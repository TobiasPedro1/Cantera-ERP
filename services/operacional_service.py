"""
Serviço Operacional / Diário de Obra.
Implementa:
- RN12: Consistência e histórico imutável de avanço físico
- RN13: Apontamento de mão de obra com reflexo automático em contas a pagar
- RFC-00 G4: Validação cruzada etapa.obra_id == obra_id
"""
from datetime import date
from decimal import Decimal
from typing import Any, Mapping, Optional
from config.database import transaction
from repositories import cadastros_repo, financeiro_repo, obras_repo, operacional_repo
from services.exceptions import NotFoundError, ValidationError
from services.money import to_money, to_pct, to_qty
from services.rbac import assert_roles, get_actor_id, PerfilUsuario


# ==============================================================================
# RN12: AVANÇO FÍSICO COM HISTÓRICO IMUTÁVEL
# ==============================================================================

def atualizar_avanco_fisico_etapa(
    actor: Mapping[str, Any],
    etapa_id: int,
    percentual_novo: Any,
    observacao: Optional[str] = None,
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    """
    RN12: Atualizar avanço físico de uma etapa:
    - 0 <= P_novo <= 100
    - Executa em uma mesma transação:
      1. Atualiza etapas_obra.percentual_concluido (e status para 'CONCLUIDA' se 100%, 'EM_ANDAMENTO' se > 0)
      2. Insere registro append-only em historico_avanco_etapa.
    """
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.ENCARREGADO)
    usuario_id = get_actor_id(actor)
    p_novo = to_pct(percentual_novo, "Percentual de avanço")

    with transaction(cur) as c:
        etapa = obras_repo.buscar_etapa_com_lock(c, etapa_id)
        if not etapa:
            raise NotFoundError(f"Etapa #{etapa_id} não encontrada.")

        p_anterior = to_pct(etapa["percentual_concluido"], "Percentual anterior")
        if p_novo == p_anterior:
            raise ValidationError(
                f"RN12: O novo percentual ({p_novo:.2f}%) deve ser diferente do percentual atual ({p_anterior:.2f}%)."
            )

        # Determina o novo status da etapa
        if p_novo >= Decimal("100"):
            novo_status = "CONCLUIDA"
        elif p_novo > Decimal("0"):
            novo_status = "EM_ANDAMENTO"
        else:
            novo_status = "NAO_INICIADA"

        # 1. Atualiza a etapa
        etapa_atualizada = obras_repo.atualizar_percentual_etapa(c, etapa_id, p_novo, novo_status)

        # 2. Grava histórico imutável
        operacional_repo.inserir_historico_avanco(
            c,
            etapa_id=etapa_id,
            percentual_anterior=p_anterior,
            percentual_novo=p_novo,
            observacao=observacao,
            usuario_id=usuario_id,
        )

        return etapa_atualizada


def listar_historico_avanco(etapa_id: int, cur: Optional[Any] = None) -> list[dict[str, Any]]:
    with transaction(cur) as c:
        return operacional_repo.listar_historico_etapa(c, etapa_id)


# ==============================================================================
# RN13: APONTAMENTO DE MÃO DE OBRA COM REFLEXO FINANCEIRO
# ==============================================================================

def apontar_mao_de_obra(
    actor: Mapping[str, Any],
    obra_id: int,
    etapa_id: int,
    funcionario_id: int,
    qtd_diarias: Any,
    data_trabalho: Optional[str] = None,
    data_vencimento_financeiro: Optional[str] = None,
    observacao: Optional[str] = None,
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    """
    RN13: Apontamento de Mão de Obra com reflexo financeiro:
    1. Valida que etapa pertence à obra (RFC-00 G4).
    2. Busca valor_diaria_atual do funcionário e congela em valor_diaria_snapshot.
    3. Calcula valor_total = round(qtd_diarias * valor_diaria_snapshot, 2).
    4. Na mesma transação:
       - Grava em apontamentos_mao_obra
       - Insere lançamento em lancamentos_financeiros (DESPESA, EXTERNO, MAO_DE_OBRA, PENDENTE).
    """
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.ENCARREGADO)
    usuario_id = get_actor_id(actor)
    diarias_dec = to_qty(qtd_diarias, "Quantidade de diárias")

    if diarias_dec <= Decimal("0"):
        raise ValidationError("Quantidade de diárias deve ser maior que zero.")

    data_trab = data_trabalho or date.today().isoformat()
    data_venc = data_vencimento_financeiro or data_trab

    with transaction(cur) as c:
        # G4: Validação cruzada etapa.obra_id == obra_id
        etapa = obras_repo.buscar_etapa_por_id(c, etapa_id)
        if not etapa:
            raise NotFoundError(f"Etapa #{etapa_id} não encontrada.")
        if etapa["obra_id"] != obra_id:
            raise ValidationError(f"A etapa #{etapa_id} não pertence à obra #{obra_id}.")

        func = cadastros_repo.buscar_funcionario_por_id(c, funcionario_id)
        if not func:
            raise NotFoundError(f"Funcionário #{funcionario_id} não encontrado.")
        if not func["ativo"]:
            raise ValidationError(f"Funcionário #{funcionario_id} ({func['nome']}) está inativo.")

        # Snapshot do valor da diária atual
        valor_diaria_snapshot = to_money(func["valor_diaria_atual"], "Valor da diária snapshot")
        valor_total = to_money(diarias_dec * valor_diaria_snapshot, "Valor total do apontamento")

        # 1. Grava apontamento
        apontamento = operacional_repo.inserir_apontamento(
            c,
            obra_id=obra_id,
            etapa_id=etapa_id,
            funcionario_id=funcionario_id,
            data_trabalho=data_trab,
            qtd_diarias=diarias_dec,
            valor_diaria_snapshot=valor_diaria_snapshot,
            observacao=observacao,
            usuario_id=usuario_id,
        )
        apontamento_id = apontamento["id"]

        # 2. Gera lançamento financeiro (Conta a Pagar de mão de obra)
        financeiro_repo.inserir_lancamento(
            c,
            obra_id=obra_id,
            tipo="DESPESA",
            natureza="EXTERNO",
            categoria="MAO_DE_OBRA",
            descricao=f"Mão de obra - {func['nome']} ({diarias_dec:.2f} diárias em {etapa['nome']})",
            valor=valor_total,
            data_competencia=data_trab,
            data_vencimento=data_venc,
            data_pagamento=None,
            status="PENDENTE",
            origem_tabela="apontamentos_mao_obra",
            origem_id=apontamento_id,
            usuario_id=usuario_id,
        )

        return operacional_repo.buscar_apontamento_por_id(c, apontamento_id)


def listar_apontamentos_obra(
    obra_id: int,
    etapa_id: Optional[int] = None,
    data_inicio: Optional[str] = None,
    data_fim: Optional[str] = None,
    cur: Optional[Any] = None,
) -> list[dict[str, Any]]:
    with transaction(cur) as c:
        return operacional_repo.listar_apontamentos_obra(c, obra_id, etapa_id, data_inicio, data_fim)
