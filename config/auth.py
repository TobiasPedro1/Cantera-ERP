from typing import Any

import streamlit as st

from config.database import fetch_one
from ui.components import render_brand

PERFIS_VALIDOS = ("ENGENHEIRO_ADMIN", "ENCARREGADO", "FINANCEIRO")


def _auth_is_configured() -> bool:
    try:
        auth = st.secrets.get("auth", {})
        required = ("redirect_uri", "cookie_secret", "client_id", "client_secret", "server_metadata_url")
        return all(auth.get(key) for key in required)
    except Exception:
        return False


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


def require_auth() -> dict[str, Any]:
    """
    Deve ser chamado no topo de toda página.
    Bloqueia o acesso enquanto o usuário não fizer login com Google e retorna o usuário atual.
    """
    is_logged_in = getattr(st.user, "is_logged_in", False)
    if not is_logged_in:
        auth_configured = _auth_is_configured()
        st.markdown(
            """
            <div class="cantera-login">
                <div class="cantera-login__mark">C</div>
                <h1>Gestão de obras, sem pontos cegos.</h1>
                <p>
                    Centralize custos, compras, estoque e avanço físico em uma
                    operação clara, segura e orientada por dados.
                </p>
            </div>
            """,
            unsafe_allow_html=True,
        )
        _, center, _ = st.columns([1, 1.5, 1])
        with center:
            st.button(
                "Entrar com Google",
                type="primary",
                on_click=st.login,
                args=("google",),
                use_container_width=True,
                disabled=not auth_configured,
            )
            if auth_configured:
                st.caption("Acesso restrito a usuários autorizados pela sua organização.")
            else:
                st.info(
                    "A autenticação ainda não foi configurada neste ambiente. "
                    "Adicione as credenciais OAuth do Google aos segredos do Streamlit."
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

    _render_sidebar_user_panel(cached)
    return get_current_user()


def _logout() -> None:
    st.session_state.pop("usuario_db", None)
    st.session_state.pop("perfil_simulado", None)
    st.logout()


def _render_sidebar_user_panel(usuario_db: dict[str, Any]) -> None:
    with st.sidebar:
        render_brand()
        st.caption("CONTEXTO ATUAL")
        st.selectbox(
            "Obra",
            ["Todas as obras"],
            help="As obras disponíveis serão carregadas conforme as permissões do usuário.",
        )
        st.divider()
        st.markdown(f"**{usuario_db['nome']}**")
        st.caption(usuario_db["email"])

        if usuario_db["perfil"] == "ENGENHEIRO_ADMIN":
            perfil_atual = st.session_state.get("perfil_simulado", usuario_db["perfil"])
            st.session_state["perfil_simulado"] = st.selectbox(
                "Perfil em visualização",
                options=PERFIS_VALIDOS,
                index=PERFIS_VALIDOS.index(perfil_atual),
                help="Disponível apenas para administradores durante testes.",
            )
        else:
            st.caption(f"Perfil: {usuario_db['perfil'].replace('_', ' ').title()}")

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


def require_roles(*allowed_roles: str) -> dict[str, Any]:
    """Restringe uma página ou ação a perfis específicos."""
    user = require_auth()
    if user["perfil"] not in allowed_roles:
        st.warning(
            f"Acesso restrito. Esta funcionalidade exige um dos perfis: {', '.join(allowed_roles)}."
        )
        st.stop()
    return user
