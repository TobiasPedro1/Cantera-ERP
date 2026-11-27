from contextlib import contextmanager
from typing import Any, Iterator

import psycopg2
from psycopg2.extras import RealDictCursor
from psycopg2.pool import ThreadedConnectionPool
import streamlit as st


@st.cache_resource
def _get_pool() -> ThreadedConnectionPool:
    db_url = st.secrets["database"]["url"]
    return ThreadedConnectionPool(
        minconn=1,
        maxconn=10,
        dsn=db_url,
        cursor_factory=RealDictCursor,
    )


def _acquire_connection():
    pool = _get_pool()
    conn = pool.getconn()
    try:
        # Valida se a conexão do pool não foi encerrada por ociosidade no Supabase
        with conn.cursor() as cur:
            cur.execute("SELECT 1;")
        conn.rollback()
        return conn
    except (psycopg2.OperationalError, psycopg2.InterfaceError):
        pool.putconn(conn, close=True)
        return pool.getconn()


@contextmanager
def transaction() -> Iterator[Any]:
    """
    Abre um cursor dentro de uma transação atômica.
    Faz COMMIT ao sair sem erros e ROLLBACK automático em caso de exceção.

    Uso nos services:
        with transaction() as cur:
            cur.execute("INSERT INTO ...", (...))
            cur.execute("UPDATE ...", (...))
    """
    pool = _get_pool()
    conn = _acquire_connection()
    broken = False
    try:
        with conn.cursor() as cur:
            yield cur
        conn.commit()
    except (psycopg2.OperationalError, psycopg2.InterfaceError):
        broken = True
        raise
    except Exception:
        conn.rollback()
        raise
    finally:
        pool.putconn(conn, close=broken)


def fetch_all(query: str, params: tuple | dict | None = None) -> list[dict[str, Any]]:
    with transaction() as cur:
        cur.execute(query, params)
        return [dict(row) for row in cur.fetchall()]


def fetch_one(query: str, params: tuple | dict | None = None) -> dict[str, Any] | None:
    with transaction() as cur:
        cur.execute(query, params)
        row = cur.fetchone()
        return dict(row) if row else None


def execute(query: str, params: tuple | dict | None = None) -> None:
    with transaction() as cur:
        cur.execute(query, params)