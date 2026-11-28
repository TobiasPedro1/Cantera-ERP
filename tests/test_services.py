"""
Teste de Integração End-to-End do Ciclo Completo do Cantera ERP.
Executa todo o ciclo de vida operacional, comercial, estoque, suprimentos e financeiro
cobrindo as 16 Regras de Negócio (RN01 a RN16) de ponta a ponta.
"""
from decimal import Decimal
import pytest

from services import (
    auth_service,
    bi_service,
    cadastros_service,
    comercial_service,
    compras_service,
    estoque_service,
    financeiro_service,
    operacional_service,
)
from services.exceptions import EstoqueInsuficienteError, ValidationError


def test_full_lifecycle_rn01_to_rn16(actor_admin, actor_encarregado, actor_financeiro):
    # -------------------------------------------------------------------------
    # 1. CADASTROS BASE (RN01, RN03)
    # -------------------------------------------------------------------------
    cliente = cadastros_service.criar_cliente(
        actor_admin, "Incorporadora Horizonte", "10.200.300/0001-40", "(87) 3761-0000", "contato@horizonte.com"
    )
    fornecedor = cadastros_service.criar_fornecedor(
        actor_admin, "Comercial de Cimento do Agreste", "20.300.400/0001-50", "Cimento e Argamassas", "(87) 3762-0000"
    )
    insumo_cimento = cadastros_service.criar_insumo(
        actor_admin, "CIM-CP4", "Cimento CP-IV 50kg", "Cimento", "saco", "38.00"
    )
    funcionario_pedreiro = cadastros_service.criar_funcionario(
        actor_admin, "Sebastião Ferreira", "Pedreiro Especialista", "175.00"
    )

    # -------------------------------------------------------------------------
    # 2. OBRAS E PLANEJAMENTO
    # -------------------------------------------------------------------------
    # Obra 1 (Principal) nasce em ORCAMENTO
    obra1 = cadastros_service.criar_obra(
        actor_admin, cliente["id"], "Edifício Solar do Parque", "Av. Rui Barbosa, 500",
        valor_contrato="800000.00", orcamento_custo_previsto="550000.00"
    )
    assert obra1["status"] == "ORCAMENTO"

    # Obra 2 (Doadora de sobras para RN07 / RN11)
    obra2 = cadastros_service.criar_obra(
        actor_admin, cliente["id"], "Residencial Jardins das Flores", "Rua das Flores, 200",
        valor_contrato="600000.00", orcamento_custo_previsto="400000.00"
    )

    # Etapa da Obra 1
    etapa_fundacao = cadastros_service.criar_etapa(
        actor_admin, obra1["id"], "Fundação e Baldrame", ordem=1, custo_mao_obra_previsto="60000.00"
    )
    assert etapa_fundacao["status"] == "NAO_INICIADA"

    # Previsão da etapa: 200 sacos de cimento
    cadastros_service.configurar_previsao_insumo(
        actor_admin, etapa_fundacao["id"], insumo_cimento["id"], "200.000"
    )

    # -------------------------------------------------------------------------
    # 3. COMPRAS, PREVENÇÃO DE DESPERDÍCIO E ALERTA (RN04, RN05, RN06, RN07)
    # -------------------------------------------------------------------------
    # Simula saldo prévio na Obra 2 para verificar sugestão de sobras (RN07)
    estoque_service.registrar_ajuste_inventario(
        actor_admin, obra2["id"], insumo_cimento["id"], "80.000", "36.00"
    )

    # Encarregado solicita 250 sacos de cimento (previsão era 200) -> RN04 estouro de previsão
    req_cimento = compras_service.criar_requisicao(
        actor_encarregado, obra1["id"], etapa_fundacao["id"], insumo_cimento["id"], "250.000"
    )
    assert req_cimento["alerta_estouro"] == 1
    assert "RN04: Estouro de previsão" in req_cimento["detalhe_alerta"]

    # RN07: Engenheiro consulta obras com sobras do insumo
    sobras = compras_service.sugerir_realocacao_interna(req_cimento["id"])
    assert len(sobras) == 1
    assert sobras[0]["obra_id"] == obra2["id"]
    assert sobras[0]["saldo_disponivel"] == 80.0

    # RN06: Engenheiro aprova com justificativa técnica obrigatória
    req_aprovada = compras_service.aprovar_requisicao(
        actor_admin,
        req_cimento["id"],
        quantidade_aprovada="200.000",
        justificativa="Aprovado limite de 200 sacos conforme solo rochoso encontrado na escavação.",
    )
    assert req_aprovada["status"] == "APROVADA_COMPRA"

    # -------------------------------------------------------------------------
    # 4. PEDIDO DE COMPRA E RECEBIMENTO ATÔMICO (RN09, RN10, RFC-00 G5/G8)
    # -------------------------------------------------------------------------
    itens_compra = [
        {"insumo_id": insumo_cimento["id"], "quantidade": "200.000", "preco_unitario": "37.50"}
    ]
    pedido = compras_service.criar_pedido_compra(
        actor_admin, obra1["id"], fornecedor["id"], itens_compra, requisicao_id=req_aprovada["id"]
    )
    assert pedido["valor_total"] == 7500.0  # 200 * 37.50

    # RN10: Recebimento atômico do pedido
    pedido_recebido = estoque_service.receber_pedido_compra(actor_admin, pedido["id"])
    assert pedido_recebido["status"] == "RECEBIDO"

    # Estoque Obra 1 possui 200 sacos a R$ 37.50 (RN09)
    estoque_o1 = estoque_service.consultar_posicao_estoque(obra1["id"])
    assert estoque_o1[0]["quantidade_atual"] == 200.0
    assert estoque_o1[0]["custo_medio_unitario"] == 37.5

    # -------------------------------------------------------------------------
    # 5. TRANSFERÊNCIA ENTRE OBRAS COM COMPENSAÇÃO INTERNA (RN11, RN08)
    # -------------------------------------------------------------------------
    # Transfere 50 sacos da Obra 2 (custo R$ 36,00) para a Obra 1
    transf = estoque_service.transferir_entre_obras(
        actor_admin,
        obra_origem_id=obra2["id"],
        obra_destino_id=obra1["id"],
        insumo_id=insumo_cimento["id"],
        quantidade="50.000",
        observacao="Transferência para suprir início das estacas",
    )
    assert transf["status"] == "CONCLUIDA"
    assert transf["valor_total"] == 1800.0  # 50 * 36.00

    # Estoque Obra 2: 80 - 50 = 30
    assert estoque_service.consultar_posicao_estoque(obra2["id"])[0]["quantidade_atual"] == 30.0

    # Estoque Obra 1: 200 sacos @ 37.50 + 50 sacos @ 36.00:
    # C_novo = (7500 + 1800) / 250 = 9300 / 250 = 37.2000 (RN09)
    pos_o1_apos_transf = estoque_service.consultar_posicao_estoque(obra1["id"])[0]
    assert pos_o1_apos_transf["quantidade_atual"] == 250.0
    assert pos_o1_apos_transf["custo_medio_unitario"] == 37.2

    # -------------------------------------------------------------------------
    # 6. OPERACIONAL: CONSUMO, AVANÇO FÍSICO E MÃO DE OBRA (RN12, RN13)
    # -------------------------------------------------------------------------
    # Consumo de 120 sacos na etapa de Fundação
    mov_cons = estoque_service.registrar_saida_consumo(
        actor_encarregado, obra1["id"], etapa_fundacao["id"], insumo_cimento["id"], "120.000"
    )
    assert mov_cons["tipo"] == "SAIDA_CONSUMO"
    assert estoque_service.consultar_posicao_estoque(obra1["id"])[0]["quantidade_atual"] == 130.0

    # RN12: Atualiza avanço físico da fundação para 60%
    etapa_avanco = operacional_service.atualizar_avanco_fisico_etapa(
        actor_encarregado, etapa_fundacao["id"], "60.00", observacao="Estacas e vigas concretadas"
    )
    assert etapa_avanco["percentual_concluido"] == 60.0
    assert etapa_avanco["status"] == "EM_ANDAMENTO"

    # RN13: Apontamento de 4 diárias de pedreiro (4 * 175 = R$ 700,00)
    apontamento = operacional_service.apontar_mao_de_obra(
        actor_encarregado, obra1["id"], etapa_fundacao["id"], funcionario_pedreiro["id"], "4.00"
    )
    assert apontamento["valor_total"] == 700.0

    # -------------------------------------------------------------------------
    # 7. COMERCIAL E FATURAMENTO DE MEDIÇÃO (RN14)
    # -------------------------------------------------------------------------
    # Aprova contrato da Obra 1
    comercial_service.aprovar_contrato_obra(actor_admin, obra1["id"])

    # Emite e fatura medição 1: R$ 200.000,00 (25% do contrato)
    med1 = comercial_service.emitir_medicao(
        actor_admin, obra1["id"], "Medição 01 - Fundação Concluída", "25.00", "200000.00", "2026-03-01", "2026-03-15"
    )
    comercial_service.aprovar_medicao(actor_admin, med1["id"])
    med1_faturada = comercial_service.faturar_medicao(actor_admin, med1["id"])
    assert med1_faturada["status"] == "FATURADA"

    # -------------------------------------------------------------------------
    # 8. SEGREGAÇÃO CONTÁBIL E LIQUIDAÇÃO (RN15, RN16)
    # -------------------------------------------------------------------------
    # RN15: Centro de Custo da Obra 1:
    # Receita Medição = 200.000,00
    # Despesa Compra = 7.500,00
    # Despesa Mão de Obra = 700,00
    # Débito Transferência = 1.800,00 (recebeu material da Obra 2)
    # Crédito Transferência = 0,00
    # Custo Líquido = 7.500 + 700 + 1.800 = 10.000,00
    # Resultado Líquido Obra 1 = 200.000 - 10.000 = +190.000,00
    res_obra1 = financeiro_service.obter_resultado_centro_custo_obra(obra1["id"])
    assert res_obra1["total_receitas"] == 200000.0
    assert res_obra1["total_despesas"] == 8200.0  # 7500 + 700
    assert res_obra1["debitos_transferencia"] == 1800.0
    assert res_obra1["resultado_liquido"] == 190000.0

    # RN15: Consolidado da Empresa (Zero efeito de transferências internas! Apenas EXTERNO):
    # Receita Externa = 200.000,00
    # Despesas Externas = 7.500 + 700 = 8.200,00
    # Resultado Consolidado Empresa = 200.000 - 8.200 = +191.800,00
    consolidado = financeiro_service.obter_resultado_consolidado_empresa()
    assert consolidado["total_receitas_externas"] == 200000.0
    assert consolidado["total_despesas_externas"] == 8200.0
    assert consolidado["resultado_consolidado"] == 191800.0

    # RN16: Baixa/Liquidação dos títulos pendentes
    titulos = financeiro_service.listar_lancamentos(obra_id=obra1["id"], status="PENDENTE")
    assert len(titulos) == 3  # Compra (7500), Mão de Obra (700), Medição (200000)

    for tit in titulos:
        financeiro_service.liquidar_titulo(actor_financeiro, tit["id"], data_pagamento="2026-03-20")

    # Confirma que todos foram liquidados
    titulos_restantes = financeiro_service.listar_lancamentos(obra_id=obra1["id"], status="PENDENTE")
    assert len(titulos_restantes) == 0

    # -------------------------------------------------------------------------
    # 9. CONSULTAS ANALÍTICAS DO BI (2ª VA)
    # -------------------------------------------------------------------------
    kpi_transf = bi_service.obter_economia_transferencias()
    assert kpi_transf["total_transferencias"] >= 1
    assert kpi_transf["total_economizado"] == 1800.0

    desvios = bi_service.obter_desvios_consumo_etapas(obra1["id"])
    assert len(desvios) >= 1
    assert desvios[0]["quantidade_consumida"] == 120.0
