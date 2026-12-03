"""
Testes Financeiros:
- RN15: Segregação contábil estrita (Centro de Custo da Obra vs Fluxo Consolidado da Empresa)
- RN16: Ciclo de vida e liquidação de títulos
"""
from decimal import Decimal
import pytest
from services import cadastros_service, financeiro_service, estoque_service
from services.exceptions import ValidationError


def _setup_financeiro_cenario(actor_admin):
    cliente = cadastros_service.criar_cliente(actor_admin, "Cliente Fin", "123.456.789-00")
    obra_a = cadastros_service.criar_obra(actor_admin, cliente["id"], "Obra Alpha", "Rua A", "200000.00")
    obra_b = cadastros_service.criar_obra(actor_admin, cliente["id"], "Obra Beta", "Rua B", "300000.00")
    insumo = cadastros_service.criar_insumo(actor_admin, "TAB-PINHO", "Tábua de Pinho", "Madeiras", "un", "20.00")
    return cliente, obra_a, obra_b, insumo


def test_rn15_segregacao_contabil_obra_vs_empresa(actor_admin):
    _, obra_a, obra_b, insumo = _setup_financeiro_cenario(actor_admin)

    # 1. Lança despesa externa na Obra A: R$ 5.000
    financeiro_service.criar_despesa_avulsa(
        actor_admin, "Locação de Andaimes", "5000.00", "2026-03-01", "2026-03-10", obra_id=obra_a["id"]
    )

    # 2. Transfere R$ 2.000 de material da Obra A para a Obra B (Transferência Interna)
    estoque_service.registrar_ajuste_inventario(actor_admin, obra_a["id"], insumo["id"], "100.000", "20.00")
    estoque_service.transferir_entre_obras(actor_admin, obra_a["id"], obra_b["id"], insumo["id"], "100.000")

    # 3. RN15: Centro de Custo da Obra A:
    # Despesa = 5.000
    # Crédito de Transferência = 2.000
    # Resultado Obra A = 2.000 (crédito) - 5.000 (despesa) = -3.000
    res_a = financeiro_service.obter_resultado_centro_custo_obra(obra_a["id"])
    assert res_a["total_despesas"] == 5000.0
    assert res_a["creditos_transferencia"] == 2000.0
    assert res_a["resultado_liquido"] == -3000.0

    # 4. RN15: Centro de Custo da Obra B:
    # Débito de Transferência = 2.000
    # Resultado Obra B = -2.000
    res_b = financeiro_service.obter_resultado_centro_custo_obra(obra_b["id"])
    assert res_b["debitos_transferencia"] == 2000.0
    assert res_b["resultado_liquido"] == -2000.0

    # 5. RN15: Consolidado da Empresa (Apenas EXTERNO! Transferências internas são ignoradas):
    # Total Despesas Externas = 5.000
    # Total Receitas Externas = 0
    # Resultado Consolidado = -5.000
    consolidado = financeiro_service.obter_resultado_consolidado_empresa()
    assert consolidado["total_despesas_externas"] == 5000.0
    assert consolidado["total_receitas_externas"] == 0.0
    assert consolidado["resultado_consolidado"] == -5000.0


def test_rn16_ciclo_de_vida_e_liquidacao(actor_admin, actor_financeiro):
    _, obra_a, _, _ = _setup_financeiro_cenario(actor_admin)

    # 1. Cria despesa que nasce PENDENTE
    despesa = financeiro_service.criar_despesa_avulsa(
        actor_financeiro, "Conta de Energia da Obra", "1200.00", "2026-03-01", "2026-03-20", obra_id=obra_a["id"]
    )
    assert despesa["status"] == "PENDENTE"
    assert despesa["data_pagamento"] is None

    # 2. Liquida o título
    liquidado = financeiro_service.liquidar_titulo(
        actor_financeiro, despesa["id"], data_pagamento="2026-03-18"
    )
    assert liquidado["status"] == "LIQUIDADO"
    assert liquidado["data_pagamento"] == "2026-03-18"

    # 3. Tenta cancelar título já liquidado -> Deve ser rejeitado
    with pytest.raises(ValidationError):
        financeiro_service.cancelar_titulo(actor_admin, despesa["id"])
