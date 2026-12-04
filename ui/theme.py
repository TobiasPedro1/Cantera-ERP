"""Tokens visuais, tipografia e estilização operacional do Cantera ERP."""

from __future__ import annotations

import streamlit as st


_BASE_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');

:root {
    --cantera-canvas: #F4F6F8;
    --cantera-panel: #FFFFFF;
    --cantera-sidebar: #17212B;
    --cantera-sidebar-border: #253341;
    --cantera-sidebar-hover: #1F2D3B;
    --cantera-sidebar-active: #243847;
    --cantera-ink: #1C2733;
    --cantera-muted: #637080;
    --cantera-border: #DCE2E8;
    --cantera-brand: #176B87;
    --cantera-brand-dark: #0F536B;
    --cantera-accent: #D97706;
    --cantera-success: #287A52;
    --cantera-warning: #B8660B;
    --cantera-danger: #B53A3A;
    --cantera-info: #2563A8;
    --cantera-neutral: #667382;
    --cantera-radius: 10px;
}

html, body, [class*="css"] {
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
    color: var(--cantera-ink);
}

.stApp {
    background-color: var(--cantera-canvas);
}

[data-testid="stHeader"] {
    background: rgba(244, 246, 248, 0.92);
    backdrop-filter: blur(6px);
}

.block-container {
    max-width: 1420px;
    padding-top: 1.75rem;
    padding-bottom: 3.5rem;
}

/* ---------------- Sidebar (Navegação e Contexto Operacional) ---------------- */
[data-testid="stSidebar"] {
    background-color: var(--cantera-sidebar);
    border-right: 1px solid var(--cantera-sidebar-border);
}

[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p,
[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] strong,
[data-testid="stSidebar"] [data-testid="stWidgetLabel"] p,
[data-testid="stSidebar"] label {
    color: #E2E8F0;
}

[data-testid="stSidebar"] .stCaption,
[data-testid="stSidebar"] [data-testid="stCaptionContainer"] p {
    color: #9FB0C0;
}

[data-testid="stSidebar"] hr {
    border-color: var(--cantera-sidebar-border);
    margin: 0.75rem 0;
}

[data-testid="stSidebar"] [data-baseweb="select"] > div {
    background-color: #202D3A;
    border-color: #324455;
    color: #F1F5F9;
    border-radius: 8px;
}

[data-testid="stSidebar"] [data-baseweb="select"] svg {
    fill: #CBD5E1;
}

[data-testid="stSidebar"] [data-testid="stButton"] button {
    background-color: #202D3A;
    border: 1px solid #324455;
    color: #F1F5F9;
    border-radius: 8px;
}

[data-testid="stSidebar"] [data-testid="stButton"] button:hover {
    background-color: #293949;
    border-color: #465D73;
}

[data-testid="stSidebarNav"] [data-testid="stSidebarNavHeader"],
[data-testid="stSidebarNav"] header {
    color: #8EA1B4;
    font-size: 0.72rem;
    font-weight: 600;
    letter-spacing: 0.06em;
    text-transform: uppercase;
}

[data-testid="stSidebarNav"] a {
    border-radius: 8px;
    margin: 2px 6px;
    color: #CBD5E1;
}

[data-testid="stSidebarNav"] a span,
[data-testid="stSidebarNav"] a p {
    color: #CBD5E1;
}

[data-testid="stSidebarNav"] a:hover {
    background-color: var(--cantera-sidebar-hover);
}

[data-testid="stSidebarNav"] a[aria-current="page"] {
    background-color: var(--cantera-sidebar-active);
    border-left: 3px solid var(--cantera-accent);
}

[data-testid="stSidebarNav"] a[aria-current="page"] span,
[data-testid="stSidebarNav"] a[aria-current="page"] p {
    color: #FFFFFF;
    font-weight: 600;
}

.cantera-brand {
    padding: 0.35rem 0.25rem 0.75rem 0.25rem;
    margin-bottom: 0.5rem;
    border-bottom: 1px solid var(--cantera-sidebar-border);
}

.cantera-brand__row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.5rem;
}

.cantera-brand__mark {
    display: inline-flex;
    align-items: center;
    gap: 0.55rem;
}

.cantera-brand__logo {
    width: 28px;
    height: 28px;
    border-radius: 7px;
    background: var(--cantera-brand);
    color: #FFFFFF;
    font-size: 0.9rem;
    font-weight: 700;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    letter-spacing: -0.02em;
}

.cantera-brand__name {
    color: #FFFFFF;
    font-size: 1.08rem;
    font-weight: 700;
    letter-spacing: -0.02em;
    line-height: 1.1;
}

.cantera-brand__sub {
    color: #93A4B5;
    font-size: 0.72rem;
    font-weight: 500;
    margin-top: 0.25rem;
}

.cantera-env-pill {
    display: inline-flex;
    align-items: center;
    padding: 0.14rem 0.48rem;
    border-radius: 999px;
    background: rgba(217, 119, 6, 0.16);
    border: 1px solid rgba(217, 119, 6, 0.42);
    color: #FCD34D;
    font-size: 0.67rem;
    font-weight: 600;
    letter-spacing: 0.04em;
    text-transform: uppercase;
}

.cantera-user-card {
    background: #1C2834;
    border: 1px solid var(--cantera-sidebar-border);
    border-radius: 8px;
    padding: 0.65rem 0.75rem;
    margin-bottom: 0.55rem;
}

.cantera-user-card__name {
    color: #F8FAFC;
    font-size: 0.86rem;
    font-weight: 600;
    line-height: 1.25;
}

.cantera-user-card__email {
    color: #93A4B5;
    font-size: 0.75rem;
    margin-top: 0.15rem;
    word-break: break-word;
}

.cantera-user-card__role {
    display: inline-flex;
    align-items: center;
    margin-top: 0.45rem;
    padding: 0.16rem 0.5rem;
    border-radius: 999px;
    background: #243847;
    border: 1px solid #355066;
    color: #E2E8F0;
    font-size: 0.68rem;
    font-weight: 600;
    letter-spacing: 0.03em;
    text-transform: uppercase;
}

.cantera-admin-tool {
    margin-top: 0.55rem;
    padding: 0.5rem 0.65rem 0.25rem 0.65rem;
    border: 1px dashed rgba(217, 119, 6, 0.5);
    border-radius: 8px;
    background: rgba(217, 119, 6, 0.08);
}

.cantera-admin-tool__label {
    color: #FBBF24;
    font-size: 0.68rem;
    font-weight: 700;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    margin-bottom: 0.25rem;
}

/* ---------------- Tipografia e Cabeçalho de Página ---------------- */
h1, h2, h3 {
    color: var(--cantera-ink);
    letter-spacing: -0.02em;
}

h2 {
    font-size: 1.15rem !important;
    font-weight: 600 !important;
    margin-top: 0.75rem !important;
}

h3 {
    font-size: 1rem !important;
    font-weight: 600 !important;
}

.cantera-breadcrumb {
    color: var(--cantera-muted);
    font-size: 0.78rem;
    font-weight: 500;
    margin-bottom: 0.3rem;
}

.cantera-page-header {
    margin-bottom: 1.25rem;
    padding-bottom: 0.9rem;
    border-bottom: 1px solid var(--cantera-border);
}

.cantera-page-header__top {
    display: flex;
    align-items: center;
    gap: 0.7rem;
    flex-wrap: wrap;
}

.cantera-page-title {
    font-size: clamp(1.65rem, 2.2vw, 1.95rem);
    font-weight: 600;
    color: var(--cantera-ink);
    letter-spacing: -0.025em;
    margin: 0;
    line-height: 1.2;
}

.cantera-page-subtitle {
    font-size: 0.92rem;
    color: var(--cantera-muted);
    margin: 0.35rem 0 0 0;
    line-height: 1.45;
    max-width: 820px;
}

.cantera-section-label {
    color: var(--cantera-muted);
    font-size: 0.73rem;
    font-weight: 700;
    letter-spacing: 0.06em;
    margin: 0.25rem 0 0.65rem 0;
    text-transform: uppercase;
}

/* ---------------- Badges Semânticos (cor + indicador textual) ---------------- */
.cantera-badge {
    display: inline-flex;
    align-items: center;
    gap: 0.35rem;
    padding: 0.2rem 0.6rem;
    border-radius: 9999px;
    font-size: 0.72rem;
    font-weight: 600;
    letter-spacing: 0.02em;
    line-height: 1.35;
    white-space: nowrap;
    text-transform: uppercase;
}

.cantera-badge-success { background-color: #EBF5EF; color: #287A52; border: 1px solid #C2E2D0; }
.cantera-badge-warning { background-color: #FDF3E7; color: #B8660B; border: 1px solid #F4D7B0; }
.cantera-badge-danger  { background-color: #FCEEEE; color: #B53A3A; border: 1px solid #EFC5C5; }
.cantera-badge-info    { background-color: #EDF3FA; color: #2563A8; border: 1px solid #C6D9F1; }
.cantera-badge-neutral { background-color: #F1F4F7; color: #667382; border: 1px solid #DCE2E8; }

/* ---------------- Cards, Métricas, Tabelas e Tabular Nums ---------------- */
div[data-testid="stVerticalBlockBorderWrapper"] {
    background-color: var(--cantera-panel);
    border: 1px solid var(--cantera-border) !important;
    border-radius: var(--cantera-radius) !important;
    box-shadow: 0 1px 2px rgba(23, 33, 43, 0.03);
}

div[data-testid="stMetric"] {
    padding: 0.25rem 0.15rem;
}

div[data-testid="stMetricLabel"] {
    font-size: 0.8rem;
    font-weight: 500;
    color: var(--cantera-muted);
}

div[data-testid="stMetricValue"] {
    font-size: 1.48rem;
    font-weight: 600;
    color: var(--cantera-ink);
    letter-spacing: -0.015em;
    font-variant-numeric: tabular-nums;
}

[data-testid="stDataFrame"] {
    border: 1px solid var(--cantera-border);
    border-radius: var(--cantera-radius);
    overflow: hidden;
    font-variant-numeric: tabular-nums;
}

/* st.html não herda a tipografia do contêiner Markdown: alinha ao corpo de texto do app */
[data-testid="stHtml"] {
    font-size: 0.9rem;
    line-height: 1.5;
}

.cantera-num {
    font-variant-numeric: tabular-nums;
}

/* ---------------- Tabs ---------------- */
button[data-baseweb="tab"] {
    font-weight: 500;
    font-size: 0.9rem;
    color: var(--cantera-muted);
}

button[data-baseweb="tab"][aria-selected="true"] {
    font-weight: 600;
    color: var(--cantera-brand);
}

/* ---------------- Chips de Filtro ---------------- */
.cantera-chips {
    display: flex;
    flex-wrap: wrap;
    gap: 0.4rem;
    align-items: center;
    margin: 0.35rem 0 0.75rem 0;
}

.cantera-chip {
    display: inline-flex;
    align-items: center;
    gap: 0.3rem;
    background: #FFFFFF;
    border: 1px solid var(--cantera-border);
    border-radius: 999px;
    padding: 0.18rem 0.65rem;
    font-size: 0.75rem;
    color: var(--cantera-ink);
}

.cantera-chip strong {
    color: var(--cantera-muted);
    font-weight: 600;
}

/* ---------------- Empty State & Erro Estruturado ---------------- */
.cantera-empty-state {
    background-color: var(--cantera-panel);
    border: 1px dashed #C7D1DB;
    border-radius: var(--cantera-radius);
    padding: 2rem 1.5rem;
    text-align: center;
    margin: 0.75rem 0;
}

.cantera-empty-eyebrow {
    color: var(--cantera-brand);
    font-size: 0.7rem;
    font-weight: 700;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    margin-bottom: 0.35rem;
}

.cantera-empty-title {
    font-size: 1rem;
    font-weight: 600;
    color: var(--cantera-ink);
    margin-bottom: 0.3rem;
}

.cantera-empty-desc {
    font-size: 0.875rem;
    color: var(--cantera-muted);
    margin: 0 auto;
    max-width: 540px;
    line-height: 1.5;
}

.cantera-error-box {
    background: #FCEEEE;
    border: 1px solid #EFC5C5;
    border-left: 4px solid var(--cantera-danger);
    border-radius: 8px;
    padding: 0.9rem 1rem;
    margin: 0.6rem 0;
    color: var(--cantera-ink);
    font-size: 0.88rem;
    line-height: 1.45;
}

.cantera-error-box__title {
    color: var(--cantera-danger);
    font-weight: 600;
    margin-bottom: 0.25rem;
}

/* ---------------- Tela de Login Institucional ---------------- */
.cantera-login {
    margin: 6vh auto 1.25rem auto;
    max-width: 440px;
    background: var(--cantera-panel);
    border: 1px solid var(--cantera-border);
    border-radius: 12px;
    padding: 2rem 1.75rem 1.65rem 1.75rem;
    text-align: center;
}

.cantera-login__mark {
    width: 46px;
    height: 46px;
    border-radius: 10px;
    background: var(--cantera-sidebar);
    color: #FFFFFF;
    font-size: 1.15rem;
    font-weight: 700;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    margin-bottom: 1.1rem;
}

.cantera-login h1 {
    font-size: 1.55rem !important;
    font-weight: 600 !important;
    color: var(--cantera-ink);
    margin: 0 0 0.4rem 0;
}

.cantera-login p {
    color: var(--cantera-muted);
    font-size: 0.92rem;
    line-height: 1.55;
    margin: 0;
}
</style>
"""

_COMPACT_CSS = """
<style>
.block-container {
    padding-top: 1.15rem;
    padding-bottom: 2.25rem;
}
.cantera-page-header {
    margin-bottom: 0.85rem;
    padding-bottom: 0.6rem;
}
div[data-testid="stVerticalBlockBorderWrapper"] {
    padding-top: 0.55rem;
    padding-bottom: 0.55rem;
}
div[data-testid="stMetricValue"] {
    font-size: 1.28rem;
}
</style>
"""


def apply_theme(density: str | None = None) -> None:
    """Injeta tokens visuais corporativos do Cantera ERP e ajusta densidade."""
    st.markdown(_BASE_CSS, unsafe_allow_html=True)
    effective_density = density or st.session_state.get("cantera_ui_density", "Confortável")
    if effective_density == "Compacta":
        st.markdown(_COMPACT_CSS, unsafe_allow_html=True)
