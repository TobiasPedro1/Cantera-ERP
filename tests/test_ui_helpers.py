import sys
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

if "streamlit" not in sys.modules:
    sys.modules["streamlit"] = SimpleNamespace(
        cache_data=SimpleNamespace(clear=lambda: None),
        session_state={},
        markdown=lambda *a, **kw: None,
        error=lambda *a, **kw: None,
        toast=lambda *a, **kw: None,
        success=lambda *a, **kw: None,
        rerun=lambda: None,
    )

from ui.helpers import (
    clean_msg,
    fmt_brl,
    fmt_date,
    fmt_pct,
    fmt_qty,
    map_status_variant,
    resolve_obra_default_index,
    status_badge,
)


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
    assert map_status_variant("EMITIDO") == "warning"
    assert map_status_variant("RASCUNHO") == "warning"
    assert map_status_variant("REJEITADA") == "danger"
    assert map_status_variant("INTERNO") == "info"


def test_status_badge_includes_indicator_and_escapes_html():
    html_out = status_badge("Em <teste>", "success")
    assert "cantera-badge-success" in html_out
    assert "●" in html_out
    assert "&lt;teste&gt;" in html_out


def test_resolve_obra_default_index():
    opts = {"Todas": None, "#1 — Obra A": 1, "#2 — Obra B": 2}
    assert resolve_obra_default_index(opts, None) == 0
    assert resolve_obra_default_index(opts, 2) == 2
    assert resolve_obra_default_index(opts, 999) == 0


def test_clean_msg_removes_internal_rule_codes():
    assert clean_msg("RN04: Estouro de previsão! Total excede o previsto.") == "Estouro de previsão! Total excede o previsto."
    assert clean_msg("Alerta preventivo (RN04/RN05) ativo") == "Alerta preventivo ativo"
    assert clean_msg("Limite RN13 excedido") == "Limite excedido"
    assert clean_msg("RN12: O novo percentual deve ser diferente. RN05: Pedido desproporcional.") == "O novo percentual deve ser diferente. Pedido desproporcional."
    assert clean_msg(ValueError("Sem código algum")) == "Sem código algum"
