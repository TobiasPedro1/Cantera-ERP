"""
Serviço de Compras, Requisições de Material e Motor Preventivo de Desperdício (RFC-03).

Implementa:
- RN04: Alerta de estouro de previsão (incluindo item fora do orçamento quando Q_prev is None)
- RN05: Alerta pedido desproporcional ao avanço físico (incluindo RFC-00 G6 para P = 100%)
- RN06: Aprovação consciente com justificativa obrigatória (>= 10 caracteres) quando há alerta ativo
- RN07: Sugestão de realocação interna de sobras e atendimento via transferência
- RN10: Recebimento atômico de pedido de compra (estoque + custo médio RN09 + conta a pagar)
- G1: Precisão Decimal estrita (zero float na camada de domínio)
- G2: Locks determinísticos na entrada de múltiplos itens (ordenado por insumo_id ASC)
- G4: Validação cruzada etapa.obra_id == obra_id
- G5: Bloqueio FOR UPDATE na requisição e prevenção de pedido duplicado ativo
- G7: Defense in depth com RBAC (services/rbac.py)
- G8: Recálculo e consistência de pedidos_compra.valor_total = SUM(subtotal)
"""
from datetime import date
from decimal import Decimal
import re
from typing import Any, Mapping, Optional

from config.database import transaction
from repositories import cadastros_repo, compras_repo, estoque_repo, obras_repo
from services import estoque_service, financeiro_service
from services.exceptions import AuthorizationError, ConflictError, NotFoundError, ValidationError
from services.money import to_money, to_pct, to_qty, to_unit_cost
from services.rbac import PerfilUsuario, assert_roles, get_actor_id


STATUS_REQUISICAO = frozenset({
    "PENDENTE",
    "APROVADA_COMPRA",
    "ATENDIDA_TRANSFERENCIA",
    "REJEITADA",
})
STATUS_PEDIDO_COMPRA = frozenset({"ABERTO", "RECEBIDO", "CANCELADO"})
OBRA_STATUS_SUPRIMENTOS = frozenset({"EM_ANDAMENTO", "ORCAMENTO"})


def _is_actor(obj: Any) -> bool:
    """Detecta se o argumento representa um ator RBAC (qualquer Mapping, mesmo vazio)."""
    return isinstance(obj, Mapping)


def _exigir_perfis(actor: Any, *allowed_roles: str) -> None:
    """Valida actor como Mapping e aplica assert_roles sem vazar AttributeError."""
    if actor is not None and not isinstance(actor, Mapping):
        raise AuthorizationError("Usuário não identificado para a operação.")
    assert_roles(actor, *allowed_roles)


def _parse_positive_int(valor: Any, nome_campo: str) -> int:
    """Normaliza IDs inteiros positivos rejeitando bool, float e strings não numéricas."""
    if valor is None or isinstance(valor, (bool, float)):
        raise ValidationError(f"{nome_campo} inválido: '{valor}'.")
    if isinstance(valor, int):
        parsed = valor
    elif isinstance(valor, str):
        texto = valor.strip()
        if not re.fullmatch(r"[+-]?[0-9]+", texto):
            raise ValidationError(f"{nome_campo} inválido: '{valor}'.")
        parsed = int(texto)
    else:
        raise ValidationError(f"{nome_campo} inválido: '{valor}'.")

    if parsed <= 0:
        raise ValidationError(f"{nome_campo} deve ser um inteiro positivo.")
    return parsed


def _limpar_texto(valor: Optional[str]) -> Optional[str]:
    if isinstance(valor, str):
        texto = valor.strip()
        return texto if texto else None
    return None


def _validar_justificativa_rn06(justificativa: Optional[str]) -> str:
    just_limpa = _limpar_texto(justificativa)
    if not just_limpa or len(just_limpa) < 10:
        raise ValidationError(
            "RN06: Esta requisição possui alerta preventivo de desperdício ativo. "
            "Para aprovar, reduza a quantidade para dentro dos limites ou informe "
            "uma justificativa técnica com pelo menos 10 caracteres."
        )
    return just_limpa


# ==============================================================================
# MOTOR DE ANÁLISE PREVENTIVA (RN04 / RN05 / RN07)
# ==============================================================================

def analisar_requisicao(
    obra_id: int,
    etapa_id: int,
    insumo_id: int,
    quantidade_solicitada: Decimal | str | int,
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    """
    Executa o diagnóstico preventivo completo (RFC-03 Seção 3) em Decimal puro:
    - Passo 1: Valida quantidade_solicitada > 0, existência da obra/insumo/etapa e G4 (etapa.obra_id == obra_id).
    - Passo 2: Coleta Q_prev, Q_cons (SAIDA_CONSUMO), Q_est e percentual P da etapa.
    - Passo 3: Avalia RN04 (estouro / item fora do orçamento), RN05 (desproporcional + G6 P=100) e RN07 (sobras).
    """
    q_req = to_qty(quantidade_solicitada, "Quantidade solicitada")
    if q_req <= Decimal("0.000"):
        raise ValidationError("Quantidade solicitada deve ser maior que zero.")

    obra_id_norm = _parse_positive_int(obra_id, "obra_id")
    etapa_id_norm = _parse_positive_int(etapa_id, "etapa_id")
    insumo_id_norm = _parse_positive_int(insumo_id, "insumo_id")

    with transaction(cur) as c:
        obra = obras_repo.buscar_obra_por_id(c, obra_id_norm)
        if not obra:
            raise NotFoundError(f"Obra #{obra_id_norm} não encontrada.")

        insumo = cadastros_repo.buscar_insumo_por_id(c, insumo_id_norm)
        if not insumo:
            raise NotFoundError(f"Insumo #{insumo_id_norm} não encontrado.")

        metricas = compras_repo.buscar_metricas_diagnostico_requisicao(
            c, obra_id_norm, etapa_id_norm, insumo_id_norm
        )
        if not metricas:
            raise NotFoundError(f"Etapa #{etapa_id_norm} não encontrada.")
        if metricas["etapa_obra_id"] != obra_id_norm:
            raise ValidationError(
                f"G4: A etapa #{etapa_id_norm} não pertence à obra #{obra_id_norm}."
            )

        sobras_raw = compras_repo.buscar_sobras_outras_obras(c, obra_id_norm, insumo_id_norm)

    q_prev = (
        to_qty(metricas["quantidade_prevista"], "Quantidade prevista")
        if metricas["quantidade_prevista"] is not None
        else None
    )
    q_cons = to_qty(metricas["quantidade_consumida"], "Quantidade consumida")
    q_est = to_qty(metricas["saldo_atual_obra"], "Saldo atual na obra")
    p = to_pct(metricas["percentual_concluido"], "Avanço físico da etapa")

    motivos_alerta: list[str] = []

    # 1. RN04 — Estouro de Previsão (ou Item fora do Orçamento)
    q_total = to_qty(q_cons + q_est + q_req, "Quantidade total comprometida")
    item_fora_orcamento = q_prev is None
    estouro_previsao = item_fora_orcamento or (q_total > q_prev)

    if q_prev is not None and q_total > q_prev:
        excedente_previsao = to_qty(q_total - q_prev, "Excedente de previsão")
    else:
        excedente_previsao = Decimal("0.000")

    if item_fora_orcamento:
        motivos_alerta.append(
            f"RN04: Insumo '{insumo['nome']}' não está previsto no orçamento desta etapa (item fora do orçamento)."
        )
    elif q_total > q_prev:
        motivos_alerta.append(
            f"RN04: Estouro de previsão! Total projetado ({q_total:.3f}) excede o previsto ({q_prev:.3f}) "
            f"em {excedente_previsao:.3f}."
        )

    # 2. RN05 — Pedido Desproporcional ao Avanço Físico (inclui G6 para P = 100%)
    if p > Decimal("0.00") and (q_cons > Decimal("0.000") or p == Decimal("100.00")):
        if p >= Decimal("100.00"):
            q_proj_rest = Decimal("0.000")
        else:
            q_proj_rest = to_qty(
                (q_cons * (Decimal("100.00") - p)) / p,
                "Projeção restante RN05",
            )

        q_limite = to_qty(Decimal("1.10") * q_proj_rest, "Limite seguro RN05")
        alerta_desproporcional = (q_est + q_req) > q_limite
        quantidade_sugerida_rn05 = max(
            Decimal("0.000"),
            to_qty(q_limite - q_est, "Quantidade sugerida RN05"),
        )

        if alerta_desproporcional:
            motivos_alerta.append(
                f"RN05: Pedido desproporcional ao avanço físico ({p:.2f}%)! "
                f"Saldo + Pedido ({(q_est + q_req):.3f}) excede o limite seguro de 110% da "
                f"projeção restante ({q_limite:.3f}; sugerido até {quantidade_sugerida_rn05:.3f})."
            )
    else:
        q_proj_rest = None
        alerta_desproporcional = False
        quantidade_sugerida_rn05 = None

    # 3. Flag consolidada
    alerta_estouro = estouro_previsao or alerta_desproporcional

    # 4. RN07 — Formatação padronizada das sobras em outras obras
    sobras_outras_obras = [
        {
            "obra_id": s["obra_id"],
            "obra_nome": s["obra_nome"],
            "quantidade_atual": to_qty(s["quantidade_atual"], "Saldo disponível"),
            "custo_medio_unitario": to_unit_cost(
                s["custo_medio_unitario"], "Custo médio unitário"
            ),
        }
        for s in sobras_raw
    ]

    return {
        "quantidade_prevista": q_prev,
        "quantidade_consumida": q_cons,
        "saldo_atual_obra": q_est,
        "percentual_etapa": p,
        "quantidade_total_comprometida": q_total,
        "item_fora_orcamento": item_fora_orcamento,
        "estouro_previsao": estouro_previsao,
        "excedente_previsao": excedente_previsao,
        "projecao_restante_rn05": q_proj_rest,
        "alerta_desproporcional": alerta_desproporcional,
        "quantidade_sugerida_rn05": quantidade_sugerida_rn05,
        "alerta_estouro": alerta_estouro,
        "motivos_alerta": motivos_alerta,
        "sobras_outras_obras": sobras_outras_obras,
    }


def calcular_alertas_requisicao(
    cur: Any,
    obra_id: int,
    etapa_id: int,
    insumo_id: int,
    quantidade_solicitada: Decimal,
) -> tuple[bool, Optional[str]]:
    """Atalho compatível que delega ao motor oficial `analisar_requisicao`."""
    diag = analisar_requisicao(obra_id, etapa_id, insumo_id, quantidade_solicitada, cur=cur)
    detalhe = " | ".join(diag["motivos_alerta"]) if diag["motivos_alerta"] else None
    return diag["alerta_estouro"], detalhe


# ==============================================================================
# FLUXOS DE REQUISIÇÕES DE MATERIAL
# ==============================================================================

def criar_requisicao(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """
    Cria requisição de material com análise automática de desperdício (RN04/RN05).
    Suporta duas convenções de assinatura:
    - RFC-03: `criar_requisicao(obra_id, etapa_id, insumo_id, quantidade_solicitada, justificativa, actor, cur=None)`
    - Legada: `criar_requisicao(actor, obra_id, etapa_id, insumo_id, quantidade_solicitada, cur=None)`
    """
    if args and _is_actor(args[0]):
        actor = args[0]
        obra_id = args[1] if len(args) > 1 else kwargs.get("obra_id")
        etapa_id = args[2] if len(args) > 2 else kwargs.get("etapa_id")
        insumo_id = args[3] if len(args) > 3 else kwargs.get("insumo_id")
        quantidade_solicitada = args[4] if len(args) > 4 else kwargs.get("quantidade_solicitada")
        if (
            len(args) == 6
            and "cur" not in kwargs
            and args[5] is not None
            and not isinstance(args[5], str)
        ):
            justificativa = kwargs.get("justificativa")
            cur = args[5]
        else:
            justificativa = args[5] if len(args) > 5 else kwargs.get("justificativa")
            cur = args[6] if len(args) > 6 else kwargs.get("cur")
    else:
        obra_id = args[0] if len(args) > 0 else kwargs.get("obra_id")
        etapa_id = args[1] if len(args) > 1 else kwargs.get("etapa_id")
        insumo_id = args[2] if len(args) > 2 else kwargs.get("insumo_id")
        quantidade_solicitada = args[3] if len(args) > 3 else kwargs.get("quantidade_solicitada")
        justificativa = args[4] if len(args) > 4 else kwargs.get("justificativa")
        actor = args[5] if len(args) > 5 else kwargs.get("actor")
        cur = args[6] if len(args) > 6 else kwargs.get("cur")

    _exigir_perfis(actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.ENCARREGADO)
    solicitante_id = get_actor_id(actor)

    obra_id_norm = _parse_positive_int(obra_id, "obra_id")
    etapa_id_norm = _parse_positive_int(etapa_id, "etapa_id")
    insumo_id_norm = _parse_positive_int(insumo_id, "insumo_id")
    qtd_req = to_qty(quantidade_solicitada, "Quantidade solicitada")

    if qtd_req <= Decimal("0.000"):
        raise ValidationError("Quantidade solicitada deve ser maior que zero.")

    just_limpa = _limpar_texto(justificativa)

    with transaction(cur) as c:
        obra = obras_repo.buscar_obra_por_id(c, obra_id_norm)
        if not obra:
            raise NotFoundError(f"Obra #{obra_id_norm} não encontrada.")
        if obra["status"] not in OBRA_STATUS_SUPRIMENTOS:
            raise ValidationError(
                f"Não é possível criar requisição para obra #{obra_id_norm} com status '{obra['status']}'."
            )

        insumo = cadastros_repo.buscar_insumo_por_id(c, insumo_id_norm)
        if not insumo:
            raise NotFoundError(f"Insumo #{insumo_id_norm} não encontrado.")
        if not insumo["ativo"]:
            raise ValidationError(
                f"Insumo '{insumo['nome']}' está inativo e não pode ser requisitado."
            )

        etapa = obras_repo.buscar_etapa_por_id(c, etapa_id_norm)
        if not etapa:
            raise NotFoundError(f"Etapa #{etapa_id_norm} não encontrada.")
        if etapa["obra_id"] != obra_id_norm:
            raise ValidationError(
                f"G4: A etapa #{etapa_id_norm} não pertence à obra #{obra_id_norm}."
            )
        if etapa["status"] == "CANCELADA":
            raise ValidationError(f"Etapa #{etapa_id_norm} está cancelada.")

        diag = analisar_requisicao(obra_id_norm, etapa_id_norm, insumo_id_norm, qtd_req, cur=c)
        detalhe = " | ".join(diag["motivos_alerta"]) if diag["motivos_alerta"] else None

        req = compras_repo.inserir_requisicao(
            c,
            obra_id=obra_id_norm,
            etapa_id=etapa_id_norm,
            insumo_id=insumo_id_norm,
            quantidade_solicitada=qtd_req,
            alerta_estouro=diag["alerta_estouro"],
            detalhe_alerta=detalhe,
            solicitante_id=solicitante_id,
            justificativa=just_limpa,
        )
        return compras_repo.buscar_requisicao_por_id(c, req["id"]) or req


def listar_requisicoes(
    obra_id: Optional[int] = None,
    status: Optional[str] = None,
    cur: Optional[Any] = None,
) -> list[dict[str, Any]]:
    obra_id_norm = _parse_positive_int(obra_id, "obra_id") if obra_id is not None else None
    status_norm: Optional[str] = None
    if status is not None:
        status_norm = str(status).strip().upper()
        if status_norm not in STATUS_REQUISICAO:
            raise ValidationError(f"Status de requisição inválido: '{status}'.")

    with transaction(cur) as c:
        return compras_repo.listar_requisicoes(c, obra_id=obra_id_norm, status=status_norm)


def sugerir_realocacao_interna(requisicao_id: int, cur: Optional[Any] = None) -> list[dict[str, Any]]:
    """RN07 (compatibilidade legada): Retorna outras obras com saldo disponível e campo `saldo_disponivel`."""
    req_id_norm = _parse_positive_int(requisicao_id, "requisicao_id")
    with transaction(cur) as c:
        req = compras_repo.buscar_requisicao_por_id(c, req_id_norm)
        if not req:
            raise NotFoundError(f"Requisição #{req_id_norm} não encontrada.")

        return estoque_repo.buscar_outras_obras_com_saldo(c, req["insumo_id"], req["obra_id"])


def _criar_pedido_compra_tx(
    cur: Any,
    *,
    obra_id: int,
    fornecedor_id: int,
    itens: list[dict[str, Any]],
    data_pedido: date,
    observacao: Optional[str],
    usuario_id: str,
    requisicao_id: Optional[int] = None,
) -> dict[str, Any]:
    """Núcleo transacional compartilhado para criação de Pedido de Compra (G5 + G8)."""
    obra_id_norm = _parse_positive_int(obra_id, "obra_id")
    fornecedor_id_norm = _parse_positive_int(fornecedor_id, "fornecedor_id")
    req_id_norm = (
        _parse_positive_int(requisicao_id, "requisicao_id")
        if requisicao_id is not None
        else None
    )

    if not isinstance(itens, (list, tuple)) or not itens:
        raise ValidationError("Pedido de compra deve conter pelo menos 1 item.")

    itens_normalizados: list[tuple[int, Decimal, Decimal]] = []
    insumos_vistos: set[int] = set()
    for item in itens:
        if not isinstance(item, Mapping):
            raise ValidationError("Cada item do pedido deve ser um dicionário válido.")
        insumo_raw = item.get("insumo_id")
        if insumo_raw is None:
            raise ValidationError("insumo_id é obrigatório em todos os itens do pedido.")
        insumo_id = _parse_positive_int(insumo_raw, "insumo_id")
        if insumo_id in insumos_vistos:
            raise ValidationError(
                f"Insumo #{insumo_id} está duplicado no mesmo pedido de compra."
            )
        insumos_vistos.add(insumo_id)

        qtd = to_qty(item.get("quantidade"), "Quantidade do item")
        preco = to_money(item.get("preco_unitario"), "Preço unitário do item")
        if qtd <= Decimal("0.000"):
            raise ValidationError("Quantidade do item deve ser maior que zero.")
        if preco < Decimal("0.00"):
            raise ValidationError("Preço unitário do item não pode ser negativo.")

        itens_normalizados.append((insumo_id, qtd, preco))

    obra = obras_repo.buscar_obra_por_id(cur, obra_id_norm)
    if not obra:
        raise NotFoundError(f"Obra #{obra_id_norm} não encontrada.")
    if obra["status"] not in OBRA_STATUS_SUPRIMENTOS:
        raise ValidationError(
            f"Obra #{obra_id_norm} com status '{obra['status']}' não aceita novos pedidos de compra."
        )

    forn = cadastros_repo.buscar_fornecedor_por_id(cur, fornecedor_id_norm)
    if not forn:
        raise NotFoundError(f"Fornecedor #{fornecedor_id_norm} não encontrado.")
    if not forn["ativo"]:
        raise ValidationError(
            f"Fornecedor '{forn['nome_razao_social']}' está inativo e não pode receber pedidos."
        )

    for insumo_id, _, _ in itens_normalizados:
        insumo = cadastros_repo.buscar_insumo_por_id(cur, insumo_id)
        if not insumo:
            raise NotFoundError(f"Insumo #{insumo_id} não encontrado.")
        if not insumo["ativo"]:
            raise ValidationError(
                f"Insumo '{insumo['nome']}' está inativo e não pode compor pedido de compra."
            )

    # G5: Bloqueio FOR UPDATE na requisição e verificação de pedido não cancelado existente
    if req_id_norm is not None:
        req = compras_repo.buscar_requisicao_com_lock(cur, req_id_norm)
        if not req:
            raise NotFoundError(f"Requisição #{req_id_norm} não encontrada.")
        if req["status"] != "APROVADA_COMPRA":
            raise ValidationError(
                f"Requisição #{req_id_norm} precisa estar 'APROVADA_COMPRA' para gerar pedido "
                f"(status atual: '{req['status']}')."
            )
        if req["obra_id"] != obra_id_norm:
            raise ValidationError(
                f"Requisição #{req_id_norm} pertence à obra #{req['obra_id']}, "
                f"divergente da obra #{obra_id_norm} do pedido."
            )

        pedido_existente = compras_repo.buscar_pedido_aberto_por_requisicao(cur, req_id_norm)
        if pedido_existente:
            raise ConflictError(
                f"G5: Já existe um pedido de compra ativo (#{pedido_existente['id']}, "
                f"status: '{pedido_existente['status']}') para a requisição #{req_id_norm}."
            )

    obs_limpa = _limpar_texto(observacao)
    pedido = compras_repo.inserir_pedido_compra(
        cur,
        obra_id=obra_id_norm,
        fornecedor_id=fornecedor_id_norm,
        requisicao_id=req_id_norm,
        valor_total=Decimal("0.00"),
        observacao=obs_limpa,
        usuario_id=usuario_id,
        data_pedido=data_pedido.isoformat(),
    )
    pedido_id = pedido["id"]

    valor_esperado = Decimal("0.00")
    for insumo_id, qtd, preco in itens_normalizados:
        valor_esperado += to_money(qtd * preco, "Subtotal do item")
        compras_repo.inserir_item_pedido(cur, pedido_id, insumo_id, qtd, preco)

    # G8: Recalcula valor_total diretamente da soma dos subtotais persistidos em itens_pedido_compra
    soma_db = compras_repo.somar_itens_pedido(cur, pedido_id)
    total_db = to_money(soma_db["total_calculado"], "Valor total calculado do pedido")
    if abs(total_db - valor_esperado) > Decimal("0.05"):
        raise ValidationError(
            f"G8: Inconsistência no recálculo de subtotais do pedido #{pedido_id} "
            f"(calculado={valor_esperado}, banco={total_db})."
        )

    compras_repo.atualizar_valor_total_pedido(cur, pedido_id, total_db)
    return compras_repo.buscar_pedido_compra_por_id(cur, pedido_id)


def _aprovar_requisicao_compra_impl(
    *,
    requisicao_id: int,
    quantidade_aprovada: Decimal | str | int,
    justificativa: Optional[str],
    actor: Mapping[str, Any],
    fornecedor_id: Optional[int] = None,
    preco_unitario: Optional[Decimal | str | int] = None,
    data_pedido: Optional[date | str] = None,
    permitir_isencao_fora_orcamento_sem_justificativa: bool = False,
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    _exigir_perfis(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    aprovador_id = get_actor_id(actor)
    req_id_norm = _parse_positive_int(requisicao_id, "requisicao_id")
    qtd_aprov = to_qty(quantidade_aprovada, "Quantidade aprovada")

    if (fornecedor_id is None) != (preco_unitario is None):
        raise ValidationError(
            "Para gerar o pedido de compra automaticamente na aprovação, informe fornecedor_id e preco_unitario em conjunto."
        )

    fornecedor_id_norm: Optional[int] = None
    preco_unit_norm: Optional[Decimal] = None
    if fornecedor_id is not None:
        fornecedor_id_norm = _parse_positive_int(fornecedor_id, "fornecedor_id")
        preco_unit_norm = to_money(preco_unitario, "Preço unitário do item")
        if preco_unit_norm < Decimal("0.00"):
            raise ValidationError("Preço unitário do item não pode ser negativo.")

    dt_pedido = (
        financeiro_service.parse_date(data_pedido, "Data do pedido", required=False)
        or date.today()
    )

    with transaction(cur) as c:
        req = compras_repo.buscar_requisicao_com_lock(c, req_id_norm)
        if not req:
            raise NotFoundError(f"Requisição #{req_id_norm} não encontrada.")

        if req["status"] != "PENDENTE":
            raise ConflictError(
                f"Requisição #{req_id_norm} já está com status '{req['status']}'."
            )

        pedido_ativo = compras_repo.buscar_pedido_aberto_por_requisicao(c, req_id_norm)
        if pedido_ativo:
            raise ConflictError(
                f"G5: Requisição #{req_id_norm} já possui pedido ativo (#{pedido_ativo['id']})."
            )

        qtd_solic = to_qty(req["quantidade_solicitada"], "Quantidade solicitada")
        if qtd_aprov <= Decimal("0.000") or qtd_aprov > qtd_solic:
            raise ValidationError(
                f"Quantidade aprovada ({qtd_aprov}) deve ser maior que zero e menor ou igual à solicitada ({qtd_solic})."
            )

        # RN06: Reavalia alertas com a quantidade efetivamente aprovada
        analise_aprov = analisar_requisicao(
            req["obra_id"], req["etapa_id"], req["insumo_id"], qtd_aprov, cur=c
        )
        just_limpa = _limpar_texto(justificativa)

        exige_rn06 = analise_aprov["alerta_estouro"]
        if (
            permitir_isencao_fora_orcamento_sem_justificativa
            and justificativa is None
            and analise_aprov["item_fora_orcamento"]
            and not analise_aprov["alerta_desproporcional"]
        ):
            exige_rn06 = False

        if exige_rn06:
            just_limpa = _validar_justificativa_rn06(justificativa)

        just_final = just_limpa if just_limpa is not None else req.get("justificativa")
        detalhe_aprov = (
            " | ".join(analise_aprov["motivos_alerta"])
            if analise_aprov["motivos_alerta"]
            else None
        )

        compras_repo.aprovar_requisicao(
            c,
            requisicao_id=req_id_norm,
            quantidade_aprovada=qtd_aprov,
            status="APROVADA_COMPRA",
            justificativa=just_final,
            aprovador_id=aprovador_id,
            alerta_estouro=analise_aprov["alerta_estouro"],
            detalhe_alerta=detalhe_aprov,
            atualizar_alerta=True,
        )

        res = compras_repo.buscar_requisicao_por_id(c, req_id_norm)

        if fornecedor_id_norm is not None and preco_unit_norm is not None:
            pedido = _criar_pedido_compra_tx(
                c,
                obra_id=req["obra_id"],
                fornecedor_id=fornecedor_id_norm,
                itens=[
                    {
                        "insumo_id": req["insumo_id"],
                        "quantidade": qtd_aprov,
                        "preco_unitario": preco_unit_norm,
                    }
                ],
                data_pedido=dt_pedido,
                observacao=f"Gerado automaticamente na aprovação da Requisição #{req_id_norm}",
                usuario_id=aprovador_id,
                requisicao_id=req_id_norm,
            )
            res["pedido_compra"] = pedido
            res["pedido_compra_id"] = pedido["id"]

        return res


def aprovar_requisicao_compra(
    requisicao_id: int,
    quantidade_aprovada: Decimal | str | int,
    justificativa: Optional[str],
    actor: Mapping[str, Any],
    fornecedor_id: Optional[int] = None,
    preco_unitario: Optional[Decimal | str | int] = None,
    data_pedido: Optional[date | str] = None,
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    """
    RN06 (RFC-03): Aprovação consciente para compra externa pelo Engenheiro Admin.
    Se houver alerta ativo após reanálise com `quantidade_aprovada`, exige `justificativa` >= 10 chars.
    Opcionalmente já gera o `pedidos_compra` (+ 1 item) na mesma transação atômica.
    """
    return _aprovar_requisicao_compra_impl(
        requisicao_id=requisicao_id,
        quantidade_aprovada=quantidade_aprovada,
        justificativa=justificativa,
        actor=actor,
        fornecedor_id=fornecedor_id,
        preco_unitario=preco_unitario,
        data_pedido=data_pedido,
        permitir_isencao_fora_orcamento_sem_justificativa=False,
        cur=cur,
    )


def aprovar_requisicao(
    actor: Mapping[str, Any],
    requisicao_id: int,
    quantidade_aprovada: Any,
    justificativa: Optional[str] = None,
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    """
    Interface legada compatível com os testes de Rodada 0 (`aprovar_requisicao(actor, req_id, qtd, ...)`).
    Novas integrações devem utilizar `aprovar_requisicao_compra`.
    """
    return _aprovar_requisicao_compra_impl(
        requisicao_id=requisicao_id,
        quantidade_aprovada=quantidade_aprovada,
        justificativa=justificativa,
        actor=actor,
        permitir_isencao_fora_orcamento_sem_justificativa=True,
        cur=cur,
    )


def atender_requisicao_transferencia(
    requisicao_id: int,
    obra_origem_id: int,
    quantidade_aprovada: Decimal | str | int,
    justificativa: Optional[str],
    actor: Mapping[str, Any],
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    """
    RN07 + RN06 + RN11 (RFC-03): Atende requisição pendente por transferência interna entre obras
    dentro de uma única transação atômica via `estoque_service.executar_transferencia_tx`.
    """
    _exigir_perfis(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    aprovador_id = get_actor_id(actor)
    req_id_norm = _parse_positive_int(requisicao_id, "requisicao_id")
    obra_origem_norm = _parse_positive_int(obra_origem_id, "obra_origem_id")
    qtd_aprov = to_qty(quantidade_aprovada, "Quantidade aprovada")

    with transaction(cur) as c:
        req = compras_repo.buscar_requisicao_com_lock(c, req_id_norm)
        if not req:
            raise NotFoundError(f"Requisição #{req_id_norm} não encontrada.")

        if req["status"] != "PENDENTE":
            raise ConflictError(
                f"Requisição #{req_id_norm} já está com status '{req['status']}'."
            )

        pedido_ativo = compras_repo.buscar_pedido_aberto_por_requisicao(c, req_id_norm)
        if pedido_ativo:
            raise ConflictError(
                f"G5: Requisição #{req_id_norm} já possui pedido ativo (#{pedido_ativo['id']})."
            )

        qtd_solic = to_qty(req["quantidade_solicitada"], "Quantidade solicitada")
        if qtd_aprov <= Decimal("0.000") or qtd_aprov > qtd_solic:
            raise ValidationError(
                f"Quantidade aprovada ({qtd_aprov}) deve ser maior que zero e menor ou igual à solicitada ({qtd_solic})."
            )

        # RN06: Reavalia alertas com quantidade efetivamente transferida
        analise_aprov = analisar_requisicao(
            req["obra_id"], req["etapa_id"], req["insumo_id"], qtd_aprov, cur=c
        )
        just_limpa = _limpar_texto(justificativa)
        if analise_aprov["alerta_estouro"]:
            just_limpa = _validar_justificativa_rn06(justificativa)

        obs_transf = just_limpa or f"Atendimento da Requisição #{req_id_norm} via transferência interna"

        # Executa transferência atômica na mesma transação (RN11 + RN08 + RN09 + financeiro INTERNO)
        transf = estoque_service.executar_transferencia_tx(
            c,
            obra_origem_id=obra_origem_norm,
            obra_destino_id=req["obra_id"],
            insumo_id=req["insumo_id"],
            quantidade=qtd_aprov,
            observacao=obs_transf,
            solicitado_por=str(req["solicitante_id"]),
            aprovado_por=aprovador_id,
            requisicao_id=req_id_norm,
        )

        just_final = just_limpa if just_limpa is not None else req.get("justificativa")
        detalhe_aprov = (
            " | ".join(analise_aprov["motivos_alerta"])
            if analise_aprov["motivos_alerta"]
            else None
        )

        compras_repo.aprovar_requisicao(
            c,
            requisicao_id=req_id_norm,
            quantidade_aprovada=qtd_aprov,
            status="ATENDIDA_TRANSFERENCIA",
            justificativa=just_final,
            aprovador_id=aprovador_id,
            alerta_estouro=analise_aprov["alerta_estouro"],
            detalhe_alerta=detalhe_aprov,
            atualizar_alerta=True,
        )

        res = compras_repo.buscar_requisicao_por_id(c, req_id_norm)
        res["transferencia"] = transf
        res["transferencia_id"] = transf["id"]
        return res


def rejeitar_requisicao(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """
    Rejeita requisição pendente (exclusivo ENGENHEIRO_ADMIN) exigindo justificativa >= 5 chars.
    Suporta assinaturas:
    - RFC-03: `rejeitar_requisicao(requisicao_id, justificativa, actor, cur=None)`
    - Legada: `rejeitar_requisicao(actor, requisicao_id, motivo, cur=None)`
    """
    if args and _is_actor(args[0]):
        actor = args[0]
        requisicao_id = args[1] if len(args) > 1 else kwargs.get("requisicao_id")
        justificativa = args[2] if len(args) > 2 else (kwargs.get("motivo") or kwargs.get("justificativa"))
        cur = args[3] if len(args) > 3 else kwargs.get("cur")
    else:
        requisicao_id = args[0] if len(args) > 0 else kwargs.get("requisicao_id")
        justificativa = args[1] if len(args) > 1 else (kwargs.get("justificativa") or kwargs.get("motivo"))
        actor = args[2] if len(args) > 2 else kwargs.get("actor")
        cur = args[3] if len(args) > 3 else kwargs.get("cur")

    _exigir_perfis(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    aprovador_id = get_actor_id(actor)
    req_id_norm = _parse_positive_int(requisicao_id, "requisicao_id")

    just_limpa = _limpar_texto(justificativa)
    if not just_limpa or len(just_limpa) < 5:
        raise ValidationError("Motivo/justificativa da rejeição deve ter pelo menos 5 caracteres.")

    with transaction(cur) as c:
        req = compras_repo.buscar_requisicao_com_lock(c, req_id_norm)
        if not req:
            raise NotFoundError(f"Requisição #{req_id_norm} não encontrada.")

        if req["status"] != "PENDENTE":
            raise ConflictError(
                f"Requisição #{req_id_norm} não está pendente (status atual: '{req['status']}')."
            )

        pedido_ativo = compras_repo.buscar_pedido_aberto_por_requisicao(c, req_id_norm)
        if pedido_ativo:
            raise ConflictError(
                f"G5: Requisição #{req_id_norm} possui pedido ativo (#{pedido_ativo['id']})."
            )

        compras_repo.aprovar_requisicao(
            c,
            requisicao_id=req_id_norm,
            quantidade_aprovada=Decimal("0.000"),
            status="REJEITADA",
            justificativa=just_limpa,
            aprovador_id=aprovador_id,
            atualizar_alerta=False,
        )
        return compras_repo.buscar_requisicao_por_id(c, req_id_norm)


# ==============================================================================
# PEDIDOS DE COMPRA E RECEBIMENTO ATÔMICO (RN10 / G5 / G8)
# ==============================================================================

def criar_pedido_compra(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """
    Cria pedido de compra com itens dentro de uma única transação atômica.
    Suporta duas convenções de assinatura:
    - RFC-03: `criar_pedido_compra(obra_id, fornecedor_id, itens, data_pedido, observacao, actor, requisicao_id=None, cur=None)`
    - Legada: `criar_pedido_compra(actor, obra_id, fornecedor_id, itens, requisicao_id=None, observacao=None, cur=None)`
    """
    if args and _is_actor(args[0]):
        actor = args[0]
        obra_id = args[1] if len(args) > 1 else kwargs.get("obra_id")
        fornecedor_id = args[2] if len(args) > 2 else kwargs.get("fornecedor_id")
        itens = args[3] if len(args) > 3 else kwargs.get("itens")
        requisicao_id = args[4] if len(args) > 4 else kwargs.get("requisicao_id")
        observacao = args[5] if len(args) > 5 else kwargs.get("observacao")
        cur = args[6] if len(args) > 6 else kwargs.get("cur")
        data_pedido = kwargs.get("data_pedido")
    else:
        obra_id = args[0] if len(args) > 0 else kwargs.get("obra_id")
        fornecedor_id = args[1] if len(args) > 1 else kwargs.get("fornecedor_id")
        itens = args[2] if len(args) > 2 else kwargs.get("itens")
        data_pedido = args[3] if len(args) > 3 else kwargs.get("data_pedido")
        observacao = args[4] if len(args) > 4 else kwargs.get("observacao")
        actor = args[5] if len(args) > 5 else kwargs.get("actor")
        requisicao_id = args[6] if len(args) > 6 else kwargs.get("requisicao_id")
        cur = args[7] if len(args) > 7 else kwargs.get("cur")

    _exigir_perfis(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    usuario_id = get_actor_id(actor)
    dt_pedido = (
        financeiro_service.parse_date(data_pedido, "Data do pedido", required=False)
        or date.today()
    )

    with transaction(cur) as c:
        return _criar_pedido_compra_tx(
            c,
            obra_id=obra_id,
            fornecedor_id=fornecedor_id,
            itens=itens,
            data_pedido=dt_pedido,
            observacao=observacao,
            usuario_id=usuario_id,
            requisicao_id=requisicao_id,
        )


def listar_pedidos_compra(
    obra_id: Optional[int] = None,
    status: Optional[str] = None,
    cur: Optional[Any] = None,
) -> list[dict[str, Any]]:
    obra_id_norm = _parse_positive_int(obra_id, "obra_id") if obra_id is not None else None
    status_norm: Optional[str] = None
    if status is not None:
        status_norm = str(status).strip().upper()
        if status_norm not in STATUS_PEDIDO_COMPRA:
            raise ValidationError(f"Status de pedido de compra inválido: '{status}'.")

    with transaction(cur) as c:
        return compras_repo.listar_pedidos_compra(c, obra_id=obra_id_norm, status=status_norm)


def listar_itens_pedido(
    pedido_compra_id: int,
    cur: Optional[Any] = None,
) -> list[dict[str, Any]]:
    pedido_id_norm = _parse_positive_int(pedido_compra_id, "pedido_compra_id")
    with transaction(cur) as c:
        pedido = compras_repo.buscar_pedido_compra_por_id(c, pedido_id_norm)
        if not pedido:
            raise NotFoundError(f"Pedido de compra #{pedido_id_norm} não encontrado.")
        return compras_repo.listar_itens_pedido(c, pedido_id_norm)


def obter_pedido_compra(pedido_id: int, cur: Optional[Any] = None) -> dict[str, Any]:
    pedido_id_norm = _parse_positive_int(pedido_id, "pedido_id")
    with transaction(cur) as c:
        pedido = compras_repo.buscar_pedido_compra_por_id(c, pedido_id_norm)
        if not pedido:
            raise NotFoundError(f"Pedido de compra #{pedido_id_norm} não encontrado.")
        pedido["itens"] = compras_repo.listar_itens_pedido(c, pedido_id_norm)
        return pedido


def receber_pedido_compra(
    pedido_compra_id: int,
    data_recebimento: date | str,
    data_vencimento: date | str,
    actor: Mapping[str, Any],
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    """
    RN10 (RFC-03): Confirma recebimento de pedido de compra (ABERTO -> RECEBIDO)
    em uma única transação atômica:
    1. Lock FOR UPDATE no pedido e exige status == 'ABERTO'.
    2. Valida data_recebimento >= data_pedido.
    3. Recalcula total a partir de itens_pedido_compra (G8) e sincroniza valor_total.
    4. Atualiza status = 'RECEBIDO' e data_recebimento.
    5. Para cada item (ordenado por insumo_id ASC - G2), dá entrada no estoque + RN09.
    6. Se valor > 0, gera DESPESA EXTERNO COMPRA_MATERIAL PENDENTE no financeiro.
    """
    _exigir_perfis(actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.FINANCEIRO)
    usuario_id = get_actor_id(actor)
    pedido_id_norm = _parse_positive_int(pedido_compra_id, "pedido_compra_id")

    dt_recebimento = financeiro_service.parse_date(
        data_recebimento, "Data de recebimento", required=True
    )
    dt_vencimento = financeiro_service.parse_date(
        data_vencimento, "Data de vencimento", required=True
    )

    with transaction(cur) as c:
        pedido = compras_repo.buscar_pedido_compra_com_lock(c, pedido_id_norm)
        if not pedido:
            raise NotFoundError(f"Pedido de compra #{pedido_id_norm} não encontrado.")

        if pedido["status"] != "ABERTO":
            raise ConflictError(
                f"Pedido #{pedido_id_norm} não pode ser recebido porque seu status é '{pedido['status']}'."
            )

        dt_pedido = financeiro_service.parse_date(
            pedido["data_pedido"], "Data do pedido", required=True
        )
        if dt_recebimento < dt_pedido:
            raise ValidationError(
                f"Data de recebimento ({dt_recebimento}) não pode ser anterior à data do pedido ({dt_pedido})."
            )

        itens = compras_repo.listar_itens_pedido(c, pedido_id_norm)
        if not itens:
            raise ValidationError(f"Pedido #{pedido_id_norm} não possui itens para receber.")

        # RFC-00 G8: Recalcular total a partir dos subtotais dos itens e sincronizar se necessário
        soma_db = compras_repo.somar_itens_pedido(c, pedido_id_norm)
        total_itens = to_money(soma_db["total_calculado"], "Total dos itens do pedido")
        valor_header = to_money(pedido["valor_total"], "Valor total do pedido")
        if total_itens != valor_header:
            compras_repo.atualizar_valor_total_pedido(c, pedido_id_norm, total_itens)

        compras_repo.atualizar_status_pedido_compra(
            c,
            pedido_id_norm,
            "RECEBIDO",
            data_recebimento=dt_recebimento.isoformat(),
        )

        # RFC-00 G2: Ordenação determinística por insumo_id ASC para evitar deadlock
        itens_ordenados = sorted(itens, key=lambda it: it["insumo_id"])
        for item in itens_ordenados:
            estoque_service.registrar_entrada_compra_tx(
                c,
                obra_id=pedido["obra_id"],
                insumo_id=item["insumo_id"],
                quantidade=item["quantidade"],
                preco_unitario=item["preco_unitario"],
                pedido_compra_id=pedido_id_norm,
                usuario_id=usuario_id,
            )

        if total_itens > Decimal("0.00"):
            forn = cadastros_repo.buscar_fornecedor_por_id(c, pedido["fornecedor_id"])
            fornecedor_nome = (
                forn["nome_razao_social"]
                if forn
                else f"Fornecedor #{pedido['fornecedor_id']}"
            )
            financeiro_service.criar_lancamento_tx(
                c,
                obra_id=pedido["obra_id"],
                tipo="DESPESA",
                natureza="EXTERNO",
                categoria="COMPRA_MATERIAL",
                descricao=f"Pedido de Compra #{pedido_id_norm} - {fornecedor_nome}"[:255],
                valor=total_itens,
                data_competencia=dt_recebimento,
                data_vencimento=dt_vencimento,
                status="PENDENTE",
                data_pagamento=None,
                origem_tabela="pedidos_compra",
                origem_id=pedido_id_norm,
                usuario_id=usuario_id,
            )

        return compras_repo.buscar_pedido_compra_por_id(c, pedido_id_norm)


def cancelar_pedido_compra(
    pedido_compra_id: int,
    actor: Mapping[str, Any],
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    """
    Cancela pedido de compra exclusivamente quando status == 'ABERTO'.
    Exclusivo para ENGENHEIRO_ADMIN. Pedidos RECEBIDO ou já CANCELADO lançam ConflictError.
    """
    _exigir_perfis(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    get_actor_id(actor)
    pedido_id_norm = _parse_positive_int(pedido_compra_id, "pedido_compra_id")

    with transaction(cur) as c:
        pedido = compras_repo.buscar_pedido_compra_com_lock(c, pedido_id_norm)
        if not pedido:
            raise NotFoundError(f"Pedido de compra #{pedido_id_norm} não encontrado.")

        if pedido["status"] != "ABERTO":
            raise ConflictError(
                f"Pedido #{pedido_id_norm} não pode ser cancelado porque seu status é '{pedido['status']}'."
            )

        compras_repo.atualizar_status_pedido_compra(c, pedido_id_norm, "CANCELADO")
        return compras_repo.buscar_pedido_compra_por_id(c, pedido_id_norm)
