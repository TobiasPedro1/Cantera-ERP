import streamlit as st

from config.auth import require_auth
from config.database import fetch_all

st.set_page_config(
    page_title="Cantera",
    page_icon="🏗️",
    layout="wide",
)

usuario = require_auth()

st.title("ERP de Gestão de Obras — Validação de Ambiente")
st.success(f"Conectado como **{usuario['nome']}** (`{usuario['perfil']}`)")

col1, col2 = st.columns(2)

with col1:
    st.subheader("Sessão Autenticada")
    st.json(usuario)

with col2:
    st.subheader("Tabelas no Supabase (PostgreSQL)")
    tabelas = fetch_all(
        """
        SELECT table_name
        FROM information_schema.tables
        WHERE table_schema = 'public'
        ORDER BY table_name;
        """
    )
    st.metric("Total de tabelas encontradas", len(tabelas))
    st.dataframe(tabelas, use_container_width=True, hide_index=True)