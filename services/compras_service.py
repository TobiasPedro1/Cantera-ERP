"""
Serviço de Compras e Requisições de Material.
Implementa o controle preventivo de desperdício:
- RN04: Alerta de estouro de previsão
- RN05: Alerta pedido desproporcional ao avanço físico (G6)
- RN06: Aprovação consciente
- RN07: Sugestão de realocação interna
- G4: Validação cruzada etapa.obra_id == obra_id
- G5: Prevenção de pedidos de compra duplicados
- G8: Recálculo do valor total do pedido a partir dos itens
"""
from decimal import Decimal
from typing import Any, Mapping, Optional
from config.database import transaction
from repositories import compras_repo, estoque_repo, obras_repo, cadastros_repo
from services.exceptions import ConflictError, NotFoundError, ValidationError
from services.money import to_money, to_qty, to_pct
from services.rbac import assert_roles, get_actor_id, PerfilUsuario


def calcular_alertas_requisicao(
    cur: Any,
    obra_id: int,
    etapa_id: int,
    insumo_id: int,
    quantidade_solicitada: Decimal,
) -> tuple[bool, Optional[str]]:
    """
    Calcula as regras preventivas de desperdício RN04 e RN05:
    - RN04: Q_total = Q_cons + Q_est + Q_req > Q_prev
    - RN05: Q_est + Q_req > 1.10 * Q_proj_rest onde Q_proj_rest = Q_cons * ((100 - P) / P) (ou 0 se P == 100)
    """
    alerta = False
    detalhes: list[str] = []

    # 1. Consumo já registrado na etapa (SAIDA_CONSUMO)
    q_cons_raw = estoque_repo.somar_consumo_etapa_insumo(cur, etapa_id, insumo_id)
    q_cons = to_qty(q_cons_raw or 0, "Consumo")

    # 2. Saldo atual do insumo na obra
    pos_est = estoque_repo.buscar_estoque(cur, obra_id, insumo_id)
    q_est = to_qty(pos_est["quantidade_atual"] if pos_est else 0, "Estoque atual")

    q_req = quantidade_solicitada
    q_total = q_cons + q_est + q_req

    # 3. RN04 — Alerta de Estouro de Previsão
    prev = obras_repo.buscar_previsao(cur, etapa_id, insumo_id)
    if prev:
        q_prev = to_qty(prev["quantidade_prevista"], "Quantidade prevista")
        if q_total > q_prev:
            delta = q_total - q_prev
            alerta = True
            detalhes.append(
                f"RN04: Estouro de previsão! Total projetado ({q_total:.3f}) excede o previsto ({q_prev:.3f}) em {delta:.3f}."
            )

    # 4. RN05 — Pedido Desproporcional ao Avanço Físico (RFC-00 G6)
    etapa = obras_repo.buscar_etapa_por_id(cur, etapa_id)
    if etapa:
        p = to_pct(etapa["percentual_concluido"], "Avanço físico")
        if p > Decimal("0") and q_cons > Decimal("0"):
            if p >= Decimal("100"):
                # G6: Etapa já concluída (100%), qualquer pedido adicional é excedente
                q_proj_rest = Decimal("0")
            else:
                q_proj_rest = q_cons * ((Decimal("100") - p) / p)

            limite_seguro = Decimal("1.10") * q_proj_rest
            if (q_est + q_req) > limite_seguro:
                alerta = True
                detalhes.append(
                    f"RN05: Pedido desproporcional ao avanço físico ({p:.1f}%)! "
                    f"Saldo + Pedido ({q_est + q_req:.3f}) excede o limite seguro de 110% da projeção restante ({limite_seguro:.3f})."
                )

    detalhe_str = " | ".join(detalhes) if detalhes else None
    return alerta, detalhe_str


def criar_requisicao(
    actor: Mapping[str, Any],
    obra_id: int,
    etapa_id: int,
    insumo_id: int,
    quantidade_solicitada: Any,
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    """Cria requisição de material com análise automática de desperdício (RN04/RN05)."""
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.ENCARREGADO)
    solicitante_id = get_actor_id(actor)
    qtd_req = to_qty(quantidade_solicitada, "Quantidade solicitada")

    if qtd_req <= Decimal("0"):
        raise ValidationError("Quantidade solicitada deve ser maior que zero.")

    with transaction(cur) as c:
        # G4: Validação cruzada etapa.obra_id == obra_id
        etapa = obras_repo.buscar_etapa_por_id(c, etapa_id)
        if not etapa:
            raise NotFoundError(f"Etapa #{etapa_id} não encontrada.")
        if etapa["obra_id"] != obra_id:
            raise ValidationError(f"A etapa #{etapa_id} não pertence à obra #{obra_id}.")

        insumo = cadastros_repo.buscar_insumo_por_id(c, insumo_id)
        if not insumo:
            raise NotFoundError(f"Insumo #{insumo_id} não encontrado.")

        alerta, detalhe = calcular_alertas_requisicao(c, obra_id, etapa_id, insumo_id, qtd_req)

        return compras_repo.inserir_requisicao(
            c, obra_id, etapa_id, insumo_id, qtd_req, alerta, detalhe, solicitante_id
        )


def sugerir_realocacao_interna(requisicao_id: int, cur: Optional[Any] = None) -> list[dict[str, Any]]:
    """RN07: Retorna outras obras com saldo disponível para o insumo da requisição."""
    with transaction(cur) as c:
        req = compras_repo.buscar_requisicao_por_id(c, requisicao_id)
        if not req:
            raise NotFoundError(f"Requisição #{requisicao_id} não encontrada.")

        return estoque_repo.buscar_outras_obras_com_saldo(c, req["insumo_id"], req["obra_id"])


def aprovar_requisicao(
    actor: Mapping[str, Any],
    requisicao_id: int,
    quantidade_aprovada: Any,
    justificativa: Optional[str] = None,
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    """
    RN06: Aprovação consciente pelo engenheiro.
    Se alerta_estouro = TRUE, exige justificativa com no mínimo 10 caracteres
    ou corte de quantidade_aprovada.
    """
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    aprovador_id = get_actor_id(actor)
    qtd_aprov = to_qty(quantidade_aprovada, "Quantidade aprovada")

    with transaction(cur) as c:
        req = compras_repo.buscar_requisicao_com_lock(c, requisicao_id)
        if not req:
            raise NotFoundError(f"Requisição #{requisicao_id} não encontrada.")

        if req["status"] != "PENDENTE":
            raise ConflictError(f"Requisição #{requisicao_id} já está com status '{req['status']}'.")

        qtd_solic = to_qty(req["quantidade_solicitada"], "Quantidade solicitada")
        if qtd_aprov <= Decimal("0") or qtd_aprov > qtd_solic:
            raise ValidationError(
                f"Quantidade aprovada ({qtd_aprov}) deve ser maior que zero e menor ou igual à solicitada ({qtd_solic})."
            )

        # RN06: Se alerta_estouro for TRUE, valida justificativa ou corte
        if req["alerta_estouro"]:
            just_limpa = (justificativa or "").strip()
            # Se a quantidade aprovada NÃO foi cortada e não tem justificativa >= 10 caracteres
            if len(just_limpa) < 10:
                raise ValidationError(
                    "RN06: Esta requisição possui alerta de desperdício ativo. "
                    "Para aprová-la, é obrigatório fornecer uma justificativa técnica com pelo menos 10 caracteres."
                )

        req_aprovada = compras_repo.aprovar_requisicao(
            c, requisicao_id, qtd_aprov, "APROVADA_COMPRA", justificativa, aprovador_id
        )
        return req_aprovada


def rejeitar_requisicao(
    actor: Mapping[str, Any],
    requisicao_id: int,
    motivo: str,
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    aprovador_id = get_actor_id(actor)
    if not motivo or len(motivo.strip()) < 5:
        raise ValidationError("Motivo da rejeição deve ter pelo menos 5 caracteres.")

    with transaction(cur) as c:
        req = compras_repo.buscar_requisicao_com_lock(c, requisicao_id)
        if not req:
            raise NotFoundError(f"Requisição #{requisicao_id} não encontrada.")

        if req["status"] != "PENDENTE":
            raise ConflictError(f"Requisição #{requisicao_id} não está pendente.")

        req_rejeitada = compras_repo.aprovar_requisicao(
            c, requisicao_id, Decimal("0"), "REJEITADA", motivo.strip(), aprovador_id
        )
        return req_rejeitada


# ==============================================================================
# PEDIDOS DE COMPRA
# ==============================================================================

def criar_pedido_compra(
    actor: Mapping[str, Any],
    obra_id: int,
    fornecedor_id: int,
    itens: list[dict[str, Any]],
    requisicao_id: Optional[int] = None,
    observacao: Optional[str] = None,
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    """
    Cria pedido de compra com itens dentro de uma mesma transação atômica.
    RFC-00 G5: Bloqueia requisição_id com FOR UPDATE e impede duplicidade.
    RFC-00 G8: Recalcula e grava valor_total = SUM(subtotal).
    """
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    usuario_id = get_actor_id(actor)

    if not itens:
        raise ValidationError("Pedido de compra deve conter pelo menos 1 item.")

    with transaction(cur) as c:
        obra = obras_repo.buscar_obra_por_id(c, obra_id)
        if not obra:
            raise NotFoundError(f"Obra #{obra_id} não encontrada.")

        forn = cadastros_repo.buscar_fornecedor_por_id(c, fornecedor_id)
        if not forn:
            raise NotFoundError(f"Fornecedor #{fornecedor_id} não encontrado.")

        # G5: Se vinculado a uma requisição, valida lock e unicidade de pedido
        if requisicao_id:
            req = compras_repo.buscar_requisicao_com_lock(c, requisicao_id)
            if not req:
                raise NotFoundError(f"Requisição #{requisicao_id} não encontrada.")
            if req["status"] != "APROVADA_COMPRA":
                raise ValidationError(f"Requisição #{requisicao_id} precisa estar 'APROVADA_COMPRA' para gerar pedido.")

            pedido_existente = compras_repo.buscar_pedido_aberto_por_requisicao(c, requisicao_id)
            if pedido_existente:
                raise ConflictError(
                    f"G5: Já existe um pedido de compra ativo (#{pedido_existente['id']}) para a requisição #{requisicao_id}."
                )

        # 1. Cria cabeçalho provisório
        pedido = compras_repo.inserir_pedido_compra(
            c, obra_id, fornecedor_id, requisicao_id, Decimal("0.00"), observacao, usuario_id
        )
        pedido_id = pedido["id"]

        # 2. Insere itens e calcula total exato
        valor_total = Decimal("0.00")
        for item in itens:
            insumo_id = item["insumo_id"]
            qtd = to_qty(item["quantidade"], "Quantidade do item")
            preco = to_money(item["preco_unitario"], "Preço unitário")

            if qtd <= Decimal("0"):
                raise ValidationError("Quantidade do item deve ser maior que zero.")
            if preco < Decimal("0"):
                raise ValidationError("Preço unitário do item não pode ser negativo.")

            subtotal = to_money(qtd * preco, "Subtotal")
            valor_total += subtotal

            compras_repo.inserir_item_pedido(c, pedido_id, insumo_id, qtd, preco)

        # 3. G8: Atualiza valor total calculado
        pedido_atualizado = compras_repo.atualizar_valor_total_pedido(c, pedido_id, valor_total)
        return pedido_atualizado


def obter_pedido_compra(pedido_id: int, cur: Optional[Any] = None) -> dict[str, Any]:
    with transaction(cur) as c:
        pedido = compras_repo.buscar_pedido_compra_por_id(c, pedido_id)
        if not pedido:
            raise NotFoundError(f"Pedido de compra #{pedido_id} não encontrado.")
        itens = compras_repo.listar_itens_pedido(c, pedido_id)
        pedido["itens"] = itens
        return pedido


def listar_pedidos_compra(obra_id: Optional[int] = None, status: Optional[str] = None, cur: Optional[Any] = None) -> list[dict[str, Any]]:
    with transaction(cur) as c:
        return compras_repo.listar_pedidos_compra(c, obra_id, status)
