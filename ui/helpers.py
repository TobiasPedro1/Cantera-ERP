"""Helpers compartilhados de formatação, contexto, feedback, tabelas e componentes UI."""

from __future__ import annotations

import html
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Sequence

import streamlit as st

from services.exceptions import CanteraError
from ui.theme import apply_theme

ACTIVE_OBRA_KEY = "cantera_active_obra_id"
DENSITY_KEY = "cantera_ui_density"

_VARIANT_GLYPH = {
    "success": "●",
    "warning": "▲",
    "danger": "✕",
    "info": "ℹ",
    "neutral": "•",
}


_RN_GROUP_RE = re.compile(r"\s*\((?:RN\d{2}\s*[/,+]?\s*)+\)")
_RN_PREFIX_RE = re.compile(r"\bRN\d{2}\s*:\s*")
_RN_BARE_RE = re.compile(r"\s*\bRN\d{2}\b")


def clean_msg(value: Any) -> str:
    """Remove códigos internos de regra (RN04, RN12...) de mensagens exibidas ao usuário."""
    text = str(value)
    text = _RN_GROUP_RE.sub("", text)
    text = _RN_PREFIX_RE.sub("", text)
    text = _RN_BARE_RE.sub("", text)
    return text.strip()


def render_html(fragment: str) -> None:
    """
    Renderiza um fragmento HTML já escapado via `st.html`.

    Diferente de `st.markdown(..., unsafe_allow_html=True)`, não passa pelo parser Markdown:
    `$`, crases, `*`, `_`, indentação e linhas em branco em dados dinâmicos não corrompem o HTML.
    """
    st.html(fragment)


def num_html(text: str, prefix: str = "", suffix: str = "") -> str:
    """Retorna HTML inline de valor numérico em destaque (texto sempre escapado)."""
    return f'{html.escape(prefix)}<span class="cantera-num"><strong>{html.escape(text)}</strong></span>{html.escape(suffix)}'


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


def get_active_obra_id() -> int | None:
    """Retorna o ID da obra ativa no contexto global da sidebar (ou None para todas)."""
    val = st.session_state.get(ACTIVE_OBRA_KEY)
    return int(val) if isinstance(val, int) else None


def set_active_obra_id(obra_id: int | None) -> None:
    """Define a obra ativa no contexto global da sessão."""
    st.session_state[ACTIVE_OBRA_KEY] = obra_id


def resolve_obra_default_index(
    obra_opts: dict[str, int | None],
    active_obra_id: int | None = None,
) -> int:
    """Resolve o índice inicial de um seletor de obra respeitando a obra ativa da sidebar."""
    target_id = active_obra_id if active_obra_id is not None else get_active_obra_id()
    if target_id is None:
        return 0
    for idx, val in enumerate(obra_opts.values()):
        if val == target_id:
            return idx
    return 0


def get_density() -> str:
    """Retorna a densidade operacional selecionada ('Confortável' ou 'Compacta')."""
    val = st.session_state.get(DENSITY_KEY, "Confortável")
    return val if val in ("Confortável", "Compacta") else "Confortável"


def render_density_toggle(key: str) -> str:
    """Renderiza seletor discreto de densidade de tabela/listagem."""
    atual = get_density()
    escolha = st.segmented_control(
        "Densidade",
        options=["Confortável", "Compacta"],
        default=atual,
        key=key,
        label_visibility="collapsed",
    )
    if escolha in ("Confortável", "Compacta") and escolha != atual:
        st.session_state[DENSITY_KEY] = escolha
    return get_density()


def render_structured_error(what: str, impact: str, action: str) -> None:
    """Exibe erro operacional claro sem vazar detalhes técnicos ou stacktraces."""
    html_block = (
        '<div class="cantera-error-box">'
        f'<div class="cantera-error-box__title">{html.escape(clean_msg(what))}</div>'
        f'<div><strong>Impacto:</strong> {html.escape(impact)}</div>'
        f'<div><strong>Como resolver:</strong> {html.escape(action)}</div>'
        "</div>"
    )
    render_html(html_block)


def run_action(
    fn: Callable[..., Any],
    success_msg: str,
    *args: Any,
    **kwargs: Any,
) -> tuple[bool, Any]:
    """
    Executa ação de escrita no service com tratamento uniforme de CanteraError.
    Em caso de sucesso, limpa cache, exibe feedback com ID (quando houver) e executa st.rerun().
    """
    try:
        result = fn(*args, **kwargs)
    except CanteraError as exc:
        render_structured_error(
            what=str(exc),
            impact="A operação não foi gravada no banco de dados.",
            action="Revise os dados informados no formulário e tente novamente.",
        )
        return False, None
    except Exception:
        render_structured_error(
            what="Não foi possível concluir a operação no momento.",
            impact="Nenhuma alteração foi aplicada para preservar a integridade dos dados.",
            action="Verifique sua conexão e tente novamente. Se persistir, acione o administrador.",
        )
        return False, None

    record_id = result.get("id") if isinstance(result, dict) else None
    final_msg = f"{success_msg} (Registro #{record_id})" if record_id and f"#{record_id}" not in success_msg else success_msg

    st.cache_data.clear()
    st.toast(final_msg)
    st.success(final_msg)
    st.rerun()
    return True, result


def page_header(
    title: str,
    subtitle: str = "",
    breadcrumb: str = "",
    status_label: str | None = None,
    status_variant: str = "neutral",
) -> None:
    """Aplica o tema e renderiza o cabeçalho padrão de página com breadcrumb e badge."""
    apply_theme()
    safe_title = html.escape(title)
    crumb_html = (
        f'<div class="cantera-breadcrumb">{html.escape(breadcrumb)}</div>'
        if breadcrumb
        else ""
    )
    badge_html = status_badge(status_label, status_variant) if status_label else ""
    sub_html = (
        f'<div class="cantera-page-subtitle">{html.escape(subtitle)}</div>'
        if subtitle
        else ""
    )
    html_block = (
        '<div class="cantera-page-header">'
        f"{crumb_html}"
        '<div class="cantera-page-header__top">'
        f'<h1 class="cantera-page-title">{safe_title}</h1>'
        f"{badge_html}"
        "</div>"
        f"{sub_html}"
        "</div>"
    )
    render_html(html_block)


def section_label(label: str) -> None:
    """Renderiza rótulo de seção discreto."""
    render_html(f'<div class="cantera-section-label">{html.escape(label)}</div>')


def status_badge(label: str, variant: str = "neutral") -> str:
    """Retorna HTML de badge semântico com indicador visual textual (não apenas cor)."""
    allowed = {"success", "warning", "danger", "info", "neutral"}
    v = variant if variant in allowed else "neutral"
    glyph = _VARIANT_GLYPH[v]
    return (
        f'<span class="cantera-badge cantera-badge-{v}">'
        f'<span aria-hidden="true">{glyph}</span>'
        f'{html.escape(label)}</span>'
    )


def render_badge(label: str, variant: str = "neutral") -> None:
    """Renderiza um badge semântico diretamente na interface."""
    render_html(status_badge(label, variant))


def empty_state(
    title: str,
    description: str,
    icon: str | None = None,
    eyebrow: str = "Sem registros",
) -> None:
    """Exibe estado vazio orientativo sem uso de emojis."""
    _ = icon  # Mantido apenas por compatibilidade de assinatura legada.
    html_block = (
        '<div class="cantera-empty-state">'
        f'<div class="cantera-empty-eyebrow">{html.escape(eyebrow)}</div>'
        f'<div class="cantera-empty-title">{html.escape(title)}</div>'
        f'<div class="cantera-empty-desc">{html.escape(description)}</div>'
        "</div>"
    )
    render_html(html_block)


def render_filter_chips(
    active_filters: dict[str, str],
    clear_button_key: str,
    reset_keys: Sequence[str] = (),
) -> bool:
    """
    Exibe filtros ativos como chips e oferece botão explícito 'Limpar filtros'.
    Retorna True se o usuário clicou em limpar.
    """
    cleaned = {k: v for k, v in active_filters.items() if v}
    if not cleaned:
        return False

    c_chips, c_btn = st.columns([5, 1.1])
    with c_chips:
        chips_html = "".join(
            f'<span class="cantera-chip"><strong>{html.escape(k)}:</strong> {html.escape(v)}</span>'
            for k, v in cleaned.items()
        )
        render_html(f'<div class="cantera-chips">{chips_html}</div>')
    with c_btn:
        if st.button("Limpar filtros", key=clear_button_key, use_container_width=True):
            for rk in reset_keys:
                st.session_state.pop(rk, None)
            st.rerun()
            return True
    return False


def paginate_records(
    records: list[Any],
    key: str,
    page_size: int = 12,
) -> list[Any]:
    """Pagina listas operacionais longas com contagem explícita de registros."""
    total = len(records)
    if total <= page_size:
        if total > 0:
            st.caption(f"Exibindo {total} de {total} registro(s).")
        return records

    total_pages = max((total + page_size - 1) // page_size, 1)
    page_key = f"{key}_page"
    current = int(st.session_state.get(page_key, 1))
    current = max(1, min(current, total_pages))

    start = (current - 1) * page_size
    end = min(start + page_size, total)
    sliced = records[start:end]

    info_col, prev_col, next_col = st.columns([4, 1, 1])
    with info_col:
        st.caption(f"Exibindo {start + 1}–{end} de {total} registros (Página {current} de {total_pages})")
    with prev_col:
        if st.button("Anterior", key=f"{key}_prev", disabled=current <= 1, use_container_width=True):
            st.session_state[page_key] = current - 1
            st.rerun()
    with next_col:
        if st.button("Próxima", key=f"{key}_next", disabled=current >= total_pages, use_container_width=True):
            st.session_state[page_key] = current + 1
            st.rerun()

    return sliced


def map_status_variant(status: str | None) -> str:
    """Mapeia status comuns do domínio Cantera para variantes semânticas de badge."""
    s = (status or "").upper()
    if s in {
        "ATIVA",
        "CONCLUIDA",
        "APROVADO",
        "APROVADA",
        "APROVADA_PARCIAL",
        "APROVADA_COMPRA",
        "LIQUIDADO",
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
        "EMITIDO",
        "ABERTO",
        "PARCIAL",
        "PLANEJADA",
        "AGUARDANDO",
        "ALERTA",
        "PAUSADA",
        "RASCUNHO",
    }:
        return "warning"
    if s in {"REJEITADA", "CANCELADA", "CANCELADO", "VENCIDO", "BLOQUEADA", "ESTOURO"}:
        return "danger"
    if s in {"ATENDIDA_TRANSFERENCIA", "INTERNO", "EXTERNO", "EM_ANDAMENTO"}:
        return "info"
    return "neutral"
