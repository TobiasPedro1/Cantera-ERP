import streamlit as st

from ui.components import module_workspace

module_workspace(
    section="Campo",
    title="Operacional",
    description="Registre o avanço das etapas e acompanhe a produtividade das equipes em campo.",
    tabs=["Etapas", "Avanço físico", "Mão de obra", "Requisições"],
    empty_title="Nenhuma atividade encontrada",
    empty_description="Etapas, apontamentos e requisições aparecerão aqui para acompanhamento.",
    action_label="Novo apontamento",
)
