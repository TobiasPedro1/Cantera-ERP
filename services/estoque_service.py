"""
Serviço de Estoque Multi-Obra, Movimentações e Transferências.
Implementa:
- RN08: Proibição de estoque negativo com locks determinísticos (RFC-00 G2)
- RN09: Custo médio ponderado por obra
- RN10: Recebimento atômico de pedido de compra
- RN11: Transferência atômica entre obras com compensação financeira interna ("Uma obra compra a outra")
"""
from datetime import date
from decimal import Decimal
from typing import Any, Mapping, Optional
from config.database import transaction
from repositories import compras_repo, estoque_repo, financeiro_repo, obras_repo
from services.exceptions import (
    ConflictError,
    EstoqueInsuficienteError,
    NotFoundError,
    ValidationError,
)
from services.money import to_money, to_qty, to_unit_cost
from services.rbac import assert_roles, get_actor_id, PerfilUsuario


# ==============================================================================
# RN09: CUSTO MÉDIO PONDERADO POR OBRA
# ==============================================================================

def calcular_novo_custo_medio(
    qtd_atual: Decimal,
    custo_medio_atual: Decimal,
    qtd_nova: Decimal,
    preco_novo: Decimal,
) -> tuple[Decimal, Decimal]:
    """
    RN09:
    C_novo = ((Q_atual * C_atual) + (Q_nova * P_novo)) / (Q_atual + Q_nova)
    Retorna (nova_quantidade, novo_custo_medio_unitario).
    """
    qtd_total = qtd_atual + qtd_nova
    if qtd_total <= Decimal("0"):
        return Decimal("0.000"), Decimal("0.0000")

    valor_atual = qtd_atual * custo_medio_atual
    valor_novo = qtd_nova * preco_novo
    custo_medio_ponderado = (valor_atual + valor_novo) / qtd_total

    return to_qty(qtd_total), to_unit_cost(custo_medio_ponderado)


# ==============================================================================
# RN10: RECEBIMENTO ATÔMICO DE COMPRA
# ==============================================================================

def receber_pedido_compra(
    actor: Mapping[str, Any],
    pedido_id: int,
    data_vencimento_financeiro: Optional[str] = None,
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    """
    RN10: Confirmar recebimento de pedido de compra (status ABERTO -> RECEBIDO)
    executando em uma única transação PostgreSQL:
    1. Valida pedido ABERTO com >= 1 item.
    2. Atualiza pedidos_compra.status = 'RECEBIDO'.
    3. Para cada item: atualiza estoque_obra (RN09) e insere movimentacoes_estoque (ENTRADA_COMPRA).
    4. Insere lancamentos_financeiros (DESPESA, EXTERNO, COMPRA_MATERIAL, PENDENTE).
    """
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    usuario_id = get_actor_id(actor)

    with transaction(cur) as c:
        pedido = compras_repo.buscar_pedido_compra_com_lock(c, pedido_id)
        if not pedido:
            raise NotFoundError(f"Pedido de compra #{pedido_id} não encontrado.")

        if pedido["status"] != "ABERTO":
            raise ConflictError(f"Pedido #{pedido_id} não pode ser recebido porque seu status é '{pedido['status']}'.")

        itens = compras_repo.listar_itens_pedido(c, pedido_id)
        if not itens:
            raise ValidationError(f"Pedido #{pedido_id} não possui itens para receber.")

        obra_id = pedido["obra_id"]
        valor_total_pedido = to_money(pedido["valor_total"], "Valor total do pedido")

        # 1. Atualiza status do pedido
        compras_repo.atualizar_status_pedido_compra(c, pedido_id, "RECEBIDO")

        # 2. Atualiza estoque e registra movimentações para cada item
        for item in itens:
            insumo_id = item["insumo_id"]
            qtd_item = to_qty(item["quantidade"], "Quantidade do item")
            preco_item = to_unit_cost(item["preco_unitario"], "Preço unitário")

            # Lock no estoque da obra
            estoque_atual = estoque_repo.buscar_estoque_com_lock(c, obra_id, insumo_id)
            if estoque_atual:
                q_atual = to_qty(estoque_atual["quantidade_atual"])
                c_atual = to_unit_cost(estoque_atual["custo_medio_unitario"])
                q_nova, c_novo = calcular_novo_custo_medio(q_atual, c_atual, qtd_item, preco_item)
                estoque_repo.atualizar_saldo_e_custo(c, estoque_atual["id"], q_nova, c_novo)
            else:
                q_nova = qtd_item
                c_novo = preco_item
                estoque_repo.upsert_estoque(c, obra_id, insumo_id, q_nova, c_novo)

            # Grava movimentação imutável
            estoque_repo.inserir_movimentacao(
                c,
                obra_id=obra_id,
                insumo_id=insumo_id,
                etapa_id=None,
                tipo="ENTRADA_COMPRA",
                quantidade=qtd_item,
                custo_unitario_snapshot=preco_item,
                referencia_tabela="pedidos_compra",
                referencia_id=pedido_id,
                observacao=f"Recebimento de compra do Pedido #{pedido_id}",
                usuario_id=usuario_id,
            )

        # 3. Gera lançamento financeiro (Conta a Pagar)
        hoje = date.today().isoformat()
        vencimento = data_vencimento_financeiro or hoje
        financeiro_repo.inserir_lancamento(
            c,
            obra_id=obra_id,
            tipo="DESPESA",
            natureza="EXTERNO",
            categoria="COMPRA_MATERIAL",
            descricao=f"Compra de materiais - Pedido #{pedido_id}",
            valor=valor_total_pedido,
            data_competencia=hoje,
            data_vencimento=vencimento,
            data_pagamento=None,
            status="PENDENTE",
            origem_tabela="pedidos_compra",
            origem_id=pedido_id,
            usuario_id=usuario_id,
        )

        return compras_repo.buscar_pedido_compra_por_id(c, pedido_id)


# ==============================================================================
# RN11: TRANSFERÊNCIA ENTRE OBRAS ("UMA OBRA COMPRA A OUTRA")
# ==============================================================================

def transferir_entre_obras(
    actor: Mapping[str, Any],
    obra_origem_id: int,
    obra_destino_id: int,
    insumo_id: int,
    quantidade: Any,
    requisicao_id: Optional[int] = None,
    observacao: Optional[str] = None,
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    """
    RN11: Transação Atômica de Transferência entre Obras:
    - Origem e destino obrigatoriamente distintos.
    - Locks determinísticos ordenados por (obra_id ASC, insumo_id ASC) (RFC-00 G2).
    - Validação de saldo na origem com bloqueio (RN08).
    - Decrementa origem (SAIDA_TRANSFERENCIA) e incrementa destino (ENTRADA_TRANSFERENCIA + RN09).
    - Inserção de DOIS lançamentos financeiros INTERNOS liquidados (Crédito na Origem, Débito no Destino).
    - Se requisicao_id informada, atualiza status para 'ATENDIDA_TRANSFERENCIA'.
    """
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    usuario_id = get_actor_id(actor)

    if obra_origem_id == obra_destino_id:
        raise ValidationError("Obra de origem e destino não podem ser iguais.")

    qtd_transf = to_qty(quantidade, "Quantidade a transferir")
    if qtd_transf <= Decimal("0"):
        raise ValidationError("Quantidade a transferir deve ser maior que zero.")

    with transaction(cur) as c:
        # 1. Locks determinísticos para evitar deadlock (RFC-00 G2)
        pares_locks = [(obra_origem_id, insumo_id), (obra_destino_id, insumo_id)]
        locks = estoque_repo.buscar_estoque_multiplo_com_lock(c, pares_locks)

        estoque_origem = locks.get((obra_origem_id, insumo_id))
        if not estoque_origem:
            raise EstoqueInsuficienteError(
                f"RN08: Insumo #{insumo_id} não possui saldo cadastrado na obra de origem #{obra_origem_id}."
            )

        saldo_origem = to_qty(estoque_origem["quantidade_atual"], "Saldo de origem")
        if saldo_origem < qtd_transf:
            raise EstoqueInsuficienteError(
                f"RN08: Saldo insuficiente na obra de origem #{obra_origem_id}. Disponível: {saldo_origem}, Requerido: {qtd_transf}."
            )

        custo_unitario = to_unit_cost(estoque_origem["custo_medio_unitario"], "Custo unitário da origem")
        valor_total = to_money(qtd_transf * custo_unitario, "Valor total da transferência")

        # 2. Grava registro da transferência
        transf = estoque_repo.inserir_transferencia(
            c,
            obra_origem_id=obra_origem_id,
            obra_destino_id=obra_destino_id,
            insumo_id=insumo_id,
            requisicao_id=requisicao_id,
            quantidade=qtd_transf,
            custo_unitario=custo_unitario,
            status="CONCLUIDA",
            observacao=observacao,
            solicitado_por=usuario_id,
            aprovado_por=usuario_id,
        )
        transf_id = transf["id"]

        # 3. Decrementa estoque na Obra Origem e registra SAIDA_TRANSFERENCIA
        novo_saldo_origem = saldo_origem - qtd_transf
        estoque_repo.atualizar_saldo_e_custo(
            c, estoque_origem["id"], novo_saldo_origem, estoque_origem["custo_medio_unitario"]
        )
        estoque_repo.inserir_movimentacao(
            c,
            obra_id=obra_origem_id,
            insumo_id=insumo_id,
            etapa_id=None,
            tipo="SAIDA_TRANSFERENCIA",
            quantidade=qtd_transf,
            custo_unitario_snapshot=custo_unitario,
            referencia_tabela="transferencias_obras",
            referencia_id=transf_id,
            observacao=f"Transferência enviada para Obra #{obra_destino_id}",
            usuario_id=usuario_id,
        )

        # 4. Incrementa estoque na Obra Destino (RN09) e registra ENTRADA_TRANSFERENCIA
        estoque_destino = locks.get((obra_destino_id, insumo_id))
        if estoque_destino:
            q_dest_atual = to_qty(estoque_destino["quantidade_atual"])
            c_dest_atual = to_unit_cost(estoque_destino["custo_medio_unitario"])
            q_dest_nova, c_dest_novo = calcular_novo_custo_medio(
                q_dest_atual, c_dest_atual, qtd_transf, custo_unitario
            )
            estoque_repo.atualizar_saldo_e_custo(c, estoque_destino["id"], q_dest_nova, c_dest_novo)
        else:
            q_dest_nova = qtd_transf
            c_dest_novo = custo_unitario
            estoque_repo.upsert_estoque(c, obra_destino_id, insumo_id, q_dest_nova, c_dest_novo)

        estoque_repo.inserir_movimentacao(
            c,
            obra_id=obra_destino_id,
            insumo_id=insumo_id,
            etapa_id=None,
            tipo="ENTRADA_TRANSFERENCIA",
            quantidade=qtd_transf,
            custo_unitario_snapshot=custo_unitario,
            referencia_tabela="transferencias_obras",
            referencia_id=transf_id,
            observacao=f"Transferência recebida da Obra #{obra_origem_id}",
            usuario_id=usuario_id,
        )

        # 5. Gera os dois lançamentos financeiros INTERNOS (RN11)
        hoje = date.today().isoformat()

        # Obra Origem: Crédito interno (reembolso por fornecer o material)
        financeiro_repo.inserir_lancamento(
            c,
            obra_id=obra_origem_id,
            tipo="TRANSFERENCIA_CREDITO",
            natureza="INTERNO",
            categoria="TRANSFERENCIA_OBRA",
            descricao=f"Transferência de insumo #{insumo_id} para Obra #{obra_destino_id} (Transf #{transf_id})",
            valor=valor_total,
            data_competencia=hoje,
            data_vencimento=hoje,
            data_pagamento=hoje,
            status="LIQUIDADO",
            origem_tabela="transferencias_obras",
            origem_id=transf_id,
            usuario_id=usuario_id,
        )

        # Obra Destino: Débito interno (custo por receber o material)
        financeiro_repo.inserir_lancamento(
            c,
            obra_id=obra_destino_id,
            tipo="TRANSFERENCIA_DEBITO",
            natureza="INTERNO",
            categoria="TRANSFERENCIA_OBRA",
            descricao=f"Transferência de insumo #{insumo_id} recebida da Obra #{obra_origem_id} (Transf #{transf_id})",
            valor=valor_total,
            data_competencia=hoje,
            data_vencimento=hoje,
            data_pagamento=hoje,
            status="LIQUIDADO",
            origem_tabela="transferencias_obras",
            origem_id=transf_id,
            usuario_id=usuario_id,
        )

        # 6. Se vinculada a uma requisição de material, atualiza status
        if requisicao_id:
            compras_repo.atualizar_status_requisicao(c, requisicao_id, "ATENDIDA_TRANSFERENCIA")

        return estoque_repo.buscar_transferencia_por_id(c, transf_id)


# ==============================================================================
# CONSUMO E AJUSTES OPERACIONAIS
# ==============================================================================

def registrar_saida_consumo(
    actor: Mapping[str, Any],
    obra_id: int,
    etapa_id: int,
    insumo_id: int,
    quantidade: Any,
    observacao: Optional[str] = None,
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    """
    Baixa de material por consumo em etapa da obra.
    Valida RN08 (estoque não negativo com lock) e grava SAIDA_CONSUMO.
    """
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.ENCARREGADO)
    usuario_id = get_actor_id(actor)
    qtd_consumo = to_qty(quantidade, "Quantidade consumida")

    if qtd_consumo <= Decimal("0"):
        raise ValidationError("Quantidade consumida deve ser maior que zero.")

    with transaction(cur) as c:
        # Validação cruzada etapa.obra_id == obra_id (RFC-00 G4)
        etapa = obras_repo.buscar_etapa_por_id(c, etapa_id)
        if not etapa:
            raise NotFoundError(f"Etapa #{etapa_id} não encontrada.")
        if etapa["obra_id"] != obra_id:
            raise ValidationError(f"A etapa #{etapa_id} não pertence à obra #{obra_id}.")

        # RN08: Lock e validação de saldo
        estoque = estoque_repo.buscar_estoque_com_lock(c, obra_id, insumo_id)
        if not estoque:
            raise EstoqueInsuficienteError(f"RN08: Insumo #{insumo_id} não possui saldo na obra #{obra_id}.")

        saldo_atual = to_qty(estoque["quantidade_atual"], "Saldo atual")
        if saldo_atual < qtd_consumo:
            raise EstoqueInsuficienteError(
                f"RN08: Saldo insuficiente para consumo na obra #{obra_id}. "
                f"Disponível: {saldo_atual}, Solicitado: {qtd_consumo}."
            )

        novo_saldo = saldo_atual - qtd_consumo
        custo_unit = to_unit_cost(estoque["custo_medio_unitario"])
        estoque_repo.atualizar_saldo_e_custo(c, estoque["id"], novo_saldo, custo_unit)

        mov = estoque_repo.inserir_movimentacao(
            c,
            obra_id=obra_id,
            insumo_id=insumo_id,
            etapa_id=etapa_id,
            tipo="SAIDA_CONSUMO",
            quantidade=qtd_consumo,
            custo_unitario_snapshot=custo_unit,
            referencia_tabela="etapas_obra",
            referencia_id=etapa_id,
            observacao=observacao,
            usuario_id=usuario_id,
        )
        return mov


def registrar_ajuste_inventario(
    actor: Mapping[str, Any],
    obra_id: int,
    insumo_id: int,
    quantidade_ajuste: Any,
    custo_unitario_ajuste: Optional[Any] = None,
    observacao: Optional[str] = None,
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    """Ajuste de inventário (positivo ou negativo) com validação de RN08."""
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    usuario_id = get_actor_id(actor)
    qtd_ajuste = to_qty(quantidade_ajuste, "Quantidade do ajuste")

    if qtd_ajuste == Decimal("0"):
        raise ValidationError("Quantidade de ajuste não pode ser zero.")

    with transaction(cur) as c:
        estoque = estoque_repo.buscar_estoque_com_lock(c, obra_id, insumo_id)

        if qtd_ajuste < Decimal("0"):
            # Ajuste negativo (baixa de perda/quebra)
            if not estoque:
                raise EstoqueInsuficienteError(f"RN08: Insumo #{insumo_id} não possui saldo na obra #{obra_id}.")
            saldo_atual = to_qty(estoque["quantidade_atual"])
            if saldo_atual < abs(qtd_ajuste):
                raise EstoqueInsuficienteError(
                    f"RN08: Saldo insuficiente ({saldo_atual}) para ajuste negativo de {qtd_ajuste}."
                )
            novo_saldo = saldo_atual + qtd_ajuste  # qtd_ajuste é negativa
            custo_unit = to_unit_cost(estoque["custo_medio_unitario"])
            estoque_repo.atualizar_saldo_e_custo(c, estoque["id"], novo_saldo, custo_unit)
        else:
            # Ajuste positivo (entrada de sobras ou acerto físico)
            if estoque:
                q_atual = to_qty(estoque["quantidade_atual"])
                c_atual = to_unit_cost(estoque["custo_medio_unitario"])
                p_novo = to_unit_cost(custo_unitario_ajuste if custo_unitario_ajuste is not None else c_atual)
                novo_saldo, custo_unit = calcular_novo_custo_medio(q_atual, c_atual, qtd_ajuste, p_novo)
                estoque_repo.atualizar_saldo_e_custo(c, estoque["id"], novo_saldo, custo_unit)
            else:
                novo_saldo = qtd_ajuste
                custo_unit = to_unit_cost(custo_unitario_ajuste or 0)
                estoque_repo.upsert_estoque(c, obra_id, insumo_id, novo_saldo, custo_unit)

        mov = estoque_repo.inserir_movimentacao(
            c,
            obra_id=obra_id,
            insumo_id=insumo_id,
            etapa_id=None,
            tipo="AJUSTE_INVENTARIO",
            quantidade=qtd_ajuste,
            custo_unitario_snapshot=custo_unit,
            referencia_tabela=None,
            referencia_id=None,
            observacao=observacao,
            usuario_id=usuario_id,
        )
        return mov


def consultar_posicao_estoque(obra_id: int, cur: Optional[Any] = None) -> list[dict[str, Any]]:
    with transaction(cur) as c:
        return estoque_repo.listar_estoque_obra(c, obra_id)


def consultar_extrato_movimentacoes(
    obra_id: int,
    insumo_id: Optional[int] = None,
    etapa_id: Optional[int] = None,
    cur: Optional[Any] = None,
) -> list[dict[str, Any]]:
    with transaction(cur) as c:
        return estoque_repo.listar_movimentacoes_obra(c, obra_id, insumo_id, etapa_id)
