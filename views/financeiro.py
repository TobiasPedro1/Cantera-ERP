import streamlit as st

from ui.components import module_workspace

module_workspace(
    section="Gestão",
    title="Financeiro",
    description="Controle compromissos, recebimentos e o fluxo financeiro de cada obra.",
    tabs=["Visão geral", "Contas a pagar", "Contas a receber", "Fluxo de caixa"],
    empty_title="Nenhum lançamento encontrado",
    empty_description="Lançamentos financeiros aparecerão aqui com seus vencimentos e situação.",
    action_label="Novo lançamento",
)
