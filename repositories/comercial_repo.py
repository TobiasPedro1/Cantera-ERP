"""
Repositório Comercial: Medições de Venda.
Apenas consultas SQL parametrizadas.
"""
from typing import Any, Optional
from repositories.pg_errors import handle_db_errors


def inserir_medicao(
    cur: Any,
    obra_id: int,
    numero_medicao: int,
    descricao: str,
    percentual_medido: Any,
    valor_medicao: Any,
    data_medicao: str,
    data_vencimento: str,
    usuario_id: str,
) -> dict[str, Any]:
    with handle_db_errors("Medição de Venda"):
        query = """
            INSERT INTO medicoes_venda (
                obra_id, numero_medicao, descricao, percentual_medido,
                valor_medicao, data_medicao, data_vencimento, status, usuario_id
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, 'RASCUNHO', %s)
            RETURNING *;
        """
        cur.execute(query, (
            obra_id, numero_medicao, descricao.strip(), percentual_medido,
            valor_medicao, data_medicao, data_vencimento, usuario_id
        ))
        return dict(cur.fetchone())


def buscar_medicao_por_id(cur: Any, medicao_id: int) -> Optional[dict[str, Any]]:
    query = """
        SELECT mv.*, o.nome AS obra_nome, o.valor_contrato, u.nome AS usuario_nome
        FROM medicoes_venda mv
        JOIN obras o ON o.id = mv.obra_id
        JOIN usuarios u ON u.id = mv.usuario_id
        WHERE mv.id = %s;
    """
    cur.execute(query, (medicao_id,))
    row = cur.fetchone()
    return dict(row) if row else None


def buscar_medicao_com_lock(cur: Any, medicao_id: int) -> Optional[dict[str, Any]]:
    query = "SELECT * FROM medicoes_venda WHERE id = %s FOR UPDATE;"
    cur.execute(query, (medicao_id,))
    row = cur.fetchone()
    return dict(row) if row else None


def listar_medicoes_obra(cur: Any, obra_id: int) -> list[dict[str, Any]]:
    query = """
        SELECT mv.*, u.nome AS usuario_nome
        FROM medicoes_venda mv
        JOIN usuarios u ON u.id = mv.usuario_id
        WHERE mv.obra_id = %s
        ORDER BY mv.numero_medicao ASC;
    """
    cur.execute(query, (obra_id,))
    rows = cur.fetchall()
    return [dict(r) for r in rows] if rows else []


def obter_proximo_numero_medicao(cur: Any, obra_id: int) -> int:
    query = "SELECT COALESCE(MAX(numero_medicao), 0) + 1 AS proximo FROM medicoes_venda WHERE obra_id = %s;"
    cur.execute(query, (obra_id,))
    row = cur.fetchone()
    return int(row["proximo"]) if row else 1


def somar_medicoes_faturadas_e_aprovadas(cur: Any, obra_id: int, exceto_medicao_id: Optional[int] = None) -> Any:
    """RN14: Soma medições APROVADAS ou FATURADAS para validar teto do contrato."""
    query = """
        SELECT COALESCE(SUM(valor_medicao), 0) AS total_medido
        FROM medicoes_venda
        WHERE obra_id = %s
          AND status IN ('APROVADA', 'FATURADA')
          AND (%s IS NULL OR id <> %s);
    """
    cur.execute(query, (obra_id, exceto_medicao_id, exceto_medicao_id))
    row = cur.fetchone()
    return row["total_medido"] if row else 0


def atualizar_status_medicao(cur: Any, medicao_id: int, novo_status: str) -> Optional[dict[str, Any]]:
    with handle_db_errors("Medição de Venda"):
        query = """
            UPDATE medicoes_venda
            SET status = %s
            WHERE id = %s
            RETURNING *;
        """
        cur.execute(query, (novo_status, medicao_id))
        row = cur.fetchone()
        return dict(row) if row else None
