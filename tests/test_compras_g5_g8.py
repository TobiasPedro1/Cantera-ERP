"""
Testes de Compras com foco em RFC-00:
- G5: Prevenção de pedidos de compra duplicados para a mesma requisição
- G8: Recálculo do valor total do pedido a partir da soma dos subtotais dos itens
"""
from decimal import Decimal
import pytest
from services import cadastros_service, compras_service
from services.exceptions import ConflictError, ValidationError


def test_rfc00_g5_g8_pedidos_compra(actor_admin, actor_encarregado):
    cliente = cadastros_service.criar_cliente(actor_admin, "Cliente Compras", "666.777.888-99")
    fornecedor = cadastros_service.criar_fornecedor(actor_admin, "Fornecedor Materiais", "44.555.666/0001-88")
    obra = cadastros_service.criar_obra(actor_admin, cliente["id"], "Obra Compras", "Rua C", "200000.00")
    etapa = cadastros_service.criar_etapa(actor_admin, obra["id"], "Pintura", 1, "15000.00")
    insumo = cadastros_service.criar_insumo(actor_admin, "TIN-LAT", "Lata de Tinta 18L", "Pintura", "l", "250.00")

    # 1. Cria requisição e aprova
    req = compras_service.criar_requisicao(actor_encarregado, obra["id"], etapa["id"], insumo["id"], "10.000")
    compras_service.aprovar_requisicao(actor_admin, req["id"], "10.000")

    # 2. G8: Cria pedido de compra com 2 itens e verifica que valor_total é exatamente a soma dos subtotais
    # Item 1: 10 unidades @ R$ 250,00 = 2500,00
    # Item 2: 5 unidades @ R$ 100,00 = 500,00
    # Total = 3000,00
    insumo2 = cadastros_service.criar_insumo(actor_admin, "PIN-ROL", "Rolo de Lã", "Pintura", "un", "100.00")
    itens = [
        {"insumo_id": insumo["id"], "quantidade": "10.000", "preco_unitario": "250.00"},
        {"insumo_id": insumo2["id"], "quantidade": "5.000", "preco_unitario": "100.00"},
    ]
    pedido = compras_service.criar_pedido_compra(
        actor_admin, obra["id"], fornecedor["id"], itens, requisicao_id=req["id"]
    )
    assert pedido["valor_total"] == 3000.0

    # 3. G5: Tentar criar um SEGUNDO pedido de compra para a mesma requisição deve falhar com ConflictError
    with pytest.raises(ConflictError):
        compras_service.criar_pedido_compra(
            actor_admin, obra["id"], fornecedor["id"], itens, requisicao_id=req["id"]
        )
