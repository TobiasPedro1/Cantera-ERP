"""
Serviço Operacional / Diário de Obra Simplificado (RFC-04).

Implementa:
- Consumo de material por etapa com baixa atômica e comparativo previsto vs. consumido
- RN12: Consistência e histórico imutável de avanço físico (% + transição de status)
- RN13: Apontamento de mão de obra com trava global de 2 diárias/dia, snapshot e Despesa Financeira
- G1: Precisão Decimal estrita (zero float na camada de domínio)
- G4: Validação cruzada etapa.obra_id == obra_id
- G7: Defense in depth com RBAC (services/rbac.py)
"""
from datetime import date, timedelta
from decimal import Decimal
import re
from typing import Any, Mapping, Optional

from config.database import transaction
from repositories import obras_repo, operacional_repo
from services import estoque_service, financeiro_service
from services.exceptions import AuthorizationError, ConflictError, NotFoundError, ValidationError
from services.money import to_money, to_pct, to_qty, to_unit_cost
from services.rbac import PerfilUsuario, assert_roles, get_actor_id


LIMITE_DIARIAS_DIA = Decimal("2.00")
OBRA_STATUS_LEGADO_OPERACIONAL = frozenset({"ORCAMENTO", "EM_ANDAMENTO"})


def _is_actor(obj: Any) -> bool:
    """Detecta se o argumento representa um ator RBAC (qualquer Mapping, mesmo vazio)."""
    return isinstance(obj, Mapping)


def _exigir_perfis(actor: Any, *allowed_roles: str) -> str:
    """Valida actor como Mapping, exige um dos perfis permitidos e retorna usuario_id."""
    if actor is not None and not isinstance(actor, Mapping):
        raise AuthorizationError("Usuário não identificado para a operação.")
    assert_roles(actor, *allowed_roles)
    usuario_id = get_actor_id(actor).strip()
    if not usuario_id:
        raise ValidationError("Identificador do usuário (actor.id) é obrigatório para auditoria.")
    return usuario_id


def _parse_positive_int(valor: Any, nome_campo: str) -> int:
    """Normaliza IDs inteiros positivos rejeitando bool, float e strings inválidas."""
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


def _normalizar_movimentacao(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    if out.get("quantidade") is not None:
        out["quantidade"] = to_qty(out["quantidade"], "Quantidade")
    if out.get("custo_unitario_snapshot") is not None:
        out["custo_unitario_snapshot"] = to_unit_cost(
            out["custo_unitario_snapshot"], "Custo unitário snapshot"
        )
    if out.get("valor_total") is not None:
        out["valor_total"] = to_money(out["valor_total"], "Valor total da movimentação")
    return out


def _normalizar_comparativo(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    q_prev = (
        to_qty(out["quantidade_prevista"], "Quantidade prevista")
        if out.get("quantidade_prevista") is not None
        else None
    )
    raw_consumo = out.get("consumo_acumulado")
    raw_saldo = out.get("saldo_restante_obra")
    consumo = to_qty(
        raw_consumo if raw_consumo is not None else Decimal("0.000"),
        "Consumo acumulado",
    )
    saldo = to_qty(
        raw_saldo if raw_saldo is not None else Decimal("0.000"),
        "Saldo restante na obra",
    )
    out["quantidade_prevista"] = q_prev
    out["consumo_acumulado"] = consumo
    out["saldo_restante_obra"] = saldo
    out["acima_previsao"] = (q_prev is None) or (consumo > q_prev)
    return out


def _normalizar_etapa(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    if out.get("percentual_concluido") is not None:
        out["percentual_concluido"] = to_pct(out["percentual_concluido"], "Percentual concluído")
    if out.get("custo_mao_obra_previsto") is not None:
        out["custo_mao_obra_previsto"] = to_money(
            out["custo_mao_obra_previsto"], "Custo de mão de obra previsto"
        )
    return out


def _normalizar_historico(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    if out.get("percentual_anterior") is not None:
        out["percentual_anterior"] = to_pct(out["percentual_anterior"], "Percentual anterior")
    if out.get("percentual_novo") is not None:
        out["percentual_novo"] = to_pct(out["percentual_novo"], "Percentual novo")
    return out


def _normalizar_apontamento(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    if out.get("qtd_diarias") is not None:
        out["qtd_diarias"] = to_qty(out["qtd_diarias"], "Quantidade de diárias")
    if out.get("valor_diaria_snapshot") is not None:
        out["valor_diaria_snapshot"] = to_money(
            out["valor_diaria_snapshot"], "Valor da diária snapshot"
        )
    if out.get("valor_total") is not None:
        out["valor_total"] = to_money(out["valor_total"], "Valor total do apontamento")
    return out


def _validar_obra_e_etapa_operacional(
    cur: Any,
    obra_id: int,
    etapa_id: int,
    *,
    exigir_em_andamento: bool,
    contexto: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    obra = obras_repo.buscar_obra_por_id(cur, obra_id)
    if not obra:
        raise NotFoundError(f"Obra #{obra_id} não encontrada.")

    if exigir_em_andamento:
        if obra["status"] != "EM_ANDAMENTO":
            raise ValidationError(
                f"Apenas obras 'EM_ANDAMENTO' permitem {contexto} "
                f"(status atual da obra #{obra_id}: '{obra['status']}')."
            )
    elif obra["status"] not in OBRA_STATUS_LEGADO_OPERACIONAL:
        raise ValidationError(
            f"Obra #{obra_id} com status '{obra['status']}' não permite {contexto}."
        )

    etapa = obras_repo.buscar_etapa_por_id(cur, etapa_id)
    if not etapa:
        raise NotFoundError(f"Etapa #{etapa_id} não encontrada.")
    if etapa["obra_id"] != obra_id:
        raise ValidationError(f"G4: A etapa #{etapa_id} não pertence à obra #{obra_id}.")
    if etapa["status"] == "CANCELADA":
        raise ValidationError(f"Etapa #{etapa_id} está cancelada.")

    return obra, etapa


# ==============================================================================
# CONSUMO DE MATERIAL POR ETAPA & COMPARATIVO PREVISTO VS. CONSUMIDO
# ==============================================================================

def registrar_consumo_material(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """
    Registra consumo de material em etapa da obra (`SAIDA_CONSUMO`).

    Suporta:
    - RFC-04: `registrar_consumo_material(obra_id, etapa_id, insumo_id, quantidade, observacao, actor, cur=None)`
    - Alternativa actor-first: `registrar_consumo_material(actor, obra_id, etapa_id, insumo_id, quantidade, observacao=None, cur=None)`
    """
    local_kw = dict(kwargs)
    if args and _is_actor(args[0]):
        actor = args[0]
        obra_id = args[1] if len(args) > 1 else local_kw.pop("obra_id", None)
        etapa_id = args[2] if len(args) > 2 else local_kw.pop("etapa_id", None)
        insumo_id = args[3] if len(args) > 3 else local_kw.pop("insumo_id", None)
        quantidade = args[4] if len(args) > 4 else local_kw.pop("quantidade", None)
        observacao = args[5] if len(args) > 5 else local_kw.pop("observacao", None)
        cur = args[6] if len(args) > 6 else local_kw.pop("cur", None)
    else:
        obra_id = args[0] if len(args) > 0 else local_kw.pop("obra_id", None)
        etapa_id = args[1] if len(args) > 1 else local_kw.pop("etapa_id", None)
        insumo_id = args[2] if len(args) > 2 else local_kw.pop("insumo_id", None)
        quantidade = args[3] if len(args) > 3 else local_kw.pop("quantidade", None)
        if len(args) == 5 and _is_actor(args[4]) and "actor" not in local_kw:
            observacao = local_kw.pop("observacao", None)
            actor = args[4]
            cur = local_kw.pop("cur", None)
        else:
            observacao = args[4] if len(args) > 4 else local_kw.pop("observacao", None)
            actor = args[5] if len(args) > 5 else local_kw.pop("actor", None)
            cur = args[6] if len(args) > 6 else local_kw.pop("cur", None)

    usuario_id = _exigir_perfis(
        actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.ENCARREGADO
    )
    obra_id_norm = _parse_positive_int(obra_id, "obra_id")
    etapa_id_norm = _parse_positive_int(etapa_id, "etapa_id")
    insumo_id_norm = _parse_positive_int(insumo_id, "insumo_id")

    qtd_consumo = to_qty(quantidade, "Quantidade consumida")
    if qtd_consumo <= Decimal("0.000"):
        raise ValidationError("Quantidade consumida deve ser maior que zero.")

    obs_limpa = _limpar_texto(observacao)

    with transaction(cur) as c:
        _validar_obra_e_etapa_operacional(
            c,
            obra_id_norm,
            etapa_id_norm,
            exigir_em_andamento=True,
            contexto="apontamento de consumo de material",
        )

        mov = estoque_service.registrar_saida_consumo_tx(
            c,
            obra_id=obra_id_norm,
            etapa_id=etapa_id_norm,
            insumo_id=insumo_id_norm,
            quantidade=qtd_consumo,
            observacao=obs_limpa,
            usuario_id=usuario_id,
        )

        comp_rows = operacional_repo.obter_comparativo_previsto_consumido(
            c, etapa_id_norm, insumo_id=insumo_id_norm
        )
        comp = (
            _normalizar_comparativo(comp_rows[0])
            if comp_rows
            else {
                "insumo_id": insumo_id_norm,
                "quantidade_prevista": None,
                "consumo_acumulado": qtd_consumo,
                "saldo_restante_obra": Decimal("0.000"),
                "acima_previsao": True,
            }
        )

        mov_norm = _normalizar_movimentacao(mov)
        mov_norm["comparativo_insumo"] = {
            "insumo_id": comp["insumo_id"],
            "codigo_sku": comp.get("codigo_sku"),
            "insumo_nome": comp.get("insumo_nome"),
            "unidade_medida": comp.get("unidade_medida"),
            "quantidade_prevista": comp["quantidade_prevista"],
            "consumo_acumulado": comp["consumo_acumulado"],
            "saldo_restante_obra": comp["saldo_restante_obra"],
            "acima_previsao": comp["acima_previsao"],
        }
        return mov_norm


def listar_consumos_etapa(
    obra_id: int,
    etapa_id: Optional[int] = None,
    cur: Optional[Any] = None,
) -> list[dict[str, Any]]:
    obra_id_norm = _parse_positive_int(obra_id, "obra_id")
    etapa_id_norm = _parse_positive_int(etapa_id, "etapa_id") if etapa_id is not None else None

    with transaction(cur) as c:
        obra = obras_repo.buscar_obra_por_id(c, obra_id_norm)
        if not obra:
            raise NotFoundError(f"Obra #{obra_id_norm} não encontrada.")
        if etapa_id_norm is not None:
            etapa = obras_repo.buscar_etapa_por_id(c, etapa_id_norm)
            if not etapa:
                raise NotFoundError(f"Etapa #{etapa_id_norm} não encontrada.")
            if etapa["obra_id"] != obra_id_norm:
                raise ValidationError(
                    f"G4: A etapa #{etapa_id_norm} não pertence à obra #{obra_id_norm}."
                )

        rows = estoque_service.listar_movimentacoes(
            obra_id=obra_id_norm,
            tipo="SAIDA_CONSUMO",
            etapa_id=etapa_id_norm,
            cur=c,
        )
        return [_normalizar_movimentacao(r) for r in rows]


def obter_comparativo_previsto_consumido(
    etapa_id: int,
    cur: Optional[Any] = None,
) -> list[dict[str, Any]]:
    etapa_id_norm = _parse_positive_int(etapa_id, "etapa_id")

    with transaction(cur) as c:
        etapa = obras_repo.buscar_etapa_por_id(c, etapa_id_norm)
        if not etapa:
            raise NotFoundError(f"Etapa #{etapa_id_norm} não encontrada.")

        rows = operacional_repo.obter_comparativo_previsto_consumido(c, etapa_id_norm)
        return [_normalizar_comparativo(r) for r in rows]


# ==============================================================================
# RN12: AVANÇO FÍSICO COM HISTÓRICO IMUTÁVEL
# ==============================================================================

def _resolver_args_avanco(*args: Any, **kwargs: Any) -> tuple[Any, Any, Any, Any, Any]:
    local_kw = dict(kwargs)
    if args and _is_actor(args[0]):
        actor = args[0]
        etapa_id = args[1] if len(args) > 1 else local_kw.pop("etapa_id", None)
        percentual_novo = args[2] if len(args) > 2 else local_kw.pop("percentual_novo", None)
        observacao = args[3] if len(args) > 3 else local_kw.pop("observacao", None)
        cur = args[4] if len(args) > 4 else local_kw.pop("cur", None)
    else:
        etapa_id = args[0] if len(args) > 0 else local_kw.pop("etapa_id", None)
        percentual_novo = args[1] if len(args) > 1 else local_kw.pop("percentual_novo", None)
        if len(args) == 3 and _is_actor(args[2]) and "actor" not in local_kw:
            observacao = local_kw.pop("observacao", None)
            actor = args[2]
            cur = local_kw.pop("cur", None)
        else:
            observacao = args[2] if len(args) > 2 else local_kw.pop("observacao", None)
            actor = args[3] if len(args) > 3 else local_kw.pop("actor", None)
            cur = args[4] if len(args) > 4 else local_kw.pop("cur", None)
    return etapa_id, percentual_novo, observacao, actor, cur


def _atualizar_avanco_etapa_impl(
    etapa_id: Any,
    percentual_novo: Any,
    observacao: Optional[str],
    actor: Any,
    cur: Optional[Any],
    *,
    exigir_obra_em_andamento: bool,
) -> dict[str, Any]:
    usuario_id = _exigir_perfis(
        actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.ENCARREGADO
    )
    etapa_id_norm = _parse_positive_int(etapa_id, "etapa_id")
    p_novo = to_pct(percentual_novo, "Percentual de avanço")
    obs_limpa = _limpar_texto(observacao)

    with transaction(cur) as c:
        etapa = obras_repo.buscar_etapa_com_lock(c, etapa_id_norm)
        if not etapa:
            raise NotFoundError(f"Etapa #{etapa_id_norm} não encontrada.")
        if etapa["status"] == "CANCELADA":
            raise ValidationError(f"Etapa #{etapa_id_norm} está cancelada.")

        obra = obras_repo.buscar_obra_por_id(c, etapa["obra_id"])
        if not obra:
            raise NotFoundError(f"Obra #{etapa['obra_id']} não encontrada.")
        if exigir_obra_em_andamento:
            if obra["status"] != "EM_ANDAMENTO":
                raise ValidationError(
                    f"Apenas obras 'EM_ANDAMENTO' permitem atualização de avanço físico "
                    f"(status atual da obra #{obra['id']}: '{obra['status']}')."
                )
        elif obra["status"] not in OBRA_STATUS_LEGADO_OPERACIONAL:
            raise ValidationError(
                f"Obra #{obra['id']} com status '{obra['status']}' não permite atualização de avanço."
            )

        p_anterior = to_pct(etapa["percentual_concluido"], "Percentual anterior")
        if p_novo == p_anterior:
            raise ValidationError(
                f"RN12: O novo percentual ({p_novo:.2f}%) deve ser diferente do percentual atual ({p_anterior:.2f}%)."
            )

        if p_novo < p_anterior and (not obs_limpa or len(obs_limpa) < 5):
            raise ValidationError(
                "RN12: Em caso de regressão de avanço físico, é obrigatório informar "
                "observação/justificativa com pelo menos 5 caracteres."
            )

        # Nota de schema: `sql/001_schema.sql` usa CHECK (status IN ('NAO_INICIADA', 'EM_ANDAMENTO', 'CONCLUIDA', 'CANCELADA')).
        if p_novo >= Decimal("100.00"):
            novo_status = "CONCLUIDA"
        elif p_novo > Decimal("0.00"):
            novo_status = "EM_ANDAMENTO"
        else:
            novo_status = "NAO_INICIADA"

        etapa_atualizada = obras_repo.atualizar_percentual_etapa(
            c, etapa_id_norm, p_novo, novo_status
        )
        if not etapa_atualizada:
            raise NotFoundError(f"Etapa #{etapa_id_norm} não encontrada.")

        operacional_repo.inserir_historico_avanco(
            c,
            etapa_id=etapa_id_norm,
            percentual_anterior=p_anterior,
            percentual_novo=p_novo,
            observacao=obs_limpa,
            usuario_id=usuario_id,
        )

        return _normalizar_etapa(etapa_atualizada)


def atualizar_avanco_etapa(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """
    RN12 (RFC-04): Atualiza avanço físico de etapa com lock FOR UPDATE,
    validação de obra em andamento, justificativa (>= 5 chars) em regressão
    e gravação de log imutável em `historico_avanco_etapa`.

    Assinatura oficial:
        `atualizar_avanco_etapa(etapa_id, percentual_novo, observacao, actor, cur=None)`
    Também aceita `actor` como primeiro argumento.
    """
    etapa_id, percentual_novo, observacao, actor, cur = _resolver_args_avanco(*args, **kwargs)
    return _atualizar_avanco_etapa_impl(
        etapa_id,
        percentual_novo,
        observacao,
        actor,
        cur,
        exigir_obra_em_andamento=True,
    )


def atualizar_avanco_fisico_etapa(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """Alias retrocompatível com testes da Rodada 0 / R3 (permite obras em ORCAMENTO)."""
    etapa_id, percentual_novo, observacao, actor, cur = _resolver_args_avanco(*args, **kwargs)
    return _atualizar_avanco_etapa_impl(
        etapa_id,
        percentual_novo,
        observacao,
        actor,
        cur,
        exigir_obra_em_andamento=False,
    )


def listar_historico_avanco(
    obra_id: Optional[int] = None,
    etapa_id: Optional[int] = None,
    cur: Optional[Any] = None,
) -> list[dict[str, Any]]:
    obra_id_norm = _parse_positive_int(obra_id, "obra_id") if obra_id is not None else None
    etapa_id_norm = _parse_positive_int(etapa_id, "etapa_id") if etapa_id is not None else None

    with transaction(cur) as c:
        rows = operacional_repo.listar_historico_etapa(
            c, obra_id=obra_id_norm, etapa_id=etapa_id_norm
        )
        return [_normalizar_historico(r) for r in rows]


# ==============================================================================
# RN13: APONTAMENTO DE MÃO DE OBRA COM REFLEXO FINANCEIRO
# ==============================================================================

def _registrar_apontamento_mao_obra_impl(
    *,
    obra_id: Any,
    etapa_id: Any,
    funcionario_id: Any,
    data_trabalho: Any,
    qtd_diarias: Any,
    actor: Any,
    data_vencimento: Any,
    observacao: Optional[str],
    cur: Optional[Any],
    exigir_obra_em_andamento: bool,
    exigir_limite_diario: bool,
    exigir_unicidade_etapa_dia: bool,
    default_dias_vencimento: int,
) -> dict[str, Any]:
    usuario_id = _exigir_perfis(
        actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.ENCARREGADO
    )
    obra_id_norm = _parse_positive_int(obra_id, "obra_id")
    etapa_id_norm = _parse_positive_int(etapa_id, "etapa_id")
    funcionario_id_norm = _parse_positive_int(funcionario_id, "funcionario_id")

    diarias_dec = to_qty(qtd_diarias, "Quantidade de diárias")
    if diarias_dec <= Decimal("0.000"):
        raise ValidationError("Quantidade de diárias deve ser maior que zero.")
    if exigir_limite_diario and diarias_dec > LIMITE_DIARIAS_DIA:
        raise ValidationError(
            "RN13: Quantidade de diárias por apontamento deve estar no intervalo (0, 2.00]."
        )

    dt_trab = financeiro_service.parse_date(data_trabalho, "Data de trabalho", required=True)
    dt_venc = financeiro_service.parse_date(data_vencimento, "Data de vencimento", required=False)
    if dt_venc is None:
        dt_venc = dt_trab + timedelta(days=default_dias_vencimento)
    if dt_venc < dt_trab:
        raise ValidationError(
            "Data de vencimento não pode ser anterior à data de trabalho."
        )

    obs_limpa = _limpar_texto(observacao)

    with transaction(cur) as c:
        _, etapa = _validar_obra_e_etapa_operacional(
            c,
            obra_id_norm,
            etapa_id_norm,
            exigir_em_andamento=exigir_obra_em_andamento,
            contexto="apontamento de mão de obra",
        )

        # Lock determinístico no funcionário para garantir trava global de 2 diárias/dia e unicidade
        func = operacional_repo.buscar_funcionario_com_lock(c, funcionario_id_norm)
        if not func:
            raise NotFoundError(f"Funcionário #{funcionario_id_norm} não encontrado.")
        if not func["ativo"]:
            raise ValidationError(
                f"Funcionário #{funcionario_id_norm} ({func['nome']}) está inativo."
            )

        if exigir_unicidade_etapa_dia:
            duplicado = operacional_repo.buscar_apontamento_duplicado(
                c, funcionario_id_norm, dt_trab, etapa_id_norm
            )
            if duplicado:
                raise ConflictError(
                    f"Já existe apontamento para '{func['nome']}' na etapa '{etapa['nome']}' "
                    f"em {dt_trab.isoformat()}."
                )

        if exigir_limite_diario:
            soma_existente = to_qty(
                operacional_repo.somar_diarias_funcionario_data(c, funcionario_id_norm, dt_trab),
                "Diárias já apontadas no dia",
            )
            soma_projetada = soma_existente + diarias_dec
            if soma_projetada > LIMITE_DIARIAS_DIA:
                raise ValidationError(
                    f"RN13: Limite diário de {LIMITE_DIARIAS_DIA:.2f} diárias excedido para "
                    f"'{func['nome']}' em {dt_trab.isoformat()} "
                    f"(já apontado: {soma_existente:.2f}, novo: {diarias_dec:.2f}, total: {soma_projetada:.2f})."
                )

        valor_diaria_snapshot = to_money(
            func["valor_diaria_atual"], "Valor da diária snapshot"
        )
        if valor_diaria_snapshot <= Decimal("0.00"):
            raise ValidationError(
                f"Funcionário #{funcionario_id_norm} ({func['nome']}) possui diária inválida ({valor_diaria_snapshot})."
            )

        valor_total_previsto = to_money(
            diarias_dec * valor_diaria_snapshot, "Valor total do apontamento"
        )
        if valor_total_previsto <= Decimal("0.00"):
            raise ValidationError(
                "Valor total do apontamento de mão de obra deve ser maior que zero."
            )

        apontamento = operacional_repo.inserir_apontamento(
            c,
            obra_id=obra_id_norm,
            etapa_id=etapa_id_norm,
            funcionario_id=funcionario_id_norm,
            data_trabalho=dt_trab.isoformat(),
            qtd_diarias=diarias_dec,
            valor_diaria_snapshot=valor_diaria_snapshot,
            observacao=obs_limpa,
            usuario_id=usuario_id,
        )
        apontamento_id = apontamento["id"]
        valor_total = to_money(apontamento["valor_total"], "Valor total do apontamento")

        qtd_desc = to_money(diarias_dec, "Quantidade de diárias")
        descricao_lanc = (
            f"Mão de Obra - {func['nome']} ({qtd_desc:.2f} diária(s)) - {etapa['nome']}"
        )[:255]

        financeiro_service.criar_lancamento_tx(
            c,
            obra_id=obra_id_norm,
            tipo="DESPESA",
            natureza="EXTERNO",
            categoria="MAO_DE_OBRA",
            descricao=descricao_lanc,
            valor=valor_total,
            data_competencia=dt_trab,
            data_vencimento=dt_venc,
            status="PENDENTE",
            data_pagamento=None,
            origem_tabela="apontamentos_mao_obra",
            origem_id=apontamento_id,
            usuario_id=usuario_id,
        )

        detalhado = operacional_repo.buscar_apontamento_por_id(c, apontamento_id) or apontamento
        return _normalizar_apontamento(detalhado)


def registrar_apontamento_mao_obra(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """
    RN13 (RFC-04): Aponta mão de obra com trava global <= 2.00 diárias/dia,
    snapshot de `valor_diaria_atual` e criação atômica de Conta a Pagar (`PENDENTE`).

    Assinatura oficial:
        `registrar_apontamento_mao_obra(obra_id, etapa_id, funcionario_id, data_trabalho, qtd_diarias, actor, data_vencimento=None, observacao=None, cur=None)`
    Também aceita `actor` como primeiro argumento.
    """
    local_kw = dict(kwargs)
    if args and _is_actor(args[0]):
        actor = args[0]
        obra_id = args[1] if len(args) > 1 else local_kw.pop("obra_id", None)
        etapa_id = args[2] if len(args) > 2 else local_kw.pop("etapa_id", None)
        funcionario_id = args[3] if len(args) > 3 else local_kw.pop("funcionario_id", None)
        data_trabalho = args[4] if len(args) > 4 else local_kw.pop("data_trabalho", None)
        qtd_diarias = args[5] if len(args) > 5 else local_kw.pop("qtd_diarias", None)
        data_vencimento = args[6] if len(args) > 6 else local_kw.pop("data_vencimento", None)
        observacao = args[7] if len(args) > 7 else local_kw.pop("observacao", None)
        cur = args[8] if len(args) > 8 else local_kw.pop("cur", None)
    else:
        obra_id = args[0] if len(args) > 0 else local_kw.pop("obra_id", None)
        etapa_id = args[1] if len(args) > 1 else local_kw.pop("etapa_id", None)
        funcionario_id = args[2] if len(args) > 2 else local_kw.pop("funcionario_id", None)
        data_trabalho = args[3] if len(args) > 3 else local_kw.pop("data_trabalho", None)
        qtd_diarias = args[4] if len(args) > 4 else local_kw.pop("qtd_diarias", None)
        actor = args[5] if len(args) > 5 else local_kw.pop("actor", None)
        data_vencimento = args[6] if len(args) > 6 else local_kw.pop("data_vencimento", None)
        observacao = args[7] if len(args) > 7 else local_kw.pop("observacao", None)
        cur = args[8] if len(args) > 8 else local_kw.pop("cur", None)

    return _registrar_apontamento_mao_obra_impl(
        obra_id=obra_id,
        etapa_id=etapa_id,
        funcionario_id=funcionario_id,
        data_trabalho=data_trabalho,
        qtd_diarias=qtd_diarias,
        actor=actor,
        data_vencimento=data_vencimento,
        observacao=observacao,
        cur=cur,
        exigir_obra_em_andamento=True,
        exigir_limite_diario=True,
        exigir_unicidade_etapa_dia=True,
        default_dias_vencimento=7,
    )


def apontar_mao_de_obra(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """
    Interface legada (Rodada 0) mantida para retrocompatibilidade com
    `test_operacional_rn12_rn13.py` e `test_services.py`.
    """
    local_kw = dict(kwargs)
    if args and _is_actor(args[0]):
        actor = args[0]
        obra_id = args[1] if len(args) > 1 else local_kw.pop("obra_id", None)
        etapa_id = args[2] if len(args) > 2 else local_kw.pop("etapa_id", None)
        funcionario_id = args[3] if len(args) > 3 else local_kw.pop("funcionario_id", None)
        qtd_diarias = args[4] if len(args) > 4 else local_kw.pop("qtd_diarias", None)
        data_trabalho = args[5] if len(args) > 5 else local_kw.pop("data_trabalho", None)
        data_vencimento = (
            args[6]
            if len(args) > 6
            else local_kw.pop("data_vencimento_financeiro", local_kw.pop("data_vencimento", None))
        )
        observacao = args[7] if len(args) > 7 else local_kw.pop("observacao", None)
        cur = args[8] if len(args) > 8 else local_kw.pop("cur", None)
    else:
        obra_id = args[0] if len(args) > 0 else local_kw.pop("obra_id", None)
        etapa_id = args[1] if len(args) > 1 else local_kw.pop("etapa_id", None)
        funcionario_id = args[2] if len(args) > 2 else local_kw.pop("funcionario_id", None)
        qtd_diarias = args[3] if len(args) > 3 else local_kw.pop("qtd_diarias", None)
        data_trabalho = args[4] if len(args) > 4 else local_kw.pop("data_trabalho", None)
        data_vencimento = (
            args[5]
            if len(args) > 5
            else local_kw.pop("data_vencimento_financeiro", local_kw.pop("data_vencimento", None))
        )
        observacao = args[6] if len(args) > 6 else local_kw.pop("observacao", None)
        actor = args[7] if len(args) > 7 else local_kw.pop("actor", None)
        cur = args[8] if len(args) > 8 else local_kw.pop("cur", None)

    data_trab_efetiva = data_trabalho if data_trabalho is not None else date.today()
    return _registrar_apontamento_mao_obra_impl(
        obra_id=obra_id,
        etapa_id=etapa_id,
        funcionario_id=funcionario_id,
        data_trabalho=data_trab_efetiva,
        qtd_diarias=qtd_diarias,
        actor=actor,
        data_vencimento=data_vencimento,
        observacao=observacao,
        cur=cur,
        exigir_obra_em_andamento=False,
        exigir_limite_diario=False,
        exigir_unicidade_etapa_dia=False,
        default_dias_vencimento=0,
    )


def _listar_apontamentos_impl(
    *,
    obra_id: Optional[int],
    etapa_id: Optional[int],
    data_inicio: Optional[date | str],
    data_fim: Optional[date | str],
    cur: Optional[Any],
) -> list[dict[str, Any]]:
    obra_id_norm = _parse_positive_int(obra_id, "obra_id") if obra_id is not None else None
    etapa_id_norm = _parse_positive_int(etapa_id, "etapa_id") if etapa_id is not None else None

    dt_ini = financeiro_service.parse_date(data_inicio, "Data inicial", required=False)
    dt_fim = financeiro_service.parse_date(data_fim, "Data final", required=False)
    if dt_ini and dt_fim and dt_fim < dt_ini:
        raise ValidationError("Data final não pode ser anterior à data inicial.")

    with transaction(cur) as c:
        rows = operacional_repo.listar_apontamentos_obra(
            c,
            obra_id=obra_id_norm,
            etapa_id=etapa_id_norm,
            data_inicio=dt_ini.isoformat() if dt_ini else None,
            data_fim=dt_fim.isoformat() if dt_fim else None,
        )
        return [_normalizar_apontamento(r) for r in rows]


def listar_apontamentos_mao_obra(
    obra_id: Optional[int] = None,
    data_inicio: Optional[date | str] = None,
    data_fim: Optional[date | str] = None,
    etapa_id: Optional[int] = None,
    cur: Optional[Any] = None,
) -> list[dict[str, Any]]:
    return _listar_apontamentos_impl(
        obra_id=obra_id,
        etapa_id=etapa_id,
        data_inicio=data_inicio,
        data_fim=data_fim,
        cur=cur,
    )


def listar_apontamentos_obra(
    obra_id: Optional[int] = None,
    etapa_id: Optional[int] = None,
    data_inicio: Optional[date | str] = None,
    data_fim: Optional[date | str] = None,
    cur: Optional[Any] = None,
) -> list[dict[str, Any]]:
    return _listar_apontamentos_impl(
        obra_id=obra_id,
        etapa_id=etapa_id,
        data_inicio=data_inicio,
        data_fim=data_fim,
        cur=cur,
    )


def obter_resumo_mao_obra_obra(
    obra_id: int,
    cur: Optional[Any] = None,
) -> dict[str, Decimal]:
    obra_id_norm = _parse_positive_int(obra_id, "obra_id")

    with transaction(cur) as c:
        obra = obras_repo.buscar_obra_por_id(c, obra_id_norm)
        if not obra:
            raise NotFoundError(f"Obra #{obra_id_norm} não encontrada.")

        resumo = operacional_repo.obter_resumo_mao_obra_obra(c, obra_id_norm) or {}
        raw_total_diarias = resumo.get("total_diarias")
        raw_valor_total = resumo.get("valor_total")
        total_diarias = (
            to_qty(raw_total_diarias, "Total de diárias")
            if raw_total_diarias is not None
            else Decimal("0.000")
        )
        valor_total = (
            to_money(raw_valor_total, "Valor total de mão de obra")
            if raw_valor_total is not None
            else Decimal("0.00")
        )
        return {
            "total_diarias": total_diarias,
            "valor_total": valor_total,
            "valor_total_mao_obra": valor_total,
        }
