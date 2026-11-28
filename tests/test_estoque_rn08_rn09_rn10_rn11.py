"""
Testes de Estoque e Movimentações:
- RN08: Proibição de estoque negativo e lock determinístico
- RN09: Custo médio ponderado por obra
- RN10: Recebimento atômico de pedido de compra
- RN11: Transferência multi-obra atômica com compensação financeira interna ("Uma obra compra a outra")
"""
from decimal import Decimal
import pytest
from services import cadastros_service, compras_service, estoque_service, financeiro_service
from services.exceptions import EstoqueInsuficienteError, ValidationError


def _setup_cenario(actor_admin):
    cliente = cadastros_service.criar_cliente(actor_admin, "Cliente Estoque", "444.555.666-77")
    fornecedor = cadastros_service.criar_fornecedor(actor_admin, "Distribuidora de Aço", "11.222.333/0001-44")
    obra_a = cadastros_service.criar_obra(actor_admin, cliente["id"], "Obra A", "Rua A", "500000.00")
    obra_b = cadastros_service.criar_obra(actor_admin, cliente["id"], "Obra B", "Rua B", "500000.00")
    insumo = cadastros_service.criar_insumo(actor_admin, "ACO-CA50", "Barra de Aço 10mm", "Ferragens", "barra", "45.00")
    return cliente, fornecedor, obra_a, obra_b, insumo


def test_rn08_proibicao_estoque_negativo(actor_admin):
    _, _, obra_a, _, insumo = _setup_cenario(actor_admin)

    # Tenta dar baixa de saída com estoque vazio -> EstoqueInsuficienteError
    with pytest.raises(EstoqueInsuficienteError):
        estoque_service.registrar_ajuste_inventario(actor_admin, obra_a["id"], insumo["id"], "-10.000")

    # Dá entrada de 5 barras
    estoque_service.registrar_ajuste_inventario(actor_admin, obra_a["id"], insumo["id"], "5.000", "50.00")

    # Tenta retirar 6 barras -> Deve falhar por saldo insuficiente (5 < 6)
    with pytest.raises(EstoqueInsuficienteError):
        estoque_service.registrar_ajuste_inventario(actor_admin, obra_a["id"], insumo["id"], "-6.000")

    # Retira 3 barras -> Saldo fica 2
    estoque_service.registrar_ajuste_inventario(actor_admin, obra_a["id"], insumo["id"], "-3.000")
    pos = estoque_service.consultar_posicao_estoque(obra_a["id"])
    assert pos[0]["quantidade_atual"] == 2.0


def test_rn09_custo_medio_ponderado():
    # Teste unitário da fórmula exata da RN09:
    # Q1 = 100 @ 10.00 (Valor 1000)
    # Q2 = 50 @ 16.00 (Valor 800)
    # Total Q = 150, Total Valor = 1800 -> Custo Médio = 1800 / 150 = 12.0000
    q_nova, c_novo = estoque_service.calcular_novo_custo_medio(
        Decimal("100.000"), Decimal("10.0000"), Decimal("50.000"), Decimal("16.0000")
    )
    assert q_nova == Decimal("150.000")
    assert c_novo == Decimal("12.0000")


def test_rn10_recebimento_atomico_pedido_compra(actor_admin):
    _, fornecedor, obra_a, _, insumo = _setup_cenario(actor_admin)

    # 1. Cria pedido de compra com 100 barras a R$ 40,00
    itens = [{"insumo_id": insumo["id"], "quantidade": "100.000", "preco_unitario": "40.00"}]
    pedido = compras_service.criar_pedido_compra(actor_admin, obra_a["id"], fornecedor["id"], itens)
    assert pedido["valor_total"] == 4000.0
    assert pedido["status"] == "ABERTO"

    # 2. Confirma recebimento do pedido (RN10)
    pedido_recebido = estoque_service.receber_pedido_compra(actor_admin, pedido["id"])
    assert pedido_recebido["status"] == "RECEBIDO"

    # Verifica impacto no estoque da obra A
    pos = estoque_service.consultar_posicao_estoque(obra_a["id"])
    assert len(pos) == 1
    assert pos[0]["quantidade_atual"] == 100.0
    assert pos[0]["custo_medio_unitario"] == 40.0

    # Verifica movimentação imutável ENTRADA_COMPRA
    extrato = estoque_service.consultar_extrato_movimentacoes(obra_a["id"])
    assert len(extrato) == 1
    assert extrato[0]["tipo"] == "ENTRADA_COMPRA"
    assert extrato[0]["quantidade"] == 100.0

    # Verifica lançamento financeiro DESPESA PENDENTE
    lancamentos = financeiro_service.listar_lancamentos(obra_id=obra_a["id"])
    assert len(lancamentos) == 1
    assert lancamentos[0]["tipo"] == "DESPESA"
    assert lancamentos[0]["natureza"] == "EXTERNO"
    assert lancamentos[0]["categoria"] == "COMPRA_MATERIAL"
    assert lancamentos[0]["valor"] == 4000.0
    assert lancamentos[0]["status"] == "PENDENTE"


def test_rn11_transferencia_atomica_entre_obras(actor_admin):
    """RN11: Uma obra compra a outra com impacto em estoques e financeiro interno."""
    _, _, obra_a, obra_b, insumo = _setup_cenario(actor_admin)

    # Obra A tem 100 barras com custo médio de R$ 50,00
    estoque_service.registrar_ajuste_inventario(actor_admin, obra_a["id"], insumo["id"], "100.000", "50.00")

    # Transfere 40 barras da Obra A para a Obra B
    transf = estoque_service.transferir_entre_obras(
        actor_admin, obra_a["id"], obra_b["id"], insumo["id"], "40.000", observacao="Sobras da fundação"
    )
    assert transf["id"] is not None
    assert transf["status"] == "CONCLUIDA"
    assert transf["quantidade"] == 40.0
    assert transf["custo_unitario"] == 50.0
    assert transf["valor_total"] == 2000.0

    # Estoque Obra A: 100 - 40 = 60
    pos_a = estoque_service.consultar_posicao_estoque(obra_a["id"])
    assert pos_a[0]["quantidade_atual"] == 60.0

    # Estoque Obra B: 0 + 40 = 40 (custo médio R$ 50,00)
    pos_b = estoque_service.consultar_posicao_estoque(obra_b["id"])
    assert pos_b[0]["quantidade_atual"] == 40.0
    assert pos_b[0]["custo_medio_unitario"] == 50.0

    # Lançamentos Financeiros INTERNOS:
    # Obra A: Crédito de R$ 2000,00
    lanc_a = financeiro_service.listar_lancamentos(obra_id=obra_a["id"])
    assert len(lanc_a) == 1
    assert lanc_a[0]["tipo"] == "TRANSFERENCIA_CREDITO"
    assert lanc_a[0]["natureza"] == "INTERNO"
    assert lanc_a[0]["valor"] == 2000.0
    assert lanc_a[0]["status"] == "LIQUIDADO"

    # Obra B: Débito de R$ 2000,00
    lanc_b = financeiro_service.listar_lancamentos(obra_id=obra_b["id"])
    assert len(lanc_b) == 1
    assert lanc_b[0]["tipo"] == "TRANSFERENCIA_DEBITO"
    assert lanc_b[0]["natureza"] == "INTERNO"
    assert lanc_b[0]["valor"] == 2000.0
    assert lanc_b[0]["status"] == "LIQUIDADO"
