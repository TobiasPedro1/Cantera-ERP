"""
Serviço Comercial / Vendas, Contratos e Medições (RFC-05).
Implementa:
- Ciclo comercial de obras (ORCAMENTO -> EM_ANDAMENTO -> PAUSADA / CONCLUIDA / CANCELADA)
- RN14: Controle de medições com teto de 100% / valor_contrato e faturamento atômico
- Cancelamento atômico de medições com proteção contra título já liquidado
- Geração de comprovante textual da medição
- G1: Precisão Decimal estrita (zero float na camada de domínio)
- G7: Defense in depth com RBAC (ENGENHEIRO_ADMIN e FINANCEIRO)
"""
from datetime import date, datetime
from decimal import Decimal
import re
from typing import Any, Iterable, Mapping, Optional, Sequence

from config.database import transaction
from repositories import comercial_repo, financeiro_repo, obras_repo
from services import financeiro_service
from services.exceptions import (
    AuthorizationError,
    ConflictError,
    NotFoundError,
    ValidationError,
)
from services.money import to_money, to_pct
from services.rbac import PerfilUsuario, assert_roles, get_actor_id


STATUS_OBRA_VALIDOS = frozenset({"ORCAMENTO", "EM_ANDAMENTO", "PAUSADA", "CONCLUIDA", "CANCELADA"})
STATUS_MEDICAO_VALIDOS = frozenset({"RASCUNHO", "APROVADA", "FATURADA", "CANCELADA"})
STATUS_OBRA_PERMITE_MEDICAO = frozenset({"EM_ANDAMENTO", "CONCLUIDA"})

# Matriz de transição de status da obra (RFC-05 Seção 3.1)
TRANSICOES_OBRA_PERMITIDAS: dict[str, frozenset[str]] = {
    "ORCAMENTO": frozenset({"EM_ANDAMENTO", "CANCELADA"}),
    "EM_ANDAMENTO": frozenset({"PAUSADA", "CONCLUIDA"}),
    "PAUSADA": frozenset({"EM_ANDAMENTO", "CANCELADA"}),
    "CONCLUIDA": frozenset(),
    "CANCELADA": frozenset(),
}

PERFIS_COMERCIAL = (PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.FINANCEIRO)


def _is_actor(obj: Any) -> bool:
    return isinstance(obj, Mapping)


def _exigir_perfis(actor: Any, *allowed_roles: str) -> str:
    if actor is not None and not isinstance(actor, Mapping):
        raise AuthorizationError("Usuário não identificado para a operação.")
    assert_roles(actor, *allowed_roles)
    usuario_id = get_actor_id(actor).strip()
    if not usuario_id:
        raise ValidationError("Identificador do usuário (actor.id) é obrigatório para auditoria.")
    return usuario_id


def _validar_ator_leitura(actor: Optional[Any]) -> None:
    if actor is not None:
        if not isinstance(actor, Mapping):
            raise AuthorizationError("Usuário não identificado para a operação.")
        assert_roles(actor, *PERFIS_COMERCIAL)


def _money_or_zero(valor: Any, nome_campo: str) -> Decimal:
    return to_money(valor if valor is not None else 0, nome_campo)


def _normalizar_filtro_status(
    valor: Optional[Sequence[str] | str],
    validos: frozenset[str],
    nome_campo: str,
) -> Optional[list[str]]:
    if valor is None:
        return None
    if isinstance(valor, str):
        s = valor.strip().upper()
        if s not in validos:
            raise ValidationError(f"{nome_campo} inválido: '{valor}'.")
        return [s]
    if isinstance(valor, (bytes, bytearray, Mapping)) or not isinstance(valor, Iterable):
        raise ValidationError(f"{nome_campo} inválido: '{valor}'.")
    lista: list[str] = []
    for item in valor:
        if not isinstance(item, str):
            raise ValidationError(f"{nome_campo} inválido: '{item}'.")
        s = item.strip().upper()
        if s not in validos:
            raise ValidationError(f"{nome_campo} inválido: '{item}'.")
        lista.append(s)
    return lista


def _parse_positive_int(valor: Any, nome_campo: str) -> int:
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


def _normalizar_obra(row: Mapping[str, Any]) -> dict[str, Any]:
    out = dict(row)
    if out.get("valor_contrato") is not None:
        out["valor_contrato"] = to_money(out["valor_contrato"], "Valor do contrato")
    if out.get("orcamento_custo_previsto") is not None:
        out["orcamento_custo_previsto"] = to_money(
            out["orcamento_custo_previsto"], "Orçamento de custo previsto"
        )
    return out


def _normalizar_contrato_obra(row: Mapping[str, Any]) -> dict[str, Any]:
    out = _normalizar_obra(row)
    raw_contrato = out.get("valor_contrato")
    valor_contrato = raw_contrato if raw_contrato is not None else Decimal("0.00")
    out["valor_contrato"] = valor_contrato
    total_faturado = _money_or_zero(out.get("total_faturado"), "Total faturado")
    total_aprovado = _money_or_zero(out.get("total_aprovado"), "Total aprovado")
    total_rascunho = _money_or_zero(out.get("total_rascunho"), "Total em rascunho")
    total_medido = _money_or_zero(out.get("total_medido_ativo"), "Total medido")

    pct_faturado = _money_or_zero(out.get("pct_faturado"), "Percentual faturado")
    pct_comprometido = _money_or_zero(out.get("pct_comprometido"), "Percentual comprometido")

    saldo_a_faturar = max(Decimal("0.00"), to_money(valor_contrato - total_faturado))
    saldo_disponivel = max(Decimal("0.00"), to_money(valor_contrato - total_medido))

    out["total_contratado"] = valor_contrato
    out["total_faturado"] = total_faturado
    out["total_aprovado"] = total_aprovado
    out["total_rascunho"] = total_rascunho
    out["total_medido_ativo"] = total_medido
    out["pct_faturado"] = pct_faturado
    out["pct_comprometido"] = pct_comprometido
    out["saldo_a_faturar"] = saldo_a_faturar
    out["saldo_disponivel"] = saldo_disponivel
    out["qtd_medicoes_ativas"] = int(out["qtd_medicoes_ativas"]) if out.get("qtd_medicoes_ativas") is not None else 0
    return out


def _normalizar_medicao(row: Mapping[str, Any]) -> dict[str, Any]:
    out = dict(row)
    if out.get("percentual_medido") is not None:
        out["percentual_medido"] = to_pct(out["percentual_medido"], "Percentual medido")
    if out.get("valor_medicao") is not None:
        out["valor_medicao"] = to_money(out["valor_medicao"], "Valor da medição")
    if out.get("valor_contrato") is not None:
        out["valor_contrato"] = to_money(out["valor_contrato"], "Valor do contrato")
    return out


def _fmt_brl(valor: Decimal) -> str:
    formatado = f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {formatado}"


def _fmt_pct(valor: Decimal) -> str:
    return f"{valor:.2f}".replace(".", ",") + "%"


def _fmt_date_br(valor: Any) -> str:
    if valor is None:
        return "-"
    if isinstance(valor, datetime):
        return valor.date().strftime("%d/%m/%Y")
    if isinstance(valor, date):
        return valor.strftime("%d/%m/%Y")
    if isinstance(valor, str) and valor.strip():
        try:
            return date.fromisoformat(valor.strip()[:10]).strftime("%d/%m/%Y")
        except ValueError:
            return valor.strip()
    return str(valor)


def _fmt_cpf_cnpj(doc: Optional[str]) -> str:
    if not doc:
        return "-"
    digits = re.sub(r"\D", "", str(doc))
    if len(digits) == 11:
        return f"{digits[:3]}.{digits[3:6]}.{digits[6:9]}-{digits[9:]}"
    if len(digits) == 14:
        return f"{digits[:2]}.{digits[2:5]}.{digits[5:8]}/{digits[8:12]}-{digits[12:]}"
    return str(doc)


def _validar_teto_medicoes(
    cur: Any,
    obra: Mapping[str, Any],
    pct_medido: Decimal,
    valor_medicao: Decimal,
    *,
    exceto_medicao_id: Optional[int] = None,
) -> None:
    valor_contrato = _money_or_zero(obra.get("valor_contrato"), "Valor do contrato")
    ativas = comercial_repo.somar_medicoes_ativas(
        cur, obra["id"], exceto_medicao_id=exceto_medicao_id
    )
    soma_pct = _money_or_zero(ativas.get("total_percentual"), "Percentual medido acumulado")
    soma_valor = _money_or_zero(ativas.get("total_valor"), "Valor medido acumulado")

    if soma_pct + pct_medido > Decimal("100.00"):
        excedente_pct = (soma_pct + pct_medido) - Decimal("100.00")
        raise ValidationError(
            f"RN14: Percentual acumulado ({soma_pct + pct_medido:.2f}%) excede o teto de 100.00% "
            f"do contrato (já comprometido: {soma_pct:.2f}%, excedente: {excedente_pct:.2f}%)."
        )

    if soma_valor + valor_medicao > valor_contrato:
        excedente_val = (soma_valor + valor_medicao) - valor_contrato
        raise ValidationError(
            f"RN14: Valor da medição (R$ {valor_medicao:.2f}) excede o saldo contratual restante da obra. "
            f"Contrato: R$ {valor_contrato:.2f}, Já medido/aprovado: R$ {soma_valor:.2f}, "
            f"Excedente: R$ {excedente_val:.2f}."
        )


# ==============================================================================
# CONTRATOS E CICLO COMERCIAL DE OBRAS
# ==============================================================================

def listar_contratos_obras(
    status_filtro: Optional[Sequence[str] | str] = None,
    *,
    actor: Optional[Mapping[str, Any]] = None,
    cur: Optional[Any] = None,
) -> list[dict[str, Any]]:
    """Lista obras com informações de cliente e consolidado de medições."""
    _validar_ator_leitura(actor)

    status_norm = _normalizar_filtro_status(
        status_filtro, STATUS_OBRA_VALIDOS, "Status de obra no filtro"
    )

    with transaction(cur) as c:
        rows = comercial_repo.listar_obras_comercial(c, status_filtro=status_norm)
        return [_normalizar_contrato_obra(r) for r in rows]


def aprovar_orcamento_obra(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """
    Aprova o orçamento comercial de uma obra em ORCAMENTO -> EM_ANDAMENTO,
    atualizando valor_contrato, data_inicio (obrigatória) e data_previsao_fim.

    Assinatura oficial (RFC-05):
        aprovar_orcamento_obra(obra_id, valor_contrato, data_inicio, data_previsao_fim, actor, cur=None)
    Também aceita `actor` como primeiro argumento.
    """
    local_kw = dict(kwargs)
    if args and _is_actor(args[0]):
        actor = args[0]
        obra_id = args[1] if len(args) > 1 else local_kw.pop("obra_id", None)
        valor_contrato = args[2] if len(args) > 2 else local_kw.pop("valor_contrato", None)
        data_inicio = args[3] if len(args) > 3 else local_kw.pop("data_inicio", None)
        data_previsao_fim = args[4] if len(args) > 4 else local_kw.pop("data_previsao_fim", None)
        cur = args[5] if len(args) > 5 else local_kw.pop("cur", None)
    else:
        obra_id = args[0] if len(args) > 0 else local_kw.pop("obra_id", None)
        valor_contrato = args[1] if len(args) > 1 else local_kw.pop("valor_contrato", None)
        data_inicio = args[2] if len(args) > 2 else local_kw.pop("data_inicio", None)
        if len(args) == 4 and _is_actor(args[3]) and "actor" not in local_kw:
            data_previsao_fim = local_kw.pop("data_previsao_fim", None)
            actor = args[3]
            cur = local_kw.pop("cur", None)
        else:
            data_previsao_fim = args[3] if len(args) > 3 else local_kw.pop("data_previsao_fim", None)
            actor = args[4] if len(args) > 4 else local_kw.pop("actor", None)
            cur = args[5] if len(args) > 5 else local_kw.pop("cur", None)

    _exigir_perfis(actor, *PERFIS_COMERCIAL)
    obra_id_norm = _parse_positive_int(obra_id, "obra_id")

    contrato_dec = to_money(valor_contrato, "Valor do contrato")
    if contrato_dec <= Decimal("0.00"):
        raise ValidationError("Valor do contrato deve ser maior que zero para aprovar o orçamento.")

    dt_inicio = financeiro_service.parse_date(data_inicio, "Data de início", required=True)
    dt_fim = financeiro_service.parse_date(data_previsao_fim, "Data de previsão de término", required=False)
    if dt_fim is not None and dt_fim < dt_inicio:
        raise ValidationError("Data de previsão de término não pode ser anterior à data de início.")

    with transaction(cur) as c:
        obra = comercial_repo.buscar_obra_com_lock(c, obra_id_norm)
        if not obra:
            raise NotFoundError(f"Obra #{obra_id_norm} não encontrada.")

        if obra["status"] != "ORCAMENTO":
            raise ConflictError(
                f"Obra #{obra_id_norm} está com status '{obra['status']}' e não pode ter orçamento aprovado."
            )

        atualizada = comercial_repo.atualizar_dados_contrato_obra(
            c,
            obra_id=obra_id_norm,
            valor_contrato=contrato_dec,
            data_inicio=dt_inicio.isoformat(),
            data_previsao_fim=dt_fim.isoformat() if dt_fim else None,
            novo_status="EM_ANDAMENTO",
        )
        if not atualizada:
            raise NotFoundError(f"Obra #{obra_id_norm} não encontrada.")
        return _normalizar_obra(atualizada)


def alterar_status_obra(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """
    Executa transição controlada do status da obra segundo a matriz da RFC-05 Seção 3.1.

    Assinatura oficial (RFC-05):
        alterar_status_obra(obra_id, novo_status, actor, cur=None)
    Também aceita `actor` como primeiro argumento.
    """
    local_kw = dict(kwargs)
    if args and _is_actor(args[0]):
        actor = args[0]
        obra_id = args[1] if len(args) > 1 else local_kw.pop("obra_id", None)
        novo_status = args[2] if len(args) > 2 else local_kw.pop("novo_status", None)
        cur = args[3] if len(args) > 3 else local_kw.pop("cur", None)
    else:
        obra_id = args[0] if len(args) > 0 else local_kw.pop("obra_id", None)
        novo_status = args[1] if len(args) > 1 else local_kw.pop("novo_status", None)
        actor = args[2] if len(args) > 2 else local_kw.pop("actor", None)
        cur = args[3] if len(args) > 3 else local_kw.pop("cur", None)

    _exigir_perfis(actor, *PERFIS_COMERCIAL)
    obra_id_norm = _parse_positive_int(obra_id, "obra_id")

    novo_status_norm = novo_status.strip().upper() if isinstance(novo_status, str) else ""
    if novo_status_norm not in STATUS_OBRA_VALIDOS:
        raise ValidationError(f"Status de obra inválido: '{novo_status}'.")

    with transaction(cur) as c:
        obra = comercial_repo.buscar_obra_com_lock(c, obra_id_norm)
        if not obra:
            raise NotFoundError(f"Obra #{obra_id_norm} não encontrada.")

        status_atual = obra["status"]
        permitidos = TRANSICOES_OBRA_PERMITIDAS.get(status_atual, frozenset())
        if novo_status_norm not in permitidos:
            raise ConflictError(
                f"Transição de status inválida para obra #{obra_id_norm}: "
                f"'{status_atual}' -> '{novo_status_norm}'."
            )

        if status_atual == "ORCAMENTO" and novo_status_norm == "EM_ANDAMENTO":
            valor_contrato = _money_or_zero(obra.get("valor_contrato"), "Valor do contrato")
            if valor_contrato <= Decimal("0.00"):
                raise ValidationError(
                    "Obra não pode iniciar sem valor de contrato maior que zero."
                )
            if not obra.get("data_inicio"):
                raise ValidationError(
                    "Obra não pode iniciar sem data_inicio definida."
                )

        if novo_status_norm == "CANCELADA":
            bloqueio = comercial_repo.verificar_bloqueio_cancelamento_obra(c, obra_id_norm)
            if bloqueio["bloqueado"]:
                raise ConflictError(
                    f"Não é possível cancelar a obra #{obra_id_norm}: existem "
                    f"{bloqueio['medicoes_faturadas']} medição(ões) faturada(s) e "
                    f"{bloqueio['lancamentos_liquidados']} lançamento(s) liquidado(s)."
                )

        atualizada = obras_repo.atualizar_status_obra(c, obra_id_norm, novo_status_norm)
        if not atualizada:
            raise NotFoundError(f"Obra #{obra_id_norm} não encontrada.")
        return _normalizar_obra(atualizada)


def aprovar_contrato_obra(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """
    Interface legada (Rodada 0) mantida para retrocompatibilidade com testes R0/R3/R4.
    Aprova obra em ORCAMENTO -> EM_ANDAMENTO exigindo valor_contrato > 0.
    """
    local_kw = dict(kwargs)
    if args and _is_actor(args[0]):
        actor = args[0]
        obra_id = args[1] if len(args) > 1 else local_kw.pop("obra_id", None)
        cur = args[2] if len(args) > 2 else local_kw.pop("cur", None)
    else:
        obra_id = args[0] if len(args) > 0 else local_kw.pop("obra_id", None)
        actor = args[1] if len(args) > 1 else local_kw.pop("actor", None)
        cur = args[2] if len(args) > 2 else local_kw.pop("cur", None)

    _exigir_perfis(actor, *PERFIS_COMERCIAL)
    obra_id_norm = _parse_positive_int(obra_id, "obra_id")

    with transaction(cur) as c:
        obra = comercial_repo.buscar_obra_com_lock(c, obra_id_norm)
        if not obra:
            raise NotFoundError(f"Obra #{obra_id_norm} não encontrada.")

        if obra["status"] != "ORCAMENTO":
            raise ConflictError(f"Obra #{obra_id_norm} já possui status '{obra['status']}'.")

        valor_contrato = _money_or_zero(obra.get("valor_contrato"), "Valor do contrato")
        if valor_contrato <= Decimal("0.00"):
            raise ValidationError("Obra não pode ser aprovada com valor de contrato zerado.")

        atualizada = obras_repo.atualizar_status_obra(c, obra_id_norm, "EM_ANDAMENTO")
        if not atualizada:
            raise NotFoundError(f"Obra #{obra_id_norm} não encontrada.")
        return _normalizar_obra(atualizada)


def obter_resumo_faturamento_obra(
    obra_id: int,
    *,
    actor: Optional[Mapping[str, Any]] = None,
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    """Retorna o consolidado contratual e de medições de uma obra em Decimal."""
    _validar_ator_leitura(actor)
    obra_id_norm = _parse_positive_int(obra_id, "obra_id")

    with transaction(cur) as c:
        row = comercial_repo.obter_resumo_faturamento_obra(c, obra_id_norm)
        if not row:
            raise NotFoundError(f"Obra #{obra_id_norm} não encontrada.")

    valor_contrato = _money_or_zero(row.get("valor_contrato"), "Valor do contrato")
    total_faturado = _money_or_zero(row.get("total_faturado"), "Total faturado")
    total_aprovado = _money_or_zero(row.get("total_aprovado"), "Total aprovado")
    total_rascunho = _money_or_zero(row.get("total_rascunho"), "Total em rascunho")
    total_medido = _money_or_zero(row.get("total_medido"), "Total medido")

    pct_faturado = _money_or_zero(row.get("pct_faturado"), "Percentual faturado")
    pct_aprovado = _money_or_zero(row.get("pct_aprovado"), "Percentual aprovado")
    pct_rascunho = _money_or_zero(row.get("pct_rascunho"), "Percentual em rascunho")
    pct_medido = _money_or_zero(row.get("pct_medido"), "Percentual medido")

    saldo_a_faturar = max(Decimal("0.00"), to_money(valor_contrato - total_faturado))
    saldo_disponivel = max(Decimal("0.00"), to_money(valor_contrato - total_medido))
    percentual_disponivel = max(Decimal("0.00"), to_money(Decimal("100.00") - pct_medido))

    return {
        "obra_id": int(row["obra_id"]),
        "obra_nome": row["obra_nome"],
        "obra_status": row["obra_status"],
        "valor_contrato": valor_contrato,
        "total_contratado": valor_contrato,
        "total_faturado": total_faturado,
        "total_aprovado": total_aprovado,
        "total_rascunho": total_rascunho,
        "total_medido": total_medido,
        "saldo_a_faturar": saldo_a_faturar,
        "saldo_disponivel": saldo_disponivel,
        "percentual_faturado": pct_faturado,
        "percentual_aprovado": pct_aprovado,
        "percentual_rascunho": pct_rascunho,
        "percentual_medido": pct_medido,
        "percentual_disponivel": percentual_disponivel,
    }


# ==============================================================================
# RN14: MEDIÇÕES DE VENDA E FATURAMENTO
# ==============================================================================

def _criar_medicao_impl(
    *,
    obra_id: Any,
    descricao: Any,
    percentual_medido: Any,
    data_medicao: Any,
    data_vencimento: Any,
    actor: Any,
    valor_medicao_override: Optional[Any] = None,
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    usuario_id = _exigir_perfis(actor, *PERFIS_COMERCIAL)
    obra_id_norm = _parse_positive_int(obra_id, "obra_id")

    if not isinstance(descricao, str) or not descricao.strip():
        raise ValidationError("Descrição da medição é obrigatória.")
    desc_limpa = descricao.strip()
    if len(desc_limpa) > 255:
        raise ValidationError("Descrição da medição deve ter no máximo 255 caracteres.")

    pct_dec = to_pct(percentual_medido, "Percentual medido")
    if pct_dec <= Decimal("0.00"):
        raise ValidationError("Percentual medido deve ser maior que zero.")

    dt_med = financeiro_service.parse_date(data_medicao, "Data da medição", required=True)
    dt_venc = financeiro_service.parse_date(data_vencimento, "Data de vencimento", required=True)
    if dt_venc < dt_med:
        raise ValidationError("Data de vencimento não pode ser anterior à data da medição.")

    valor_override_dec: Optional[Decimal] = None
    if valor_medicao_override is not None:
        valor_override_dec = to_money(valor_medicao_override, "Valor da medição")
        if valor_override_dec <= Decimal("0.00"):
            raise ValidationError("Valor da medição deve ser maior que zero.")

    with transaction(cur) as c:
        obra = comercial_repo.buscar_obra_com_lock(c, obra_id_norm)
        if not obra:
            raise NotFoundError(f"Obra #{obra_id_norm} não encontrada.")

        if obra["status"] not in STATUS_OBRA_PERMITE_MEDICAO:
            raise ValidationError(
                f"RN14: Não é permitido emitir ou faturar medições para obras em status '{obra['status']}'."
            )

        valor_contrato = to_money(obra["valor_contrato"], "Valor do contrato")
        if valor_contrato <= Decimal("0.00"):
            raise ValidationError("RN14: Obra não possui valor de contrato válido (> 0) para medição.")

        valor_dec = (
            valor_override_dec
            if valor_override_dec is not None
            else to_money((valor_contrato * pct_dec) / Decimal("100"), "Valor da medição")
        )
        if valor_dec <= Decimal("0.00"):
            raise ValidationError("Valor calculado da medição deve ser maior que zero.")

        _validar_teto_medicoes(c, obra, pct_dec, valor_dec)

        proximo_numero = comercial_repo.obter_proximo_numero_medicao(c, obra_id_norm)

        inserida = comercial_repo.inserir_medicao(
            c,
            obra_id=obra_id_norm,
            numero_medicao=proximo_numero,
            descricao=desc_limpa,
            percentual_medido=pct_dec,
            valor_medicao=valor_dec,
            data_medicao=dt_med.isoformat(),
            data_vencimento=dt_venc.isoformat(),
            usuario_id=usuario_id,
        )
        return _normalizar_medicao(inserida)


def criar_medicao(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """
    RN14 (RFC-05): Cria medição de venda em status RASCUNHO serializada por lock na obra.
    Calcula valor_medicao = to_money(valor_contrato * percentual_medido / 100) e valida
    teto de 100% e saldo contratual sobre medições ativas (status <> 'CANCELADA').

    Assinatura oficial (RFC-05):
        criar_medicao(obra_id, descricao, percentual_medido, data_medicao, data_vencimento, actor, valor_medicao_override=None, cur=None)
    Também aceita `actor` como primeiro argumento.
    """
    local_kw = dict(kwargs)
    valor_medicao_override = local_kw.pop("valor_medicao_override", local_kw.pop("valor_medicao", None))
    if args and _is_actor(args[0]):
        actor = args[0]
        obra_id = args[1] if len(args) > 1 else local_kw.pop("obra_id", None)
        descricao = args[2] if len(args) > 2 else local_kw.pop("descricao", None)
        percentual_medido = args[3] if len(args) > 3 else local_kw.pop("percentual_medido", None)
        data_medicao = args[4] if len(args) > 4 else local_kw.pop("data_medicao", None)
        data_vencimento = args[5] if len(args) > 5 else local_kw.pop("data_vencimento", None)
        cur = args[6] if len(args) > 6 else local_kw.pop("cur", None)
    else:
        obra_id = args[0] if len(args) > 0 else local_kw.pop("obra_id", None)
        descricao = args[1] if len(args) > 1 else local_kw.pop("descricao", None)
        percentual_medido = args[2] if len(args) > 2 else local_kw.pop("percentual_medido", None)
        data_medicao = args[3] if len(args) > 3 else local_kw.pop("data_medicao", None)
        data_vencimento = args[4] if len(args) > 4 else local_kw.pop("data_vencimento", None)
        actor = args[5] if len(args) > 5 else local_kw.pop("actor", None)
        cur = args[6] if len(args) > 6 else local_kw.pop("cur", None)

    return _criar_medicao_impl(
        obra_id=obra_id,
        descricao=descricao,
        percentual_medido=percentual_medido,
        data_medicao=data_medicao,
        data_vencimento=data_vencimento,
        actor=actor,
        valor_medicao_override=valor_medicao_override,
        cur=cur,
    )


def emitir_medicao(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """
    Interface legada (Rodada 0) mantida para retrocompatibilidade.
    Aceita valor_medicao explícito na assinatura:
        emitir_medicao(actor, obra_id, descricao, percentual_medido, valor_medicao, data_medicao, data_vencimento, cur=None)
    """
    local_kw = dict(kwargs)
    if args and _is_actor(args[0]):
        actor = args[0]
        obra_id = args[1] if len(args) > 1 else local_kw.pop("obra_id", None)
        descricao = args[2] if len(args) > 2 else local_kw.pop("descricao", None)
        percentual_medido = args[3] if len(args) > 3 else local_kw.pop("percentual_medido", None)
        valor_medicao = args[4] if len(args) > 4 else local_kw.pop("valor_medicao", None)
        data_medicao = args[5] if len(args) > 5 else local_kw.pop("data_medicao", None)
        data_vencimento = args[6] if len(args) > 6 else local_kw.pop("data_vencimento", None)
        cur = args[7] if len(args) > 7 else local_kw.pop("cur", None)
    else:
        obra_id = args[0] if len(args) > 0 else local_kw.pop("obra_id", None)
        descricao = args[1] if len(args) > 1 else local_kw.pop("descricao", None)
        percentual_medido = args[2] if len(args) > 2 else local_kw.pop("percentual_medido", None)
        valor_medicao = args[3] if len(args) > 3 else local_kw.pop("valor_medicao", None)
        data_medicao = args[4] if len(args) > 4 else local_kw.pop("data_medicao", None)
        data_vencimento = args[5] if len(args) > 5 else local_kw.pop("data_vencimento", None)
        actor = args[6] if len(args) > 6 else local_kw.pop("actor", None)
        cur = args[7] if len(args) > 7 else local_kw.pop("cur", None)

    return _criar_medicao_impl(
        obra_id=obra_id,
        descricao=descricao,
        percentual_medido=percentual_medido,
        data_medicao=data_medicao,
        data_vencimento=data_vencimento,
        actor=actor,
        valor_medicao_override=valor_medicao,
        cur=cur,
    )


def _resolver_medicao_id_actor(*args: Any, **kwargs: Any) -> tuple[Any, Any, Optional[Any]]:
    local_kw = dict(kwargs)
    if args and _is_actor(args[0]):
        actor = args[0]
        medicao_id = args[1] if len(args) > 1 else local_kw.pop("medicao_id", None)
        cur = args[2] if len(args) > 2 else local_kw.pop("cur", None)
    else:
        medicao_id = args[0] if len(args) > 0 else local_kw.pop("medicao_id", None)
        actor = args[1] if len(args) > 1 else local_kw.pop("actor", None)
        cur = args[2] if len(args) > 2 else local_kw.pop("cur", None)
    return medicao_id, actor, cur


def aprovar_medicao(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """
    Aprova uma medição em RASCUNHO (RASCUNHO -> APROVADA) com lock FOR UPDATE
    e revalidação do teto contratual.

    Aceita tanto `aprovar_medicao(medicao_id, actor)` quanto `aprovar_medicao(actor, medicao_id)`.
    """
    medicao_id, actor, cur = _resolver_medicao_id_actor(*args, **kwargs)
    _exigir_perfis(actor, *PERFIS_COMERCIAL)
    medicao_id_norm = _parse_positive_int(medicao_id, "medicao_id")

    with transaction(cur) as c:
        med_ref = comercial_repo.buscar_medicao_por_id(c, medicao_id_norm)
        if not med_ref:
            raise NotFoundError(f"Medição #{medicao_id_norm} não encontrada.")

        # Ordem determinística de lock: obras -> medicoes_venda
        obra = comercial_repo.buscar_obra_com_lock(c, med_ref["obra_id"])
        if not obra:
            raise NotFoundError(f"Obra #{med_ref['obra_id']} não encontrada.")
        medicao = comercial_repo.buscar_medicao_com_lock(c, medicao_id_norm)
        if not medicao:
            raise NotFoundError(f"Medição #{medicao_id_norm} não encontrada.")

        if medicao["status"] != "RASCUNHO":
            raise ConflictError(
                f"Medição #{medicao_id_norm} está com status '{medicao['status']}', não pode ser aprovada."
            )

        if obra["status"] not in STATUS_OBRA_PERMITE_MEDICAO:
            raise ValidationError(
                f"RN14: Não é permitido aprovar medições para obras em status '{obra['status']}'."
            )

        pct_medido = to_pct(medicao["percentual_medido"], "Percentual medido")
        valor_medicao = to_money(medicao["valor_medicao"], "Valor da medição")
        _validar_teto_medicoes(c, obra, pct_medido, valor_medicao, exceto_medicao_id=medicao_id_norm)

        atualizada = comercial_repo.atualizar_status_medicao(c, medicao_id_norm, "APROVADA")
        if not atualizada:
            raise NotFoundError(f"Medição #{medicao_id_norm} não encontrada.")
        return _normalizar_medicao(atualizada)


def faturar_medicao(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """
    RN14: Faturamento atômico (APROVADA -> FATURADA):
    1. Exige medição em status 'APROVADA' com lock FOR UPDATE (idempotente).
    2. Atualiza medicoes_venda.status = 'FATURADA'.
    3. Cria Conta a Receber via financeiro_service.criar_lancamento_tx(...,
       tipo='RECEITA', natureza='EXTERNO', categoria='MEDICAO_CLIENTE',
       status='PENDENTE', origem_tabela='medicoes_venda', origem_id=medicao.id).

    Aceita tanto `faturar_medicao(medicao_id, actor)` quanto `faturar_medicao(actor, medicao_id)`.
    """
    medicao_id, actor, cur = _resolver_medicao_id_actor(*args, **kwargs)
    usuario_id = _exigir_perfis(actor, *PERFIS_COMERCIAL)
    medicao_id_norm = _parse_positive_int(medicao_id, "medicao_id")

    with transaction(cur) as c:
        med_ref = comercial_repo.buscar_medicao_por_id(c, medicao_id_norm)
        if not med_ref:
            raise NotFoundError(f"Medição #{medicao_id_norm} não encontrada.")

        # Ordem determinística de lock: obras -> medicoes_venda -> lancamentos_financeiros
        obra = comercial_repo.buscar_obra_com_lock(c, med_ref["obra_id"])
        if not obra:
            raise NotFoundError(f"Obra #{med_ref['obra_id']} não encontrada.")
        medicao = comercial_repo.buscar_medicao_com_lock(c, medicao_id_norm)
        if not medicao:
            raise NotFoundError(f"Medição #{medicao_id_norm} não encontrada.")

        if medicao["status"] != "APROVADA":
            raise ConflictError(
                f"Medição #{medicao_id_norm} exige status 'APROVADA' para faturamento "
                f"(status atual: '{medicao['status']}')."
            )

        if obra["status"] not in STATUS_OBRA_PERMITE_MEDICAO:
            raise ValidationError(
                f"RN14: Não é permitido faturar medições de obras em status '{obra['status']}'."
            )

        vinculados = financeiro_repo.buscar_lancamentos_por_origem_com_lock(
            c, "medicoes_venda", medicao_id_norm
        )
        if any(l["status"] != "CANCELADO" for l in vinculados):
            raise ConflictError(
                f"Medição #{medicao_id_norm} já possui lançamento financeiro ativo vinculado."
            )

        pct_medido = to_pct(medicao["percentual_medido"], "Percentual medido")
        valor_medicao = to_money(medicao["valor_medicao"], "Valor da medição")
        _validar_teto_medicoes(c, obra, pct_medido, valor_medicao, exceto_medicao_id=medicao_id_norm)

        medicao_faturada = comercial_repo.atualizar_status_medicao(c, medicao_id_norm, "FATURADA")
        if not medicao_faturada:
            raise NotFoundError(f"Medição #{medicao_id_norm} não encontrada.")

        descricao_lanc = f"Medição #{medicao['numero_medicao']} - {medicao['descricao']}"[:255].strip()
        financeiro_service.criar_lancamento_tx(
            c,
            obra_id=medicao["obra_id"],
            tipo="RECEITA",
            natureza="EXTERNO",
            categoria="MEDICAO_CLIENTE",
            descricao=descricao_lanc,
            valor=valor_medicao,
            data_competencia=medicao["data_medicao"],
            data_vencimento=medicao["data_vencimento"],
            status="PENDENTE",
            data_pagamento=None,
            origem_tabela="medicoes_venda",
            origem_id=medicao_id_norm,
            usuario_id=usuario_id,
        )

        return _normalizar_medicao(medicao_faturada)


def cancelar_medicao(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """
    Cancela uma medição (RASCUNHO/APROVADA -> CANCELADA).
    Se estiver FATURADA, cancela atomicamente a Conta a Receber pendente vinculada;
    se o lançamento já estiver LIQUIDADO, aborta com ConflictError.

    Aceita `cancelar_medicao(medicao_id, actor)` ou `cancelar_medicao(actor, medicao_id)`.
    """
    medicao_id, actor, cur = _resolver_medicao_id_actor(*args, **kwargs)
    _exigir_perfis(actor, *PERFIS_COMERCIAL)
    medicao_id_norm = _parse_positive_int(medicao_id, "medicao_id")

    with transaction(cur) as c:
        med_ref = comercial_repo.buscar_medicao_por_id(c, medicao_id_norm)
        if not med_ref:
            raise NotFoundError(f"Medição #{medicao_id_norm} não encontrada.")

        obra = comercial_repo.buscar_obra_com_lock(c, med_ref["obra_id"])
        if not obra:
            raise NotFoundError(f"Obra #{med_ref['obra_id']} não encontrada.")
        medicao = comercial_repo.buscar_medicao_com_lock(c, medicao_id_norm)
        if not medicao:
            raise NotFoundError(f"Medição #{medicao_id_norm} não encontrada.")

        if medicao["status"] == "CANCELADA":
            raise ConflictError(f"Medição #{medicao_id_norm} já está cancelada.")

        if medicao["status"] == "FATURADA":
            vinculados = financeiro_repo.buscar_lancamentos_por_origem_com_lock(
                c, "medicoes_venda", medicao_id_norm
            )
            if any(l["status"] == "LIQUIDADO" for l in vinculados):
                raise ConflictError("Não é possível cancelar medição já recebida no financeiro.")
            financeiro_service.cancelar_lancamento_por_origem_tx(
                c, "medicoes_venda", medicao_id_norm
            )

        cancelada = comercial_repo.atualizar_status_medicao(c, medicao_id_norm, "CANCELADA")
        if not cancelada:
            raise NotFoundError(f"Medição #{medicao_id_norm} não encontrada.")
        return _normalizar_medicao(cancelada)


def listar_medicoes(
    obra_id: Optional[int] = None,
    status: Optional[Sequence[str] | str] = None,
    *,
    actor: Optional[Mapping[str, Any]] = None,
    cur: Optional[Any] = None,
) -> list[dict[str, Any]]:
    _validar_ator_leitura(actor)

    obra_id_norm = _parse_positive_int(obra_id, "obra_id") if obra_id is not None else None
    status_norm = _normalizar_filtro_status(
        status, STATUS_MEDICAO_VALIDOS, "Status de medição"
    )

    with transaction(cur) as c:
        rows = comercial_repo.listar_medicoes(c, obra_id=obra_id_norm, status=status_norm)
        return [_normalizar_medicao(r) for r in rows]


def gerar_comprovante_medicao_texto(
    medicao_id: int,
    *,
    actor: Optional[Mapping[str, Any]] = None,
    cur: Optional[Any] = None,
) -> str:
    """
    Gera comprovante textual estruturado contendo dados da obra, cliente (nome + CPF/CNPJ),
    número da medição, percentual, valor formatado em R$, datas, status e saldo contratual restante.
    """
    _validar_ator_leitura(actor)
    medicao_id_norm = _parse_positive_int(medicao_id, "medicao_id")

    with transaction(cur) as c:
        med = comercial_repo.buscar_medicao_por_id(c, medicao_id_norm)
        if not med:
            raise NotFoundError(f"Medição #{medicao_id_norm} não encontrada.")
        resumo = obter_resumo_faturamento_obra(med["obra_id"], cur=c)

    pct = to_pct(med["percentual_medido"], "Percentual medido")
    valor = to_money(med["valor_medicao"], "Valor da medição")
    cpf_cnpj_raw = str(med.get("cliente_cpf_cnpj") or "")
    cpf_cnpj_fmt = _fmt_cpf_cnpj(cpf_cnpj_raw)
    doc_exibicao = (
        f"{cpf_cnpj_fmt} ({cpf_cnpj_raw})"
        if cpf_cnpj_raw and cpf_cnpj_fmt != cpf_cnpj_raw
        else cpf_cnpj_fmt
    )

    linhas = [
        "================================================================",
        "CANTERA ERP — COMPROVANTE DE MEDIÇÃO DE OBRA",
        "================================================================",
        f"Obra: {med['obra_nome']} (#{med['obra_id']})",
        f"Cliente: {med['cliente_nome']}",
        f"CPF/CNPJ: {doc_exibicao}",
        "----------------------------------------------------------------",
        f"Medição Nº: #{med['numero_medicao']}",
        f"Descrição: {med['descricao']}",
        f"Status: {med['status']}",
        f"Percentual Medido: {_fmt_pct(pct)}",
        f"Valor da Medição: {_fmt_brl(valor)}",
        f"Data da Medição: {_fmt_date_br(med['data_medicao'])}",
        f"Data de Vencimento: {_fmt_date_br(med['data_vencimento'])}",
        "----------------------------------------------------------------",
        "RESUMO CONTRATUAL DA OBRA",
        f"Valor do Contrato: {_fmt_brl(resumo['valor_contrato'])}",
        f"Total Faturado: {_fmt_brl(resumo['total_faturado'])}",
        f"Saldo Contratual Restante (a faturar): {_fmt_brl(resumo['saldo_a_faturar'])}",
        f"Saldo Disponível para Medições: {_fmt_brl(resumo['saldo_disponivel'])}",
        "----------------------------------------------------------------",
        f"Registrado por: {med.get('usuario_nome') or '-'}",
        "================================================================",
    ]
    return "\n".join(linhas)
