"""
Hierarquia de exceções de domínio do Cantera ERP.
Todas as regras de negócio e validações devem lançar exclusivamente exceções desta hierarquia.
"""

class CanteraError(Exception):
    """Exceção base de domínio do Cantera ERP."""


class ValidationError(CanteraError):
    """Entrada inválida ou violação de regra de negócio (RN)."""


class AuthorizationError(CanteraError):
    """Usuário sem perfil permitido para a operação (RBAC)."""


class NotFoundError(CanteraError):
    """Entidade solicitada não foi encontrada."""


class ConflictError(CanteraError):
    """Violação de unicidade, concorrência ou transição de estado inválida."""


class InsufficientStockError(ValidationError):
    """Saldo insuficiente na obra para consumo, transferência ou ajuste negativo (RN08)."""


# Aliases para compatibilidade total com nomenclaturas das regras e RFCs
EstoqueInsuficienteError = InsufficientStockError
RegraNegocioError = ValidationError
PermissaoNegadaError = AuthorizationError
EntidadeNaoEncontradaError = NotFoundError
ConflitoEstadoError = ConflictError
