"""Entrypoint do Cantera ERP — Autenticação Google, contexto operacional e navegação por perfil."""

import streamlit as st

from config.auth import (
    render_sidebar_context,
    render_sidebar_user_panel,
    require_auth,
)
from ui.theme import apply_theme

st.set_page_config(
    page_title="Cantera ERP — Gestão de Obras",
    layout="wide",
    initial_sidebar_state="expanded",
)

apply_theme()
actor = require_auth(render_sidebar=False)
perfil = actor["perfil"]

# Topo da sidebar: Marca Cantera, ambiente e Obra Ativa
render_sidebar_context(actor)

p_home = st.Page(
    "views/visao_geral.py",
    title="Visão geral",
    icon=":material/dashboard:",
    default=True,
)
p_operacional = st.Page(
    "views/operacional_diario.py",
    title="Operacional",
    icon=":material/engineering:",
)
p_compras = st.Page(
    "views/compras_requisicoes.py",
    title="Compras",
    icon=":material/shopping_cart:",
)
p_estoque = st.Page(
    "views/estoque_transferencias.py",
    title="Estoque",
    icon=":material/inventory_2:",
)
p_comercial = st.Page(
    "views/comercial_medicoes.py",
    title="Comercial",
    icon=":material/handshake:",
)
p_financeiro = st.Page(
    "views/financeiro.py",
    title="Financeiro",
    icon=":material/account_balance_wallet:",
)
p_cadastros = st.Page(
    "views/cadastros_planejamento.py",
    title="Cadastros e Obras",
    icon=":material/domain:",
)

if perfil == "ENGENHEIRO_ADMIN":
    nav_pages = {
        "Visão geral": [p_home],
        "Obras e Operação": [p_operacional, p_compras, p_estoque],
        "Comercial e Financeiro": [p_comercial, p_financeiro],
        "Cadastros": [p_cadastros],
    }
elif perfil == "ENCARREGADO":
    nav_pages = {
        "Visão geral": [p_home],
        "Obras e Operação": [p_operacional, p_compras, p_estoque],
        "Cadastros": [p_cadastros],
    }
elif perfil == "FINANCEIRO":
    nav_pages = {
        "Visão geral": [p_home],
        "Suprimentos": [p_compras, p_estoque],
        "Comercial e Financeiro": [p_comercial, p_financeiro],
        "Cadastros": [p_cadastros],
    }
else:
    nav_pages = {"Visão geral": [p_home]}

pg = st.navigation(nav_pages, position="sidebar")

# Rodapé da sidebar: Usuário autenticado, ferramenta administrativa de perfil e logout
render_sidebar_user_panel(actor)

pg.run()
