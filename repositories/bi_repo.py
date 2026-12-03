"""
Repositório de Business Intelligence / Consultas Analíticas (2ª VA).
Consome views SQL nativas e agregações sem nunca simular dados.
"""
from typing import Any, Optional


def obter_resumo_financeiro_obras(cur: Any, obra_id: Optional[int] = None) -> list[dict[str, Any]]:
    """Consulta a view vw_resumo_financeiro_obra."""
    query = """
        SELECT * FROM vw_resumo_financeiro_obra
        WHERE (%s IS NULL OR obra_id = %s)
        ORDER BY obra_nome ASC;
    """
    cur.execute(query, (obra_id, obra_id))
    rows = cur.fetchall()
    return [dict(r) for r in rows] if rows else []


def obter_fluxo_caixa_consolidado(cur: Any) -> list[dict[str, Any]]:
    """Consulta a view vw_fluxo_caixa_consolidado_empresa (Apenas EXTERNO)."""
    query = "SELECT * FROM vw_fluxo_caixa_consolidado_empresa ORDER BY mes_referencia ASC;"
    cur.execute(query)
    rows = cur.fetchall()
    return [dict(r) for r in rows] if rows else []


def obter_desvios_consumo_etapas(cur: Any, obra_id: Optional[int] = None) -> list[dict[str, Any]]:
    """Consulta a view vw_desvio_consumo_etapa."""
    query = """
        SELECT * FROM vw_desvio_consumo_etapa
        WHERE (%s IS NULL OR obra_id = %s)
        ORDER BY obra_nome ASC, etapa_nome ASC, insumo_nome ASC;
    """
    cur.execute(query, (obra_id, obra_id))
    rows = cur.fetchall()
    return [dict(r) for r in rows] if rows else []


def obter_curva_abc_insumos(cur: Any, obra_id: Optional[int] = None) -> list[dict[str, Any]]:
    """Calcula a curva ABC de insumos pelo valor total movimentado/consumido."""
    query = """
        SELECT
            i.id AS insumo_id,
            i.codigo_sku,
            i.nome AS insumo_nome,
            i.categoria,
            COALESCE(SUM(me.valor_total), 0) AS valor_total_consumido,
            COALESCE(SUM(me.quantidade), 0) AS quantidade_total_consumida
        FROM insumos i
        JOIN movimentacoes_estoque me ON me.insumo_id = i.id
        WHERE me.tipo IN ('SAIDA_CONSUMO', 'ENTRADA_COMPRA')
          AND (%s IS NULL OR me.obra_id = %s)
        GROUP BY i.id, i.codigo_sku, i.nome, i.categoria
        ORDER BY valor_total_consumido DESC;
    """
    cur.execute(query, (obra_id, obra_id))
    rows = cur.fetchall()
    return [dict(r) for r in rows] if rows else []


def obter_economia_transferencias(cur: Any) -> dict[str, Any]:
    """KPI: Economia gerada por realocação interna de materiais entre obras."""
    query = """
        SELECT
            COUNT(*) AS total_transferencias,
            COALESCE(SUM(valor_total), 0) AS total_economizado
        FROM transferencias_obras
        WHERE status = 'CONCLUIDA';
    """
    cur.execute(query)
    row = cur.fetchone()
    return dict(row) if row else {"total_transferencias": 0, "total_economizado": 0}


def obter_taxa_alertas_requisicoes(cur: Any) -> dict[str, Any]:
    """KPI: Taxa de requisições com alerta de desperdício e corte na aprovação."""
    query = """
        SELECT
            COUNT(*) AS total_requisicoes,
            COALESCE(SUM(CASE WHEN alerta_estouro THEN 1 ELSE 0 END), 0) AS requisicoes_com_alerta,
            COALESCE(SUM(
                CASE WHEN status = 'APROVADA_COMPRA' AND quantidade_aprovada < quantidade_solicitada
                     THEN (quantidade_solicitada - quantidade_aprovada)
                     ELSE 0 END
            ), 0) AS total_quantidade_cortada
        FROM requisicoes_material;
    """
    cur.execute(query)
    row = cur.fetchone()
    return dict(row) if row else {"total_requisicoes": 0, "requisicoes_com_alerta": 0, "total_quantidade_cortada": 0}
