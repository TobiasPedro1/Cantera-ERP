"""Entrypoint do Cantera ERP — Autenticação Google e navegação dinâmica por perfil."""

import streamlit as st

from config.auth import require_auth
from ui.theme import apply_theme

st.set_page_config(
    page_title="Cantera ERP — Gestão de Obras",
    page_icon="🏗️",
    layout="wide",
    initial_sidebar_state="expanded",
)

apply_theme()
actor = require_auth()
perfil = actor["perfil"]

p_home = st.Page("views/visao_geral.py", title="Visão Geral", icon="🏠", default=True)
p_cadastros = st.Page(
    "views/cadastros_planejamento.py",
    title="Cadastros & Planejamento",
    icon="📋",
)
p_comercial = st.Page(
    "views/comercial_medicoes.py",
    title="Comercial & Medições",
    icon="📑",
)
p_compras = st.Page(
    "views/compras_requisicoes.py",
    title="Compras & Requisições",
    icon="🛒",
)
p_estoque = st.Page(
    "views/estoque_transferencias.py",
    title="Estoque & Transferências",
    icon="📦",
)
p_operacional = st.Page(
    "views/operacional_diario.py",
    title="Diário Operacional",
    icon="👷",
)
p_financeiro = st.Page(
    "views/financeiro.py",
    title="Financeiro",
    icon="💰",
)

if perfil == "ENGENHEIRO_ADMIN":
    nav_pages = {
        "Início": [p_home],
        "Planejamento & Comercial": [p_cadastros, p_comercial],
        "Suprimentos & Campo": [p_compras, p_estoque, p_operacional],
        "Controladoria": [p_financeiro],
    }
elif perfil == "ENCARREGADO":
    nav_pages = {
        "Início": [p_home],
        "Consulta & Campo": [p_cadastros, p_compras, p_estoque, p_operacional],
    }
elif perfil == "FINANCEIRO":
    nav_pages = {
        "Início": [p_home],
        "Gestão & Controladoria": [p_cadastros, p_comercial, p_compras, p_estoque, p_financeiro],
    }
else:
    nav_pages = {"Início": [p_home]}

with st.sidebar:
    st.caption("Cantera ERP • Gestão por Centro de Custo")

pg = st.navigation(nav_pages)
pg.run()
