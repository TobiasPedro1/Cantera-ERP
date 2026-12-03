import streamlit as st

from ui.components import module_workspace

module_workspace(
    section="Gestão",
    title="Comercial",
    description="Organize contratos, medições e faturamento dos serviços executados.",
    tabs=["Contratos", "Medições", "Faturamento"],
    empty_title="Nenhum registro comercial encontrado",
    empty_description="Contratos e medições serão exibidos aqui quando vinculados às obras.",
    action_label="Nova medição",
)
