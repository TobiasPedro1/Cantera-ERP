import streamlit as st

from ui.components import module_workspace

module_workspace(
    section="Operação",
    title="Estoque",
    description="Monitore saldos, movimentações e transferências de materiais entre obras.",
    tabs=["Saldos", "Movimentações", "Transferências", "Alertas"],
    empty_title="Nenhum item de estoque encontrado",
    empty_description="Os saldos e alertas serão exibidos conforme as movimentações forem registradas.",
    action_label="Registrar movimento",
)
