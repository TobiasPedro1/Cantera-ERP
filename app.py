import streamlit as st

from config.auth import require_auth
from ui.styles import apply_global_styles

st.set_page_config(
    page_title="Cantera",
    layout="wide",
    initial_sidebar_state="expanded",
)

apply_global_styles()
require_auth()

pages = {
    "Visão geral": [
        st.Page("views/bi_dashboard.py", title="Visão geral", icon=":material/dashboard:", default=True),
    ],
    "Operação": [
        st.Page("views/operacional.py", title="Operacional", icon=":material/engineering:"),
        st.Page("views/compras.py", title="Compras", icon=":material/shopping_cart:"),
        st.Page("views/estoque.py", title="Estoque", icon=":material/inventory_2:"),
        st.Page("views/comercial.py", title="Comercial", icon=":material/handshake:"),
        st.Page("views/financeiro.py", title="Financeiro", icon=":material/account_balance_wallet:"),
    ],
    "Configuração": [
        st.Page("views/cadastros.py", title="Cadastros", icon=":material/database:"),
    ],
}

st.navigation(pages, position="sidebar").run()
