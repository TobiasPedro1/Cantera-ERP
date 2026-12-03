"""Estilização refinada e identidade visual corporativa do Cantera ERP."""

import streamlit as st


_CUSTOM_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');

html, body, [class*="css"] {
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
}

/* Espaçamento geral do container principal */
.block-container {
    padding-top: 2rem;
    padding-bottom: 3rem;
    max-width: 1320px;
}

/* Cabeçalho de página SaaS */
.cantera-page-header {
    margin-bottom: 1.5rem;
    padding-bottom: 1rem;
    border-bottom: 1px solid #E2E8F0;
}
.cantera-page-title {
    font-size: 1.65rem;
    font-weight: 700;
    color: #0F172A;
    letter-spacing: -0.02em;
    margin: 0 0 0.25rem 0;
    line-height: 1.25;
}
.cantera-page-subtitle {
    font-size: 0.92rem;
    color: #475569;
    margin: 0;
}

/* Badges semânticos */
.cantera-badge {
    display: inline-flex;
    align-items: center;
    gap: 0.35rem;
    padding: 0.2rem 0.65rem;
    border-radius: 9999px;
    font-size: 0.75rem;
    font-weight: 600;
    letter-spacing: 0.01em;
    line-height: 1.4;
    white-space: nowrap;
}
.cantera-badge-success { background-color: #DCFCE7; color: #166534; border: 1px solid #BBF7D0; }
.cantera-badge-warning { background-color: #FEF3C7; color: #92400E; border: 1px solid #FDE68A; }
.cantera-badge-danger  { background-color: #FEE2E2; color: #991B1B; border: 1px solid #FECACA; }
.cantera-badge-info    { background-color: #E0F2FE; color: #075985; border: 1px solid #BAE6FD; }
.cantera-badge-neutral { background-color: #F1F5F9; color: #334155; border: 1px solid #E2E8F0; }

/* Cards com borda sutil */
div[data-testid="stVerticalBlockBorderWrapper"] {
    background-color: #FFFFFF;
    border: 1px solid #E2E8F0 !important;
    border-radius: 10px !important;
    box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
}

/* Métricas */
div[data-testid="stMetric"] {
    padding: 0.25rem 0.1rem;
}
div[data-testid="stMetricLabel"] {
    font-size: 0.8rem;
    font-weight: 500;
    color: #64748B;
}
div[data-testid="stMetricValue"] {
    font-size: 1.45rem;
    font-weight: 700;
    color: #0F172A;
    letter-spacing: -0.01em;
}

/* Tabs mais limpas */
button[data-baseweb="tab"] {
    font-weight: 500;
    font-size: 0.9rem;
    color: #475569;
}
button[data-baseweb="tab"][aria-selected="true"] {
    font-weight: 600;
    color: #1E3A5F;
}

/* Empty State */
.cantera-empty-state {
    background-color: #FFFFFF;
    border: 1px dashed #CBD5E1;
    border-radius: 10px;
    padding: 2.25rem 1.5rem;
    text-align: center;
    margin: 0.75rem 0;
}
.cantera-empty-icon {
    font-size: 2rem;
    margin-bottom: 0.5rem;
}
.cantera-empty-title {
    font-size: 1rem;
    font-weight: 600;
    color: #0F172A;
    margin-bottom: 0.25rem;
}
.cantera-empty-desc {
    font-size: 0.875rem;
    color: #64748B;
    margin: 0;
}
</style>
"""


def apply_theme() -> None:
    """Injeta CSS corporativo sutil e consistente em toda a aplicação."""
    st.markdown(_CUSTOM_CSS, unsafe_allow_html=True)
