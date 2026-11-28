"""
Controle de acesso baseado em papéis (RBAC) para a camada de serviços (RFC-00 G7).
Defense in depth: valida perfil antes de executar ações privilegiadas.
"""
from typing import Any, Mapping
from services.exceptions import AuthorizationError, ValidationError


class PerfilUsuario:
    ENGENHEIRO_ADMIN = "ENGENHEIRO_ADMIN"
    ENCARREGADO = "ENCARREGADO"
    FINANCEIRO = "FINANCEIRO"
    TODOS = (ENGENHEIRO_ADMIN, ENCARREGADO, FINANCEIRO)


def assert_roles(actor: Mapping[str, Any], *allowed_roles: str) -> None:
    if not actor:
        raise AuthorizationError("Usuário não identificado para a operação.")

    perfil = actor.get("perfil")
    if not perfil or perfil not in allowed_roles:
        raise AuthorizationError(
            f"Ação não permitida para o perfil '{perfil}'. "
            f"Perfis autorizados: {', '.join(allowed_roles)}."
        )


def get_actor_id(actor: Mapping[str, Any]) -> str:
    if not actor or not actor.get("id"):
        raise ValidationError("Identificador do usuário (actor.id) é obrigatório para auditoria.")
    return str(actor["id"])
