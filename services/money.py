"""
Política de precisão numérica e utilitários de conversão (RFC-00 G1).
Banido o uso de float na camada de domínio.
"""
from decimal import Decimal, ROUND_HALF_UP, InvalidOperation
from typing import Any
from services.exceptions import ValidationError


def _safe_decimal(val: Any, name: str = "Valor") -> Decimal:
    if val is None:
        raise ValidationError(f"{name} não pode ser nulo.")
    if isinstance(val, Decimal):
        d = val
    elif isinstance(val, (int, str)):
        try:
            d = Decimal(str(val).strip())
        except InvalidOperation:
            raise ValidationError(f"{name} inválido: '{val}'.")
    elif isinstance(val, float):
        try:
            d = Decimal(str(val))
        except (InvalidOperation, ValueError):
            raise ValidationError(f"{name} inválido: '{val}'.")
    else:
        try:
            d = Decimal(str(val))
        except Exception:
            raise ValidationError(f"{name} com tipo não suportado: {type(val)}.")

    if d.is_nan() or d.is_infinite():
        raise ValidationError(f"{name} não pode ser NaN ou Infinito.")
    return d


def to_money(val: Any, name: str = "Valor monetário") -> Decimal:
    """Converte e quantiza para NUMERIC(14, 2) com ROUND_HALF_UP."""
    d = _safe_decimal(val, name)
    return d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def to_qty(val: Any, name: str = "Quantidade") -> Decimal:
    """Converte e quantiza para NUMERIC(14, 3) com ROUND_HALF_UP."""
    d = _safe_decimal(val, name)
    return d.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)


def to_unit_cost(val: Any, name: str = "Custo unitário") -> Decimal:
    """Converte e quantiza para NUMERIC(14, 4) com ROUND_HALF_UP."""
    d = _safe_decimal(val, name)
    return d.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def to_pct(val: Any, name: str = "Percentual") -> Decimal:
    """Converte e quantiza para NUMERIC(5, 2) com ROUND_HALF_UP."""
    d = _safe_decimal(val, name)
    q = d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if q < Decimal("0") or q > Decimal("100"):
        raise ValidationError(f"{name} deve estar entre 0.00 e 100.00%. Recebido: {q}")
    return q
