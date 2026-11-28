"""
Repositório Operacional: Avanço Físico e Apontamentos de Mão de Obra.
Apenas consultas SQL parametrizadas.
"""
from typing import Any, Optional
from repositories.pg_errors import handle_db_errors


# ==============================================================================
# HISTÓRICO DE AVANÇO FÍSICO (Log Imutável - RN12)
# ==============================================================================

def inserir_historico_avanco(
    cur: Any,
    etapa_id: int,
    percentual_anterior: Any,
    percentual_novo: Any,
    observacao: Optional[str],
    usuario_id: str,
) -> dict[str, Any]:
    with handle_db_errors("Histórico de Avanço de Etapa"):
        query = """
            INSERT INTO historico_avanco_etapa (
                etapa_id, percentual_anterior, percentual_novo, observacao, usuario_id
            )
            VALUES (%s, %s, %s, %s, %s)
            RETURNING *;
        """
        cur.execute(query, (etapa_id, percentual_anterior, percentual_novo, observacao, usuario_id))
        return dict(cur.fetchone())


def listar_historico_etapa(cur: Any, etapa_id: int) -> list[dict[str, Any]]:
    query = """
        SELECT hae.*, u.nome AS usuario_nome
        FROM historico_avanco_etapa hae
        JOIN usuarios u ON u.id = hae.usuario_id
        WHERE hae.etapa_id = %s
        ORDER BY hae.created_at DESC, hae.id DESC;
    """
    cur.execute(query, (etapa_id,))
    rows = cur.fetchall()
    return [dict(r) for r in rows] if rows else []


# ==============================================================================
# APONTAMENTOS DE MÃO DE OBRA (Log Imutável - RN13)
# ==============================================================================

def inserir_apontamento(
    cur: Any,
    obra_id: int,
    etapa_id: int,
    funcionario_id: int,
    data_trabalho: str,
    qtd_diarias: Any,
    valor_diaria_snapshot: Any,
    observacao: Optional[str],
    usuario_id: str,
) -> dict[str, Any]:
    with handle_db_errors("Apontamento de Mão de Obra"):
        query = """
            INSERT INTO apontamentos_mao_obra (
                obra_id, etapa_id, funcionario_id, data_trabalho,
                qtd_diarias, valor_diaria_snapshot, observacao, usuario_id
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING *;
        """
        cur.execute(query, (
            obra_id, etapa_id, funcionario_id, data_trabalho,
            qtd_diarias, valor_diaria_snapshot, observacao, usuario_id
        ))
        return dict(cur.fetchone())


def buscar_apontamento_por_id(cur: Any, apontamento_id: int) -> Optional[dict[str, Any]]:
    query = """
        SELECT amo.*, f.nome AS funcionario_nome, f.funcao AS funcionario_funcao,
               o.nome AS obra_nome, e.nome AS etapa_nome, u.nome AS usuario_nome
        FROM apontamentos_mao_obra amo
        JOIN funcionarios f ON f.id = amo.funcionario_id
        JOIN obras o ON o.id = amo.obra_id
        JOIN etapas_obra e ON e.id = amo.etapa_id
        JOIN usuarios u ON u.id = amo.usuario_id
        WHERE amo.id = %s;
    """
    cur.execute(query, (apontamento_id,))
    row = cur.fetchone()
    return dict(row) if row else None


def listar_apontamentos_obra(
    cur: Any,
    obra_id: int,
    etapa_id: Optional[int] = None,
    data_inicio: Optional[str] = None,
    data_fim: Optional[str] = None,
) -> list[dict[str, Any]]:
    query = """
        SELECT amo.*, f.nome AS funcionario_nome, f.funcao AS funcionario_funcao,
               e.nome AS etapa_nome, u.nome AS usuario_nome
        FROM apontamentos_mao_obra amo
        JOIN funcionarios f ON f.id = amo.funcionario_id
        JOIN etapas_obra e ON e.id = amo.etapa_id
        JOIN usuarios u ON u.id = amo.usuario_id
        WHERE amo.obra_id = %s
          AND (%s IS NULL OR amo.etapa_id = %s)
          AND (%s IS NULL OR amo.data_trabalho >= %s::date)
          AND (%s IS NULL OR amo.data_trabalho <= %s::date)
        ORDER BY amo.data_trabalho DESC, amo.created_at DESC;
    """
    cur.execute(query, (obra_id, etapa_id, etapa_id, data_inicio, data_inicio, data_fim, data_fim))
    rows = cur.fetchall()
    return [dict(r) for r in rows] if rows else []
