"""
Mapeamento de exceções do PostgreSQL / psycopg2 para a hierarquia de domínio CanteraError.
"""
from contextlib import contextmanager
from typing import Iterator
import sqlite3
import psycopg2
from services.exceptions import ConflictError, NotFoundError, ValidationError, CanteraError


@contextmanager
def handle_db_errors(entity_name: str = "Registro") -> Iterator[None]:
    try:
        yield
    except sqlite3.IntegrityError as e:
        msg = str(e).strip()
        msg_upper = msg.upper()
        if "UNIQUE" in msg_upper:
            raise ConflictError(f"{entity_name} já existe com esses dados identificadores ({msg}).") from e
        elif "FOREIGN KEY" in msg_upper:
            raise NotFoundError(f"Referência inválida ou não encontrada em {entity_name} ({msg}).") from e
        elif "CHECK" in msg_upper:
            raise ValidationError(f"Restrição de integridade violada em {entity_name} ({msg}).") from e
        else:
            raise ConflictError(f"Erro de integridade de dados ao processar {entity_name}: {msg}") from e
    except psycopg2.IntegrityError as e:
        pgcode = getattr(e, "pgcode", None)
        diag = getattr(e, "diag", None)
        constraint_name = getattr(diag, "constraint_name", "") if diag else ""
        msg = str(e).strip()

        if pgcode == "23505":  # unique_violation
            raise ConflictError(f"{entity_name} já existe com esses dados identificadores ({constraint_name or msg}).") from e
        elif pgcode == "23503":  # foreign_key_violation
            raise NotFoundError(f"Referência inválida ou não encontrada em {entity_name} ({constraint_name or msg}).") from e
        elif pgcode == "23514":  # check_violation
            raise ValidationError(f"Restrição de integridade violada em {entity_name} ({constraint_name or msg}).") from e
        else:
            raise ValidationError(f"Erro de integridade de dados ao processar {entity_name}: {msg}") from e
    except (psycopg2.Error, sqlite3.Error) as e:
        raise CanteraError(f"Erro de banco de dados em {entity_name}: {e}") from e
