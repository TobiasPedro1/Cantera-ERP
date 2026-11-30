"""
Repositório Operacional: Consumo Comparativo, Avanço Físico e Apontamentos de Mão de Obra.
Apenas consultas SQL parametrizadas. Zero regra de negócio.
"""
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Optional

from repositories.pg_errors import handle_db_errors


def _normalize_date_param(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return value


# ==============================================================================
# COMPARATIVO PREVISTO VS CONSUMIDO (DIÁRIO DE OBRA)
# ==============================================================================

def obter_comparativo_previsto_consumido(
    cur: Any,
    etapa_id: int,
    insumo_id: Optional[int] = None,
) -> list[dict[str, Any]]:
    """
    Executa FULL OUTER JOIN entre `etapa_insumos_previstos` e o agregado de
    `SAIDA_CONSUMO` em `movimentacoes_estoque` para a etapa, fazendo LEFT JOIN
    com `estoque_obra` da respectiva obra.

    Insumos consumidos fora da previsão orçamentária aparecem com
    `quantidade_prevista = None`.
    """
    conditions = ["e.id = %s"]
    params: list[Any] = [etapa_id, etapa_id, etapa_id]
    if insumo_id is not None:
        conditions.append("i.id = %s")
        params.append(insumo_id)

    where_clause = " AND ".join(conditions)
    query = f"""
        SELECT
            e.id AS etapa_id,
            e.obra_id,
            e.nome AS etapa_nome,
            i.id AS insumo_id,
            i.codigo_sku,
            i.nome AS insumo_nome,
            i.categoria,
            i.unidade_medida,
            itens.quantidade_prevista,
            COALESCE(itens.consumo_acumulado, 0) AS consumo_acumulado,
            COALESCE(eo.quantidade_atual, 0) AS saldo_restante_obra
        FROM etapas_obra e
        CROSS JOIN (
            SELECT
                COALESCE(eip.insumo_id, cons.insumo_id) AS insumo_id,
                eip.quantidade_prevista,
                cons.consumo_acumulado
            FROM (
                SELECT insumo_id, quantidade_prevista
                FROM etapa_insumos_previstos
                WHERE etapa_id = %s
            ) eip
            FULL OUTER JOIN (
                SELECT insumo_id, SUM(quantidade) AS consumo_acumulado
                FROM movimentacoes_estoque
                WHERE etapa_id = %s
                  AND tipo = 'SAIDA_CONSUMO'
                GROUP BY insumo_id
            ) cons ON cons.insumo_id = eip.insumo_id
        ) itens
        JOIN insumos i ON i.id = itens.insumo_id
        LEFT JOIN estoque_obra eo ON eo.obra_id = e.obra_id AND eo.insumo_id = i.id
        WHERE {where_clause}
        ORDER BY i.nome ASC, i.id ASC;
    """
    cur.execute(query, tuple(params))
    rows = cur.fetchall()
    return [dict(r) for r in rows] if rows else []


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


def listar_historico_etapa(
    cur: Any,
    obra_id: Optional[int] = None,
    etapa_id: Optional[int] = None,
) -> list[dict[str, Any]]:
    conditions: list[str] = []
    params: list[Any] = []

    if obra_id is not None:
        conditions.append("e.obra_id = %s")
        params.append(obra_id)
    if etapa_id is not None:
        conditions.append("hae.etapa_id = %s")
        params.append(etapa_id)

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    query = f"""
        SELECT hae.*,
               e.obra_id,
               e.nome AS etapa_nome,
               e.ordem AS etapa_ordem,
               o.nome AS obra_nome,
               u.nome AS usuario_nome
        FROM historico_avanco_etapa hae
        JOIN etapas_obra e ON e.id = hae.etapa_id
        JOIN obras o ON o.id = e.obra_id
        JOIN usuarios u ON u.id = hae.usuario_id
        {where_clause}
        ORDER BY hae.created_at DESC, hae.id DESC;
    """
    cur.execute(query, tuple(params))
    rows = cur.fetchall()
    return [dict(r) for r in rows] if rows else []


# ==============================================================================
# APONTAMENTOS DE MÃO DE OBRA (Log Imutável - RN13)
# ==============================================================================

def buscar_funcionario_com_lock(cur: Any, funcionario_id: int) -> Optional[dict[str, Any]]:
    query = "SELECT * FROM funcionarios WHERE id = %s FOR UPDATE;"
    cur.execute(query, (funcionario_id,))
    row = cur.fetchone()
    return dict(row) if row else None


def somar_diarias_funcionario_data(
    cur: Any,
    funcionario_id: int,
    data_trabalho: date | str,
) -> Decimal:
    dt_str = _normalize_date_param(data_trabalho)
    query = """
        SELECT COALESCE(SUM(qtd_diarias), 0) AS total_diarias
        FROM apontamentos_mao_obra
        WHERE funcionario_id = %s
          AND data_trabalho = %s::date;
    """
    cur.execute(query, (funcionario_id, dt_str))
    row = cur.fetchone()
    val = row["total_diarias"] if row and row["total_diarias"] is not None else 0
    return Decimal(str(val))


def buscar_apontamento_duplicado(
    cur: Any,
    funcionario_id: int,
    data_trabalho: date | str,
    etapa_id: int,
) -> Optional[dict[str, Any]]:
    dt_str = _normalize_date_param(data_trabalho)
    query = """
        SELECT *
        FROM apontamentos_mao_obra
        WHERE funcionario_id = %s
          AND data_trabalho = %s::date
          AND etapa_id = %s
        LIMIT 1;
    """
    cur.execute(query, (funcionario_id, dt_str, etapa_id))
    row = cur.fetchone()
    return dict(row) if row else None


def inserir_apontamento(
    cur: Any,
    obra_id: int,
    etapa_id: int,
    funcionario_id: int,
    data_trabalho: date | str,
    qtd_diarias: Any,
    valor_diaria_snapshot: Any,
    observacao: Optional[str],
    usuario_id: str,
) -> dict[str, Any]:
    with handle_db_errors("Apontamento de Mão de Obra"):
        dt_str = _normalize_date_param(data_trabalho)
        query = """
            INSERT INTO apontamentos_mao_obra (
                obra_id, etapa_id, funcionario_id, data_trabalho,
                qtd_diarias, valor_diaria_snapshot, observacao, usuario_id
            )
            VALUES (%s, %s, %s, %s::date, %s, %s, %s, %s)
            RETURNING *;
        """
        cur.execute(
            query,
            (
                obra_id,
                etapa_id,
                funcionario_id,
                dt_str,
                qtd_diarias,
                valor_diaria_snapshot,
                observacao,
                usuario_id,
            ),
        )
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
    obra_id: Optional[int] = None,
    etapa_id: Optional[int] = None,
    data_inicio: Optional[date | str] = None,
    data_fim: Optional[date | str] = None,
) -> list[dict[str, Any]]:
    conditions: list[str] = []
    params: list[Any] = []

    if obra_id is not None:
        conditions.append("amo.obra_id = %s")
        params.append(obra_id)
    if etapa_id is not None:
        conditions.append("amo.etapa_id = %s")
        params.append(etapa_id)
    if data_inicio is not None:
        conditions.append("amo.data_trabalho >= %s::date")
        params.append(_normalize_date_param(data_inicio))
    if data_fim is not None:
        conditions.append("amo.data_trabalho <= %s::date")
        params.append(_normalize_date_param(data_fim))

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    query = f"""
        SELECT amo.*, f.nome AS funcionario_nome, f.funcao AS funcionario_funcao,
               o.nome AS obra_nome, e.nome AS etapa_nome, u.nome AS usuario_nome
        FROM apontamentos_mao_obra amo
        JOIN funcionarios f ON f.id = amo.funcionario_id
        JOIN obras o ON o.id = amo.obra_id
        JOIN etapas_obra e ON e.id = amo.etapa_id
        JOIN usuarios u ON u.id = amo.usuario_id
        {where_clause}
        ORDER BY amo.data_trabalho DESC, amo.created_at DESC, amo.id DESC;
    """
    cur.execute(query, tuple(params))
    rows = cur.fetchall()
    return [dict(r) for r in rows] if rows else []


def obter_resumo_mao_obra_obra(cur: Any, obra_id: int) -> dict[str, Any]:
    query = """
        SELECT
            COALESCE(SUM(qtd_diarias), 0) AS total_diarias,
            COALESCE(SUM(valor_total), 0) AS valor_total
        FROM apontamentos_mao_obra
        WHERE obra_id = %s;
    """
    cur.execute(query, (obra_id,))
    row = cur.fetchone()
    if not row:
        return {"total_diarias": Decimal("0.000"), "valor_total": Decimal("0.00")}
    data = dict(row)
    if data.get("total_diarias") is None:
        data["total_diarias"] = Decimal("0.000")
    if data.get("valor_total") is None:
        data["valor_total"] = Decimal("0.00")
    return data
