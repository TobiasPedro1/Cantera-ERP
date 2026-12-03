import os
from contextlib import contextmanager
from typing import Any, Callable, Iterator, Optional

import psycopg2
from psycopg2.extras import RealDictCursor
from psycopg2.pool import ThreadedConnectionPool

# Optional Streamlit import for headless/pytest execution
try:
    import streamlit as st
    HAS_STREAMLIT = True
except ImportError:
    st = None
    HAS_STREAMLIT = False

_POOL: Optional[ThreadedConnectionPool] = None
_CUSTOM_CONNECTION_PROVIDER: Optional[Callable[[], Any]] = None


def set_test_connection_provider(provider: Optional[Callable[[], Any]]) -> None:
    """Allows testing harnesses to inject custom or mocked connections."""
    global _CUSTOM_CONNECTION_PROVIDER
    _CUSTOM_CONNECTION_PROVIDER = provider


def _normalize_dsn(url: str) -> str:
    for prefix in ("postgresql+psycopg2://", "postgres+psycopg2://", "postgresql+psycopg://"):
        if url.startswith(prefix):
            return "postgresql://" + url[len(prefix):]
    return url


def _get_database_url() -> str:
    # 1. Environment variable priority (RFC-00 G3)
    env_url = os.getenv("DATABASE_URL")
    if env_url:
        return _normalize_dsn(env_url)

    # 2. Streamlit secrets fallback
    if HAS_STREAMLIT and hasattr(st, "secrets"):
        try:
            return _normalize_dsn(st.secrets["database"]["url"])
        except Exception:
            pass

    return "postgresql://postgres:postgres@localhost:5432/postgres"


def _get_pool() -> ThreadedConnectionPool:
    global _POOL
    if _POOL is None:
        db_url = _get_database_url()
        _POOL = ThreadedConnectionPool(
            minconn=1,
            maxconn=10,
            dsn=db_url,
            cursor_factory=RealDictCursor,
        )
    return _POOL


def _acquire_connection():
    if _CUSTOM_CONNECTION_PROVIDER is not None:
        return _CUSTOM_CONNECTION_PROVIDER()

    pool = _get_pool()
    conn = pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT 1;")
        conn.rollback()
        return conn
    except (psycopg2.OperationalError, psycopg2.InterfaceError):
        pool.putconn(conn, close=True)
        return pool.getconn()


@contextmanager
def transaction(cur: Optional[Any] = None) -> Iterator[Any]:
    """
    Abre um cursor dentro de uma transação atômica.
    Se `cur` já for fornecido (passado de outro serviço/repositório), reutiliza-o sem comitar prematuramente.
    Caso contrário, adquire uma conexão, faz COMMIT ao sair sem erros e ROLLBACK automático em caso de exceção.

    Uso nos services:
        with transaction(cur) as c:
            repo.salvar(c, ...)
    """
    if cur is not None:
        yield cur
        return

    conn = _acquire_connection()
    # Se for uma conexão customizada de teste
    if _CUSTOM_CONNECTION_PROVIDER is not None:
        try:
            with conn.cursor() as c:
                yield c
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        return

    pool = _get_pool()
    broken = False
    try:
        with conn.cursor() as c:
            yield c
        conn.commit()
    except (psycopg2.OperationalError, psycopg2.InterfaceError):
        broken = True
        raise
    except Exception:
        conn.rollback()
        raise
    finally:
        pool.putconn(conn, close=broken)


def fetch_all(query: str, params: tuple | dict | None = None, cur: Optional[Any] = None) -> list[dict[str, Any]]:
    with transaction(cur) as c:
        c.execute(query, params)
        rows = c.fetchall()
        return [dict(row) for row in rows] if rows else []


def fetch_one(query: str, params: tuple | dict | None = None, cur: Optional[Any] = None) -> dict[str, Any] | None:
    with transaction(cur) as c:
        c.execute(query, params)
        row = c.fetchone()
        return dict(row) if row else None


def execute(query: str, params: tuple | dict | None = None, cur: Optional[Any] = None) -> None:
    with transaction(cur) as c:
        c.execute(query, params)
