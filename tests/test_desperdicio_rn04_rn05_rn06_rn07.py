"""
Testes de Controle de Desperdício em Compras:
- RN04: Alerta de estouro de previsão
- RN05: Alerta pedido desproporcional ao avanço físico (RFC-00 G6)
- RN06: Aprovação consciente com justificativa obrigatória
- RN07: Sugestão de realocação interna de outras obras
"""
from decimal import Decimal
import pytest
from services import cadastros_service, compras_service, estoque_service
from services.exceptions import ConflictError, ValidationError


def _setup_cenario(actor_admin):
    # Cliente e Obra
    cliente = cadastros_service.criar_cliente(actor_admin, "Cliente Teste", "333.444.555-66")
    obra = cadastros_service.criar_obra(actor_admin, cliente["id"], "Obra Alertas", "Endereço Teste", "200000.00", "150000.00")
    etapa = cadastros_service.criar_etapa(actor_admin, obra["id"], "Alvenaria", 1, "30000.00")
    insumo = cadastros_service.criar_insumo(actor_admin, "TIJ-01", "Tijolo 8 Furos", "Alvenaria", "milheiro", "800.00")
    return obra, etapa, insumo


def test_rn04_alerta_estouro_previsao(actor_admin, actor_encarregado):
    obra, etapa, insumo = _setup_cenario(actor_admin)

    # Previsão: 10 milheiros
    cadastros_service.configurar_previsao_insumo(actor_admin, etapa["id"], insumo["id"], "10.000")

    # Pedido de 8 milheiros -> dentro do limite (total 8 <= 10)
    req1 = compras_service.criar_requisicao(actor_encarregado, obra["id"], etapa["id"], insumo["id"], "8.000")
    assert req1["alerta_estouro"] == 0
    assert req1["detalhe_alerta"] is None

    # Pedido de 12 milheiros -> estouro de previsão (12 > 10)
    req2 = compras_service.criar_requisicao(actor_encarregado, obra["id"], etapa["id"], insumo["id"], "12.000")
    assert req2["alerta_estouro"] == 1
    assert "RN04: Estouro de previsão" in req2["detalhe_alerta"]


def test_rn05_alerta_desproporcional_avanco_e_g6(actor_admin, actor_encarregado):
    obra, etapa, insumo = _setup_cenario(actor_admin)

    # 1. Dá entrada de 10 unidades e consome 5 unidades na etapa com avanço físico em 20%
    # Simula consumo prévio na etapa:
    estoque_service.registrar_ajuste_inventario(actor_admin, obra["id"], insumo["id"], "10.000", "800.00")
    estoque_service.registrar_saida_consumo(actor_encarregado, obra["id"], etapa["id"], insumo["id"], "5.000")

    # Atualiza avanço para 20%: P = 20%, Q_cons = 5.
    # Q_proj_rest = 5 * (100 - 20) / 20 = 20. Limite 110% = 22.
    # Saldo atual = 5. Se solicitar 20: Q_est(5) + Q_req(20) = 25 > 22 -> Dispara RN05!
    from services import operacional_service
    operacional_service.atualizar_avanco_fisico_etapa(actor_admin, etapa["id"], "20.00")

    req_desp = compras_service.criar_requisicao(actor_encarregado, obra["id"], etapa["id"], insumo["id"], "20.000")
    assert req_desp["alerta_estouro"] == 1
    assert "RN05: Pedido desproporcional" in req_desp["detalhe_alerta"]

    # G6: Caso de borda quando etapa já atingiu 100% de avanço
    operacional_service.atualizar_avanco_fisico_etapa(actor_admin, etapa["id"], "100.00")
    req_100 = compras_service.criar_requisicao(actor_encarregado, obra["id"], etapa["id"], insumo["id"], "1.000")
    assert req_100["alerta_estouro"] == 1
    assert "RN05: Pedido desproporcional" in req_100["detalhe_alerta"]


def test_rn06_aprovacao_consciente_justificativa_obrigatoria(actor_admin, actor_encarregado):
    obra, etapa, insumo = _setup_cenario(actor_admin)
    cadastros_service.configurar_previsao_insumo(actor_admin, etapa["id"], insumo["id"], "5.000")

    # Requisição com estouro de previsão (solicitado 10 > previsto 5)
    req = compras_service.criar_requisicao(actor_encarregado, obra["id"], etapa["id"], insumo["id"], "10.000")
    assert req["alerta_estouro"] == 1

    # Tenta aprovar sem justificativa ou com justificativa curta (< 10 caracteres)
    with pytest.raises(ValidationError):
        compras_service.aprovar_requisicao(actor_admin, req["id"], "10.000", justificativa="")

    with pytest.raises(ValidationError):
        compras_service.aprovar_requisicao(actor_admin, req["id"], "10.000", justificativa="curta")

    # Aprova com justificativa técnica válida (>= 10 caracteres)
    aprovada = compras_service.aprovar_requisicao(
        actor_admin, req["id"], "10.000", justificativa="Necessidade de reforço estrutural devido a alteração de projeto."
    )
    assert aprovada["status"] == "APROVADA_COMPRA"
    assert aprovada["quantidade_aprovada"] == 10.0


def test_rn07_sugestao_realocacao_interna(actor_admin, actor_encarregado):
    obra1, etapa1, insumo = _setup_cenario(actor_admin)

    # Obra 2 com saldo disponível de 15 insumos
    cliente2 = cadastros_service.criar_cliente(actor_admin, "Cliente 2", "111.222.333-00")
    obra2 = cadastros_service.criar_obra(actor_admin, cliente2["id"], "Obra Doadora 1", "End 2")
    estoque_service.registrar_ajuste_inventario(actor_admin, obra2["id"], insumo["id"], "15.000", "800.00")

    # Obra 3 com saldo disponível de 30 insumos
    cliente3 = cadastros_service.criar_cliente(actor_admin, "Cliente 3", "222.333.444-11")
    obra3 = cadastros_service.criar_obra(actor_admin, cliente3["id"], "Obra Doadora 2", "End 3")
    estoque_service.registrar_ajuste_inventario(actor_admin, obra3["id"], insumo["id"], "30.000", "800.00")

    # Cria requisição na Obra 1
    req = compras_service.criar_requisicao(actor_encarregado, obra1["id"], etapa1["id"], insumo["id"], "10.000")

    # RN07: Deve sugerir as outras obras ordenadas por maior saldo disponível
    sugestoes = compras_service.sugerir_realocacao_interna(req["id"])
    assert len(sugestoes) == 2
    # Obra 3 tem maior saldo (30), deve vir primeiro que Obra 2 (15)
    assert sugestoes[0]["obra_id"] == obra3["id"]
    assert sugestoes[0]["saldo_disponivel"] == 30.0
    assert sugestoes[1]["obra_id"] == obra2["id"]
    assert sugestoes[1]["saldo_disponivel"] == 15.0
