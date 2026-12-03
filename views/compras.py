import streamlit as st

from ui.components import module_workspace

module_workspace(
    section="Operação",
    title="Compras",
    description="Acompanhe solicitações, cotações e pedidos vinculados às obras.",
    tabs=["Solicitações", "Pedidos", "Fornecedores"],
    empty_title="Nenhum registro corresponde aos filtros",
    empty_description="Novas solicitações e pedidos serão organizados aqui conforme o fluxo de compras.",
    action_label="Nova solicitação",
)
