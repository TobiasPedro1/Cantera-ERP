"""
Serviço de Business Intelligence e KPIs Analíticos (2ª VA).
Consome o banco transacional diretamente sem dados simulados.
"""
from typing import Any, Optional
from config.database import transaction
from repositories import bi_repo


def obter_resumo_financeiro_obras(obra_id: Optional[int] = None, cur: Optional[Any] = None) -> list[dict[str, Any]]:
    """Lê da view nativa vw_resumo_financeiro_obra."""
    with transaction(cur) as c:
        return bi_repo.obter_resumo_financeiro_obras(c, obra_id)


def obter_fluxo_caixa_consolidado(cur: Optional[Any] = None) -> list[dict[str, Any]]:
    """Lê da view nativa vw_fluxo_caixa_consolidado_empresa (Apenas EXTERNO)."""
    with transaction(cur) as c:
        return bi_repo.obter_fluxo_caixa_consolidado(c)


def obter_desvios_consumo_etapas(obra_id: Optional[int] = None, cur: Optional[Any] = None) -> list[dict[str, Any]]:
    """Lê da view nativa vw_desvio_consumo_etapa."""
    with transaction(cur) as c:
        return bi_repo.obter_desvios_consumo_etapas(c, obra_id)


def obter_curva_abc_insumos(obra_id: Optional[int] = None, cur: Optional[Any] = None) -> list[dict[str, Any]]:
    """Retorna ranking dos insumos por volume financeiro consumido."""
    with transaction(cur) as c:
        return bi_repo.obter_curva_abc_insumos(c, obra_id)


def obter_economia_transferencias(cur: Optional[Any] = None) -> dict[str, Any]:
    """KPI da 2ª VA: Total economizado pela realocação entre obras."""
    with transaction(cur) as c:
        return bi_repo.obter_economia_transferencias(c)


def obter_taxa_alertas_desperdicio(cur: Optional[Any] = None) -> dict[str, Any]:
    """KPI da 2ª VA: Taxa de requisições com alerta de estouro e valor cortado."""
    with transaction(cur) as c:
        return bi_repo.obter_taxa_alertas_requisicoes(c)
