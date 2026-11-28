"""
Testes de RBAC e validação de Actor (RFC-00 G7).
"""
import pytest
from services.exceptions import AuthorizationError, ValidationError
from services.rbac import assert_roles, get_actor_id, PerfilUsuario


def test_assert_roles_success(actor_admin, actor_encarregado, actor_financeiro):
    assert_roles(actor_admin, PerfilUsuario.ENGENHEIRO_ADMIN)
    assert_roles(actor_encarregado, PerfilUsuario.ENCARREGADO)
    assert_roles(actor_financeiro, PerfilUsuario.FINANCEIRO)
    assert_roles(actor_admin, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.ENCARREGADO)


def test_assert_roles_unauthorized(actor_encarregado):
    with pytest.raises(AuthorizationError):
        assert_roles(actor_encarregado, PerfilUsuario.ENGENHEIRO_ADMIN)


def test_assert_roles_empty_actor():
    with pytest.raises(AuthorizationError):
        assert_roles({}, PerfilUsuario.ENGENHEIRO_ADMIN)

    with pytest.raises(AuthorizationError):
        assert_roles(None, PerfilUsuario.ENGENHEIRO_ADMIN)


def test_get_actor_id(actor_admin):
    assert get_actor_id(actor_admin) == actor_admin["id"]

    with pytest.raises(ValidationError):
        get_actor_id({})
