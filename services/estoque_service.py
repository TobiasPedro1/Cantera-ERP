"""
Serviço de Estoque Multi-Obra, Movimentações e Transferências.
Implementa:
- RN08: Proibição de estoque negativo com locks determinísticos (RFC-00 G2)
- RN09: Custo médio ponderado por obra (Decimal puro - RFC-00 G1)
- RN10: Recebimento atômico de pedido de compra
- RN11: Transferência atômica entre obras com compensação financeira interna ("Uma obra compra a outra")
- RFC-00 G4: Validação cruzada etapa.obra_id == obra_id
- RFC-02: Funções componíveis (*_tx) e fluxos públicos completos de estoque, ajuste e transferências
"""
from datetime import date
from decimal import Decimal
from typing import Any, Mapping, Optional

from config.database import transaction
from repositories import cadastros_repo, compras_repo, estoque_repo, obras_repo
from services import financeiro_service
from services.exceptions import (
    ConflictError,
    InsufficientStockError,
    NotFoundError,
    ValidationError,
)
from services.money import to_money, to_qty, to_unit_cost
from services.rbac import PerfilUsuario, assert_roles, get_actor_id


TIPOS_MOVIMENTACAO = frozenset({
    "ENTRADA_COMPRA",
    "SAIDA_CONSUMO",
    "ENTRADA_TRANSFERENCIA",
    "SAIDA_TRANSFERENCIA",
    "AJUSTE_INVENTARIO",
})
STATUS_TRANSFERENCIA = frozenset({"PENDENTE", "CONCLUIDA", "CANCELADA"})
DIRECOES_AJUSTE = frozenset({"ENTRADA", "SAIDA"})


def _validar_obra_e_insumo(
    cur: Any,
    obra_id: int,
    insumo_id: int,
    *,
    permitir_cancelada: bool = False,
) -> tuple[dict[str, Any], dict[str, Any]]:
    obra = obras_repo.buscar_obra_por_id(cur, obra_id)
    if not obra:
        raise NotFoundError(f"Obra #{obra_id} não encontrada.")
    if not permitir_cancelada and obra["status"] == "CANCELADA":
        raise ValidationError(f"Obra #{obra_id} está cancelada e não permite movimentação de estoque.")

    insumo = cadastros_repo.buscar_insumo_por_id(cur, insumo_id)
    if not insumo:
        raise NotFoundError(f"Insumo #{insumo_id} não encontrado.")

    return obra, insumo


def _validar_dados_transferencia(
    obra_origem_id: int,
    obra_destino_id: int,
    quantidade: Decimal | str | int,
    observacao: Optional[str],
) -> tuple[Decimal, Optional[str]]:
    if obra_origem_id == obra_destino_id:
        raise ValidationError("Obra de origem e obra de destino não podem ser iguais.")

    qtd_transf = to_qty(quantidade, "Quantidade a transferir")
    if qtd_transf <= Decimal("0.000"):
        raise ValidationError("Quantidade a transferir deve ser maior que zero.")

    obs_limpa = observacao.strip() if isinstance(observacao, str) and observacao.strip() else None
    return qtd_transf, obs_limpa


def _validar_entidades_transferencia(
    cur: Any,
    obra_origem_id: int,
    obra_destino_id: int,
    insumo_id: int,
    requisicao_id: Optional[int],
    *,
    lock_requisicao: bool,
) -> None:
    _validar_obra_e_insumo(cur, obra_origem_id, insumo_id, permitir_cancelada=True)
    obra_destino, _ = _validar_obra_e_insumo(cur, obra_destino_id, insumo_id, permitir_cancelada=True)
    if obra_destino["status"] == "CANCELADA":
        raise ValidationError(
            f"Obra de destino #{obra_destino_id} está cancelada e não pode receber transferências."
        )

    if requisicao_id is not None:
        req = (
            compras_repo.buscar_requisicao_com_lock(cur, requisicao_id)
            if lock_requisicao
            else compras_repo.buscar_requisicao_por_id(cur, requisicao_id)
        )
        if not req:
            raise NotFoundError(f"Requisição #{requisicao_id} não encontrada.")
        if req["status"] in ("REJEITADA", "ATENDIDA_TRANSFERENCIA"):
            raise ConflictError(
                f"Requisição #{requisicao_id} não pode ser atendida por transferência (status: '{req['status']}')."
            )
        pedido_ativo = compras_repo.buscar_pedido_aberto_por_requisicao(cur, requisicao_id)
        if pedido_ativo:
            raise ConflictError(
                f"Requisição #{requisicao_id} já possui pedido de compra ativo (#{pedido_ativo['id']}, status: '{pedido_ativo['status']}')."
            )
        if req["obra_id"] != obra_destino_id or req["insumo_id"] != insumo_id:
            raise ValidationError(
                f"Requisição #{requisicao_id} pertence à obra/insumo divergente da transferência."
            )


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
    RN09 (Decimal puro):
    - Se Q_atual <= 0: Q_final = Q_nova, C_novo = to_unit_cost(P_novo)
    - Se Q_atual > 0:
      Q_final = Q_atual + Q_nova
      C_novo = to_unit_cost(((Q_atual * C_atual) + (Q_nova * P_novo)) / Q_final)
    Retorna (nova_quantidade, novo_custo_medio_unitario).
    """
    q_atual = to_qty(qtd_atual, "Quantidade atual")
    c_atual = to_unit_cost(custo_medio_atual, "Custo médio atual")
    q_nova = to_qty(qtd_nova, "Quantidade nova")
    p_novo = to_unit_cost(preco_novo, "Preço unitário")

    qtd_total = to_qty(q_atual + q_nova, "Quantidade total")
    if qtd_total <= Decimal("0.000"):
        return Decimal("0.000"), Decimal("0.0000")

    if q_atual <= Decimal("0.000"):
        return qtd_total, p_novo

    valor_atual = q_atual * c_atual
    valor_novo = q_nova * p_novo
    custo_medio_ponderado = (valor_atual + valor_novo) / qtd_total

    return qtd_total, to_unit_cost(custo_medio_ponderado, "Custo médio ponderado")


# ==============================================================================
# NÚCLEO TRANSACIONAL COMPOSABLE (*_tx)
# ==============================================================================

def registrar_entrada_compra_tx(
    cur: Any,
    *,
    obra_id: int,
    insumo_id: int,
    quantidade: Decimal | str | int,
    preco_unitario: Decimal | str | int,
    pedido_compra_id: int,
    usuario_id: str,
) -> dict[str, Any]:
    """
    Registra entrada de compra em estoque dentro da transação `cur`:
    - Atualiza ou cria `estoque_obra` aplicando RN09 (custo médio ponderado).
    - Grava registro imutável `ENTRADA_COMPRA` em `movimentacoes_estoque`.
    """
    if not usuario_id or not str(usuario_id).strip():
        raise ValidationError("Identificador do usuário (usuario_id) é obrigatório.")

    qtd_entrada = to_qty(quantidade, "Quantidade de entrada")
    if qtd_entrada <= Decimal("0.000"):
        raise ValidationError("Quantidade de entrada deve ser maior que zero.")

    preco_unit = to_unit_cost(preco_unitario, "Preço unitário")
    if preco_unit < Decimal("0.0000"):
        raise ValidationError("Preço unitário não pode ser negativo.")

    with transaction(cur) as c:
        _validar_obra_e_insumo(c, obra_id, insumo_id)

        estoque_atual = estoque_repo.buscar_estoque_com_lock(c, obra_id, insumo_id)
        if not estoque_atual:
            estoque_repo.garantir_estoque_obra(c, obra_id, insumo_id)
            estoque_atual = estoque_repo.buscar_estoque_com_lock(c, obra_id, insumo_id)

        q_atual = to_qty(estoque_atual["quantidade_atual"], "Quantidade atual")
        c_atual = to_unit_cost(estoque_atual["custo_medio_unitario"], "Custo médio atual")
        q_nova, c_novo = calcular_novo_custo_medio(q_atual, c_atual, qtd_entrada, preco_unit)

        estoque_repo.atualizar_saldo_e_custo(c, estoque_atual["id"], q_nova, c_novo)

        return estoque_repo.inserir_movimentacao(
            c,
            obra_id=obra_id,
            insumo_id=insumo_id,
            etapa_id=None,
            tipo="ENTRADA_COMPRA",
            quantidade=qtd_entrada,
            custo_unitario_snapshot=preco_unit,
            referencia_tabela="pedidos_compra",
            referencia_id=pedido_compra_id,
            observacao=f"Recebimento de compra do Pedido #{pedido_compra_id}",
            usuario_id=str(usuario_id).strip(),
        )


def registrar_saida_consumo_tx(
    cur: Any,
    *,
    obra_id: int,
    etapa_id: int,
    insumo_id: int,
    quantidade: Decimal | str | int,
    observacao: Optional[str],
    usuario_id: str,
) -> dict[str, Any]:
    """
    Baixa de material por consumo em etapa da obra dentro de `cur`.
    - Valida G4: `etapas_obra.obra_id == obra_id`.
    - Valida RN08: trava linha com FOR UPDATE e proíbe estoque negativo.
    - Mantém `custo_medio_unitario` inalterado e grava `custo_unitario_snapshot`.
    """
    if not usuario_id or not str(usuario_id).strip():
        raise ValidationError("Identificador do usuário (usuario_id) é obrigatório.")

    qtd_consumo = to_qty(quantidade, "Quantidade consumida")
    if qtd_consumo <= Decimal("0.000"):
        raise ValidationError("Quantidade consumida deve ser maior que zero.")

    with transaction(cur) as c:
        # G4: Validação cruzada etapa.obra_id == obra_id
        etapa = obras_repo.buscar_etapa_por_id(c, etapa_id)
        if not etapa:
            raise NotFoundError(f"Etapa #{etapa_id} não encontrada.")
        if etapa["obra_id"] != obra_id:
            raise ValidationError("A etapa informada não pertence à obra selecionada.")

        _validar_obra_e_insumo(c, obra_id, insumo_id)

        # RN08: Lock e validação de saldo
        estoque = estoque_repo.buscar_estoque_com_lock(c, obra_id, insumo_id)
        if not estoque:
            raise InsufficientStockError(f"RN08: Insumo #{insumo_id} não possui saldo na obra #{obra_id}.")

        saldo_atual = to_qty(estoque["quantidade_atual"], "Saldo atual")
        if saldo_atual < qtd_consumo:
            raise InsufficientStockError(
                f"RN08: Saldo insuficiente para consumo na obra #{obra_id}. "
                f"Disponível: {saldo_atual}, Solicitado: {qtd_consumo}."
            )

        novo_saldo = to_qty(saldo_atual - qtd_consumo, "Novo saldo")
        custo_unit = to_unit_cost(estoque["custo_medio_unitario"], "Custo médio unitário")
        estoque_repo.atualizar_saldo_e_custo(c, estoque["id"], novo_saldo, custo_unit)

        return estoque_repo.inserir_movimentacao(
            c,
            obra_id=obra_id,
            insumo_id=insumo_id,
            etapa_id=etapa_id,
            tipo="SAIDA_CONSUMO",
            quantidade=qtd_consumo,
            custo_unitario_snapshot=custo_unit,
            referencia_tabela="etapas_obra",
            referencia_id=etapa_id,
            observacao=observacao.strip() if isinstance(observacao, str) and observacao.strip() else None,
            usuario_id=str(usuario_id).strip(),
        )


def executar_transferencia_tx(
    cur: Any,
    *,
    obra_origem_id: int,
    obra_destino_id: int,
    insumo_id: int,
    quantidade: Decimal | str | int,
    observacao: Optional[str],
    solicitado_por: str,
    aprovado_por: str,
    requisicao_id: Optional[int] = None,
    transferencia_id: Optional[int] = None,
) -> dict[str, Any]:
    """
    RN11: Transação Atômica de Transferência entre Obras ("Uma obra compra a outra"):
    1. Valida obra_origem_id != obra_destino_id, quantidade > 0, existência das obras e obra destino != CANCELADA.
    2. Adquire locks determinísticos ordenados por (obra_id ASC) em `estoque_obra` (RFC-00 G2).
    3. Valida saldo suficiente na Obra Origem (RN08) e captura `custo_medio_unitario`.
    4. Cria ou conclui registro em `transferencias_obras` (status='CONCLUIDA').
    5. Decrementa origem (`SAIDA_TRANSFERENCIA`) e incrementa destino (`ENTRADA_TRANSFERENCIA` + RN09).
    6. Se `valor_total > 0.00`, gera dois lançamentos financeiros INTERNOS LIQUIDADOS via `financeiro_service.criar_lancamento_tx`.
    7. Se `requisicao_id` informada, atualiza status para `ATENDIDA_TRANSFERENCIA`.
    """
    if not solicitado_por or not str(solicitado_por).strip():
        raise ValidationError("Identificador do solicitante (solicitado_por) é obrigatório.")
    if not aprovado_por or not str(aprovado_por).strip():
        raise ValidationError("Identificador do aprovador (aprovado_por) é obrigatório.")

    qtd_transf, obs_limpa = _validar_dados_transferencia(
        obra_origem_id, obra_destino_id, quantidade, observacao
    )

    with transaction(cur) as c:
        if transferencia_id is not None:
            transf_existente = estoque_repo.buscar_transferencia_com_lock(c, transferencia_id)
            if not transf_existente:
                raise NotFoundError(f"Transferência #{transferencia_id} não encontrada.")
            if transf_existente["status"] != "PENDENTE":
                raise ConflictError(
                    f"Transferência #{transferencia_id} não pode ser aprovada porque seu status é '{transf_existente['status']}'."
                )
            if (
                transf_existente["obra_origem_id"] != obra_origem_id
                or transf_existente["obra_destino_id"] != obra_destino_id
                or transf_existente["insumo_id"] != insumo_id
                or to_qty(transf_existente["quantidade"], "Quantidade da transferência") != qtd_transf
            ):
                raise ValidationError(
                    f"Parâmetros da execução divergem da solicitação de transferência #{transferencia_id}."
                )

        _validar_entidades_transferencia(
            c,
            obra_origem_id,
            obra_destino_id,
            insumo_id,
            requisicao_id,
            lock_requisicao=True,
        )

        # 1. Locks determinísticos em (obra_id ASC) para evitar deadlock (RFC-00 G2)
        # Se obra_destino_id < obra_origem_id, garante a existência prévia da linha destino
        # para que ambos os registros sejam travados em ordem estritamente crescente (G2).
        if obra_destino_id < obra_origem_id:
            estoque_repo.garantir_estoque_obra(c, obra_destino_id, insumo_id)

        locks = estoque_repo.buscar_estoques_transferencia_com_lock(
            c, insumo_id, obra_origem_id, obra_destino_id
        )

        estoque_origem = locks.get(obra_origem_id)
        if not estoque_origem:
            raise InsufficientStockError(
                f"RN08: Insumo #{insumo_id} não possui saldo cadastrado na obra de origem #{obra_origem_id}."
            )

        saldo_origem = to_qty(estoque_origem["quantidade_atual"], "Saldo de origem")
        if saldo_origem < qtd_transf:
            raise InsufficientStockError(
                f"RN08: Saldo insuficiente na obra de origem #{obra_origem_id}. "
                f"Disponível: {saldo_origem}, Requerido: {qtd_transf}."
            )

        custo_unit = to_unit_cost(estoque_origem["custo_medio_unitario"], "Custo unitário da origem")
        valor_total = to_money(qtd_transf * custo_unit, "Valor total da transferência")

        # 2. Persiste cabeçalho da transferência
        if transferencia_id is None:
            transf = estoque_repo.inserir_transferencia(
                c,
                obra_origem_id=obra_origem_id,
                obra_destino_id=obra_destino_id,
                insumo_id=insumo_id,
                requisicao_id=requisicao_id,
                quantidade=qtd_transf,
                custo_unitario=custo_unit,
                status="CONCLUIDA",
                observacao=obs_limpa,
                solicitado_por=str(solicitado_por).strip(),
                aprovado_por=str(aprovado_por).strip(),
            )
            transf_id = transf["id"]
        else:
            transf_atualizada = estoque_repo.concluir_transferencia_pendente(
                c,
                transferencia_id,
                custo_unitario=custo_unit,
                aprovado_por=str(aprovado_por).strip(),
            )
            if not transf_atualizada:
                raise ConflictError(f"Não foi possível concluir a transferência #{transferencia_id}.")
            transf_id = transferencia_id

        # 3. Saída Origem: decrementa saldo (custo médio inalterado) + movimentação
        novo_saldo_origem = to_qty(saldo_origem - qtd_transf, "Novo saldo origem")
        estoque_repo.atualizar_saldo_e_custo(c, estoque_origem["id"], novo_saldo_origem, custo_unit)
        obs_saida = f"Transferência #{transf_id} enviada para Obra #{obra_destino_id}"
        if obs_limpa:
            obs_saida = f"{obs_saida} ({obs_limpa})"
        estoque_repo.inserir_movimentacao(
            c,
            obra_id=obra_origem_id,
            insumo_id=insumo_id,
            etapa_id=None,
            tipo="SAIDA_TRANSFERENCIA",
            quantidade=qtd_transf,
            custo_unitario_snapshot=custo_unit,
            referencia_tabela="transferencias_obras",
            referencia_id=transf_id,
            observacao=obs_saida,
            usuario_id=str(aprovado_por).strip(),
        )

        # 4. Entrada Destino: aplica RN09 com P_novo = custo_unit + movimentação
        estoque_destino = locks.get(obra_destino_id)
        if not estoque_destino:
            estoque_repo.garantir_estoque_obra(c, obra_destino_id, insumo_id)
            estoque_destino = estoque_repo.buscar_estoque_com_lock(c, obra_destino_id, insumo_id)

        q_dest_atual = to_qty(estoque_destino["quantidade_atual"], "Saldo destino atual")
        c_dest_atual = to_unit_cost(estoque_destino["custo_medio_unitario"], "Custo médio destino atual")
        q_dest_nova, c_dest_novo = calcular_novo_custo_medio(q_dest_atual, c_dest_atual, qtd_transf, custo_unit)
        estoque_repo.atualizar_saldo_e_custo(c, estoque_destino["id"], q_dest_nova, c_dest_novo)

        obs_entrada = f"Transferência #{transf_id} recebida da Obra #{obra_origem_id}"
        if obs_limpa:
            obs_entrada = f"{obs_entrada} ({obs_limpa})"
        estoque_repo.inserir_movimentacao(
            c,
            obra_id=obra_destino_id,
            insumo_id=insumo_id,
            etapa_id=None,
            tipo="ENTRADA_TRANSFERENCIA",
            quantidade=qtd_transf,
            custo_unitario_snapshot=custo_unit,
            referencia_tabela="transferencias_obras",
            referencia_id=transf_id,
            observacao=obs_entrada,
            usuario_id=str(aprovado_por).strip(),
        )

        # 5. Impacto Financeiro Interno (RN11) — somente quando valor_total > 0.00
        if valor_total > Decimal("0.00"):
            hoje = date.today()
            aprov_id = str(aprovado_por).strip()

            financeiro_service.criar_lancamento_tx(
                c,
                obra_id=obra_origem_id,
                tipo="TRANSFERENCIA_CREDITO",
                natureza="INTERNO",
                categoria="TRANSFERENCIA_OBRA",
                descricao=f"Transferência de insumo #{insumo_id} para Obra #{obra_destino_id} (Transf #{transf_id})",
                valor=valor_total,
                data_competencia=hoje,
                data_vencimento=hoje,
                usuario_id=aprov_id,
                status="LIQUIDADO",
                data_pagamento=hoje,
                origem_tabela="transferencias_obras",
                origem_id=transf_id,
            )

            financeiro_service.criar_lancamento_tx(
                c,
                obra_id=obra_destino_id,
                tipo="TRANSFERENCIA_DEBITO",
                natureza="INTERNO",
                categoria="TRANSFERENCIA_OBRA",
                descricao=f"Transferência de insumo #{insumo_id} recebida da Obra #{obra_origem_id} (Transf #{transf_id})",
                valor=valor_total,
                data_competencia=hoje,
                data_vencimento=hoje,
                usuario_id=aprov_id,
                status="LIQUIDADO",
                data_pagamento=hoje,
                origem_tabela="transferencias_obras",
                origem_id=transf_id,
            )

        # 6. Atualiza requisição vinculada, se houver
        if requisicao_id is not None:
            compras_repo.atualizar_status_requisicao(c, requisicao_id, "ATENDIDA_TRANSFERENCIA")

        return estoque_repo.buscar_transferencia_por_id(c, transf_id)


# ==============================================================================
# RN10: RECEBIMENTO ATÔMICO DE COMPRA
# ==============================================================================

def receber_pedido_compra(
    actor: Mapping[str, Any],
    pedido_id: int,
    data_vencimento_financeiro: Optional[date | str] = None,
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    """
    RN10: Confirmar recebimento de pedido de compra (status ABERTO -> RECEBIDO)
    executando em uma única transação:
    1. Valida pedido ABERTO com >= 1 item.
    2. Atualiza pedidos_compra.status = 'RECEBIDO'.
    3. Para cada item: chama `registrar_entrada_compra_tx`.
    4. Se valor_total > 0, gera lançamento financeiro externo pendente via `financeiro_service.criar_lancamento_tx`.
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

        # RFC-00 G8: Revalidação de consistência entre itens e valor_total do pedido
        total_itens = sum(
            (to_money(it["subtotal"]) for it in itens),
            Decimal("0.00"),
        )
        if abs(total_itens - valor_total_pedido) > Decimal("0.05"):
            raise ValidationError(
                f"Valor total do pedido (R$ {valor_total_pedido}) diverge da soma dos itens (R$ {total_itens})."
            )

        compras_repo.atualizar_status_pedido_compra(c, pedido_id, "RECEBIDO")

        # RFC-00 G2: Ordenar itens por insumo_id ASC para locks determinísticos
        itens_ordenados = sorted(itens, key=lambda it: it["insumo_id"])

        for item in itens_ordenados:
            registrar_entrada_compra_tx(
                c,
                obra_id=obra_id,
                insumo_id=item["insumo_id"],
                quantidade=item["quantidade"],
                preco_unitario=item["preco_unitario"],
                pedido_compra_id=pedido_id,
                usuario_id=usuario_id,
            )

        if valor_total_pedido > Decimal("0.00"):
            hoje = date.today()
            vencimento = (
                financeiro_service.parse_date(
                    data_vencimento_financeiro, "Data de vencimento", required=False
                )
                or hoje
            )
            financeiro_service.criar_lancamento_tx(
                c,
                obra_id=obra_id,
                tipo="DESPESA",
                natureza="EXTERNO",
                categoria="COMPRA_MATERIAL",
                descricao=f"Compra de materiais - Pedido #{pedido_id}",
                valor=valor_total_pedido,
                data_competencia=hoje,
                data_vencimento=vencimento,
                usuario_id=usuario_id,
                status="PENDENTE",
                data_pagamento=None,
                origem_tabela="pedidos_compra",
                origem_id=pedido_id,
            )

        return compras_repo.buscar_pedido_compra_por_id(c, pedido_id)


# ==============================================================================
# FLUXOS PÚBLICOS DE TRANSFERÊNCIAS, AJUSTES E CONSULTAS (RFC-02)
# ==============================================================================

def solicitar_transferencia(
    obra_origem_id: int,
    obra_destino_id: int,
    insumo_id: int,
    quantidade: Decimal | str | int,
    observacao: Optional[str],
    actor: Mapping[str, Any],
    requisicao_id: Optional[int] = None,
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    """
    Cria solicitação de transferência entre obras com status inicial `PENDENTE`.
    Permitido para `ENCARREGADO` e `ENGENHEIRO_ADMIN`.
    """
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.ENCARREGADO)
    solicitante_id = get_actor_id(actor)
    qtd_transf, obs_limpa = _validar_dados_transferencia(
        obra_origem_id, obra_destino_id, quantidade, observacao
    )

    with transaction(cur) as c:
        _validar_entidades_transferencia(
            c,
            obra_origem_id,
            obra_destino_id,
            insumo_id,
            requisicao_id,
            lock_requisicao=False,
        )

        estoque_origem = estoque_repo.buscar_estoque(c, obra_origem_id, insumo_id)
        custo_estimado = (
            to_unit_cost(estoque_origem["custo_medio_unitario"], "Custo médio estimado")
            if estoque_origem
            else Decimal("0.0000")
        )

        transf = estoque_repo.inserir_transferencia(
            c,
            obra_origem_id=obra_origem_id,
            obra_destino_id=obra_destino_id,
            insumo_id=insumo_id,
            requisicao_id=requisicao_id,
            quantidade=qtd_transf,
            custo_unitario=custo_estimado,
            status="PENDENTE",
            observacao=obs_limpa,
            solicitado_por=solicitante_id,
            aprovado_por=None,
        )
        return estoque_repo.buscar_transferencia_por_id(c, transf["id"])


def executar_transferencia_direta(
    obra_origem_id: int,
    obra_destino_id: int,
    insumo_id: int,
    quantidade: Decimal | str | int,
    observacao: Optional[str],
    actor: Mapping[str, Any],
    requisicao_id: Optional[int] = None,
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    """
    Executa transferência direta entre obras (status `CONCLUIDA` imediato).
    Exige perfil `ENGENHEIRO_ADMIN`.
    """
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    usuario_id = get_actor_id(actor)

    with transaction(cur) as c:
        return executar_transferencia_tx(
            c,
            obra_origem_id=obra_origem_id,
            obra_destino_id=obra_destino_id,
            insumo_id=insumo_id,
            quantidade=quantidade,
            observacao=observacao,
            solicitado_por=usuario_id,
            aprovado_por=usuario_id,
            requisicao_id=requisicao_id,
            transferencia_id=None,
        )


def aprovar_transferencia_pendente(
    transferencia_id: int,
    actor: Mapping[str, Any],
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    """
    Aprova e efetiva uma solicitação de transferência `PENDENTE` (RN11).
    Exige perfil `ENGENHEIRO_ADMIN`.
    """
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    aprovador_id = get_actor_id(actor)

    with transaction(cur) as c:
        transf = estoque_repo.buscar_transferencia_com_lock(c, transferencia_id)
        if not transf:
            raise NotFoundError(f"Transferência #{transferencia_id} não encontrada.")
        if transf["status"] != "PENDENTE":
            raise ConflictError(
                f"Transferência #{transferencia_id} não está pendente (status atual: '{transf['status']}')."
            )

        return executar_transferencia_tx(
            c,
            obra_origem_id=transf["obra_origem_id"],
            obra_destino_id=transf["obra_destino_id"],
            insumo_id=transf["insumo_id"],
            quantidade=to_qty(transf["quantidade"], "Quantidade da transferência"),
            observacao=transf.get("observacao"),
            solicitado_por=str(transf["solicitado_por"]),
            aprovado_por=aprovador_id,
            requisicao_id=transf.get("requisicao_id"),
            transferencia_id=transferencia_id,
        )


def cancelar_transferencia(
    transferencia_id: int,
    actor: Mapping[str, Any],
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    """
    Cancela uma solicitação de transferência `PENDENTE`.
    Exige perfil `ENGENHEIRO_ADMIN`. Transferências já concluídas não podem ser canceladas.
    """
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    aprovador_id = get_actor_id(actor)

    with transaction(cur) as c:
        transf = estoque_repo.buscar_transferencia_com_lock(c, transferencia_id)
        if not transf:
            raise NotFoundError(f"Transferência #{transferencia_id} não encontrada.")
        if transf["status"] != "PENDENTE":
            raise ConflictError(
                f"Apenas transferências pendentes podem ser canceladas (status atual: '{transf['status']}')."
            )

        estoque_repo.atualizar_status_transferencia(
            c, transferencia_id, "CANCELADA", aprovado_por=aprovador_id
        )
        return estoque_repo.buscar_transferencia_por_id(c, transferencia_id)


def _aplicar_ajuste_inventario_tx(
    cur: Any,
    *,
    obra_id: int,
    insumo_id: int,
    direcao: str,
    quantidade: Decimal,
    observacao: str,
    usuario_id: str,
    custo_unitario_override: Optional[Decimal] = None,
) -> dict[str, Any]:
    _, insumo = _validar_obra_e_insumo(cur, obra_id, insumo_id)
    estoque = estoque_repo.buscar_estoque_com_lock(cur, obra_id, insumo_id)

    if direcao == "SAIDA":
        if not estoque:
            raise InsufficientStockError(f"RN08: Insumo #{insumo_id} não possui saldo na obra #{obra_id}.")
        saldo_atual = to_qty(estoque["quantidade_atual"], "Saldo atual")
        if saldo_atual < quantidade:
            raise InsufficientStockError(
                f"RN08: Saldo insuficiente ({saldo_atual}) para ajuste negativo de {quantidade}."
            )
        novo_saldo = to_qty(saldo_atual - quantidade, "Novo saldo")
        custo_unit = to_unit_cost(estoque["custo_medio_unitario"], "Custo médio unitário")
        estoque_repo.atualizar_saldo_e_custo(cur, estoque["id"], novo_saldo, custo_unit)
        qtd_mov = -quantidade
        obs_mov = f"[AJUSTE -] {observacao}"
    else:
        if not estoque:
            estoque_repo.garantir_estoque_obra(cur, obra_id, insumo_id)
            estoque = estoque_repo.buscar_estoque_com_lock(cur, obra_id, insumo_id)

        q_atual = to_qty(estoque["quantidade_atual"], "Saldo atual")
        c_atual = to_unit_cost(estoque["custo_medio_unitario"], "Custo médio atual")

        if custo_unitario_override is not None:
            p_usado = custo_unitario_override
        elif q_atual > Decimal("0.000"):
            p_usado = c_atual
        else:
            p_usado = to_unit_cost(insumo["custo_referencia"], "Custo de referência do insumo")

        novo_saldo, custo_novo = calcular_novo_custo_medio(q_atual, c_atual, quantidade, p_usado)
        estoque_repo.atualizar_saldo_e_custo(cur, estoque["id"], novo_saldo, custo_novo)
        custo_unit = p_usado
        qtd_mov = quantidade
        obs_mov = f"[AJUSTE +] {observacao}"

    return estoque_repo.inserir_movimentacao(
        cur,
        obra_id=obra_id,
        insumo_id=insumo_id,
        etapa_id=None,
        tipo="AJUSTE_INVENTARIO",
        quantidade=qtd_mov,
        custo_unitario_snapshot=custo_unit,
        referencia_tabela=None,
        referencia_id=None,
        observacao=obs_mov,
        usuario_id=usuario_id,
    )


def realizar_ajuste_inventario(
    obra_id: int,
    insumo_id: int,
    direcao: str,
    quantidade: Decimal | str | int,
    observacao: str,
    actor: Mapping[str, Any],
    custo_unitario_override: Optional[Decimal | str | int] = None,
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    """
    RFC-02 Seção 3.5: Ajuste de inventário (AJUSTE_INVENTARIO):
    - Exige perfil ENGENHEIRO_ADMIN.
    - `direcao` deve ser 'ENTRADA' ou 'SAIDA'; `quantidade > 0`.
    - `observacao` obrigatória com mínimo 5 caracteres.
    - Registra prefixo '[AJUSTE +]' ou '[AJUSTE -]' na movimentação.
    """
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    usuario_id = get_actor_id(actor)

    direcao_norm = (direcao or "").strip().upper()
    if direcao_norm not in DIRECOES_AJUSTE:
        raise ValidationError(f"Direção do ajuste inválida: '{direcao}'. Use 'ENTRADA' ou 'SAIDA'.")

    qtd = to_qty(quantidade, "Quantidade do ajuste")
    if qtd <= Decimal("0.000"):
        raise ValidationError("Quantidade do ajuste deve ser maior que zero.")

    obs_limpa = (observacao or "").strip()
    if len(obs_limpa) < 5:
        raise ValidationError("Observação/justificativa do ajuste é obrigatória (mínimo 5 caracteres).")

    custo_override_dec: Optional[Decimal] = None
    if custo_unitario_override is not None:
        custo_override_dec = to_unit_cost(custo_unitario_override, "Custo unitário override")
        if custo_override_dec < Decimal("0.0000"):
            raise ValidationError("Custo unitário não pode ser negativo.")

    with transaction(cur) as c:
        return _aplicar_ajuste_inventario_tx(
            c,
            obra_id=obra_id,
            insumo_id=insumo_id,
            direcao=direcao_norm,
            quantidade=qtd,
            observacao=obs_limpa,
            usuario_id=usuario_id,
            custo_unitario_override=custo_override_dec,
        )


def listar_estoque_por_obra(
    obra_id: Optional[int] = None,
    apenas_com_saldo: bool = True,
    cur: Optional[Any] = None,
) -> list[dict[str, Any]]:
    with transaction(cur) as c:
        return estoque_repo.listar_estoque_obra(c, obra_id=obra_id, apenas_com_saldo=apenas_com_saldo)


def listar_movimentacoes(
    obra_id: Optional[int] = None,
    insumo_id: Optional[int] = None,
    tipo: Optional[str] = None,
    data_inicio: Optional[date | str] = None,
    data_fim: Optional[date | str] = None,
    etapa_id: Optional[int] = None,
    cur: Optional[Any] = None,
) -> list[dict[str, Any]]:
    tipo_norm = tipo.strip().upper() if isinstance(tipo, str) and tipo.strip() else None
    if tipo_norm is not None and tipo_norm not in TIPOS_MOVIMENTACAO:
        raise ValidationError(f"Tipo de movimentação inválido: '{tipo}'.")

    dt_ini = financeiro_service.parse_date(data_inicio, "Data inicial", required=False)
    dt_fim = financeiro_service.parse_date(data_fim, "Data final", required=False)
    if dt_ini and dt_fim and dt_fim < dt_ini:
        raise ValidationError("Data final não pode ser anterior à data inicial.")

    with transaction(cur) as c:
        return estoque_repo.listar_movimentacoes(
            c,
            obra_id=obra_id,
            insumo_id=insumo_id,
            tipo=tipo_norm,
            etapa_id=etapa_id,
            data_inicio=dt_ini.isoformat() if dt_ini else None,
            data_fim=dt_fim.isoformat() if dt_fim else None,
        )


def listar_transferencias(
    obra_id: Optional[int] = None,
    status: Optional[str] = None,
    cur: Optional[Any] = None,
) -> list[dict[str, Any]]:
    status_norm = status.strip().upper() if isinstance(status, str) and status.strip() else None
    if status_norm is not None and status_norm not in STATUS_TRANSFERENCIA:
        raise ValidationError(f"Status de transferência inválido: '{status}'.")

    with transaction(cur) as c:
        return estoque_repo.listar_transferencias(c, obra_id=obra_id, status=status_norm)


# ==============================================================================
# ALIASES E INTERFACES LEGADAS (Retrocompatibilidade com Rodada 0/Tests)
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
    """Alias retrocompatível que delega para `executar_transferencia_direta`."""
    return executar_transferencia_direta(
        obra_origem_id=obra_origem_id,
        obra_destino_id=obra_destino_id,
        insumo_id=insumo_id,
        quantidade=quantidade,
        observacao=observacao,
        actor=actor,
        requisicao_id=requisicao_id,
        cur=cur,
    )


def registrar_saida_consumo(
    actor: Mapping[str, Any],
    obra_id: int,
    etapa_id: int,
    insumo_id: int,
    quantidade: Any,
    observacao: Optional[str] = None,
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    """Baixa de material por consumo em etapa da obra com RBAC e transação."""
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.ENCARREGADO)
    usuario_id = get_actor_id(actor)

    with transaction(cur) as c:
        return registrar_saida_consumo_tx(
            c,
            obra_id=obra_id,
            etapa_id=etapa_id,
            insumo_id=insumo_id,
            quantidade=quantidade,
            observacao=observacao,
            usuario_id=usuario_id,
        )


def registrar_ajuste_inventario(
    actor: Mapping[str, Any],
    obra_id: int,
    insumo_id: int,
    quantidade_ajuste: Any,
    custo_unitario_ajuste: Optional[Any] = None,
    observacao: Optional[str] = None,
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    """Interface legada para ajuste de inventário por quantidade com sinal (+/-)."""
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    usuario_id = get_actor_id(actor)
    qtd_ajuste = to_qty(quantidade_ajuste, "Quantidade do ajuste")

    if qtd_ajuste == Decimal("0.000"):
        raise ValidationError("Quantidade de ajuste não pode ser zero.")

    custo_override_dec: Optional[Decimal] = None
    if custo_unitario_ajuste is not None:
        custo_override_dec = to_unit_cost(custo_unitario_ajuste, "Custo unitário do ajuste")
        if custo_override_dec < Decimal("0.0000"):
            raise ValidationError("Custo unitário não pode ser negativo.")

    direcao = "SAIDA" if qtd_ajuste < Decimal("0.000") else "ENTRADA"
    obs_limpa = (observacao or "Ajuste de inventário").strip()

    with transaction(cur) as c:
        return _aplicar_ajuste_inventario_tx(
            c,
            obra_id=obra_id,
            insumo_id=insumo_id,
            direcao=direcao,
            quantidade=abs(qtd_ajuste),
            observacao=obs_limpa,
            usuario_id=usuario_id,
            custo_unitario_override=custo_override_dec,
        )


def consultar_posicao_estoque(obra_id: int, cur: Optional[Any] = None) -> list[dict[str, Any]]:
    return listar_estoque_por_obra(obra_id=obra_id, apenas_com_saldo=False, cur=cur)


def consultar_extrato_movimentacoes(
    obra_id: int,
    insumo_id: Optional[int] = None,
    etapa_id: Optional[int] = None,
    cur: Optional[Any] = None,
) -> list[dict[str, Any]]:
    return listar_movimentacoes(obra_id=obra_id, insumo_id=insumo_id, etapa_id=etapa_id, cur=cur)
