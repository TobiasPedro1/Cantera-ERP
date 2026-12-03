"""
Testes de precisão numérica e política de arredondamento (RN01, RFC-00 G1).
Valida que float é banido no domínio e que arredondamento ROUND_HALF_UP é exato.
"""
from decimal import Decimal
import pytest
from services.exceptions import ValidationError
from services.money import to_money, to_qty, to_unit_cost, to_pct


def test_to_money_quantization():
    assert to_money(Decimal("100.555")) == Decimal("100.56")
    assert to_money(Decimal("100.554")) == Decimal("100.55")
    assert to_money("1234.50") == Decimal("1234.50")
    assert to_money(10) == Decimal("10.00")
    assert to_money(0) == Decimal("0.00")


def test_to_qty_quantization():
    assert to_qty(Decimal("1.2345")) == Decimal("1.235")
    assert to_qty(Decimal("1.2344")) == Decimal("1.234")
    assert to_qty("50.000") == Decimal("50.000")
    assert to_qty(5) == Decimal("5.000")


def test_to_unit_cost_quantization():
    assert to_unit_cost(Decimal("12.34567")) == Decimal("12.3457")
    assert to_unit_cost("9.8765") == Decimal("9.8765")


def test_to_pct_validation_and_range():
    assert to_pct("50.5") == Decimal("50.50")
    assert to_pct(0) == Decimal("0.00")
    assert to_pct(100) == Decimal("100.00")

    with pytest.raises(ValidationError):
        to_pct("-1")

    with pytest.raises(ValidationError):
        to_pct("100.01")


def test_reject_nan_infinity_none():
    with pytest.raises(ValidationError):
        to_money(None)

    with pytest.raises(ValidationError):
        to_money(float("nan"))

    with pytest.raises(ValidationError):
        to_money(float("inf"))

    with pytest.raises(ValidationError):
        to_money("texto_invalido")
