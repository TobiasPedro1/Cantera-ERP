"""
Suíte de Testes de Integração da Rodada 4 (RFC-04):
Operacional (Diário de Obra Simplificado).

Cobre rigorosamente os 6 casos obrigatórios da Seção 5 da RFC-04:
  1. test_consumo_baixa_estoque_e_valida_etapa_obra
  2. test_comparativo_inclui_insumo_nao_previsto
  3. test_avanco_fisico_historico_e_transicao_status
  4. test_mao_obra_snapshot_preservado_e_despesa_criada
  5. test_mao_obra_trava_limite_2_diarias_por_dia
  6. test_integracao_end_to_end_operacional_para_rn05

Além de cenários complementares de RN08, regressão com justificativa,
duplicidade `(funcionario_id, data_trabalho, etapa_id)`, RBAC (G7),
validação cruzada G4 e rollback atômico em falha financeira.
"""
from datetime import date, datetime, timedelta
from decimal import Decimal
import pytest

from repositories import obras_repo, operacional_repo
from services import (
    cadastros_service,
    comercial_service,
    compras_service,
    estoque_service,
    financeiro_service,
    operacional_service,
)
from services.exceptions import (
    AuthorizationError,
    ConflictError,
    InsufficientStockError,
    NotFoundError,
    ValidationError,
)


def _setup_ambiente_operacional(actor_admin, *, aprovar_obras: bool = True):
    """Cria cliente, fornecedor, duas obras (EM_ANDAMENTO), etapas, insumos e funcionário."""
    cli = cadastros_service.criar_cliente(
        "Incorporadora Cantera R4",
        "44.555.666/0001-77",
        "(87) 3761-1000",
        "obras@cantera.com",
        actor=actor_admin,
    )
    forn = cadastros_service.criar_fornecedor(
        "Distribuidora Agreste R4",
        "22.333.444/0001-88",
        "Materiais Gerais",
        "(87) 3762-2000",
        "contato@agrestemateriais.com",
        actor=actor_admin,
    )
    obra_a = cadastros_service.criar_obra(
        cli["id"],
        "Obra A - Residencial Horizonte",
        "Rua Horizonte, 100",
        "600000.00",
        "420000.00",
        None,
        None,
        actor=actor_admin,
    )
    obra_b = cadastros_service.criar_obra(
        cli["id"],
        "Obra B - Galpão Norte",
        "Av. Industrial, 500",
        "800000.00",
        "550000.00",
        None,
        None,
        actor=actor_admin,
    )
    if aprovar_obras:
        comercial_service.aprovar_contrato_obra(actor_admin, obra_a["id"])
        comercial_service.aprovar_contrato_obra(actor_admin, obra_b["id"])

    etapa_a1 = cadastros_service.criar_etapa_obra(
        obra_a["id"], "Fundação", 1, "50000.00", actor=actor_admin
    )
    etapa_a2 = cadastros_service.criar_etapa_obra(
        obra_a["id"], "Alvenaria", 2, "40000.00", actor=actor_admin
    )
    etapa_b1 = cadastros_service.criar_etapa_obra(
        obra_b["id"], "Terraplanagem", 1, "35000.00", actor=actor_admin
    )

    cimento = cadastros_service.criar_insumo(
        "CIM-R4", "Cimento CP-III 50kg", "Cimento", "saco", "40.00", actor=actor_admin
    )
    prego = cadastros_service.criar_insumo(
        "PRG-R4", "Prego 18x27", "Fixação", "kg", "18.50", actor=actor_admin
    )

    pedreiro = cadastros_service.criar_funcionario(
        "Marcos Pedreiro", "Pedreiro Oficial", "200.00", actor=actor_admin
    )

    return {
        "cliente": cli,
        "fornecedor": forn,
        "obra_a": obra_a,
        "obra_b": obra_b,
        "etapa_a1": etapa_a1,
        "etapa_a2": etapa_a2,
        "etapa_b1": etapa_b1,
        "cimento": cimento,
        "prego": prego,
        "pedreiro": pedreiro,
    }


def _abastecer_via_compra(
    actor_admin,
    obra_id: int,
    fornecedor_id: int,
    itens: list[dict],
    data_ref: date = date(2026, 7, 1),
) -> dict:
    pedido = compras_service.criar_pedido_compra(
        obra_id,
        fornecedor_id,
        itens,
        data_ref,
        "Abastecimento operacional para testes R4",
        actor_admin,
    )
    return compras_service.receber_pedido_compra(
        pedido["id"],
        data_ref,
        data_ref + timedelta(days=15),
        actor_admin,
    )


# ==============================================================================
# TESTES OBRIGATÓRIOS DA SEÇÃO 5 DA RFC-04
# ==============================================================================

def test_consumo_baixa_estoque_e_valida_etapa_obra(actor_admin, actor_encarregado):
    """
    RFC-04 Seção 5 (Caso 1):
    Consumo baixa saldo em `estoque_obra`, grava `SAIDA_CONSUMO` com `etapa_id`
    e rejeita etapa pertencente a outra obra (`ValidationError` - G4).
    """
    env = _setup_ambiente_operacional(actor_admin)
    obra_a = env["obra_a"]
    etapa_a1 = env["etapa_a1"]
    etapa_b1 = env["etapa_b1"]
    cimento = env["cimento"]
    forn = env["fornecedor"]

    cadastros_service.salvar_insumo_previsto(
        etapa_a1["id"], cimento["id"], Decimal("100.000"), actor=actor_admin
    )
    _abastecer_via_compra(
        actor_admin,
        obra_a["id"],
        forn["id"],
        [{"insumo_id": cimento["id"], "quantidade": Decimal("50.000"), "preco_unitario": Decimal("40.00")}],
    )

    # G4: Etapa da Obra B informada em consumo da Obra A deve falhar
    with pytest.raises(ValidationError, match="G4"):
        operacional_service.registrar_consumo_material(
            obra_a["id"],
            etapa_b1["id"],
            cimento["id"],
            Decimal("10.000"),
            "Tentativa cruzada entre obras",
            actor_encarregado,
        )

    # Consumo válido na Obra A / Etapa A1 pelo Encarregado
    mov = operacional_service.registrar_consumo_material(
        obra_a["id"],
        etapa_a1["id"],
        cimento["id"],
        Decimal("18.500"),
        "Concretagem das sapatas",
        actor_encarregado,
    )

    # Segundo consumo na Etapa A2 usando assinatura alternativa actor-first
    mov2 = operacional_service.registrar_consumo_material(
        actor_encarregado,
        obra_a["id"],
        env["etapa_a2"]["id"],
        cimento["id"],
        Decimal("1.500"),
        "Chapisco",
    )

    assert mov["tipo"] == "SAIDA_CONSUMO"
    assert mov["obra_id"] == obra_a["id"]
    assert mov["etapa_id"] == etapa_a1["id"]
    assert isinstance(mov["quantidade"], Decimal)
    assert mov["quantidade"] == Decimal("18.500")
    assert isinstance(mov["custo_unitario_snapshot"], Decimal)
    assert mov["custo_unitario_snapshot"] == Decimal("40.0000")

    comp = mov["comparativo_insumo"]
    assert comp["quantidade_prevista"] == Decimal("100.000")
    assert comp["consumo_acumulado"] == Decimal("18.500")
    assert comp["saldo_restante_obra"] == Decimal("31.500")
    assert comp["acima_previsao"] is False

    # Confirma baixa física em estoque_obra (50 - 18.5 - 1.5 = 30.0)
    estoque = estoque_service.listar_estoque_por_obra(obra_a["id"])
    assert len(estoque) == 1
    assert Decimal(str(estoque[0]["quantidade_atual"])) == Decimal("30.000")

    # Confirma filtro por etapa e listagem consolidada da obra
    consumos_etapa1 = operacional_service.listar_consumos_etapa(obra_a["id"], etapa_a1["id"])
    assert len(consumos_etapa1) == 1
    assert consumos_etapa1[0]["id"] == mov["id"]
    assert isinstance(consumos_etapa1[0]["quantidade"], Decimal)
    assert consumos_etapa1[0]["quantidade"] == Decimal("18.500")

    consumos_obra = operacional_service.listar_consumos_etapa(obra_a["id"])
    assert {c["id"] for c in consumos_obra} == {mov["id"], mov2["id"]}


def test_comparativo_inclui_insumo_nao_previsto(actor_admin, actor_encarregado):
    """
    RFC-04 Seção 5 (Caso 2):
    Consumir insumo sem linha em `etapa_insumos_previstos` deve aparecer em
    `obter_comparativo_previsto_consumido` via FULL OUTER JOIN com `quantidade_prevista=None`.
    """
    env = _setup_ambiente_operacional(actor_admin)
    obra_a = env["obra_a"]
    etapa_a1 = env["etapa_a1"]
    cimento = env["cimento"]
    prego = env["prego"]
    forn = env["fornecedor"]

    # Apenas cimento possui previsão; prego NÃO possui previsão na etapa
    cadastros_service.salvar_insumo_previsto(
        etapa_a1["id"], cimento["id"], Decimal("80.000"), actor=actor_admin
    )
    _abastecer_via_compra(
        actor_admin,
        obra_a["id"],
        forn["id"],
        [
            {"insumo_id": cimento["id"], "quantidade": Decimal("25.000"), "preco_unitario": Decimal("40.00")},
            {"insumo_id": prego["id"], "quantidade": Decimal("12.000"), "preco_unitario": Decimal("18.50")},
        ],
    )

    # Consome o insumo NÃO previsto (prego) na etapa
    mov_nao_previsto = operacional_service.registrar_consumo_material(
        obra_a["id"],
        etapa_a1["id"],
        prego["id"],
        Decimal("4.500"),
        "Uso emergencial de pregos nas fôrmas",
        actor_encarregado,
    )
    assert mov_nao_previsto["comparativo_insumo"]["quantidade_prevista"] is None
    assert mov_nao_previsto["comparativo_insumo"]["consumo_acumulado"] == Decimal("4.500")
    assert mov_nao_previsto["comparativo_insumo"]["saldo_restante_obra"] == Decimal("7.500")
    assert mov_nao_previsto["comparativo_insumo"]["acima_previsao"] is True

    comparativo = operacional_service.obter_comparativo_previsto_consumido(etapa_a1["id"])
    por_insumo = {row["insumo_id"]: row for row in comparativo}

    assert set(por_insumo.keys()) == {cimento["id"], prego["id"]}

    # Cimento previsto mas ainda sem consumo
    assert por_insumo[cimento["id"]]["quantidade_prevista"] == Decimal("80.000")
    assert por_insumo[cimento["id"]]["consumo_acumulado"] == Decimal("0.000")
    assert por_insumo[cimento["id"]]["saldo_restante_obra"] == Decimal("25.000")
    assert por_insumo[cimento["id"]]["acima_previsao"] is False

    # Prego não previsto mas consumido
    assert por_insumo[prego["id"]]["quantidade_prevista"] is None
    assert por_insumo[prego["id"]]["consumo_acumulado"] == Decimal("4.500")
    assert por_insumo[prego["id"]]["saldo_restante_obra"] == Decimal("7.500")
    assert por_insumo[prego["id"]]["acima_previsao"] is True


def test_avanco_fisico_historico_e_transicao_status(actor_admin, actor_encarregado):
    """
    RFC-04 Seção 5 (Caso 3):
    - 0% -> 40% muda status da etapa para `EM_ANDAMENTO` e grava 1 linha em `historico_avanco_etapa`.
    - Regressão sem observação (>= 5 chars) lança `ValidationError`.
    - 40% -> 100% muda status para `CONCLUIDA`.
    """
    env = _setup_ambiente_operacional(actor_admin)
    obra_a = env["obra_a"]
    etapa_a1 = env["etapa_a1"]

    assert etapa_a1["status"] == "NAO_INICIADA"

    # 0% -> 40%
    etapa_40 = operacional_service.atualizar_avanco_etapa(
        etapa_a1["id"],
        Decimal("40.00"),
        "Escavação e armação iniciadas",
        actor_encarregado,
    )
    assert etapa_40["status"] == "EM_ANDAMENTO"
    assert isinstance(etapa_40["percentual_concluido"], Decimal)
    assert etapa_40["percentual_concluido"] == Decimal("40.00")

    historico = operacional_service.listar_historico_avanco(obra_a["id"])
    assert len(historico) == 1
    assert historico[0]["percentual_anterior"] == Decimal("0.00")
    assert historico[0]["percentual_novo"] == Decimal("40.00")
    assert historico[0]["etapa_id"] == etapa_a1["id"]

    # Regressão sem observação (None ou vazia ou < 5 chars) -> ValidationError
    with pytest.raises(ValidationError):
        operacional_service.atualizar_avanco_etapa(
            etapa_a1["id"], Decimal("30.00"), None, actor_encarregado
        )
    with pytest.raises(ValidationError):
        operacional_service.atualizar_avanco_etapa(
            etapa_a1["id"], Decimal("30.00"), "1234", actor_encarregado
        )

    # 40% -> 100%
    etapa_100 = operacional_service.atualizar_avanco_etapa(
        etapa_a1["id"],
        Decimal("100.00"),
        "Fundação 100% concretada e curada",
        actor_admin,
    )
    assert etapa_100["status"] == "CONCLUIDA"
    assert etapa_100["percentual_concluido"] == Decimal("100.00")

    historico_final = operacional_service.listar_historico_avanco(obra_a["id"], etapa_a1["id"])
    assert len(historico_final) == 2
    assert historico_final[0]["percentual_anterior"] == Decimal("40.00")
    assert historico_final[0]["percentual_novo"] == Decimal("100.00")
    assert historico_final[1]["percentual_novo"] == Decimal("40.00")


def test_mao_obra_snapshot_preservado_e_despesa_criada(actor_admin, actor_encarregado):
    """
    RFC-04 Seção 5 (Caso 4):
    Aponta 1.5 diária a R$ 200 -> valor_total=300.00 e gera DESPESA
    (MAO_DE_OBRA, EXTERNO, PENDENTE). Alterar diária do funcionário para R$ 250
    posteriormente NÃO altera o apontamento nem o lançamento financeiro anterior.
    """
    env = _setup_ambiente_operacional(actor_admin)
    obra_a = env["obra_a"]
    etapa_a1 = env["etapa_a1"]
    pedreiro = env["pedreiro"]  # valor_diaria_atual = 200.00

    dt_trabalho = date(2026, 7, 10)
    apont = operacional_service.registrar_apontamento_mao_obra(
        obra_a["id"],
        etapa_a1["id"],
        pedreiro["id"],
        dt_trabalho,
        Decimal("1.50"),
        actor_encarregado,
        observacao="Assentamento de blocos de fundação",
    )

    assert isinstance(apont["qtd_diarias"], Decimal)
    assert apont["qtd_diarias"] == Decimal("1.500")
    assert isinstance(apont["valor_diaria_snapshot"], Decimal)
    assert apont["valor_diaria_snapshot"] == Decimal("200.00")
    assert isinstance(apont["valor_total"], Decimal)
    assert apont["valor_total"] == Decimal("300.00")

    lancs = financeiro_service.listar_lancamentos(obra_id=obra_a["id"], categoria="MAO_DE_OBRA")
    assert len(lancs) == 1
    assert lancs[0]["tipo"] == "DESPESA"
    assert lancs[0]["natureza"] == "EXTERNO"
    assert lancs[0]["categoria"] == "MAO_DE_OBRA"
    assert lancs[0]["status"] == "PENDENTE"
    assert lancs[0]["origem_tabela"] == "apontamentos_mao_obra"
    assert lancs[0]["origem_id"] == apont["id"]
    assert lancs[0]["data_vencimento"] == (dt_trabalho + timedelta(days=7)).isoformat()
    assert Decimal(str(lancs[0]["valor"])) == Decimal("300.00")

    # Reajuste salarial posterior do funcionário para R$ 250,00
    cadastros_service.atualizar_funcionario(
        pedreiro["id"],
        pedreiro["nome"],
        pedreiro["funcao"],
        Decimal("250.00"),
        actor=actor_admin,
    )

    # Histórico de apontamento e financeiro anteriores permanecem congelados em R$ 200 / R$ 300
    aponts_relist = operacional_service.listar_apontamentos_mao_obra(obra_id=obra_a["id"])
    assert len(aponts_relist) == 1
    assert aponts_relist[0]["valor_diaria_snapshot"] == Decimal("200.00")
    assert aponts_relist[0]["valor_total"] == Decimal("300.00")

    lancs_relist = financeiro_service.listar_lancamentos(obra_id=obra_a["id"], categoria="MAO_DE_OBRA")
    assert Decimal(str(lancs_relist[0]["valor"])) == Decimal("300.00")

    # Novo apontamento em outro dia já usa a diária nova (R$ 250,00)
    apont_dia2 = operacional_service.registrar_apontamento_mao_obra(
        obra_a["id"],
        etapa_a1["id"],
        pedreiro["id"],
        dt_trabalho + timedelta(days=1),
        Decimal("1.00"),
        actor_encarregado,
    )
    assert apont_dia2["valor_diaria_snapshot"] == Decimal("250.00")
    assert apont_dia2["valor_total"] == Decimal("250.00")


def test_mao_obra_trava_limite_2_diarias_por_dia(actor_admin, actor_encarregado):
    """
    RFC-04 Seção 5 (Caso 5):
    Apontar 1.5 diária na Etapa 1 e tentar 1.0 na Etapa 2 no mesmo dia (soma 2.5 > 2.0)
    lança `ValidationError`. Também valida que soma global entre obras distintas respeita 2.0/dia
    e permite completar exatamente até 2.0 diárias (1.5 + 0.5).
    """
    env = _setup_ambiente_operacional(actor_admin)
    obra_a = env["obra_a"]
    obra_b = env["obra_b"]
    etapa_a1 = env["etapa_a1"]
    etapa_a2 = env["etapa_a2"]
    etapa_b1 = env["etapa_b1"]
    pedreiro = env["pedreiro"]
    dia = date(2026, 7, 15)

    # Primeiro apontamento: 1.5 diária na Etapa 1
    operacional_service.registrar_apontamento_mao_obra(
        obra_a["id"],
        etapa_a1["id"],
        pedreiro["id"],
        dia,
        Decimal("1.50"),
        actor_encarregado,
    )

    # Tentativa de 1.0 diária na Etapa 2 no mesmo dia (1.5 + 1.0 = 2.5 > 2.0) -> ValidationError
    with pytest.raises(ValidationError, match="Limite diário"):
        operacional_service.registrar_apontamento_mao_obra(
            obra_a["id"],
            etapa_a2["id"],
            pedreiro["id"],
            dia,
            Decimal("1.00"),
            actor_encarregado,
        )

    # Mesmo funcionário em OUTRA obra no mesmo dia ultrapassando 2.0 também deve falhar (trava global)
    with pytest.raises(ValidationError, match="Limite diário"):
        operacional_service.registrar_apontamento_mao_obra(
            obra_b["id"],
            etapa_b1["id"],
            pedreiro["id"],
            dia,
            Decimal("0.60"),
            actor_encarregado,
        )

    # Valor exatamente no teto restante (1.5 + 0.5 = 2.00) deve ser aceito
    apont_complemento = operacional_service.registrar_apontamento_mao_obra(
        obra_a["id"],
        etapa_a2["id"],
        pedreiro["id"],
        dia,
        Decimal("0.50"),
        actor_encarregado,
    )
    assert apont_complemento["valor_total"] == Decimal("100.00")

    resumo = operacional_service.obter_resumo_mao_obra_obra(obra_a["id"])
    assert resumo["total_diarias"] == Decimal("2.000")
    assert resumo["valor_total"] == Decimal("400.00")
    assert resumo["valor_total_mao_obra"] == Decimal("400.00")


def test_integracao_end_to_end_operacional_para_rn05(actor_admin, actor_encarregado):
    """
    RFC-04 Seção 5 (Caso 6):
    Recebe compra -> aponta consumo + avanço físico via `operacional_service` ->
    chama `compras_service.analisar_requisicao` e confirma que a projeção RN05
    reflete os novos números imediatamente.
    """
    env = _setup_ambiente_operacional(actor_admin)
    obra_a = env["obra_a"]
    etapa_a1 = env["etapa_a1"]
    cimento = env["cimento"]
    forn = env["fornecedor"]

    # Previsto: 100 sacos. Entrada por compra recebida: 50 sacos.
    cadastros_service.salvar_insumo_previsto(
        etapa_a1["id"], cimento["id"], Decimal("100.000"), actor=actor_admin
    )
    _abastecer_via_compra(
        actor_admin,
        obra_a["id"],
        forn["id"],
        [{"insumo_id": cimento["id"], "quantidade": Decimal("50.000"), "preco_unitario": Decimal("40.00")}],
    )

    # Passo 1: Consome 20 sacos (saldo cai para 30) e avança etapa para 40% (3-arg sem observação)
    # Projeção RN05 restante: Q_cons * (100 - 40) / 40 = 20 * 1.5 = 30.000
    # Limite seguro 110% = 33.000 -> pedir 3 sacos (30 + 3 = 33 <= 33) NÃO gera alerta!
    operacional_service.registrar_consumo_material(
        obra_a["id"],
        etapa_a1["id"],
        cimento["id"],
        Decimal("20.000"),
        "Primeira fase da fundação",
        actor_encarregado,
    )
    operacional_service.atualizar_avanco_etapa(
        etapa_a1["id"],
        Decimal("40.00"),
        actor_encarregado,
    )

    diag_inicial = compras_service.analisar_requisicao(
        obra_a["id"], etapa_a1["id"], cimento["id"], Decimal("3.000")
    )
    assert diag_inicial["quantidade_consumida"] == Decimal("20.000")
    assert diag_inicial["saldo_atual_obra"] == Decimal("30.000")
    assert diag_inicial["percentual_etapa"] == Decimal("40.00")
    assert diag_inicial["projecao_restante_rn05"] == Decimal("30.000")
    assert diag_inicial["alerta_desproporcional"] is False
    assert diag_inicial["alerta_estouro"] is False

    # Passo 2: Consome +10 sacos (Q_cons=30, saldo=20) e avança para 80%
    # Nova projeção RN05 restante: 30 * (20 / 80) = 7.500 (limite 110% = 8.250)
    operacional_service.registrar_consumo_material(
        obra_a["id"],
        etapa_a1["id"],
        cimento["id"],
        Decimal("10.000"),
        "Segunda concretagem",
        actor_encarregado,
    )
    operacional_service.atualizar_avanco_etapa(
        etapa_a1["id"],
        Decimal("80.00"),
        "80% da fundação concluída",
        actor_encarregado,
    )

    diag_atualizado = compras_service.analisar_requisicao(
        obra_a["id"], etapa_a1["id"], cimento["id"], Decimal("10.000")
    )
    assert diag_atualizado["quantidade_consumida"] == Decimal("30.000")
    assert diag_atualizado["saldo_atual_obra"] == Decimal("20.000")
    assert diag_atualizado["percentual_etapa"] == Decimal("80.00")
    assert diag_atualizado["projecao_restante_rn05"] == Decimal("7.500")
    assert diag_atualizado["alerta_desproporcional"] is True
    assert diag_atualizado["alerta_estouro"] is True


# ==============================================================================
# TESTES COMPLEMENTARES (RN08, REGRESSÃO, DUPLICIDADE, RBAC G7 E ROLLBACK)
# ==============================================================================

def test_consumo_rejeita_estoque_insuficiente_e_obra_nao_em_andamento(actor_admin, actor_encarregado):
    env = _setup_ambiente_operacional(actor_admin, aprovar_obras=False)
    obra_orc = env["obra_a"]
    etapa_orc = env["etapa_a1"]
    cimento = env["cimento"]

    # Obra em ORCAMENTO não permite consumo na API RFC-04
    with pytest.raises(ValidationError, match="EM_ANDAMENTO"):
        operacional_service.registrar_consumo_material(
            obra_orc["id"],
            etapa_orc["id"],
            cimento["id"],
            Decimal("1.000"),
            None,
            actor_encarregado,
        )

    # Aprova obra e dá entrada de 10 sacos; tentar consumir 12 -> InsufficientStockError (RN08)
    comercial_service.aprovar_contrato_obra(actor_admin, obra_orc["id"])
    _abastecer_via_compra(
        actor_admin,
        obra_orc["id"],
        env["fornecedor"]["id"],
        [{"insumo_id": cimento["id"], "quantidade": Decimal("10.000"), "preco_unitario": Decimal("40.00")}],
    )

    with pytest.raises(InsufficientStockError):
        operacional_service.registrar_consumo_material(
            obra_orc["id"],
            etapa_orc["id"],
            cimento["id"],
            Decimal("12.000"),
            "Tentativa acima do saldo",
            actor_encarregado,
        )

    # Saldo preservado intacto em 10.000
    estoque = estoque_service.listar_estoque_por_obra(obra_orc["id"])
    assert Decimal(str(estoque[0]["quantidade_atual"])) == Decimal("10.000")

    # G4 também rejeita listar_consumos_etapa com etapa de outra obra
    with pytest.raises(ValidationError, match="G4"):
        operacional_service.listar_consumos_etapa(obra_orc["id"], env["etapa_b1"]["id"])


def test_avanco_regressao_com_justificativa_e_obra_nao_iniciada(actor_admin, actor_encarregado):
    env = _setup_ambiente_operacional(actor_admin, aprovar_obras=False)
    obra_a = env["obra_a"]
    etapa_a1 = env["etapa_a1"]

    # Obra em ORCAMENTO rejeitada pela nova interface estrita
    with pytest.raises(ValidationError, match="EM_ANDAMENTO"):
        operacional_service.atualizar_avanco_etapa(
            etapa_a1["id"], Decimal("10.00"), "Teste", actor_encarregado
        )

    comercial_service.aprovar_contrato_obra(actor_admin, obra_a["id"])

    # Avança para 40%, depois regride com justificativa válida para 20% e para 0%
    operacional_service.atualizar_avanco_etapa(
        etapa_a1["id"], Decimal("40.00"), "Concretagem parcial", actor_encarregado
    )
    with pytest.raises(ValidationError):
        operacional_service.atualizar_avanco_etapa(
            etapa_a1["id"], Decimal("40.00"), "Mesmo percentual", actor_encarregado
        )

    etapa_20 = operacional_service.atualizar_avanco_etapa(
        etapa_a1["id"], Decimal("20.00"), "Demolição de viga fora de prumo", actor_admin
    )
    assert etapa_20["status"] == "EM_ANDAMENTO"
    assert etapa_20["percentual_concluido"] == Decimal("20.00")

    etapa_0 = operacional_service.atualizar_avanco_etapa(
        etapa_a1["id"], Decimal("0.00"), "Reabertura total da etapa", actor_admin
    )
    assert etapa_0["status"] == "NAO_INICIADA"
    assert etapa_0["percentual_concluido"] == Decimal("0.00")

    hist = operacional_service.listar_historico_avanco(obra_a["id"], etapa_a1["id"])
    assert len(hist) == 3
    assert hist[0]["percentual_novo"] == Decimal("0.00")
    assert hist[1]["percentual_novo"] == Decimal("20.00")
    assert hist[2]["percentual_novo"] == Decimal("40.00")


def test_mao_obra_duplicidade_vencimento_inativo_e_filtros(actor_admin, actor_encarregado):
    env = _setup_ambiente_operacional(actor_admin)
    obra_a = env["obra_a"]
    etapa_a1 = env["etapa_a1"]
    pedreiro = env["pedreiro"]

    # Validações de faixa e data
    with pytest.raises(ValidationError):
        operacional_service.registrar_apontamento_mao_obra(
            obra_a["id"], etapa_a1["id"], pedreiro["id"], date(2026, 7, 20), Decimal("0.00"), actor_encarregado
        )
    with pytest.raises(ValidationError):
        operacional_service.registrar_apontamento_mao_obra(
            obra_a["id"], etapa_a1["id"], pedreiro["id"], date(2026, 7, 20), Decimal("2.50"), actor_encarregado
        )
    with pytest.raises(ValidationError):
        operacional_service.registrar_apontamento_mao_obra(
            obra_a["id"],
            etapa_a1["id"],
            pedreiro["id"],
            date(2026, 7, 20),
            Decimal("1.00"),
            actor_encarregado,
            data_vencimento=date(2026, 7, 19),
        )

    # Registro válido no dia 20
    operacional_service.registrar_apontamento_mao_obra(
        obra_a["id"],
        etapa_a1["id"],
        pedreiro["id"],
        date(2026, 7, 20),
        Decimal("1.00"),
        actor_encarregado,
    )

    # Duplicidade no mesmo (funcionario_id, data_trabalho, etapa_id) -> ConflictError
    with pytest.raises(ConflictError):
        operacional_service.registrar_apontamento_mao_obra(
            obra_a["id"],
            etapa_a1["id"],
            pedreiro["id"],
            date(2026, 7, 20),
            Decimal("0.50"),
            actor_encarregado,
        )

    # Registro em outro dia funciona normalmente (testando também chamada actor-first)
    operacional_service.registrar_apontamento_mao_obra(
        actor_encarregado,
        obra_a["id"],
        etapa_a1["id"],
        pedreiro["id"],
        date(2026, 7, 22),
        Decimal("2.00"),
    )

    filtrados = operacional_service.listar_apontamentos_mao_obra(
        obra_id=obra_a["id"], data_inicio=date(2026, 7, 21), data_fim=date(2026, 7, 25)
    )
    assert len(filtrados) == 1
    assert filtrados[0]["qtd_diarias"] == Decimal("2.000")

    todos = operacional_service.listar_apontamentos_mao_obra()
    assert len(todos) == 2

    with pytest.raises(ValidationError):
        operacional_service.listar_apontamentos_mao_obra(
            obra_id=obra_a["id"], data_inicio=date(2026, 7, 25), data_fim=date(2026, 7, 21)
        )

    # Funcionário inativo deve ser rejeitado
    cadastros_service.definir_status_funcionario(pedreiro["id"], False, actor=actor_admin)
    with pytest.raises(ValidationError, match="inativo"):
        operacional_service.registrar_apontamento_mao_obra(
            obra_a["id"],
            etapa_a1["id"],
            pedreiro["id"],
            date(2026, 7, 25),
            Decimal("1.00"),
            actor_encarregado,
        )


def test_rbac_e_rollback_atomico_operacional(monkeypatch, actor_admin, actor_financeiro, actor_encarregado):
    env = _setup_ambiente_operacional(actor_admin)
    obra_a = env["obra_a"]
    etapa_a1 = env["etapa_a1"]
    cimento = env["cimento"]
    pedreiro = env["pedreiro"]

    # G7: FINANCEIRO e atores inválidos não podem apontar consumo, avanço nem mão de obra
    for ator_invalido in (actor_financeiro, {}, "admin"):
        with pytest.raises(AuthorizationError):
            operacional_service.registrar_consumo_material(
                obra_a["id"], etapa_a1["id"], cimento["id"], Decimal("1.000"), None, ator_invalido
            )
        with pytest.raises(AuthorizationError):
            operacional_service.atualizar_avanco_etapa(
                etapa_a1["id"], Decimal("10.00"), "Tentativa", ator_invalido
            )
        with pytest.raises(AuthorizationError):
            operacional_service.registrar_apontamento_mao_obra(
                obra_a["id"],
                etapa_a1["id"],
                pedreiro["id"],
                date(2026, 7, 30),
                Decimal("1.00"),
                ator_invalido,
            )

    # NotFoundError em etapas/obras inexistentes
    with pytest.raises(NotFoundError):
        operacional_service.obter_comparativo_previsto_consumido(999999)
    with pytest.raises(NotFoundError):
        operacional_service.obter_resumo_mao_obra_obra(999999)

    # Atomicidade: falha simulada ao criar lançamento financeiro deve reverter o apontamento
    def _boom(*args, **kwargs):
        raise RuntimeError("Falha simulada no motor financeiro")

    monkeypatch.setattr(financeiro_service, "criar_lancamento_tx", _boom)

    with pytest.raises(RuntimeError, match="Falha simulada"):
        operacional_service.registrar_apontamento_mao_obra(
            obra_a["id"],
            etapa_a1["id"],
            pedreiro["id"],
            date(2026, 7, 30),
            Decimal("1.00"),
            actor_encarregado,
        )

    assert operacional_service.listar_apontamentos_mao_obra(obra_id=obra_a["id"]) == []
    assert financeiro_service.listar_lancamentos(obra_id=obra_a["id"], categoria="MAO_DE_OBRA") == []


def test_auditoria_locks_concorrencia_resumo_nulos_e_rollbacks(monkeypatch, actor_admin, actor_encarregado):
    """
    Auditoria Staff (Concorrência, G1, G4, Null-safety e Atomicidade):
    - `obter_resumo_mao_obra_obra` em obra vazia e quando repo retorna None -> Decimal("0.000") / Decimal("0.00").
    - `obter_comparativo_previsto_consumido` sem nenhuma previsão cadastrada traz item consumido via FULL OUTER JOIN.
    - Lock `FOR UPDATE` em `funcionarios` é adquirido antes da soma de diárias e inserção do apontamento.
    - Lock `FOR UPDATE` em `etapas_obra` é adquirido antes de atualizar percentual e gravar histórico.
    - G4, status de obra e rollback atômico em avanço físico e consumo de material.
    """
    env = _setup_ambiente_operacional(actor_admin, aprovar_obras=False)
    obra_a = env["obra_a"]
    obra_b = env["obra_b"]
    etapa_a1 = env["etapa_a1"]
    etapa_b1 = env["etapa_b1"]
    cimento = env["cimento"]
    pedreiro = env["pedreiro"]

    # Obra em ORCAMENTO não permite apontamento na API RFC-04
    with pytest.raises(ValidationError, match="EM_ANDAMENTO"):
        operacional_service.registrar_apontamento_mao_obra(
            obra_a["id"], etapa_a1["id"], pedreiro["id"], date(2026, 8, 1), Decimal("1.00"), actor_encarregado
        )

    comercial_service.aprovar_contrato_obra(actor_admin, obra_a["id"])
    comercial_service.aprovar_contrato_obra(actor_admin, obra_b["id"])

    # Resumo em obra sem apontamentos -> Decimal("0.000") e Decimal("0.00")
    resumo_vazio = operacional_service.obter_resumo_mao_obra_obra(obra_a["id"])
    assert isinstance(resumo_vazio["total_diarias"], Decimal)
    assert isinstance(resumo_vazio["valor_total"], Decimal)
    assert resumo_vazio["total_diarias"] == Decimal("0.000")
    assert resumo_vazio["valor_total"] == Decimal("0.00")
    assert resumo_vazio["valor_total_mao_obra"] == Decimal("0.00")

    # Resumo resiliente quando repo retorna None nos agregados
    with monkeypatch.context() as mp:
        mp.setattr(
            operacional_repo,
            "obter_resumo_mao_obra_obra",
            lambda cur, oid: {"total_diarias": None, "valor_total": None},
        )
        resumo_nulo = operacional_service.obter_resumo_mao_obra_obra(obra_a["id"])
        assert resumo_nulo["total_diarias"] == Decimal("0.000")
        assert resumo_nulo["valor_total"] == Decimal("0.00")

    # G4 em registrar_apontamento_mao_obra (etapa da Obra B na Obra A)
    with pytest.raises(ValidationError, match="G4"):
        operacional_service.registrar_apontamento_mao_obra(
            obra_a["id"], etapa_b1["id"], pedreiro["id"], date(2026, 8, 1), Decimal("1.00"), actor_encarregado
        )

    # Actor com id em branco deve falhar
    with pytest.raises(ValidationError):
        operacional_service.atualizar_avanco_etapa(
            etapa_a1["id"], Decimal("10.00"), "Teste", {"id": "   ", "perfil": "ENGENHEIRO_ADMIN"}
        )

    # Normalização de datetime em _normalize_date_param
    assert operacional_repo._normalize_date_param(datetime(2026, 8, 2, 14, 30)) == "2026-08-02"

    # Ordem determinística de lock em registrar_apontamento_mao_obra (FOR UPDATE antes de somar/inserir)
    eventos_mao_obra: list[tuple[str, int]] = []
    orig_lock_func = operacional_repo.buscar_funcionario_com_lock
    orig_dup = operacional_repo.buscar_apontamento_duplicado
    orig_soma = operacional_repo.somar_diarias_funcionario_data
    orig_ins_ap = operacional_repo.inserir_apontamento

    def _spy_lock_func(cur, fid):
        eventos_mao_obra.append(("lock_funcionario", id(cur)))
        return orig_lock_func(cur, fid)

    def _spy_dup(cur, fid, dt, eid):
        eventos_mao_obra.append(("check_duplicado", id(cur)))
        return orig_dup(cur, fid, dt, eid)

    def _spy_soma(cur, fid, dt):
        eventos_mao_obra.append(("somar_diarias", id(cur)))
        return orig_soma(cur, fid, dt)

    def _spy_ins_ap(cur, *args, **kwargs):
        eventos_mao_obra.append(("inserir_apontamento", id(cur)))
        return orig_ins_ap(cur, *args, **kwargs)

    with monkeypatch.context() as mp:
        mp.setattr(operacional_repo, "buscar_funcionario_com_lock", _spy_lock_func)
        mp.setattr(operacional_repo, "buscar_apontamento_duplicado", _spy_dup)
        mp.setattr(operacional_repo, "somar_diarias_funcionario_data", _spy_soma)
        mp.setattr(operacional_repo, "inserir_apontamento", _spy_ins_ap)

        operacional_service.registrar_apontamento_mao_obra(
            obra_a["id"],
            etapa_a1["id"],
            pedreiro["id"],
            datetime(2026, 8, 2, 9, 0),
            Decimal("1.00"),
            actor_encarregado,
        )

    assert [ev[0] for ev in eventos_mao_obra] == [
        "lock_funcionario",
        "check_duplicado",
        "somar_diarias",
        "inserir_apontamento",
    ]
    # Mesmo cursor transacional compartilhado em todas as etapas
    assert len({ev[1] for ev in eventos_mao_obra}) == 1

    # Ordem determinística de lock em atualizar_avanco_etapa (FOR UPDATE antes de atualizar e gravar histórico)
    eventos_avanco: list[tuple[str, int]] = []
    orig_lock_etapa = obras_repo.buscar_etapa_com_lock
    orig_upd_etapa = obras_repo.atualizar_percentual_etapa
    orig_ins_hist = operacional_repo.inserir_historico_avanco

    def _spy_lock_etapa(cur, eid):
        eventos_avanco.append(("lock_etapa", id(cur)))
        return orig_lock_etapa(cur, eid)

    def _spy_upd_etapa(cur, eid, pct, st):
        eventos_avanco.append(("update_etapa", id(cur)))
        return orig_upd_etapa(cur, eid, pct, st)

    def _spy_ins_hist(cur, *args, **kwargs):
        eventos_avanco.append(("inserir_historico", id(cur)))
        return orig_ins_hist(cur, *args, **kwargs)

    with monkeypatch.context() as mp:
        mp.setattr(obras_repo, "buscar_etapa_com_lock", _spy_lock_etapa)
        mp.setattr(obras_repo, "atualizar_percentual_etapa", _spy_upd_etapa)
        mp.setattr(operacional_repo, "inserir_historico_avanco", _spy_ins_hist)

        operacional_service.atualizar_avanco_etapa(
            etapa_a1["id"], Decimal("25.00"), "Avanço inicial", actor_encarregado
        )

    assert [ev[0] for ev in eventos_avanco] == [
        "lock_etapa",
        "update_etapa",
        "inserir_historico",
    ]
    assert len({ev[1] for ev in eventos_avanco}) == 1

    # Rollback atômico em atualizar_avanco_etapa se falhar inserção do histórico
    with monkeypatch.context() as mp:
        mp.setattr(
            operacional_repo,
            "inserir_historico_avanco",
            lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("Falha simulada histórico")),
        )
        with pytest.raises(RuntimeError, match="Falha simulada histórico"):
            operacional_service.atualizar_avanco_etapa(
                etapa_a1["id"], Decimal("75.00"), "Avanço abortado", actor_encarregado
            )

    # Percentual e status permanecem em 25.00 / EM_ANDAMENTO
    etapa_atual = operacional_service.atualizar_avanco_etapa(
        etapa_a1["id"], Decimal("30.00"), "Prosseguindo após rollback", actor_encarregado
    )
    assert etapa_atual["percentual_concluido"] == Decimal("30.00")
    hist_a1 = operacional_service.listar_historico_avanco(obra_a["id"], etapa_a1["id"])
    assert len(hist_a1) == 2
    assert hist_a1[0]["percentual_anterior"] == Decimal("25.00")

    # Comparativo com zero previsões cadastradas + consumo fora da previsão (FULL OUTER JOIN) + rollback de consumo
    _abastecer_via_compra(
        actor_admin,
        obra_a["id"],
        env["fornecedor"]["id"],
        [{"insumo_id": cimento["id"], "quantidade": Decimal("10.000"), "preco_unitario": Decimal("40.00")}],
    )
    operacional_service.registrar_consumo_material(
        obra_a["id"], etapa_a1["id"], cimento["id"], Decimal("3.000"), "Consumo sem previsão", actor_encarregado
    )
    comp_sem_prev = operacional_service.obter_comparativo_previsto_consumido(etapa_a1["id"])
    assert len(comp_sem_prev) == 1
    assert comp_sem_prev[0]["quantidade_prevista"] is None
    assert comp_sem_prev[0]["consumo_acumulado"] == Decimal("3.000")
    assert comp_sem_prev[0]["saldo_restante_obra"] == Decimal("7.000")
    assert comp_sem_prev[0]["acima_previsao"] is True

    with monkeypatch.context() as mp:
        mp.setattr(
            operacional_repo,
            "obter_comparativo_previsto_consumido",
            lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("Falha simulada comparativo")),
        )
        with pytest.raises(RuntimeError, match="Falha simulada comparativo"):
            operacional_service.registrar_consumo_material(
                obra_a["id"], etapa_a1["id"], cimento["id"], Decimal("2.000"), "Deve reverter", actor_encarregado
            )

    estoque_pos = estoque_service.listar_estoque_por_obra(obra_a["id"])
    assert Decimal(str(estoque_pos[0]["quantidade_atual"])) == Decimal("7.000")
