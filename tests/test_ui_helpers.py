import sys
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

if "streamlit" not in sys.modules:
    sys.modules["streamlit"] = SimpleNamespace(
        cache_data=SimpleNamespace(clear=lambda: None),
        markdown=lambda *a, **kw: None,
        error=lambda *a, **kw: None,
        toast=lambda *a, **kw: None,
        success=lambda *a, **kw: None,
        rerun=lambda: None,
    )

from ui.helpers import fmt_brl, fmt_date, fmt_pct, fmt_qty, map_status_variant


def test_fmt_brl():
    assert fmt_brl(Decimal("12450")) == "R$ 12.450,00"
    assert fmt_brl(Decimal("-350.5")) == "-R$ 350,50"
    assert fmt_brl(None) == "R$ 0,00"


def test_fmt_qty():
    assert fmt_qty(Decimal("40"), "saco") == "40,000 saco"
    assert fmt_qty(Decimal("1234.5")) == "1.234,500"


def test_fmt_pct():
    assert fmt_pct(Decimal("80")) == "80,00%"
    assert fmt_pct(Decimal("12.345")) == "12,34%"
    assert fmt_pct(Decimal("12.346")) == "12,35%"


def test_fmt_date():
    assert fmt_date(date(2026, 11, 30)) == "30/11/2026"
    assert fmt_date("2026-05-01T10:00:00") == "01/05/2026"
    assert fmt_date(None) == "—"


def test_map_status_variant():
    assert map_status_variant("ATIVA") == "success"
    assert map_status_variant("PENDENTE") == "warning"
    assert map_status_variant("REJEITADA") == "danger"
    assert map_status_variant("INTERNO") == "info"
