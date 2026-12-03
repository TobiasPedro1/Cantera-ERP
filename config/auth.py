from typing import Any

import streamlit as st

from config.database import fetch_one

PERFIS_VALIDOS = ("ENGENHEIRO_ADMIN", "ENCARREGADO", "FINANCEIRO")


def _get_admin_emails() -> set[str]:
    emails = st.secrets.get("app", {}).get("admin_emails", [])
    return {e.strip().lower() for e in emails}


def _sync_usuario_google(email: str, nome: str) -> dict[str, Any]:
    """
    Insere o usuário na tabela `usuarios` no primeiro login ou atualiza o nome.
    Se o e-mail estiver em secrets[app.admin_emails], garante perfil ENGENHEIRO_ADMIN.
    """
    email_norm = email.strip().lower()
    is_admin = email_norm in _get_admin_emails()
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


def require_auth(render_sidebar: bool = True) -> dict[str, Any]:
    """
    Deve ser chamado no topo de toda página.
    Bloqueia o acesso enquanto o usuário não fizer login com Google e retorna o usuário atual.
    """
    if not st.user.is_logged_in:
        st.markdown(
            """
            <style>[data-testid="stSidebar"] { display: none; }</style>
            <div style="max-width:460px;margin:4rem auto 1.5rem auto;padding:2rem;background:#FFFFFF;border:1px solid #E2E8F0;border-radius:12px;box-shadow:0 4px 12px rgba(15,23,42,0.05);text-align:center;">
                <div style="font-size:2.25rem;margin-bottom:0.5rem;">🏗️</div>
                <h1 style="font-size:1.5rem;font-weight:700;color:#0F172A;margin:0 0 0.35rem 0;">Cantera ERP</h1>
                <p style="font-size:0.92rem;color:#475569;margin:0 0 1.25rem 0;">Gestão de Obras e Engenharia Civil por Centro de Custo</p>
            </div>
            """,
            unsafe_allow_html=True,
        )
        col_l, col_c, col_r = st.columns([1, 1.4, 1])
        with col_c:
            st.info("Faça login com sua conta Google corporativa para acessar o sistema.")
            auth_cfg = st.secrets.get("auth", {})
            login_args = ("google",) if "google" in auth_cfg else ()
            st.button(
                "Entrar com Google",
                type="primary",
                on_click=st.login,
                args=login_args,
                use_container_width=True,
            )
        st.stop()

    email = st.user.email
    nome = st.user.name or email.split("@")[0]

    # Evita consultar o banco a cada rerun mantendo o usuário em sessão
    cached = st.session_state.get("usuario_db")
    if not cached or cached.get("email") != email.strip().lower():
        cached = _sync_usuario_google(email=email, nome=nome)
        st.session_state["usuario_db"] = cached
        st.session_state["perfil_simulado"] = cached["perfil"]

    if not cached["ativo"]:
        st.error("Seu usuário está inativo. Contate o engenheiro responsável.")
        st.button("Sair", on_click=_logout)
        st.stop()

    if render_sidebar:
        _render_sidebar_user_panel(cached)
    return get_current_user()


def _logout() -> None:
    st.session_state.pop("usuario_db", None)
    st.session_state.pop("perfil_simulado", None)
    st.logout()


def _render_sidebar_user_panel(usuario_db: dict[str, Any]) -> None:
    with st.sidebar:
        st.markdown(f"**{usuario_db['nome']}**")
        st.caption(usuario_db["email"])

        if usuario_db["perfil"] == "ENGENHEIRO_ADMIN":
            perfil_atual = st.session_state.get("perfil_simulado", usuario_db["perfil"])
            st.session_state["perfil_simulado"] = st.selectbox(
                "Perfil em visualização",
                options=PERFIS_VALIDOS,
                index=PERFIS_VALIDOS.index(perfil_atual),
                help="Disponível apenas para ENGENHEIRO_ADMIN para testes e demonstração.",
            )
        else:
            st.caption(f"Perfil: `{usuario_db['perfil']}`")

        st.button("Sair", on_click=_logout, use_container_width=True)
        st.divider()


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
            f"Acesso restrito. Esta funcionalidade exige um dos perfis: {', '.join(allowed_roles)}."
        )
        st.stop()
    return user