import streamlit as st

from ui.components import module_workspace

module_workspace(
    section="Configuração",
    title="Cadastros",
    description="Mantenha as informações essenciais utilizadas em toda a operação.",
    tabs=["Obras", "Clientes", "Fornecedores", "Insumos", "Funcionários"],
    empty_title="Nenhum cadastro encontrado",
    empty_description="Os registros mestres do Cantera serão organizados nesta área.",
    action_label="Novo cadastro",
)
