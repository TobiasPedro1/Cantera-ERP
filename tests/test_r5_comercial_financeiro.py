"""
Suíte de Testes de Integração da Rodada 5 (RFC-05):
Comercial (Contratos e Medições) & Consolidação Financeira (RN14, RN15, RN16).

Cobre rigorosamente os 6 casos obrigatórios da Seção 6 da RFC-05:
  1. test_ciclo_comercial_obra_orcamento_para_andamento
  2. test_medicoes_teto_100_porcento_e_sequencial
  3. test_faturamento_gera_conta_receber_idempotente
  4. test_cancelar_medicao_faturada_pendente_vs_liquidada
  5. test_prova_matematica_rn15_segregacao_interna
  6. test_comprovante_medicao_contem_dados_essenciais

Além de testes complementares de trava de cancelamento de obra, RBAC (G7),
fluxo mensal (COMPETENCIA vs CAIXA), listagens consolidadas e rollback atômico.
"""
from datetime import date, datetime, timedelta
from decimal import Decimal
import pytest

from repositories import comercial_repo, financeiro_repo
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
    NotFoundError,
    ValidationError,
)


def _setup_cenario_comercial(actor_admin):
    cliente = cadastros_service.criar_cliente(
        "Construtora Horizonte S/A",
        "12.345.678/0001-90",
        "(87) 3761-1000",
        "comercial@horizonte.com",
        actor=actor_admin,
    )
    fornecedor = cadastros_service.criar_fornecedor(
        "Atacadão dos Materiais Ltda",
        "98.765.432/0001-10",
        "Materiais Básicos",
        "(87) 3762-2000",
        "vendas@atacadao.com",
        actor=actor_admin,
    )
    obra_a = cadastros_service.criar_obra(
        cliente["id"],
        "Obra Alpha - Residencial Parque",
        "Av. Central, 100",
        "0.00",
        "70000.00",
        None,
        None,
        actor=actor_admin,
    )
    obra_b = cadastros_service.criar_obra(
        cliente["id"],
        "Obra Beta - Centro Empresarial",
        "Rua das Flores, 250",
        "200000.00",
        "140000.00",
        None,
        None,
        actor=actor_admin,
    )
    return {
        "cliente": cliente,
        "fornecedor": fornecedor,
        "obra_a": obra_a,
        "obra_b": obra_b,
    }


# ==============================================================================
# CASOS OBRIGATÓRIOS DA SEÇÃO 6 DA RFC-05
# ==============================================================================

def test_ciclo_comercial_obra_orcamento_para_andamento(actor_admin):
    """
    RFC-05 Seção 6 (Caso 1):
    - Aprovar orçamento sem valor_contrato > 0 falha (ValidationError).
    - Aprovar sem data_inicio ou com data_previsao_fim < data_inicio falha.
    - Aprovação válida muda obra para EM_ANDAMENTO e atualiza contrato/datas.
    - Matriz de transição: PAUSADA <-> EM_ANDAMENTO -> CONCLUIDA (terminal).
    """
    env = _setup_cenario_comercial(actor_admin)
    obra = env["obra_a"]
    assert obra["status"] == "ORCAMENTO"

    # Sem valor_contrato > 0 -> ValidationError
    with pytest.raises(ValidationError):
        comercial_service.aprovar_orcamento_obra(
            obra["id"],
            Decimal("0.00"),
            date(2026, 3, 1),
            date(2026, 12, 1),
            actor_admin,
        )

    # Sem data_inicio -> ValidationError
    with pytest.raises(ValidationError):
        comercial_service.aprovar_orcamento_obra(
            obra["id"],
            Decimal("100000.00"),
            None,
            date(2026, 12, 1),
            actor_admin,
        )

    # data_previsao_fim anterior a data_inicio -> ValidationError
    with pytest.raises(ValidationError):
        comercial_service.aprovar_orcamento_obra(
            obra["id"],
            Decimal("100000.00"),
            date(2026, 6, 1),
            date(2026, 5, 1),
            actor_admin,
        )

    # alterar_status_obra ORCAMENTO -> EM_ANDAMENTO sem contrato/data_inicio falha
    with pytest.raises(ValidationError):
        comercial_service.alterar_status_obra(obra["id"], "EM_ANDAMENTO", actor_admin)

    # Aprovação válida -> EM_ANDAMENTO
    aprovada = comercial_service.aprovar_orcamento_obra(
        obra["id"],
        Decimal("100000.00"),
        date(2026, 3, 1),
        date(2026, 12, 20),
        actor_admin,
    )
    assert aprovada["status"] == "EM_ANDAMENTO"
    assert isinstance(aprovada["valor_contrato"], Decimal)
    assert aprovada["valor_contrato"] == Decimal("100000.00")
    assert aprovada["data_inicio"] == "2026-03-01"
    assert aprovada["data_previsao_fim"] == "2026-12-20"

    # Reaprovar obra já em andamento -> ConflictError
    with pytest.raises(ConflictError):
        comercial_service.aprovar_orcamento_obra(
            obra["id"],
            Decimal("120000.00"),
            date(2026, 3, 1),
            None,
            actor_admin,
        )

    # Transições válidas: EM_ANDAMENTO -> PAUSADA -> EM_ANDAMENTO -> CONCLUIDA
    pausada = comercial_service.alterar_status_obra(obra["id"], "PAUSADA", actor_admin)
    assert pausada["status"] == "PAUSADA"

    retomada = comercial_service.alterar_status_obra(obra["id"], "EM_ANDAMENTO", actor_admin)
    assert retomada["status"] == "EM_ANDAMENTO"

    # Transição inválida: EM_ANDAMENTO -> CANCELADA (precisa pausar antes)
    with pytest.raises(ConflictError):
        comercial_service.alterar_status_obra(obra["id"], "CANCELADA", actor_admin)

    concluida = comercial_service.alterar_status_obra(obra["id"], "CONCLUIDA", actor_admin)
    assert concluida["status"] == "CONCLUIDA"

    # CONCLUIDA é estado terminal -> ConflictError
    with pytest.raises(ConflictError):
        comercial_service.alterar_status_obra(obra["id"], "EM_ANDAMENTO", actor_admin)


def test_medicoes_teto_100_porcento_e_sequencial(actor_admin):
    """
    RFC-05 Seção 6 (Caso 2):
    Cria Medição #1 (60%) e Medição #2 (40%); tentativa de Medição #3 (1%)
    lança ValidationError; cancelar Medição #2 libera novamente os 40%.
    """
    env = _setup_cenario_comercial(actor_admin)
    obra = comercial_service.aprovar_orcamento_obra(
        env["obra_a"]["id"],
        Decimal("100000.00"),
        date(2026, 3, 1),
        date(2026, 12, 1),
        actor_admin,
    )

    # Medição #1: 60% -> R$ 60.000,00
    med1 = comercial_service.criar_medicao(
        obra["id"],
        "Medição 1 - Infraestrutura",
        Decimal("60.00"),
        date(2026, 3, 10),
        date(2026, 3, 25),
        actor_admin,
    )
    assert med1["numero_medicao"] == 1
    assert med1["status"] == "RASCUNHO"
    assert isinstance(med1["percentual_medido"], Decimal)
    assert med1["percentual_medido"] == Decimal("60.00")
    assert isinstance(med1["valor_medicao"], Decimal)
    assert med1["valor_medicao"] == Decimal("60000.00")

    # Medição #2: 40% -> R$ 40.000,00
    med2 = comercial_service.criar_medicao(
        obra["id"],
        "Medição 2 - Supraestrutura",
        Decimal("40.00"),
        date(2026, 4, 10),
        date(2026, 4, 25),
        actor_admin,
    )
    assert med2["numero_medicao"] == 2
    assert med2["valor_medicao"] == Decimal("40000.00")

    # Tentativa de Medição #3 com 1% ultrapassa 100% -> ValidationError
    with pytest.raises(ValidationError, match="RN14"):
        comercial_service.criar_medicao(
            obra["id"],
            "Medição Excedente",
            Decimal("1.00"),
            date(2026, 5, 1),
            date(2026, 5, 15),
            actor_admin,
        )

    # Data de vencimento anterior à data da medição -> ValidationError
    with pytest.raises(ValidationError):
        comercial_service.criar_medicao(
            obra["id"],
            "Data inválida",
            Decimal("10.00"),
            date(2026, 5, 10),
            date(2026, 5, 5),
            actor_admin,
        )

    # Cancelar Medição #2 libera novamente os 40%
    med2_cancelada = comercial_service.cancelar_medicao(med2["id"], actor_admin)
    assert med2_cancelada["status"] == "CANCELADA"

    resumo_antes = comercial_service.obter_resumo_faturamento_obra(obra["id"])
    assert resumo_antes["total_rascunho"] == Decimal("60000.00")
    assert resumo_antes["saldo_disponivel"] == Decimal("40000.00")
    assert resumo_antes["percentual_disponivel"] == Decimal("40.00")

    # Nova medição de 40% recebe numero_medicao = 3 (sequencial monotônico)
    med3 = comercial_service.criar_medicao(
        obra["id"],
        "Medição 3 - Acabamento Revisado",
        Decimal("40.00"),
        date(2026, 5, 1),
        date(2026, 5, 15),
        actor_admin,
    )
    assert med3["numero_medicao"] == 3
    assert med3["valor_medicao"] == Decimal("40000.00")

    resumo_cheio = comercial_service.obter_resumo_faturamento_obra(obra["id"])
    assert resumo_cheio["saldo_disponivel"] == Decimal("0.00")
    assert resumo_cheio["percentual_disponivel"] == Decimal("0.00")


def test_faturamento_gera_conta_receber_idempotente(actor_admin, actor_financeiro):
    """
    RFC-05 Seção 6 (Caso 3):
    aprovar_medicao -> faturar_medicao cria RECEITA (EXTERNO, MEDICAO_CLIENTE, PENDENTE);
    faturar medição em RASCUNHO ou chamar faturar_medicao novamente lança ConflictError.
    """
    env = _setup_cenario_comercial(actor_admin)
    obra = comercial_service.aprovar_orcamento_obra(
        env["obra_a"]["id"],
        Decimal("150000.00"),
        date(2026, 3, 1),
        None,
        actor_admin,
    )

    med = comercial_service.criar_medicao(
        obra["id"],
        "Medição Etapa 1",
        Decimal("20.00"),
        date(2026, 3, 15),
        date(2026, 3, 30),
        actor_admin,
    )

    # Faturar antes de aprovar (RASCUNHO) -> ConflictError
    with pytest.raises(ConflictError):
        comercial_service.faturar_medicao(med["id"], actor_financeiro)

    aprovada = comercial_service.aprovar_medicao(med["id"], actor_admin)
    assert aprovada["status"] == "APROVADA"

    faturada = comercial_service.faturar_medicao(med["id"], actor_financeiro)
    assert faturada["status"] == "FATURADA"
    assert faturada["valor_medicao"] == Decimal("30000.00")

    # Idempotência: chamar faturar_medicao novamente lança ConflictError
    with pytest.raises(ConflictError):
        comercial_service.faturar_medicao(med["id"], actor_financeiro)

    lancs = financeiro_service.listar_lancamentos(obra_id=obra["id"], categoria="MEDICAO_CLIENTE")
    assert len(lancs) == 1
    assert lancs[0]["tipo"] == "RECEITA"
    assert lancs[0]["natureza"] == "EXTERNO"
    assert lancs[0]["categoria"] == "MEDICAO_CLIENTE"
    assert lancs[0]["status"] == "PENDENTE"
    assert lancs[0]["origem_tabela"] == "medicoes_venda"
    assert lancs[0]["origem_id"] == med["id"]
    assert Decimal(str(lancs[0]["valor"])) == Decimal("30000.00")


def test_cancelar_medicao_faturada_pendente_vs_liquidada(actor_admin, actor_financeiro):
    """
    RFC-05 Seção 6 (Caso 4):
    Cancelar medição faturada cujo lançamento ainda está PENDENTE cancela ambos;
    após liquidar o lançamento, cancelar medição lança ConflictError.
    """
    env = _setup_cenario_comercial(actor_admin)
    obra = comercial_service.aprovar_orcamento_obra(
        env["obra_a"]["id"],
        Decimal("200000.00"),
        date(2026, 3, 1),
        None,
        actor_admin,
    )

    # Medição #1: Fatura e cancela enquanto Conta a Receber ainda está PENDENTE
    med1 = comercial_service.criar_medicao(
        obra["id"],
        "Medição 1 - Cancelável",
        Decimal("25.00"),
        date(2026, 3, 5),
        date(2026, 3, 20),
        actor_admin,
    )
    comercial_service.aprovar_medicao(med1["id"], actor_admin)
    comercial_service.faturar_medicao(med1["id"], actor_financeiro)

    cancelada = comercial_service.cancelar_medicao(med1["id"], actor_financeiro)
    assert cancelada["status"] == "CANCELADA"

    lancs_med1 = financeiro_service.listar_lancamentos(obra_id=obra["id"], categoria="MEDICAO_CLIENTE")
    assert len(lancs_med1) == 1
    assert lancs_med1[0]["status"] == "CANCELADO"

    # Cancelar novamente medição já cancelada -> ConflictError
    with pytest.raises(ConflictError):
        comercial_service.cancelar_medicao(med1["id"], actor_financeiro)

    # Medição #2: Fatura, liquida título no financeiro e tenta cancelar medição
    med2 = comercial_service.criar_medicao(
        obra["id"],
        "Medição 2 - Recebida",
        Decimal("25.00"),
        date(2026, 4, 5),
        date(2026, 4, 20),
        actor_admin,
    )
    comercial_service.aprovar_medicao(med2["id"], actor_admin)
    comercial_service.faturar_medicao(med2["id"], actor_financeiro)

    lancs_pend = financeiro_service.listar_lancamentos(
        obra_id=obra["id"], categoria="MEDICAO_CLIENTE", status="PENDENTE"
    )
    assert len(lancs_pend) == 1
    financeiro_service.liquidar_lancamento(lancs_pend[0]["id"], date(2026, 4, 18), actor_financeiro)

    # Lançamento já LIQUIDADO impede cancelamento da medição -> ConflictError
    with pytest.raises(ConflictError, match="recebida no financeiro"):
        comercial_service.cancelar_medicao(med2["id"], actor_admin)

    meds = comercial_service.listar_medicoes(obra_id=obra["id"], status="FATURADA")
    assert len(meds) == 1
    assert meds[0]["id"] == med2["id"]


def test_prova_matematica_rn15_segregacao_interna(actor_admin, actor_encarregado, actor_financeiro):
    """
    RFC-05 Seção 6 (Caso 5):
    Executa compra na Obra A, mão de obra na Obra A, transferência A -> B,
    despesa da sede (obra_id=None) e medição faturada na Obra A:
    - obter_resumo_centro_custo(A) inclui crédito interno e despesa de material/MO;
    - obter_resumo_centro_custo(B) inclui débito interno;
    - obter_fluxo_caixa_consolidado() tem efeito ZERO da transferência interna;
    - Soma dos resultados das obras - despesas da sede == saldo_projetado consolidado.
    """
    env = _setup_cenario_comercial(actor_admin)
    forn = env["fornecedor"]

    obra_a = comercial_service.aprovar_orcamento_obra(
        env["obra_a"]["id"],
        Decimal("300000.00"),
        date(2026, 3, 1),
        date(2026, 12, 1),
        actor_admin,
    )
    obra_b = comercial_service.aprovar_orcamento_obra(
        env["obra_b"]["id"],
        Decimal("200000.00"),
        date(2026, 3, 1),
        date(2026, 12, 1),
        actor_admin,
    )
    etapa_a = cadastros_service.criar_etapa_obra(obra_a["id"], "Fundação", 1, "20000.00", actor=actor_admin)
    insumo = cadastros_service.criar_insumo("CIM-R5", "Cimento CP-II 50kg", "Cimento", "saco", "40.00", actor=actor_admin)
    pedreiro = cadastros_service.criar_funcionario("José Pedreiro", "Pedreiro", "250.00", actor=actor_admin)

    # 1. Compra na Obra A: 100 sacos a R$ 40,00 = R$ 4.000,00 (EXTERNO / COMPRA_MATERIAL / PENDENTE)
    pedido = compras_service.criar_pedido_compra(
        obra_a["id"],
        forn["id"],
        [{"insumo_id": insumo["id"], "quantidade": Decimal("100.000"), "preco_unitario": Decimal("40.00")}],
        date(2026, 3, 2),
        "Compra cimento R5",
        actor_admin,
    )
    compras_service.receber_pedido_compra(
        pedido["id"], date(2026, 3, 3), date(2026, 3, 15), actor_admin
    )
    # Liquida compra para testar receitas/despesas liquidadas vs abertas
    lanc_compra = financeiro_service.listar_lancamentos(obra_id=obra_a["id"], categoria="COMPRA_MATERIAL")[0]
    financeiro_service.liquidar_lancamento(lanc_compra["id"], date(2026, 3, 10), actor_financeiro)

    # 2. Mão de obra na Obra A: 2 diárias * R$ 250,00 = R$ 500,00 (EXTERNO / MAO_DE_OBRA / PENDENTE vencido)
    data_passada = date.today() - timedelta(days=10)
    operacional_service.registrar_apontamento_mao_obra(
        obra_a["id"],
        etapa_a["id"],
        pedreiro["id"],
        data_passada - timedelta(days=5),
        Decimal("2.00"),
        actor_encarregado,
        data_vencimento=data_passada,
    )

    # 3. Transferência interna Obra A -> Obra B: 30 sacos * R$ 40,00 = R$ 1.200,00 (INTERNO / LIQUIDADO)
    estoque_service.executar_transferencia_direta(
        obra_a["id"],
        obra_b["id"],
        insumo["id"],
        Decimal("30.000"),
        "Realocação de sobras de cimento",
        actor_admin,
    )

    # 4. Medição na Obra A: 10% de 300.000 = R$ 30.000,00 (EXTERNO / MEDICAO_CLIENTE)
    med = comercial_service.criar_medicao(
        obra_a["id"],
        "Medição 1",
        Decimal("10.00"),
        date(2026, 3, 20),
        date.today() + timedelta(days=15),
        actor_admin,
    )
    comercial_service.aprovar_medicao(med["id"], actor_admin)
    comercial_service.faturar_medicao(med["id"], actor_financeiro)

    # Liquida apenas metade? Não, liquida esta medição e cria outra vencida em aberto!
    lanc_med = financeiro_service.listar_lancamentos(obra_id=obra_a["id"], categoria="MEDICAO_CLIENTE")[0]
    financeiro_service.liquidar_lancamento(lanc_med["id"], date(2026, 3, 25), actor_financeiro)

    # Cria segunda medição faturada em aberto e vencida (5% = R$ 15.000,00)
    med2 = comercial_service.criar_medicao(
        obra_a["id"],
        "Medição 2",
        Decimal("5.00"),
        data_passada - timedelta(days=3),
        data_passada,
        actor_admin,
    )
    comercial_service.aprovar_medicao(med2["id"], actor_admin)
    comercial_service.faturar_medicao(med2["id"], actor_financeiro)

    # 5. Despesa avulsa na Obra A (R$ 300,00) + outra cancelada (R$ 999,00 - deve ser ignorada!)
    financeiro_service.criar_lancamento_manual(
        obra_a["id"], "DESPESA", "OUTROS", "Frete extra", Decimal("300.00"),
        date(2026, 3, 12), date.today() + timedelta(days=5), actor_financeiro
    )
    desp_canc = financeiro_service.criar_lancamento_manual(
        obra_a["id"], "DESPESA", "OUTROS", "Lançamento errado", Decimal("999.00"),
        date(2026, 3, 12), date(2026, 3, 20), actor_financeiro
    )
    financeiro_service.cancelar_lancamento_manual(desp_canc["id"], actor_financeiro)

    # 6. Despesa administrativa da sede (obra_id = None, R$ 1.000,00 LIQUIDADA)
    financeiro_service.criar_lancamento_manual(
        None,
        "DESPESA",
        "DESPESA_ADMIN",
        "Aluguel escritório sede",
        Decimal("1000.00"),
        date(2026, 3, 1),
        date(2026, 3, 5),
        actor_financeiro,
        liquidar_agora=True,
        data_pagamento=date(2026, 3, 5),
    )

    # Validação Centro de Custo Obra A
    res_a = financeiro_service.obter_resumo_centro_custo(obra_a["id"])
    assert all(isinstance(v, Decimal) for v in res_a.values())
    assert res_a["receitas_externas"] == Decimal("45000.00")       # 30.000 + 15.000
    assert res_a["despesas_materiais"] == Decimal("4000.00")
    assert res_a["despesas_mao_obra"] == Decimal("500.00")
    assert res_a["outras_despesas"] == Decimal("300.00")
    assert res_a["despesas_externas_total"] == Decimal("4800.00")
    assert res_a["creditos_internos"] == Decimal("1200.00")
    assert res_a["debitos_internos"] == Decimal("0.00")
    assert res_a["saldo_transferencias_internas"] == Decimal("1200.00")
    # Custo líquido Obra A = 4.800 + 0 - 1.200 = 3.600,00
    assert res_a["custo_liquido_obra"] == Decimal("3600.00")
    # Resultado Obra A = 45.000 - 3.600 = 41.400,00
    assert res_a["resultado_obra"] == Decimal("41400.00")
    assert res_a["orcamento_custo_previsto"] == Decimal("70000.00")
    assert res_a["desvio_orcamento"] == Decimal("-66400.00")

    # Validação Centro de Custo Obra B
    res_b = financeiro_service.obter_resumo_centro_custo(obra_b["id"])
    assert res_b["receitas_externas"] == Decimal("0.00")
    assert res_b["despesas_externas_total"] == Decimal("0.00")
    assert res_b["creditos_internos"] == Decimal("0.00")
    assert res_b["debitos_internos"] == Decimal("1200.00")
    assert res_b["saldo_transferencias_internas"] == Decimal("-1200.00")
    assert res_b["custo_liquido_obra"] == Decimal("1200.00")
    assert res_b["resultado_obra"] == Decimal("-1200.00")
    assert res_b["orcamento_custo_previsto"] == Decimal("140000.00")
    assert res_b["desvio_orcamento"] == Decimal("-138800.00")

    # Validação Fluxo Consolidado da Empresa (transferência interna tem efeito ZERO!)
    fluxo = financeiro_service.obter_fluxo_caixa_consolidado()
    assert all(isinstance(v, Decimal) for v in fluxo.values())
    assert fluxo["receitas_liquidadas"] == Decimal("30000.00")     # Med #1
    assert fluxo["despesas_liquidadas"] == Decimal("5000.00")      # Compra 4.000 + Sede 1.000 (NÃO inclui 1.200 interno!)
    assert fluxo["saldo_realizado"] == Decimal("25000.00")
    assert fluxo["contas_a_receber_aberto"] == Decimal("15000.00") # Med #2
    assert fluxo["contas_a_pagar_aberto"] == Decimal("800.00")     # MO 500 + Frete 300
    assert fluxo["contas_vencidas_pagar"] == Decimal("500.00")     # MO vencida
    assert fluxo["contas_vencidas_receber"] == Decimal("15000.00") # Med #2 vencida
    # Saldo projetado = 25.000 + 15.000 - 800 = 39.200,00
    assert fluxo["saldo_projetado"] == Decimal("39200.00")
    assert fluxo["despesas_administrativas_sede"] == Decimal("1000.00")

    # Prova matemática RN15:
    # Soma dos resultados das obras (41.400 - 1.200 = 40.200) - Despesas Sede (1.000) == Saldo Projetado (39.200)
    assert (
        res_a["resultado_obra"] + res_b["resultado_obra"] - fluxo["despesas_administrativas_sede"]
        == fluxo["saldo_projetado"]
    )


def test_comprovante_medicao_contem_dados_essenciais(actor_admin, actor_financeiro):
    """
    RFC-05 Seção 6 (Caso 6):
    Valida presença do nome da obra, cliente (nome + CPF/CNPJ), número da medição,
    percentual, valor formatado em R$, datas, status e saldo contratual restante.
    """
    env = _setup_cenario_comercial(actor_admin)
    obra = comercial_service.aprovar_orcamento_obra(
        env["obra_a"]["id"],
        Decimal("100000.00"),
        date(2026, 3, 1),
        date(2026, 12, 1),
        actor_admin,
    )
    med = comercial_service.criar_medicao(
        obra["id"],
        "Medição Estrutural Bloco A",
        Decimal("35.00"),
        date(2026, 3, 10),
        date(2026, 3, 25),
        actor_admin,
    )
    comercial_service.aprovar_medicao(med["id"], actor_admin)
    comercial_service.faturar_medicao(med["id"], actor_financeiro)

    texto = comercial_service.gerar_comprovante_medicao_texto(med["id"])
    assert isinstance(texto, str)
    assert "Obra Alpha - Residencial Parque" in texto
    assert "Construtora Horizonte S/A" in texto
    assert "12.345.678/0001-90" in texto
    assert "#1" in texto
    assert "Medição Estrutural Bloco A" in texto
    assert "35,00%" in texto
    assert "R$ 35.000,00" in texto
    assert "10/03/2026" in texto
    assert "25/03/2026" in texto
    assert "FATURADA" in texto
    assert "R$ 65.000,00" in texto  # Saldo contratual restante


# ==============================================================================
# TESTES COMPLEMENTARES (TRAVAS, RBAC, SÉRIE MENSAL E ROLLBACK ATÔMICO)
# ==============================================================================

def test_trava_cancelamento_obra_com_medicao_faturada_ou_lancamento_liquidado(actor_admin, actor_financeiro):
    """
    RFC-05 Seção 3.1:
    - Obra em ORCAMENTO sem movimentação pode ser CANCELADA.
    - Obra com medição FATURADA ou lançamento LIQUIDADO não pode ser CANCELADA (ConflictError).
    """
    env = _setup_cenario_comercial(actor_admin)
    obra_limpa = cadastros_service.criar_obra(
        env["cliente"]["id"], "Obra Descartada", "Rua X", "50000.00", "30000.00", actor=actor_admin
    )
    canc_ok = comercial_service.alterar_status_obra(obra_limpa["id"], "CANCELADA", actor_admin)
    assert canc_ok["status"] == "CANCELADA"

    # Obra com medição faturada
    obra_med = comercial_service.aprovar_orcamento_obra(
        env["obra_a"]["id"], Decimal("100000.00"), date(2026, 3, 1), None, actor_admin
    )
    med = comercial_service.criar_medicao(
        obra_med["id"], "Med 1", Decimal("20.00"), date(2026, 3, 5), date(2026, 3, 20), actor_admin
    )
    comercial_service.aprovar_medicao(med["id"], actor_admin)
    comercial_service.faturar_medicao(med["id"], actor_financeiro)
    comercial_service.alterar_status_obra(obra_med["id"], "PAUSADA", actor_admin)

    with pytest.raises(ConflictError, match="medição"):
        comercial_service.alterar_status_obra(obra_med["id"], "CANCELADA", actor_admin)

    # Obra com lançamento financeiro liquidado (sem medição faturada)
    obra_liq = comercial_service.aprovar_orcamento_obra(
        env["obra_b"]["id"], Decimal("200000.00"), date(2026, 3, 1), None, actor_admin
    )
    financeiro_service.criar_lancamento_manual(
        obra_liq["id"], "DESPESA", "OUTROS", "Taxa alvará", Decimal("500.00"),
        date(2026, 3, 2), date(2026, 3, 2), actor_financeiro,
        liquidar_agora=True, data_pagamento=date(2026, 3, 2),
    )
    comercial_service.alterar_status_obra(obra_liq["id"], "PAUSADA", actor_admin)

    with pytest.raises(ConflictError, match="lançamento"):
        comercial_service.alterar_status_obra(obra_liq["id"], "CANCELADA", actor_admin)


def test_rbac_comercial_e_consolidacao_financeiro_vs_encarregado(
    actor_admin, actor_encarregado, actor_financeiro
):
    """
    G7: ENGENHEIRO_ADMIN e FINANCEIRO têm acesso ao Comercial e Consolidação;
    ENCARREGADO é bloqueado com AuthorizationError em todas as ações comerciais.
    """
    env = _setup_cenario_comercial(actor_admin)
    obra = env["obra_a"]

    with pytest.raises(AuthorizationError):
        comercial_service.aprovar_orcamento_obra(
            obra["id"], Decimal("100000.00"), date(2026, 3, 1), None, actor_encarregado
        )
    with pytest.raises(AuthorizationError):
        comercial_service.alterar_status_obra(obra["id"], "CANCELADA", actor_encarregado)

    # FINANCEIRO consegue aprovar orçamento, criar, aprovar e cancelar medição
    aprovada = comercial_service.aprovar_orcamento_obra(
        obra["id"], Decimal("100000.00"), date(2026, 3, 1), None, actor_financeiro
    )
    assert aprovada["status"] == "EM_ANDAMENTO"

    with pytest.raises(AuthorizationError):
        comercial_service.criar_medicao(
            obra["id"], "Tentativa encarregado", Decimal("10.00"), date(2026, 3, 5), date(2026, 3, 15), actor_encarregado
        )

    med = comercial_service.criar_medicao(
        obra["id"], "Medição Fin", Decimal("15.00"), date(2026, 3, 5), date(2026, 3, 15), actor_financeiro
    )

    with pytest.raises(AuthorizationError):
        comercial_service.aprovar_medicao(med["id"], actor_encarregado)
    with pytest.raises(AuthorizationError):
        comercial_service.faturar_medicao(med["id"], actor_encarregado)
    with pytest.raises(AuthorizationError):
        comercial_service.cancelar_medicao(med["id"], actor_encarregado)
    with pytest.raises(AuthorizationError):
        comercial_service.listar_contratos_obras(actor=actor_encarregado)
    with pytest.raises(AuthorizationError):
        financeiro_service.obter_fluxo_caixa_consolidado(actor=actor_encarregado)


def test_fluxo_mensal_competencia_vs_caixa_e_filtros(actor_admin, actor_financeiro):
    """
    RFC-05 Seção 4.3:
    Valida listar_fluxo_mensal_consolidado nos regimes COMPETENCIA e CAIXA,
    ignorando lançamentos INTERNO e CANCELADO.
    """
    env = _setup_cenario_comercial(actor_admin)
    obra_a = comercial_service.aprovar_orcamento_obra(
        env["obra_a"]["id"], Decimal("100000.00"), date(2026, 1, 1), None, actor_admin
    )
    obra_b = comercial_service.aprovar_orcamento_obra(
        env["obra_b"]["id"], Decimal("100000.00"), date(2026, 1, 1), None, actor_admin
    )
    insumo = cadastros_service.criar_insumo("ARE-R5", "Areia Média", "Agregados", "m3", "80.00", actor=actor_admin)

    # Competência Jan/2026, Liquidação Fev/2026 (Receita R$ 10.000)
    med = comercial_service.criar_medicao(
        obra_a["id"], "Med Jan", Decimal("10.00"), date(2026, 1, 15), date(2026, 2, 5), actor_admin
    )
    comercial_service.aprovar_medicao(med["id"], actor_admin)
    comercial_service.faturar_medicao(med["id"], actor_financeiro)
    lanc_rec = financeiro_service.listar_lancamentos(obra_id=obra_a["id"], categoria="MEDICAO_CLIENTE")[0]
    financeiro_service.liquidar_lancamento(lanc_rec["id"], date(2026, 2, 4), actor_financeiro)

    # Despesa em Jan/2026 liquidada em Jan/2026 (R$ 2.500)
    financeiro_service.criar_lancamento_manual(
        obra_a["id"], "DESPESA", "OUTROS", "Locação Jan", Decimal("2500.00"),
        date(2026, 1, 20), date(2026, 1, 25), actor_financeiro,
        liquidar_agora=True, data_pagamento=date(2026, 1, 25),
    )

    # Despesa em Fev/2026 ainda PENDENTE (R$ 1.500) -> entra em COMPETENCIA, não em CAIXA
    financeiro_service.criar_lancamento_manual(
        obra_a["id"], "DESPESA", "OUTROS", "Serviço Fev", Decimal("1500.00"),
        date(2026, 2, 10), date(2026, 2, 28), actor_financeiro,
    )

    # Transferência interna em Jan/2026 (LIQUIDADA) -> nunca aparece no consolidado
    estoque_service.realizar_ajuste_inventario(
        obra_a["id"], insumo["id"], "ENTRADA", Decimal("10.000"), "Estoque inicial R5", actor_admin, "80.00"
    )
    estoque_service.executar_transferencia_direta(
        obra_a["id"], obra_b["id"], insumo["id"], Decimal("5.000"), "Transf R5", actor_admin
    )

    serie_comp = financeiro_service.listar_fluxo_mensal_consolidado("COMPETENCIA")
    assert len(serie_comp) == 2
    assert serie_comp[0] == {
        "mes": date(2026, 1, 1),
        "receitas": Decimal("10000.00"),
        "despesas": Decimal("2500.00"),
        "saldo_mes": Decimal("7500.00"),
    }
    assert serie_comp[1] == {
        "mes": date(2026, 2, 1),
        "receitas": Decimal("0.00"),
        "despesas": Decimal("1500.00"),
        "saldo_mes": Decimal("-1500.00"),
    }

    serie_caixa = financeiro_service.listar_fluxo_mensal_consolidado("CAIXA")
    assert len(serie_caixa) == 2
    assert serie_caixa[0] == {
        "mes": date(2026, 1, 1),
        "receitas": Decimal("0.00"),
        "despesas": Decimal("2500.00"),
        "saldo_mes": Decimal("-2500.00"),
    }
    assert serie_caixa[1] == {
        "mes": date(2026, 2, 1),
        "receitas": Decimal("10000.00"),
        "despesas": Decimal("0.00"),
        "saldo_mes": Decimal("10000.00"),
    }

    with pytest.raises(ValidationError):
        financeiro_service.listar_fluxo_mensal_consolidado("INVALIDO")
    with pytest.raises(ValidationError):
        financeiro_service.obter_fluxo_caixa_consolidado(date(2026, 5, 1), date(2026, 4, 1))


def test_rollback_atomico_faturamento_e_cancelamento_medicao(actor_admin, actor_financeiro, monkeypatch):
    """
    Garante atomicidade em faturar_medicao e cancelar_medicao em caso de falha parcial.
    """
    env = _setup_cenario_comercial(actor_admin)
    obra = comercial_service.aprovar_orcamento_obra(
        env["obra_a"]["id"], Decimal("100000.00"), date(2026, 3, 1), None, actor_admin
    )
    med = comercial_service.criar_medicao(
        obra["id"], "Med Rollback", Decimal("30.00"), date(2026, 3, 10), date(2026, 3, 25), actor_admin
    )
    comercial_service.aprovar_medicao(med["id"], actor_admin)

    # 1. Falha ao criar lançamento financeiro durante faturar_medicao -> medição continua APROVADA
    def _falhar_lanc(*args, **kwargs):
        raise RuntimeError("Falha simulada ao inserir conta a receber")

    monkeypatch.setattr(financeiro_service, "criar_lancamento_tx", _falhar_lanc)
    with pytest.raises(RuntimeError, match="Falha simulada"):
        comercial_service.faturar_medicao(med["id"], actor_financeiro)

    monkeypatch.undo()
    med_apos_erro = comercial_service.listar_medicoes(obra_id=obra["id"])[0]
    assert med_apos_erro["status"] == "APROVADA"
    assert financeiro_service.listar_lancamentos(obra_id=obra["id"]) == []

    # Fatura normalmente
    comercial_service.faturar_medicao(med["id"], actor_financeiro)

    # 2. Falha ao atualizar status da medição após cancelar lançamento financeiro -> ambos preservados
    def _falhar_update_med(*args, **kwargs):
        raise RuntimeError("Falha simulada ao atualizar status da medição")

    monkeypatch.setattr(comercial_repo, "atualizar_status_medicao", _falhar_update_med)
    with pytest.raises(RuntimeError, match="Falha simulada"):
        comercial_service.cancelar_medicao(med["id"], actor_financeiro)

    monkeypatch.undo()
    med_preservada = comercial_service.listar_medicoes(obra_id=obra["id"])[0]
    assert med_preservada["status"] == "FATURADA"
    lanc_preservado = financeiro_service.listar_lancamentos(obra_id=obra["id"])[0]
    assert lanc_preservado["status"] == "PENDENTE"


def test_listagens_comerciais_e_resumo_todas_obras(actor_admin, actor_financeiro):
    """
    Valida listar_contratos_obras, listar_medicoes com filtros e listar_resumo_todas_obras
    incluindo obras sem lançamentos financeiros.
    """
    env = _setup_cenario_comercial(actor_admin)
    obra_a = comercial_service.aprovar_orcamento_obra(
        env["obra_a"]["id"], Decimal("100000.00"), date(2026, 3, 1), None, actor_admin
    )
    med = comercial_service.criar_medicao(
        obra_a["id"], "Med 1", Decimal("50.00"), date(2026, 3, 5), date(2026, 3, 20), actor_admin
    )
    comercial_service.aprovar_medicao(med["id"], actor_admin)
    comercial_service.faturar_medicao(med["id"], actor_financeiro)

    contratos_andamento = comercial_service.listar_contratos_obras(status_filtro=["EM_ANDAMENTO"])
    assert len(contratos_andamento) == 1
    assert contratos_andamento[0]["id"] == obra_a["id"]
    assert contratos_andamento[0]["total_faturado"] == Decimal("50000.00")
    assert contratos_andamento[0]["saldo_a_faturar"] == Decimal("50000.00")

    resumo_todas = financeiro_service.listar_resumo_todas_obras()
    assert len(resumo_todas) == 2
    by_id = {item["obra_id"]: item for item in resumo_todas}
    assert by_id[obra_a["id"]]["receitas_externas"] == Decimal("50000.00")
    assert by_id[env["obra_b"]["id"]]["resultado_obra"] == Decimal("0.00")

    with pytest.raises(NotFoundError):
        financeiro_service.obter_resumo_centro_custo(999999)
    with pytest.raises(NotFoundError):
        comercial_service.gerar_comprovante_medicao_texto(999999)


# ==============================================================================
# TESTES DE REGRESSÃO DA AUDITORIA (RBAC, TIPOS, PRECISÃO, BORDAS E LOCKS)
# ==============================================================================

def test_leitura_rbac_actor_sem_id_malformado_e_bloqueio_encarregado(
    actor_admin, actor_financeiro
):
    """
    Garante que:
    - Consultas aceitam actor somente com 'perfil' (sem 'id') para ENGENHEIRO_ADMIN e FINANCEIRO;
    - ENCARREGADO (mesmo sem 'id') recebe AuthorizationError em todas as leituras/escritas;
    - Actor não-Mapping recebe AuthorizationError (nunca AttributeError).
    """
    env = _setup_cenario_comercial(actor_admin)
    obra = comercial_service.aprovar_orcamento_obra(
        env["obra_a"]["id"], Decimal("100000.00"), date(2026, 3, 1), None, actor_admin
    )
    med = comercial_service.criar_medicao(
        obra["id"], "Med Auditoria RBAC", Decimal("25.00"), date(2026, 3, 10), date(2026, 3, 25), actor_admin
    )
    comercial_service.aprovar_medicao(med["id"], actor_admin)
    comercial_service.faturar_medicao(med["id"], actor_financeiro)

    actor_fin_leitura = {"perfil": "FINANCEIRO"}
    actor_enc_leitura = {"perfil": "ENCARREGADO"}

    assert len(comercial_service.listar_contratos_obras(actor=actor_fin_leitura)) >= 1
    assert comercial_service.obter_resumo_faturamento_obra(obra["id"], actor=actor_fin_leitura)["obra_id"] == obra["id"]
    assert len(comercial_service.listar_medicoes(obra_id=obra["id"], actor=actor_fin_leitura)) == 1
    assert f"#{med['numero_medicao']}" in comercial_service.gerar_comprovante_medicao_texto(
        med["id"], actor=actor_fin_leitura
    )

    assert len(financeiro_service.listar_lancamentos(obra_id=obra["id"], actor=actor_fin_leitura)) == 1
    assert financeiro_service.obter_resultado_centro_custo_obra(obra["id"], actor=actor_fin_leitura)["obra_id"] == obra["id"]
    assert isinstance(
        financeiro_service.obter_resultado_consolidado_empresa(actor=actor_fin_leitura)["resultado_consolidado"],
        Decimal,
    )
    assert financeiro_service.obter_resumo_centro_custo(obra["id"], actor=actor_fin_leitura)["receitas_externas"] == Decimal("25000.00")
    assert len(financeiro_service.listar_resumo_todas_obras(actor=actor_fin_leitura)) >= 2
    assert financeiro_service.obter_fluxo_caixa_consolidado(actor=actor_fin_leitura)["contas_a_receber_aberto"] == Decimal("25000.00")
    assert len(financeiro_service.listar_fluxo_mensal_consolidado(actor=actor_fin_leitura)) == 1

    # ENCARREGADO bloqueado em todas as leituras comerciais/financeiras
    for fn, args, kwargs in [
        (comercial_service.listar_contratos_obras, (), {"actor": actor_enc_leitura}),
        (comercial_service.obter_resumo_faturamento_obra, (obra["id"],), {"actor": actor_enc_leitura}),
        (comercial_service.listar_medicoes, (), {"obra_id": obra["id"], "actor": actor_enc_leitura}),
        (comercial_service.gerar_comprovante_medicao_texto, (med["id"],), {"actor": actor_enc_leitura}),
        (financeiro_service.listar_lancamentos, (), {"obra_id": obra["id"], "actor": actor_enc_leitura}),
        (financeiro_service.obter_resultado_centro_custo_obra, (obra["id"],), {"actor": actor_enc_leitura}),
        (financeiro_service.obter_resultado_consolidado_empresa, (), {"actor": actor_enc_leitura}),
        (financeiro_service.obter_resumo_centro_custo, (obra["id"],), {"actor": actor_enc_leitura}),
        (financeiro_service.listar_resumo_todas_obras, (), {"actor": actor_enc_leitura}),
        (financeiro_service.obter_fluxo_caixa_consolidado, (), {"actor": actor_enc_leitura}),
        (financeiro_service.listar_fluxo_mensal_consolidado, (), {"actor": actor_enc_leitura}),
    ]:
        with pytest.raises(AuthorizationError):
            fn(*args, **kwargs)

    # Actor malformado (não Mapping) nunca vaza AttributeError
    for bad_actor in ("ENGENHEIRO_ADMIN", 42):
        with pytest.raises(AuthorizationError):
            comercial_service.listar_contratos_obras(actor=bad_actor)
        with pytest.raises(AuthorizationError):
            comercial_service.aprovar_medicao(med["id"], bad_actor)
        with pytest.raises(AuthorizationError):
            financeiro_service.obter_fluxo_caixa_consolidado(actor=bad_actor)
        with pytest.raises(AuthorizationError):
            financeiro_service.criar_lancamento_manual(
                obra["id"], "DESPESA", "OUTROS", "Teste", Decimal("10.00"), date(2026, 3, 1), date(2026, 3, 2), bad_actor
            )


def test_validacao_ids_limites_tipos_e_filtros(actor_admin, actor_financeiro):
    """
    Valida IDs inválidos (bool/float/negativo/string), filtros múltiplos de status,
    limite de 255 caracteres na descrição e normalização de contrato com valor_contrato=None.
    """
    env = _setup_cenario_comercial(actor_admin)
    obra = comercial_service.aprovar_orcamento_obra(
        env["obra_a"]["id"], Decimal("100000.00"), date(2026, 3, 1), None, actor_admin
    )

    for bad_id in (True, False, 0, -5, 1.5, "abc"):
        with pytest.raises(ValidationError):
            comercial_service.obter_resumo_faturamento_obra(bad_id)
        with pytest.raises(ValidationError):
            comercial_service.aprovar_medicao(bad_id, actor_admin)
        with pytest.raises(ValidationError):
            comercial_service.listar_medicoes(obra_id=bad_id)
        with pytest.raises(ValidationError):
            financeiro_service.liquidar_lancamento(bad_id, date(2026, 3, 10), actor_financeiro)
        with pytest.raises(ValidationError):
            financeiro_service.cancelar_lancamento_manual(bad_id, actor_financeiro)
        with pytest.raises(ValidationError):
            financeiro_service.obter_resumo_centro_custo(bad_id)
        with pytest.raises(ValidationError):
            financeiro_service.obter_resultado_centro_custo_obra(bad_id)

    # Filtro de status em listar_medicoes aceita lista ou string e rejeita inválidos
    med1 = comercial_service.criar_medicao(
        obra["id"], "Med Filtro 1", Decimal("10.00"), date(2026, 3, 2), date(2026, 3, 10), actor_admin
    )
    med2 = comercial_service.criar_medicao(
        obra["id"], "Med Filtro 2", Decimal("15.00"), date(2026, 3, 3), date(2026, 3, 12), actor_admin
    )
    comercial_service.aprovar_medicao(med2["id"], actor_admin)

    filtradas = comercial_service.listar_medicoes(obra_id=obra["id"], status=["RASCUNHO", "APROVADA"])
    assert [m["id"] for m in filtradas] == [med1["id"], med2["id"]]
    assert comercial_service.listar_medicoes(obra_id=obra["id"], status=[]) == []

    with pytest.raises(ValidationError):
        comercial_service.listar_medicoes(status="INEXISTENTE")
    with pytest.raises(ValidationError):
        comercial_service.listar_medicoes(status=[123])
    with pytest.raises(ValidationError):
        comercial_service.listar_medicoes(status=123)
    with pytest.raises(ValidationError):
        financeiro_service.listar_lancamentos(natureza=123)
    with pytest.raises(ValidationError):
        financeiro_service.listar_lancamentos(status="STATUS_INVALIDO")

    # Descrição > 255 caracteres bloqueada; exatamente 255 caracteres funciona inclusive ao faturar
    with pytest.raises(ValidationError):
        comercial_service.criar_medicao(
            obra["id"], "A" * 256, Decimal("5.00"), date(2026, 3, 5), date(2026, 3, 15), actor_admin
        )
    with pytest.raises(ValidationError):
        financeiro_service.criar_lancamento_manual(
            obra["id"], "DESPESA", "OUTROS", "B" * 256, Decimal("50.00"), date(2026, 3, 5), date(2026, 3, 15), actor_financeiro
        )

    med_255 = comercial_service.criar_medicao(
        obra["id"], "M" * 255, Decimal("5.00"), date(2026, 3, 5), date(2026, 3, 15), actor_admin
    )
    comercial_service.aprovar_medicao(med_255["id"], actor_admin)
    fat_255 = comercial_service.faturar_medicao(med_255["id"], actor_financeiro)
    assert fat_255["status"] == "FATURADA"
    lancs_med_255 = [
        l for l in financeiro_service.listar_lancamentos(obra_id=obra["id"])
        if l.get("origem_id") == med_255["id"]
    ]
    assert len(lancs_med_255) == 1
    assert len(lancs_med_255[0]["descricao"]) <= 255

    # _normalizar_contrato_obra lida com valor_contrato=None sem TypeError
    normalizado = comercial_service._normalizar_contrato_obra({
        "id": 99,
        "valor_contrato": None,
        "orcamento_custo_previsto": None,
        "total_faturado": None,
        "total_aprovado": None,
        "total_rascunho": None,
        "total_medido_ativo": None,
        "pct_faturado": None,
        "pct_comprometido": None,
        "qtd_medicoes_ativas": None,
    })
    assert normalizado["valor_contrato"] == Decimal("0.00")
    assert normalizado["saldo_a_faturar"] == Decimal("0.00")
    assert normalizado["qtd_medicoes_ativas"] == 0


def test_normalizacao_datetime_precisao_decimal_e_rejeicao_vazio_repo(actor_admin, actor_financeiro):
    """
    Garante normalização segura de datetime/ISO timestamps, conversão de string vazia para None
    no repositório e retorno estrito em Decimal (zero float) nas consultas financeiras e medições fracionadas.
    """
    assert comercial_repo._normalize_date_param("   ") is None
    assert financeiro_repo._normalize_date_param("   ") is None
    assert financeiro_repo._normalize_date_param(datetime(2026, 5, 2, 16, 45)) == "2026-05-02"

    env = _setup_cenario_comercial(actor_admin)
    obra = comercial_service.aprovar_orcamento_obra(
        env["obra_a"]["id"],
        Decimal("100.01"),
        datetime(2026, 3, 1, 9, 0),
        "2026-12-31T23:59:59",
        actor_admin,
    )
    assert obra["data_inicio"] == "2026-03-01"
    assert obra["data_previsao_fim"] == "2026-12-31"

    # 50% de 100.01 = 50.005 -> ROUND_HALF_UP = 50.01
    med1 = comercial_service.criar_medicao(
        obra["id"],
        "Parcela 1",
        Decimal("50.00"),
        datetime(2026, 3, 10, 10, 0),
        datetime(2026, 3, 20, 18, 0),
        actor_admin,
    )
    assert med1["valor_medicao"] == Decimal("50.01")

    # Segunda parcela de 50% calcularia 50.01 -> total 100.02 > 100.01 -> bloqueada pelo teto RN14
    with pytest.raises(ValidationError, match="RN14"):
        comercial_service.criar_medicao(
            obra["id"],
            "Parcela 2 Excedente",
            Decimal("50.00"),
            date(2026, 4, 1),
            date(2026, 4, 15),
            actor_admin,
        )

    # Ajuste explícito de centavo fecha exatamente em R$ 100,01
    med2 = comercial_service.criar_medicao(
        obra["id"],
        "Parcela 2 Fechamento",
        Decimal("50.00"),
        date(2026, 4, 1),
        date(2026, 4, 15),
        actor_admin,
        valor_medicao_override=Decimal("50.00"),
    )
    assert med2["valor_medicao"] == Decimal("50.00")

    comercial_service.aprovar_medicao(med1["id"], actor_admin)
    comercial_service.faturar_medicao(med1["id"], actor_financeiro)
    texto = comercial_service.gerar_comprovante_medicao_texto(med1["id"], actor=actor_financeiro)
    assert "10/03/2026" in texto
    assert "20/03/2026" in texto
    assert "R$ 50,01" in texto
    assert "R$ 50,00" in texto

    lancs = financeiro_service.listar_lancamentos(obra_id=obra["id"])
    assert len(lancs) == 1
    assert isinstance(lancs[0]["valor"], Decimal)
    assert lancs[0]["valor"] == Decimal("50.01")

    liquidado = financeiro_service.liquidar_lancamento(
        lancs[0]["id"], datetime(2026, 3, 18, 12, 30), actor_financeiro
    )
    assert isinstance(liquidado["valor"], Decimal)
    assert liquidado["data_pagamento"] == "2026-03-18"

    res_obra = financeiro_service.obter_resultado_centro_custo_obra(obra["id"])
    assert all(
        isinstance(res_obra[k], Decimal)
        for k in ("valor_contrato", "orcamento_custo_previsto", "total_receitas", "total_despesas", "resultado_liquido")
    )
    assert res_obra["resultado_liquido"] == Decimal("50.01")

    res_emp = financeiro_service.obter_resultado_consolidado_empresa()
    assert all(isinstance(v, Decimal) for v in res_emp.values())
    assert res_emp["resultado_consolidado"] == Decimal("50.01")

    fluxo = financeiro_service.obter_fluxo_caixa_consolidado(
        data_inicio=datetime(2026, 3, 1, 0, 0),
        data_fim=datetime(2026, 3, 31, 23, 59),
        data_referencia=datetime(2026, 4, 1, 8, 0),
    )
    assert fluxo["receitas_liquidadas"] == Decimal("50.01")
    serie = financeiro_service.listar_fluxo_mensal_consolidado(
        "CAIXA",
        data_inicio=datetime(2026, 3, 1, 0, 0),
        data_fim=datetime(2026, 3, 31, 23, 59),
    )
    assert len(serie) == 1
    assert serie[0]["receitas"] == Decimal("50.01")


def test_locks_for_update_ordenados_medicoes(actor_admin, actor_financeiro, monkeypatch):
    """
    G2: Prova que aprovar_medicao, faturar_medicao e cancelar_medicao adquirem
    locks FOR UPDATE na ordem determinística obras -> medicoes_venda -> lancamentos_financeiros.
    """
    env = _setup_cenario_comercial(actor_admin)
    obra = comercial_service.aprovar_orcamento_obra(
        env["obra_a"]["id"], Decimal("100000.00"), date(2026, 3, 1), None, actor_admin
    )
    med = comercial_service.criar_medicao(
        obra["id"], "Med Ordem Lock", Decimal("20.00"), date(2026, 3, 5), date(2026, 3, 20), actor_admin
    )

    ordem_locks: list[str] = []
    orig_lock_obra = comercial_repo.buscar_obra_com_lock
    orig_lock_med = comercial_repo.buscar_medicao_com_lock
    orig_lock_lanc = financeiro_repo.buscar_lancamentos_por_origem_com_lock

    def _spy_obra(cur, obra_id):
        ordem_locks.append("obras")
        return orig_lock_obra(cur, obra_id)

    def _spy_med(cur, medicao_id):
        ordem_locks.append("medicoes_venda")
        return orig_lock_med(cur, medicao_id)

    def _spy_lanc(cur, origem_tabela, origem_id):
        ordem_locks.append("lancamentos_financeiros")
        return orig_lock_lanc(cur, origem_tabela, origem_id)

    monkeypatch.setattr(comercial_repo, "buscar_obra_com_lock", _spy_obra)
    monkeypatch.setattr(comercial_repo, "buscar_medicao_com_lock", _spy_med)
    monkeypatch.setattr(financeiro_repo, "buscar_lancamentos_por_origem_com_lock", _spy_lanc)

    comercial_service.aprovar_medicao(med["id"], actor_admin)
    assert ordem_locks == ["obras", "medicoes_venda"]

    ordem_locks.clear()
    comercial_service.faturar_medicao(med["id"], actor_financeiro)
    assert ordem_locks == ["obras", "medicoes_venda", "lancamentos_financeiros"]

    ordem_locks.clear()
    comercial_service.cancelar_medicao(med["id"], actor_financeiro)
    # cancelar_medicao bloqueia lancamentos para validar LIQUIDADO e dentro de cancelar_lancamento_por_origem_tx re-bloqueia
    assert ordem_locks[:3] == ["obras", "medicoes_venda", "lancamentos_financeiros"]
    assert all(item == "lancamentos_financeiros" for item in ordem_locks[2:])
