"""
Serviço Financeiro: Centro de Custo, Segregação Contábil e Ciclo de Vida (RN15/RN16).
Implementa:
- RN15: Segregação contábil estrita (Centro de custo da Obra vs Fluxo consolidado da Empresa)
- RN16: Ciclo de vida financeiro e liquidação de títulos
"""
from datetime import date
from decimal import Decimal
from typing import Any, Mapping, Optional
from config.database import transaction
from repositories import financeiro_repo, obras_repo
from services.exceptions import ConflictError, NotFoundError, ValidationError
from services.money import to_money
from services.rbac import assert_roles, get_actor_id, PerfilUsuario


# ==============================================================================
# RN16: CICLO DE VIDA FINANCEIRO E LIQUIDAÇÃO
# ==============================================================================

def liquidar_titulo(
    actor: Mapping[str, Any],
    lancamento_id: int,
    data_pagamento: Optional[str] = None,
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    """
    RN16: Liquidação (baixa) de lançamento financeiro:
    - Altera status de 'PENDENTE' para 'LIQUIDADO'
    - Registra data_pagamento obrigatória.
    """
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.FINANCEIRO)
    data_pag = data_pagamento or date.today().isoformat()

    with transaction(cur) as c:
        lancamento = financeiro_repo.buscar_lancamento_com_lock(c, lancamento_id)
        if not lancamento:
            raise NotFoundError(f"Lançamento financeiro #{lancamento_id} não encontrado.")

        if lancamento["status"] != "PENDENTE":
            raise ConflictError(
                f"Lançamento #{lancamento_id} não pode ser liquidado porque seu status é '{lancamento['status']}'."
            )

        return financeiro_repo.liquidar_lancamento(c, lancamento_id, data_pag)


def cancelar_titulo(
    actor: Mapping[str, Any],
    lancamento_id: int,
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    """Cancela um título financeiro pendente (não é permitido cancelar títulos já liquidados)."""
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    with transaction(cur) as c:
        lancamento = financeiro_repo.buscar_lancamento_com_lock(c, lancamento_id)
        if not lancamento:
            raise NotFoundError(f"Lançamento financeiro #{lancamento_id} não encontrado.")

        if lancamento["status"] == "LIQUIDADO":
            raise ValidationError(
                f"Não é permitido cancelar o lançamento #{lancamento_id} já liquidado. Realize estorno por ajuste."
            )

        if lancamento["status"] == "CANCELADO":
            raise ConflictError(f"Lançamento #{lancamento_id} já está cancelado.")

        return financeiro_repo.cancelar_lancamento(c, lancamento_id)


def criar_despesa_avulsa(
    actor: Mapping[str, Any],
    descricao: str,
    valor: Any,
    data_competencia: str,
    data_vencimento: str,
    obra_id: Optional[int] = None,
    categoria: str = "DESPESA_ADMIN",
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    """Lança despesa avulsa externa (ex: custos administrativos ou despesa de obra)."""
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.FINANCEIRO)
    usuario_id = get_actor_id(actor)

    if not descricao or not descricao.strip():
        raise ValidationError("Descrição da despesa é obrigatória.")

    valor_dec = to_money(valor, "Valor da despesa")
    if valor_dec <= Decimal("0"):
        raise ValidationError("Valor da despesa deve ser maior que zero.")

    with transaction(cur) as c:
        if obra_id:
            obra = obras_repo.buscar_obra_por_id(c, obra_id)
            if not obra:
                raise NotFoundError(f"Obra #{obra_id} não encontrada.")

        return financeiro_repo.inserir_lancamento(
            c,
            obra_id=obra_id,
            tipo="DESPESA",
            natureza="EXTERNO",
            categoria=categoria,
            descricao=descricao.strip(),
            valor=valor_dec,
            data_competencia=data_competencia,
            data_vencimento=data_vencimento,
            data_pagamento=None,
            status="PENDENTE",
            origem_tabela=None,
            origem_id=None,
            usuario_id=usuario_id,
        )


# ==============================================================================
# RN15: SEGREGAÇÃO CONTÁBIL (OBRA VS EMPRESA)
# ==============================================================================

def obter_resultado_centro_custo_obra(obra_id: int, cur: Optional[Any] = None) -> dict[str, Any]:
    """
    RN15: Resultado de uma Obra (Centro de Custo):
    Resultado = Receitas + Transferências Crédito - Despesas - Transferências Débito
    (Considera lançamentos não cancelados da obra).
    """
    with transaction(cur) as c:
        obra = obras_repo.buscar_obra_por_id(c, obra_id)
        if not obra:
            raise NotFoundError(f"Obra #{obra_id} não encontrada.")

        resumo = financeiro_repo.calcular_resultado_obra(c, obra_id)
        resumo["obra_id"] = obra_id
        resumo["obra_nome"] = obra["nome"]
        resumo["valor_contrato"] = obra["valor_contrato"]
        resumo["orcamento_custo_previsto"] = obra["orcamento_custo_previsto"]
        return resumo


def obter_resultado_consolidado_empresa(cur: Optional[Any] = None) -> dict[str, Any]:
    """
    RN15: Resultado Consolidado da Empresa:
    Filtra sempre WHERE natureza = 'EXTERNO' AND status <> 'CANCELADO'.
    Resultado = Receitas Externas - Despesas Externas.
    Transferências internas JAMAIS entram neste cálculo.
    """
    with transaction(cur) as c:
        return financeiro_repo.calcular_resultado_consolidado_empresa(c)


def listar_lancamentos(
    obra_id: Optional[int] = None,
    natureza: Optional[str] = None,
    status: Optional[str] = None,
    tipo: Optional[str] = None,
    categoria: Optional[str] = None,
    data_inicio: Optional[str] = None,
    data_fim: Optional[str] = None,
    cur: Optional[Any] = None,
) -> list[dict[str, Any]]:
    with transaction(cur) as c:
        return financeiro_repo.listar_lancamentos(
            c,
            obra_id=obra_id,
            natureza=natureza,
            status=status,
            tipo=tipo,
            categoria=categoria,
            data_inicio=data_inicio,
            data_fim=data_fim,
        )
