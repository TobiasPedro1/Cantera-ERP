"""
Repositório de Usuários. Apenas SQL parametrizado.
"""
from typing import Any, Optional
from repositories.pg_errors import handle_db_errors


def buscar_por_id(cur: Any, usuario_id: str) -> Optional[dict[str, Any]]:
    query = """
        SELECT id, nome, email, perfil, ativo, created_at, updated_at
        FROM usuarios
        WHERE id = %s;
    """
    cur.execute(query, (usuario_id,))
    row = cur.fetchone()
    return dict(row) if row else None


def buscar_por_email(cur: Any, email: str) -> Optional[dict[str, Any]]:
    query = """
        SELECT id, nome, email, perfil, ativo, created_at, updated_at
        FROM usuarios
        WHERE LOWER(email) = LOWER(%s);
    """
    cur.execute(query, (email.strip(),))
    row = cur.fetchone()
    return dict(row) if row else None


def listar(cur: Any, apenas_ativos: bool = True) -> list[dict[str, Any]]:
    query = """
        SELECT id, nome, email, perfil, ativo, created_at, updated_at
        FROM usuarios
        WHERE (%s = FALSE OR ativo = TRUE)
        ORDER BY nome ASC;
    """
    cur.execute(query, (apenas_ativos,))
    rows = cur.fetchall()
    return [dict(r) for r in rows] if rows else []


def inserir(cur: Any, nome: str, email: str, perfil: str) -> dict[str, Any]:
    with handle_db_errors("Usuário"):
        query = """
            INSERT INTO usuarios (nome, email, perfil)
            VALUES (%s, LOWER(%s), %s)
            RETURNING id, nome, email, perfil, ativo, created_at, updated_at;
        """
        cur.execute(query, (nome.strip(), email.strip(), perfil))
        return dict(cur.fetchone())


def atualizar(cur: Any, usuario_id: str, nome: str, perfil: str, ativo: bool) -> Optional[dict[str, Any]]:
    with handle_db_errors("Usuário"):
        query = """
            UPDATE usuarios
            SET nome = %s,
                perfil = %s,
                ativo = %s
            WHERE id = %s
            RETURNING id, nome, email, perfil, ativo, created_at, updated_at;
        """
        cur.execute(query, (nome.strip(), perfil, ativo, usuario_id))
        row = cur.fetchone()
        return dict(row) if row else None


def inativar(cur: Any, usuario_id: str) -> Optional[dict[str, Any]]:
    query = """
        UPDATE usuarios
        SET ativo = FALSE
        WHERE id = %s
        RETURNING id, nome, email, perfil, ativo;
    """
    cur.execute(query, (usuario_id,))
    row = cur.fetchone()
    return dict(row) if row else None
