"""
Serviço Comercial / Vendas e Medições.
Implementa:
- RN14: Faturamento de medições com trava do valor de contrato
- Aprovação e contratação de obras (ORCAMENTO -> EM_ANDAMENTO)
"""
from decimal import Decimal
from typing import Any, Mapping, Optional
from config.database import transaction
from repositories import comercial_repo, financeiro_repo, obras_repo
from services.exceptions import ConflictError, NotFoundError, ValidationError
from services.money import to_money, to_pct
from services.rbac import assert_roles, get_actor_id, PerfilUsuario


def aprovar_contrato_obra(
    actor: Mapping[str, Any],
    obra_id: int,
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    """Aprova a proposta/orçamento de uma obra, mudando seu status para EM_ANDAMENTO."""
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    with transaction(cur) as c:
        obra = obras_repo.buscar_obra_por_id(c, obra_id)
        if not obra:
            raise NotFoundError(f"Obra #{obra_id} não encontrada.")

        if obra["status"] != "ORCAMENTO":
            raise ConflictError(f"Obra #{obra_id} já possui status '{obra['status']}'.")

        valor_contrato = to_money(obra["valor_contrato"])
        if valor_contrato <= Decimal("0"):
            raise ValidationError("Obra não pode ser aprovada com valor de contrato zerado.")

        return obras_repo.atualizar_status_obra(c, obra_id, "EM_ANDAMENTO")


# ==============================================================================
# RN14: MEDIÇÕES DE VENDA E FATURAMENTO
# ==============================================================================

def emitir_medicao(
    actor: Mapping[str, Any],
    obra_id: int,
    descricao: str,
    percentual_medido: Any,
    valor_medicao: Any,
    data_medicao: str,
    data_vencimento: str,
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    """
    RN14: Emissão de Medição de Venda (status inicial RASCUNHO):
    - Obra não pode estar em 'ORCAMENTO' ou 'CANCELADA'.
    - Valida que valor_medicao + medições já aprovadas/faturadas <= obras.valor_contrato.
    """
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    usuario_id = get_actor_id(actor)

    if not descricao or not descricao.strip():
        raise ValidationError("Descrição da medição é obrigatória.")

    pct_dec = to_pct(percentual_medido, "Percentual medido")
    valor_dec = to_money(valor_medicao, "Valor da medição")

    if pct_dec <= Decimal("0"):
        raise ValidationError("Percentual medido deve ser maior que zero.")
    if valor_dec <= Decimal("0"):
        raise ValidationError("Valor da medição deve ser maior que zero.")

    with transaction(cur) as c:
        obra = obras_repo.buscar_obra_por_id(c, obra_id)
        if not obra:
            raise NotFoundError(f"Obra #{obra_id} não encontrada.")

        # RN14: Só permitido faturar medições para obras com status diferente de ORCAMENTO e CANCELADA
        if obra["status"] in ("ORCAMENTO", "CANCELADA"):
            raise ValidationError(
                f"RN14: Não é permitido emitir ou faturar medições para obras em status '{obra['status']}'."
            )

        valor_contrato = to_money(obra["valor_contrato"], "Valor do contrato")

        # RN14: Validação de teto acumulado de medições
        ja_medido = to_money(comercial_repo.somar_medicoes_faturadas_e_aprovadas(c, obra_id))
        if ja_medido + valor_dec > valor_contrato:
            excedente = (ja_medido + valor_dec) - valor_contrato
            raise ValidationError(
                f"RN14: Valor da medição (R$ {valor_dec:.2f}) excede o saldo contratual restante da obra. "
                f"Contrato: R$ {valor_contrato:.2f}, Já medido/aprovado: R$ {ja_medido:.2f}, Excedente: R$ {excedente:.2f}."
            )

        proximo_numero = comercial_repo.obter_proximo_numero_medicao(c, obra_id)

        return comercial_repo.inserir_medicao(
            c,
            obra_id=obra_id,
            numero_medicao=proximo_numero,
            descricao=descricao.strip(),
            percentual_medido=pct_dec,
            valor_medicao=valor_dec,
            data_medicao=data_medicao,
            data_vencimento=data_vencimento,
            usuario_id=usuario_id,
        )


def aprovar_medicao(
    actor: Mapping[str, Any],
    medicao_id: int,
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    """Aprova uma medição em RASCUNHO (status RASCUNHO -> APROVADA)."""
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    with transaction(cur) as c:
        medicao = comercial_repo.buscar_medicao_com_lock(c, medicao_id)
        if not medicao:
            raise NotFoundError(f"Medição #{medicao_id} não encontrada.")

        if medicao["status"] != "RASCUNHO":
            raise ConflictError(f"Medição #{medicao_id} está com status '{medicao['status']}', não pode ser aprovada.")

        # Revalida teto do contrato contra medições aprovadas/faturadas concorrentes
        obra = obras_repo.buscar_obra_por_id(c, medicao["obra_id"])
        valor_contrato = to_money(obra["valor_contrato"])
        ja_medido = to_money(
            comercial_repo.somar_medicoes_faturadas_e_aprovadas(c, medicao["obra_id"], exceto_medicao_id=medicao_id)
        )
        valor_medicao = to_money(medicao["valor_medicao"])

        if ja_medido + valor_medicao > valor_contrato:
            raise ValidationError("RN14: Teto de contrato ultrapassado por medições aprovadas simultaneamente.")

        return comercial_repo.atualizar_status_medicao(c, medicao_id, "APROVADA")


def faturar_medicao(
    actor: Mapping[str, Any],
    medicao_id: int,
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    """
    RN14: Transação atômica ao mudar medição para FATURADA:
    1. Atualiza status da medição para 'FATURADA'.
    2. Insere lançamento em lancamentos_financeiros:
       - tipo = 'RECEITA'
       - natureza = 'EXTERNO'
       - categoria = 'MEDICAO_CLIENTE'
       - status = 'PENDENTE'
       - origem_tabela = 'medicoes_venda'
       - origem_id = medicao.id
    """
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    usuario_id = get_actor_id(actor)

    with transaction(cur) as c:
        medicao = comercial_repo.buscar_medicao_com_lock(c, medicao_id)
        if not medicao:
            raise NotFoundError(f"Medição #{medicao_id} não encontrada.")

        if medicao["status"] not in ("RASCUNHO", "APROVADA"):
            raise ConflictError(f"Medição #{medicao_id} não pode ser faturada no status '{medicao['status']}'.")

        obra = obras_repo.buscar_obra_por_id(c, medicao["obra_id"])
        if obra["status"] in ("ORCAMENTO", "CANCELADA"):
            raise ValidationError(
                f"RN14: Não é permitido faturar medições de obras em status '{obra['status']}'."
            )

        # 1. Atualiza status da medição
        medicao_faturada = comercial_repo.atualizar_status_medicao(c, medicao_id, "FATURADA")

        # 2. Gera lançamento financeiro (Conta a Receber)
        valor_medicao = to_money(medicao["valor_medicao"], "Valor da medição")
        financeiro_repo.inserir_lancamento(
            c,
            obra_id=medicao["obra_id"],
            tipo="RECEITA",
            natureza="EXTERNO",
            categoria="MEDICAO_CLIENTE",
            descricao=f"Faturamento Medição #{medicao['numero_medicao']} - {medicao['descricao']} ({obra['nome']})",
            valor=valor_medicao,
            data_competencia=medicao["data_medicao"],
            data_vencimento=medicao["data_vencimento"],
            data_pagamento=None,
            status="PENDENTE",
            origem_tabela="medicoes_venda",
            origem_id=medicao_id,
            usuario_id=usuario_id,
        )

        return medicao_faturada


def listar_medicoes(obra_id: int, cur: Optional[Any] = None) -> list[dict[str, Any]]:
    with transaction(cur) as c:
        return comercial_repo.listar_medicoes_obra(c, obra_id)
