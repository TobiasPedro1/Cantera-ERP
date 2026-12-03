"""
Serviço de Autenticação, Usuários e Perfis.
"""
from typing import Any, Mapping, Optional
from config.database import transaction
from repositories import usuarios_repo
from services.exceptions import NotFoundError, ValidationError
from services.rbac import assert_roles, PerfilUsuario


def obter_usuario_por_id(usuario_id: str, cur: Optional[Any] = None) -> dict[str, Any]:
    with transaction(cur) as c:
        user = usuarios_repo.buscar_por_id(c, usuario_id)
        if not user:
            raise NotFoundError(f"Usuário #{usuario_id} não encontrado.")
        return user


def obter_usuario_por_email(email: str, cur: Optional[Any] = None) -> Optional[dict[str, Any]]:
    with transaction(cur) as c:
        return usuarios_repo.buscar_por_email(c, email)


def listar_usuarios(apenas_ativos: bool = True, cur: Optional[Any] = None) -> list[dict[str, Any]]:
    with transaction(cur) as c:
        return usuarios_repo.listar(c, apenas_ativos)


def atualizar_perfil_usuario(
    actor: Mapping[str, Any],
    usuario_id: str,
    novo_perfil: str,
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)

    if novo_perfil not in PerfilUsuario.TODOS:
        raise ValidationError(f"Perfil inválido: '{novo_perfil}'. Permitidos: {PerfilUsuario.TODOS}")

    with transaction(cur) as c:
        user = usuarios_repo.buscar_por_id(c, usuario_id)
        if not user:
            raise NotFoundError(f"Usuário #{usuario_id} não encontrado.")

        return usuarios_repo.atualizar(c, usuario_id, user["nome"], novo_perfil, user["ativo"])
