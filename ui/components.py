from html import escape
from typing import Iterable

import streamlit as st


def render_brand() -> None:
    st.markdown(
        """
        <div class="cantera-brand">
            <div class="cantera-brand__name">Cantera</div>
            <div class="cantera-brand__tagline">Gestão de obras</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def page_header(section: str, title: str, description: str, status: str | None = None) -> None:
    badge = f'<span class="cantera-status">{escape(status)}</span>' if status else ""
    st.markdown(
        f"""
        <div class="cantera-kicker">{escape(section)}</div>
        <div style="display:flex;align-items:center;gap:.75rem;flex-wrap:wrap">
            <h1 class="cantera-page-title">{escape(title)}</h1>
            {badge}
        </div>
        <p class="cantera-page-description">{escape(description)}</p>
        """,
        unsafe_allow_html=True,
    )


def section_label(label: str) -> None:
    st.markdown(
        f'<div class="cantera-section-label">{escape(label)}</div>',
        unsafe_allow_html=True,
    )


def empty_state(eyebrow: str, title: str, description: str) -> None:
    st.markdown(
        f"""
        <div class="cantera-empty">
            <div class="cantera-empty__eyebrow">{escape(eyebrow)}</div>
            <div class="cantera-empty__title">{escape(title)}</div>
            <div class="cantera-empty__body">{escape(description)}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def module_workspace(
    *,
    section: str,
    title: str,
    description: str,
    tabs: Iterable[str],
    empty_title: str,
    empty_description: str,
    action_label: str | None = None,
) -> None:
    header_col, action_col = st.columns([5, 1.25], vertical_alignment="bottom")
    with header_col:
        page_header(section, title, description)
    if action_label:
        with action_col:
            st.button(
                action_label,
                type="primary",
                use_container_width=True,
                disabled=True,
                help="A interface está preparada; a ação será habilitada quando o fluxo for conectado.",
            )

    with st.container(border=True):
        filter_cols = st.columns([2.2, 1.4, 1.4, 1])
        with filter_cols[0]:
            st.text_input("Buscar", placeholder=f"Buscar em {title.lower()}…")
        with filter_cols[1]:
            st.selectbox("Situação", ["Todas", "Pendentes", "Em andamento", "Concluídas"])
        with filter_cols[2]:
            st.selectbox("Período", ["Este mês", "Últimos 30 dias", "Este trimestre", "Este ano"])
        with filter_cols[3]:
            st.button("Limpar filtros", use_container_width=True)

    tab_names = list(tabs)
    selected_tabs = st.tabs(tab_names)
    for tab, tab_name in zip(selected_tabs, tab_names):
        with tab:
            empty_state(
                "Dados operacionais",
                empty_title,
                f"{empty_description} Visão atual: {tab_name}.",
            )
