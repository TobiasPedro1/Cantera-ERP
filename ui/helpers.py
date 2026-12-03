"""Helpers compartilhados de formatação, feedback, RBAC e componentes UI."""

from __future__ import annotations

import html
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Callable

import streamlit as st

from services.exceptions import CanteraError
from ui.theme import apply_theme


def _to_decimal(valor: Any) -> Decimal:
    if valor is None or valor == "":
        return Decimal("0")
    if isinstance(valor, Decimal):
        return valor
    try:
        return Decimal(str(valor))
    except (InvalidOperation, ValueError, TypeError):
        return Decimal("0")


def fmt_brl(valor: Any) -> str:
    """Formata valor monetário no padrão brasileiro: R$ 12.450,00."""
    dec = _to_decimal(valor).quantize(Decimal("0.01"))
    sinal = "-" if dec < 0 else ""
    abs_dec = abs(dec)
    inteiro, frac = f"{abs_dec:.2f}".split(".")
    inteiro_fmt = f"{int(inteiro):,}".replace(",", ".")
    return f"{sinal}R$ {inteiro_fmt},{frac}"


def fmt_qty(valor: Any, unidade: str = "") -> str:
    """Formata quantidade no padrão brasileiro com 3 casas: 40,000 saco."""
    dec = _to_decimal(valor).quantize(Decimal("0.001"))
    sinal = "-" if dec < 0 else ""
    abs_dec = abs(dec)
    inteiro, frac = f"{abs_dec:.3f}".split(".")
    inteiro_fmt = f"{int(inteiro):,}".replace(",", ".")
    sufixo = f" {unidade.strip()}" if unidade and unidade.strip() else ""
    return f"{sinal}{inteiro_fmt},{frac}{sufixo}"


def fmt_pct(valor: Any) -> str:
    """Formata percentual no padrão brasileiro: 80,00%."""
    dec = _to_decimal(valor).quantize(Decimal("0.01"))
    sinal = "-" if dec < 0 else ""
    abs_dec = abs(dec)
    inteiro, frac = f"{abs_dec:.2f}".split(".")
    inteiro_fmt = f"{int(inteiro):,}".replace(",", ".")
    return f"{sinal}{inteiro_fmt},{frac}%"


def fmt_date(valor: Any) -> str:
    """Formata data ou timestamp para DD/MM/AAAA."""
    if valor is None or valor == "":
        return "—"
    if isinstance(valor, datetime):
        return valor.strftime("%d/%m/%Y")
    if isinstance(valor, date):
        return valor.strftime("%d/%m/%Y")
    if isinstance(valor, str):
        texto = valor.strip()[:10]
        try:
            return datetime.strptime(texto, "%Y-%m-%d").strftime("%d/%m/%Y")
        except ValueError:
            return valor
    return str(valor)


def run_action(
    fn: Callable[..., Any],
    success_msg: str,
    *args: Any,
    **kwargs: Any,
) -> tuple[bool, Any]:
    """
    Executa ação de escrita no service com tratamento uniforme de CanteraError.
    Em caso de sucesso, limpa cache, exibe feedback e executa st.rerun().
    """
    try:
        result = fn(*args, **kwargs)
    except CanteraError as exc:
        st.error(str(exc))
        return False, None

    st.cache_data.clear()
    st.toast(success_msg, icon="✅")
    st.success(success_msg)
    st.rerun()
    return True, result


def page_header(title: str, subtitle: str = "") -> None:
    """Aplica o tema e renderiza o cabeçalho padrão de página do Cantera."""
    apply_theme()
    safe_title = html.escape(title)
    safe_sub = html.escape(subtitle)
    sub_html = f'<p class="cantera-page-subtitle">{safe_sub}</p>' if safe_sub else ""
    st.markdown(
        f"""
        <div class="cantera-page-header">
            <h1 class="cantera-page-title">{safe_title}</h1>
            {sub_html}
        </div>
        """,
        unsafe_allow_html=True,
    )


def status_badge(label: str, variant: str = "neutral") -> str:
    """Retorna HTML de badge semântico para uso com unsafe_allow_html=True."""
    allowed = {"success", "warning", "danger", "info", "neutral"}
    v = variant if variant in allowed else "neutral"
    return f'<span class="cantera-badge cantera-badge-{v}">{html.escape(label)}</span>'


def render_badge(label: str, variant: str = "neutral") -> None:
    """Renderiza um badge semântico diretamente na interface."""
    st.markdown(status_badge(label, variant), unsafe_allow_html=True)


def empty_state(title: str, description: str, icon: str = "📭") -> None:
    """Exibe estado vazio amigável e orientativo."""
    st.markdown(
        f"""
        <div class="cantera-empty-state">
            <div class="cantera-empty-icon">{html.escape(icon)}</div>
            <div class="cantera-empty-title">{html.escape(title)}</div>
            <p class="cantera-empty-desc">{html.escape(description)}</p>
        </div>
        """,
        unsafe_allow_html=True,
    )


def map_status_variant(status: str | None) -> str:
    """Mapeia status comuns do domínio Cantera para variantes semânticas de badge."""
    s = (status or "").upper()
    if s in {
        "ATIVA",
        "CONCLUIDA",
        "APROVADO",
        "APROVADA",
        "APROVADA_PARCIAL",
        "RECEBIDO",
        "PAGO",
        "RECEBIDO_COMERCIAL",
        "FATURADA",
        "EXECUTADA",
    }:
        return "success"
    if s in {
        "PENDENTE",
        "ORCAMENTO",
        "EMITIDA",
        "ABERTO",
        "PARCIAL",
        "PLANEJADA",
        "AGUARDANDO",
        "ALERTA",
    }:
        return "warning"
    if s in {"REJEITADA", "CANCELADA", "CANCELADO", "VENCIDO", "BLOQUEADA", "ESTOURO"}:
        return "danger"
    if s in {"ATENDIDA_TRANSFERENCIA", "INTERNO", "EXTERNO", "EM_ANDAMENTO"}:
        return "info"
    return "neutral"
