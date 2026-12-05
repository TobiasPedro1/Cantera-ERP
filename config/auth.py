"""Autenticação Google, contexto operacional da sidebar e RBAC do Cantera ERP."""

from __future__ import annotations

import html
from typing import Any

import streamlit as st

from config.database import fetch_one
from services import auth_service
from ui.helpers import ACTIVE_OBRA_KEY, get_active_obra_id, render_html, set_active_obra_id

PERFIS_VALIDOS = ("ENGENHEIRO_ADMIN", "ENCARREGADO", "FINANCEIRO")

_PERFIL_LABEL = {
    "ENGENHEIRO_ADMIN": "Engenheiro Admin",
    "ENCARREGADO": "Encarregado",
    "FINANCEIRO": "Financeiro",
}


def _auth_is_configured() -> bool:
    try:
        auth = st.secrets.get("auth", {})
        required = ("redirect_uri", "cookie_secret", "client_id", "client_secret", "server_metadata_url")
        return all(auth.get(key) for key in required)
    except Exception:
        return False


def _get_environment_label() -> str:
    try:
        env = st.secrets.get("app", {}).get("environment")
        if env:
            return str(env).strip()
    except Exception:
        pass
    return "Operação"


def _get_app_list(key: str) -> list[str]:
    try:
        values = st.secrets.get("app", {}).get(key, [])
        return [str(v) for v in values]
    except Exception:
        return []


def _get_admin_emails() -> set[str]:
    return {e.strip().lower() for e in _get_app_list("admin_emails")}


class AcessoNaoAutorizado(Exception):
    """Conta Google fora da lista de acesso do sistema."""


def _sync_usuario_google(email: str, nome: str) -> dict[str, Any]:
    """
    Libera apenas e-mails da lista de acesso (admin_emails, allowed_emails, allowed_domains)
    ou já cadastrados em `usuarios`; os demais levantam AcessoNaoAutorizado.
    Insere o usuário na tabela `usuarios` no primeiro login ou atualiza o nome.
    Se o e-mail estiver em secrets[app.admin_emails], garante perfil ENGENHEIRO_ADMIN.
    """
    email_norm = email.strip().lower()
    is_admin = email_norm in _get_admin_emails()
    cadastrado = auth_service.obter_usuario_por_email(email_norm) is not None
    if not auth_service.email_tem_acesso(
        email_norm,
        admin_emails=_get_app_list("admin_emails"),
        allowed_emails=_get_app_list("allowed_emails"),
        allowed_domains=_get_app_list("allowed_domains"),
        usuario_cadastrado=cadastrado,
    ):
        raise AcessoNaoAutorizado(email_norm)
    perfil_inicial = "ENGENHEIRO_ADMIN" if is_admin else "ENCARREGADO"

    query = """
        INSERT INTO usuarios (nome, email, perfil)
        VALUES (%s, %s, %s)
        ON CONFLICT (email) DO UPDATE
            SET nome = EXCLUDED.nome,
                perfil = CASE
                    WHEN %s THEN 'ENGENHEIRO_ADMIN'
                    ELSE usuarios.perfil
                END
        RETURNING id, nome, email, perfil, ativo;
    """
    usuario = fetch_one(query, (nome, email_norm, perfil_inicial, is_admin))
    if not usuario:
        raise RuntimeError("Não foi possível sincronizar o usuário no banco de dados.")
    return usuario


@st.cache_data(ttl=30, show_spinner=False)
def _load_obras_for_sidebar(actor_id: str, actor_perfil: str) -> list[dict[str, Any]]:
    from services import cadastros_service

    actor_stub = {"id": actor_id, "perfil": actor_perfil}
    return cadastros_service.listar_obras(actor=actor_stub)


def require_auth(render_sidebar: bool = True) -> dict[str, Any]:
    """
    Deve ser chamado no topo de toda página.
    Bloqueia o acesso enquanto o usuário não fizer login com Google e retorna o usuário atual.
    """
    is_logged_in = getattr(st.user, "is_logged_in", False)
    if not is_logged_in:
        auth_configured = _auth_is_configured()
        st.markdown(
            '<style>[data-testid="stSidebar"] { display: none; }</style>',
            unsafe_allow_html=True,
        )
        render_html(
            '<div class="cantera-login">'
            '<div class="cantera-login__mark">C</div>'
            "<h1>Cantera ERP</h1>"
            "<p>Precisão operacional para a gestão de obras. "
            "Controle custos, suprimentos, estoque e medições por centro de custo.</p>"
            "</div>"
        )
        _, col_c, _ = st.columns([1, 1.35, 1])
        with col_c:
            auth_cfg = st.secrets.get("auth", {}) if auth_configured else {}
            login_args = ("google",) if "google" in auth_cfg else ()
            st.button(
                "Entrar com Google",
                type="primary",
                on_click=st.login,
                args=login_args,
                use_container_width=True,
                disabled=not auth_configured,
            )
            if auth_configured:
                st.caption("Acesso restrito a contas autorizadas pela organização.")
            else:
                st.info(
                    "Autenticação Google ainda não configurada neste ambiente. "
                    "Configure as chaves em `.streamlit/secrets.toml` para habilitar o acesso."
                )
        st.stop()

    email = st.user.email
    nome = st.user.name or email.split("@")[0]

    cached = st.session_state.get("usuario_db")
    if not cached or cached.get("email") != email.strip().lower():
        if getattr(st.user, "email_verified", True) is False:
            _render_acesso_negado("O e-mail desta conta Google não está verificado.")
        try:
            cached = _sync_usuario_google(email=email, nome=nome)
        except AcessoNaoAutorizado:
            _render_acesso_negado(
                f"A conta {email} não está autorizada a acessar o Cantera ERP. "
                "Solicite a liberação ao engenheiro responsável."
            )
        st.session_state["usuario_db"] = cached
        st.session_state["perfil_simulado"] = cached["perfil"]

    if not cached["ativo"]:
        st.error("Seu usuário está inativo. Contate o engenheiro responsável pela obra.")
        st.button("Sair", on_click=_logout)
        st.stop()

    user = get_current_user()
    if render_sidebar:
        render_sidebar_context(user)
        render_sidebar_user_panel(user)
    return user


def _render_acesso_negado(mensagem: str) -> None:
    """Exibe a tela de acesso negado com opção de sair e interrompe a execução da página."""
    st.markdown(
        '<style>[data-testid="stSidebar"] { display: none; }</style>',
        unsafe_allow_html=True,
    )
    _, col_c, _ = st.columns([1, 1.6, 1])
    with col_c:
        st.error(mensagem)
        st.button("Sair e usar outra conta", on_click=_logout, use_container_width=True)
    st.stop()


def _logout() -> None:
    st.session_state.pop("usuario_db", None)
    st.session_state.pop("perfil_simulado", None)
    st.session_state.pop(ACTIVE_OBRA_KEY, None)
    st.logout()


def render_sidebar_context(actor: dict[str, Any]) -> None:
    """Renderiza a marca Cantera, ambiente e seletor persistente de obra ativa no topo da sidebar."""
    env_label = html.escape(_get_environment_label())
    with st.sidebar:
        render_html(
            '<div class="cantera-brand">'
            '<div class="cantera-brand__row">'
            '<div class="cantera-brand__mark">'
            '<span class="cantera-brand__logo">C</span>'
            '<span class="cantera-brand__name">Cantera</span>'
            "</div>"
            f'<span class="cantera-env-pill">{env_label}</span>'
            "</div>"
            '<div class="cantera-brand__sub">Gestão operacional de obras</div>'
            "</div>"
        )

        obra_options: dict[str, int | None] = {"Todas as obras": None}
        try:
            obras = _load_obras_for_sidebar(actor["id"], actor["perfil"])
            for obra in obras:
                obra_options[f"#{obra['id']} — {obra['nome']}"] = int(obra["id"])
        except Exception:
            obras = []

        active_id = get_active_obra_id()
        labels = list(obra_options.keys())
        default_idx = 0
        if active_id is not None:
            for idx, val in enumerate(obra_options.values()):
                if val == active_id:
                    default_idx = idx
                    break

        selected_lbl = st.selectbox(
            "Obra ativa (contexto)",
            options=labels,
            index=default_idx,
            key="sidebar_obra_ativa_select",
            help="Define a obra padrão pré-selecionada nos filtros e lançamentos dos módulos.",
        )
        set_active_obra_id(obra_options[selected_lbl])
        st.divider()


def render_sidebar_user_panel(actor: dict[str, Any]) -> None:
    """Renderiza dados discretos do usuário autenticado, ferramenta administrativa de perfil e logout."""
    perfil_real = actor.get("perfil_real", actor["perfil"])
    perfil_efetivo = actor["perfil"]
    perfil_texto = _PERFIL_LABEL.get(perfil_efetivo, perfil_efetivo)

    with st.sidebar:
        st.divider()
        render_html(
            '<div class="cantera-user-card">'
            f'<div class="cantera-user-card__name">{html.escape(actor["nome"])}</div>'
            f'<div class="cantera-user-card__email">{html.escape(actor["email"])}</div>'
            f'<div class="cantera-user-card__role">{html.escape(perfil_texto)}</div>'
            "</div>"
        )

        if perfil_real == "ENGENHEIRO_ADMIN":
            render_html(
                '<div class="cantera-admin-tool">'
                '<div class="cantera-admin-tool__label">Administração • Simulação de perfil</div>'
                "</div>"
            )
            perfil_atual = st.session_state.get("perfil_simulado", perfil_real)
            st.session_state["perfil_simulado"] = st.selectbox(
                "Visualizar sistema como",
                options=PERFIS_VALIDOS,
                index=PERFIS_VALIDOS.index(perfil_atual),
                format_func=lambda p: _PERFIL_LABEL.get(p, p),
                help="Ferramenta administrativa exclusiva do Engenheiro Admin para validar permissões.",
            )

        st.button("Sair da conta", on_click=_logout, use_container_width=True)


def get_current_user() -> dict[str, Any]:
    """
    Retorna os dados do usuário autenticado.
    - `id`: sempre o UUID real do usuário (para auditoria nas tabelas).
    - `perfil`: perfil efetivo (respeita simulação quando ENGENHEIRO_ADMIN).
    - `perfil_real`: perfil gravado no banco.
    """
    usuario_db = st.session_state.get("usuario_db")
    if not usuario_db:
        raise RuntimeError("Usuário não autenticado. Chame require_auth() primeiro.")

    perfil_efetivo = (
        st.session_state.get("perfil_simulado", usuario_db["perfil"])
        if usuario_db["perfil"] == "ENGENHEIRO_ADMIN"
        else usuario_db["perfil"]
    )
    return {
        "id": str(usuario_db["id"]),
        "nome": usuario_db["nome"],
        "email": usuario_db["email"],
        "perfil": perfil_efetivo,
        "perfil_real": usuario_db["perfil"],
    }


def require_roles(*allowed_roles: str, render_sidebar: bool = True) -> dict[str, Any]:
    """Restringe uma página ou ação a perfis específicos."""
    user = require_auth(render_sidebar=render_sidebar)
    if user["perfil"] not in allowed_roles:
        st.warning(
            "Acesso restrito ao seu perfil atual. "
            f"Esta área exige permissão de: {', '.join(_PERFIL_LABEL.get(r, r) for r in allowed_roles)}."
        )
        st.stop()
    return user
