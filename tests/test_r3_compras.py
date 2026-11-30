"""
Suíte de Testes de Integração da Rodada 3 (RFC-03):
Compras, Requisições e Motor Preventivo de Desperdício.

Cobre rigorosamente os 8 casos obrigatórios da Seção 6 da RFC-03:
  1. test_rn04_alerta_estouro_previsao
  2. test_rn05_cenario_engenheiro_pedir_para_sobrar
  3. test_rn05_etapa_100_porcento_dispara_alerta
  4. test_rn06_exige_justificativa_ou_reducao
  5. test_rn07_sugestao_e_atendimento_por_transferencia
  6. test_bloqueio_pedido_duplicado_para_mesma_requisicao
  7. test_recebimento_atomico_pedido_multi_itens
  8. test_recebimento_duplo_e_data_invalida

Além de cenários complementares de G4, G8, RBAC (G7), cancelamento de pedido e rollback atômico.
"""
from datetime import date
from decimal import Decimal
import pytest

from config.database import transaction
from repositories import compras_repo, obras_repo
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
from services.money import to_money, to_qty, to_unit_cost


def _setup_ambiente_base(actor_admin, *, aprovar_obras: bool = True):
    """Cria cliente, fornecedor, duas obras (EM_ANDAMENTO), etapa e dois insumos base."""
    cli = cadastros_service.criar_cliente(
        "Construtora Cantera R3",
        "98.765.432/0001-10",
        "(87) 3761-9000",
        "compras@cantera.com",
        actor=actor_admin,
    )
    forn = cadastros_service.criar_fornecedor(
        "Fornecedor Agreste Materiais",
        "11.222.333/0001-99",
        "Materiais Básicos",
        "(87) 3762-1234",
        "vendas@agreste.com",
        actor=actor_admin,
    )
    obra_a = cadastros_service.criar_obra(
        cli["id"],
        "Obra A - Residencial Alpha",
        "Rua Alpha, 10",
        "500000.00",
        "350000.00",
        None,
        None,
        actor=actor_admin,
    )
    obra_b = cadastros_service.criar_obra(
        cli["id"],
        "Obra B - Comercial Beta",
        "Av. Beta, 200",
        "700000.00",
        "480000.00",
        None,
        None,
        actor=actor_admin,
    )
    if aprovar_obras:
        comercial_service.aprovar_contrato_obra(actor_admin, obra_a["id"])
        comercial_service.aprovar_contrato_obra(actor_admin, obra_b["id"])

    etapa_a = cadastros_service.criar_etapa_obra(
        obra_a["id"], "Estrutura", 1, "60000.00", actor=actor_admin
    )
    etapa_b = cadastros_service.criar_etapa_obra(
        obra_b["id"], "Fundação", 1, "45000.00", actor=actor_admin
    )
    insumo_cimento = cadastros_service.criar_insumo(
        "CIM-R3", "Cimento CP-II 50kg", "Cimento", "saco", "38.00", actor=actor_admin
    )
    insumo_aco = cadastros_service.criar_insumo(
        "ACO-R3", "Vergalhão 10mm", "Ferragens", "barra", "45.00", actor=actor_admin
    )
    return {
        "cliente": cli,
        "fornecedor": forn,
        "obra_a": obra_a,
        "obra_b": obra_b,
        "etapa_a": etapa_a,
        "etapa_b": etapa_b,
        "cimento": insumo_cimento,
        "aco": insumo_aco,
    }


def _seed_consumo_e_saldo(
    actor_admin,
    actor_encarregado,
    obra_id: int,
    etapa_id: int,
    insumo_id: int,
    *,
    qtd_entrada: Decimal,
    custo_unit: Decimal,
    qtd_consumo: Decimal,
) -> None:
    """Semear entrada em estoque e consumo na etapa via fluxo oficial transacional."""
    if qtd_entrada > Decimal("0.000"):
        with transaction() as cur:
            estoque_service.registrar_entrada_compra_tx(
                cur,
                obra_id=obra_id,
                insumo_id=insumo_id,
                quantidade=qtd_entrada,
                preco_unitario=custo_unit,
                pedido_compra_id=9901,
                usuario_id=actor_admin["id"],
            )
    if qtd_consumo > Decimal("0.000"):
        estoque_service.registrar_saida_consumo(
            actor_encarregado,
            obra_id,
            etapa_id,
            insumo_id,
            qtd_consumo,
            "Consumo prévio em etapa",
        )


def test_rn04_alerta_estouro_previsao(actor_admin, actor_encarregado):
    """
    RFC-03 Seção 6 (RN04):
    Previsão 50 sacos, estoque 10, consumo 25, pedido 20 ->
    Q_total = 25 + 10 + 20 = 55 > 50 -> estouro_previsao=True, excedente_previsao=5.
    Também valida item_fora_orcamento=True quando Q_prev é None e dentro do limite quando <= 50.
    """
    env = _setup_ambiente_base(actor_admin)
    obra_a = env["obra_a"]
    etapa_a = env["etapa_a"]
    cimento = env["cimento"]
    aco = env["aco"]

    cadastros_service.salvar_insumo_previsto(
        etapa_a["id"], cimento["id"], Decimal("50.000"), actor=actor_admin
    )
    # Entra 35 e consome 25 -> saldo atual = 10, consumo = 25
    _seed_consumo_e_saldo(
        actor_admin,
        actor_encarregado,
        obra_a["id"],
        etapa_a["id"],
        cimento["id"],
        qtd_entrada=Decimal("35.000"),
        custo_unit=Decimal("36.0000"),
        qtd_consumo=Decimal("25.000"),
    )

    # Caso 1: Estouro -> Q_total = 25 + 10 + 20 = 55 > 50 (excedente = 5)
    diag_estouro = compras_service.analisar_requisicao(
        obra_a["id"], etapa_a["id"], cimento["id"], Decimal("20.000")
    )
    assert diag_estouro["quantidade_prevista"] == Decimal("50.000")
    assert diag_estouro["quantidade_consumida"] == Decimal("25.000")
    assert diag_estouro["saldo_atual_obra"] == Decimal("10.000")
    assert diag_estouro["quantidade_total_comprometida"] == Decimal("55.000")
    assert diag_estouro["item_fora_orcamento"] is False
    assert diag_estouro["estouro_previsao"] is True
    assert diag_estouro["excedente_previsao"] == Decimal("5.000")
    assert diag_estouro["alerta_estouro"] is True
    assert any("RN04" in m for m in diag_estouro["motivos_alerta"])

    # Caso 2: Pedido exato dentro do orçamento (15 -> Q_total = 25 + 10 + 15 = 50 <= 50)
    diag_ok = compras_service.analisar_requisicao(
        obra_a["id"], etapa_a["id"], cimento["id"], Decimal("15.000")
    )
    assert diag_ok["estouro_previsao"] is False
    assert diag_ok["excedente_previsao"] == Decimal("0.000")
    assert diag_ok["alerta_estouro"] is False
    assert diag_ok["motivos_alerta"] == []

    # Caso 3: Insumo sem previsão cadastrada na etapa (item_fora_orcamento=True)
    diag_fora = compras_service.analisar_requisicao(
        obra_a["id"], etapa_a["id"], aco["id"], Decimal("5.000")
    )
    assert diag_fora["quantidade_prevista"] is None
    assert diag_fora["item_fora_orcamento"] is True
    assert diag_fora["estouro_previsao"] is True
    assert diag_fora["excedente_previsao"] == Decimal("0.000")
    assert diag_fora["alerta_estouro"] is True


def test_rn05_cenario_engenheiro_pedir_para_sobrar(actor_admin, actor_encarregado):
    """
    RFC-03 Seção 6 (RN05 - Cenário do Engenheiro "pedir para sobrar"):
    Etapa em 80% com 40 sacos consumidos e 0 em estoque -> pedido de 40 sacos ->
    Q_proj_rest = 40 * (100 - 80) / 80 = 10, limite 110% = 11,
    alerta_desproporcional=True, quantidade_sugerida_rn05=11.
    """
    env = _setup_ambiente_base(actor_admin)
    obra_a = env["obra_a"]
    etapa_a = env["etapa_a"]
    cimento = env["cimento"]

    cadastros_service.salvar_insumo_previsto(
        etapa_a["id"], cimento["id"], Decimal("100.000"), actor=actor_admin
    )

    # Caso sem avanço ainda (P=0): não dispara RN05
    diag_p0 = compras_service.analisar_requisicao(
        obra_a["id"], etapa_a["id"], cimento["id"], Decimal("40.000")
    )
    assert diag_p0["projecao_restante_rn05"] is None
    assert diag_p0["alerta_desproporcional"] is False
    assert diag_p0["quantidade_sugerida_rn05"] is None

    # Entra 40 e consome 40 -> saldo atual = 0, consumo = 40
    _seed_consumo_e_saldo(
        actor_admin,
        actor_encarregado,
        obra_a["id"],
        etapa_a["id"],
        cimento["id"],
        qtd_entrada=Decimal("40.000"),
        custo_unit=Decimal("38.0000"),
        qtd_consumo=Decimal("40.000"),
    )
    operacional_service.atualizar_avanco_fisico_etapa(
        actor_encarregado, etapa_a["id"], "80.00", "Alvenaria/estrutura em 80%"
    )

    diag = compras_service.analisar_requisicao(
        obra_a["id"], etapa_a["id"], cimento["id"], Decimal("40.000")
    )
    assert diag["estouro_previsao"] is False  # Q_total = 40 + 0 + 40 = 80 <= 100
    assert diag["percentual_etapa"] == Decimal("80.00")
    assert diag["projecao_restante_rn05"] == Decimal("10.000")
    assert diag["alerta_desproporcional"] is True
    assert diag["quantidade_sugerida_rn05"] == Decimal("11.000")
    assert diag["alerta_estouro"] is True
    assert any("RN05" in m for m in diag["motivos_alerta"])


def test_rn05_etapa_100_porcento_dispara_alerta(actor_admin, actor_encarregado):
    """
    RFC-03 Seção 6 (G6 - Etapa concluída em 100%):
    Qualquer pedido positivo dispara alerta_desproporcional=True com
    projecao_restante_rn05=0 e quantidade_sugerida_rn05=0 (mesmo com Q_cons=0).
    """
    env = _setup_ambiente_base(actor_admin)
    obra_a = env["obra_a"]
    etapa_a = env["etapa_a"]
    cimento = env["cimento"]

    cadastros_service.salvar_insumo_previsto(
        etapa_a["id"], cimento["id"], Decimal("100.000"), actor=actor_admin
    )
    operacional_service.atualizar_avanco_fisico_etapa(
        actor_admin, etapa_a["id"], "100.00", "Etapa concluída 100%"
    )

    diag_100 = compras_service.analisar_requisicao(
        obra_a["id"], etapa_a["id"], cimento["id"], Decimal("1.000")
    )
    assert diag_100["percentual_etapa"] == Decimal("100.00")
    assert diag_100["estouro_previsao"] is False
    assert diag_100["projecao_restante_rn05"] == Decimal("0.000")
    assert diag_100["alerta_desproporcional"] is True
    assert diag_100["quantidade_sugerida_rn05"] == Decimal("0.000")
    assert diag_100["alerta_estouro"] is True

    # Persiste requisição usando a assinatura oficial da RFC-03 e confirma alerta gravado
    req = compras_service.criar_requisicao(
        obra_a["id"],
        etapa_a["id"],
        cimento["id"],
        Decimal("1.000"),
        "Solicitação tardia para arremate",
        actor_encarregado,
    )
    assert req["status"] == "PENDENTE"
    assert bool(req["alerta_estouro"]) is True
    assert "RN05" in req["detalhe_alerta"]


def test_rn06_exige_justificativa_ou_reducao(actor_admin, actor_encarregado):
    """
    RFC-03 Seção 6 (RN06):
    Aprovar com alerta ativo sem justificativa (>= 10 chars) lança ValidationError;
    reduzir quantidade_aprovada para dentro do limite permite aprovar sem justificativa.
    """
    env = _setup_ambiente_base(actor_admin)
    obra_a = env["obra_a"]
    etapa_a = env["etapa_a"]
    cimento = env["cimento"]
    forn = env["fornecedor"]

    cadastros_service.salvar_insumo_previsto(
        etapa_a["id"], cimento["id"], Decimal("100.000"), actor=actor_admin
    )
    _seed_consumo_e_saldo(
        actor_admin,
        actor_encarregado,
        obra_a["id"],
        etapa_a["id"],
        cimento["id"],
        qtd_entrada=Decimal("40.000"),
        custo_unit=Decimal("38.0000"),
        qtd_consumo=Decimal("40.000"),
    )
    operacional_service.atualizar_avanco_fisico_etapa(
        actor_encarregado, etapa_a["id"], "80.00"
    )

    # Req 1: solicita 40 sacos -> dispara RN05 (sugerido até 11)
    req1 = compras_service.criar_requisicao(
        obra_a["id"], etapa_a["id"], cimento["id"], Decimal("40.000"), None, actor_encarregado
    )
    assert bool(req1["alerta_estouro"]) is True

    # Sem justificativa ou justificativa < 10 chars mantendo quantidade alta -> ValidationError
    with pytest.raises(ValidationError):
        compras_service.aprovar_requisicao_compra(
            req1["id"], Decimal("40.000"), None, actor_admin
        )

    with pytest.raises(ValidationError):
        compras_service.aprovar_requisicao_compra(
            req1["id"], Decimal("40.000"), "curta demais"[:9], actor_admin
        )

    # Reduzindo quantidade_aprovada para o limite seguro (11.000) -> aprova SEM justificativa
    req1_reduzida = compras_service.aprovar_requisicao_compra(
        req1["id"], Decimal("11.000"), None, actor_admin
    )
    assert req1_reduzida["status"] == "APROVADA_COMPRA"
    assert to_qty(req1_reduzida["quantidade_aprovada"]) == Decimal("11.000")
    assert bool(req1_reduzida["alerta_estouro"]) is False
    assert req1_reduzida["aprovador_id"] == actor_admin["id"]

    # Req 2: aprovada acima do limite COM justificativa válida + geração automática do PO na mesma tx
    req2 = compras_service.criar_requisicao(
        obra_a["id"], etapa_a["id"], cimento["id"], Decimal("40.000"), None, actor_encarregado
    )
    req2_com_po = compras_service.aprovar_requisicao_compra(
        req2["id"],
        Decimal("30.000"),
        "Aprovado reforço estrutural extraordinário para área externa.",
        actor_admin,
        fornecedor_id=forn["id"],
        preco_unitario=Decimal("39.50"),
        data_pedido=date(2026, 5, 10),
    )
    assert req2_com_po["status"] == "APROVADA_COMPRA"
    assert bool(req2_com_po["alerta_estouro"]) is True
    pedido_auto = req2_com_po["pedido_compra"]
    assert pedido_auto["requisicao_id"] == req2["id"]
    assert to_money(pedido_auto["valor_total"]) == Decimal("1185.00")  # 30 * 39.50
    itens_auto = compras_service.listar_itens_pedido(pedido_auto["id"])
    assert len(itens_auto) == 1
    assert to_qty(itens_auto[0]["quantidade"]) == Decimal("30.000")


def test_rn07_sugestao_e_atendimento_por_transferencia(actor_admin, actor_encarregado):
    """
    RFC-03 Seção 6 (RN07 + RN11):
    Obra A tem saldo sobrando; requisição da Obra B lista Obra A em `sobras_outras_obras`;
    `atender_requisicao_transferencia` conclui requisição, movimenta estoques e gera
    lançamentos financeiros INTERNOS atomicamente.
    """
    env = _setup_ambiente_base(actor_admin)
    obra_a = env["obra_a"]
    obra_b = env["obra_b"]
    etapa_b = env["etapa_b"]
    cimento = env["cimento"]

    # Terceira obra concluída também com sobra menor, e quarta obra cancelada (não deve aparecer!)
    obra_c = cadastros_service.criar_obra(
        env["cliente"]["id"],
        "Obra C - Concluída",
        "Rua C, 30",
        "100000.00",
        "80000.00",
        None,
        None,
        actor=actor_admin,
    )
    comercial_service.aprovar_contrato_obra(actor_admin, obra_c["id"])
    with transaction() as cur:
        obras_repo.atualizar_status_obra(cur, obra_c["id"], "CONCLUIDA")
        estoque_service.registrar_entrada_compra_tx(
            cur,
            obra_id=obra_a["id"],
            insumo_id=cimento["id"],
            quantidade=Decimal("50.000"),
            preco_unitario=Decimal("36.0000"),
            pedido_compra_id=8801,
            usuario_id=actor_admin["id"],
        )
        estoque_service.registrar_entrada_compra_tx(
            cur,
            obra_id=obra_c["id"],
            insumo_id=cimento["id"],
            quantidade=Decimal("12.000"),
            preco_unitario=Decimal("34.0000"),
            pedido_compra_id=8802,
            usuario_id=actor_admin["id"],
        )

    obra_cancelada = cadastros_service.criar_obra(
        env["cliente"]["id"],
        "Obra D - Cancelada",
        "Rua D, 40",
        "100000.00",
        "80000.00",
        None,
        None,
        actor=actor_admin,
    )
    with transaction() as cur:
        estoque_service.registrar_entrada_compra_tx(
            cur,
            obra_id=obra_cancelada["id"],
            insumo_id=cimento["id"],
            quantidade=Decimal("99.000"),
            preco_unitario=Decimal("30.0000"),
            pedido_compra_id=8803,
            usuario_id=actor_admin["id"],
        )
        obras_repo.atualizar_status_obra(cur, obra_cancelada["id"], "CANCELADA")

    # Obra B tem orçamento previsto de 40 sacos e solicita 20 sacos (sem alerta)
    cadastros_service.salvar_insumo_previsto(
        etapa_b["id"], cimento["id"], Decimal("40.000"), actor=actor_admin
    )
    diag = compras_service.analisar_requisicao(
        obra_b["id"], etapa_b["id"], cimento["id"], Decimal("20.000")
    )
    sobras = diag["sobras_outras_obras"]
    assert len(sobras) == 2
    assert sobras[0]["obra_id"] == obra_a["id"]
    assert sobras[0]["quantidade_atual"] == Decimal("50.000")
    assert sobras[0]["custo_medio_unitario"] == Decimal("36.0000")
    assert sobras[1]["obra_id"] == obra_c["id"]
    assert all(s["obra_id"] != obra_cancelada["id"] for s in sobras)

    req_b = compras_service.criar_requisicao(
        obra_b["id"], etapa_b["id"], cimento["id"], Decimal("20.000"), "Para sapatas", actor_encarregado
    )
    req_atendida = compras_service.atender_requisicao_transferencia(
        req_b["id"],
        obra_origem_id=obra_a["id"],
        quantidade_aprovada=Decimal("20.000"),
        justificativa=None,
        actor=actor_admin,
    )
    assert req_atendida["status"] == "ATENDIDA_TRANSFERENCIA"
    assert to_qty(req_atendida["quantidade_aprovada"]) == Decimal("20.000")
    assert req_atendida["aprovador_id"] == actor_admin["id"]
    assert req_atendida["transferencia"]["status"] == "CONCLUIDA"

    # Estoques atualizados: Obra A 50 -> 30; Obra B 0 -> 20 @ R$ 36.00
    pos_a = estoque_service.listar_estoque_por_obra(obra_a["id"])
    pos_b = estoque_service.listar_estoque_por_obra(obra_b["id"])
    assert to_qty(pos_a[0]["quantidade_atual"]) == Decimal("30.000")
    assert to_qty(pos_b[0]["quantidade_atual"]) == Decimal("20.000")
    assert to_unit_cost(pos_b[0]["custo_medio_unitario"]) == Decimal("36.0000")

    # Financeiro INTERNO (20 * 36.00 = R$ 720,00)
    lanc_a = financeiro_service.listar_lancamentos(obra_id=obra_a["id"])
    lanc_b = financeiro_service.listar_lancamentos(obra_id=obra_b["id"])
    assert len(lanc_a) == 1
    assert lanc_a[0]["tipo"] == "TRANSFERENCIA_CREDITO"
    assert lanc_a[0]["natureza"] == "INTERNO"
    assert to_money(lanc_a[0]["valor"]) == Decimal("720.00")
    assert len(lanc_b) == 1
    assert lanc_b[0]["tipo"] == "TRANSFERENCIA_DEBITO"
    assert lanc_b[0]["natureza"] == "INTERNO"
    assert to_money(lanc_b[0]["valor"]) == Decimal("720.00")

    # Não pode aprovar novamente requisição já atendida
    with pytest.raises(ConflictError):
        compras_service.aprovar_requisicao_compra(
            req_b["id"], Decimal("10.000"), "Tentativa duplicada", actor_admin
        )


def test_bloqueio_pedido_duplicado_para_mesma_requisicao(actor_admin, actor_encarregado):
    """
    RFC-03 Seção 6 (G5 + G8):
    Criar um segundo pedido ativo para a mesma `requisicao_id` lança ConflictError.
    Cancelar o primeiro pedido libera a requisição para emissão de novo pedido.
    """
    env = _setup_ambiente_base(actor_admin)
    obra_a = env["obra_a"]
    etapa_a = env["etapa_a"]
    cimento = env["cimento"]
    forn = env["fornecedor"]

    cadastros_service.salvar_insumo_previsto(
        etapa_a["id"], cimento["id"], Decimal("100.000"), actor=actor_admin
    )
    req = compras_service.criar_requisicao(
        obra_a["id"], etapa_a["id"], cimento["id"], Decimal("30.000"), None, actor_encarregado
    )

    # Não pode criar pedido para requisição ainda PENDENTE
    itens = [{"insumo_id": cimento["id"], "quantidade": Decimal("30.000"), "preco_unitario": Decimal("37.00")}]
    with pytest.raises(ValidationError):
        compras_service.criar_pedido_compra(
            obra_a["id"],
            forn["id"],
            itens,
            date(2026, 5, 1),
            "Pedido antes de aprovar",
            actor_admin,
            requisicao_id=req["id"],
        )

    compras_service.aprovar_requisicao_compra(req["id"], Decimal("30.000"), None, actor_admin)

    # Pedido 1 criado com sucesso (G8 = 30 * 37.00 = 1110.00)
    pedido1 = compras_service.criar_pedido_compra(
        obra_a["id"],
        forn["id"],
        itens,
        date(2026, 5, 1),
        "Pedido oficial #1",
        actor_admin,
        requisicao_id=req["id"],
    )
    assert pedido1["status"] == "ABERTO"
    assert to_money(pedido1["valor_total"]) == Decimal("1110.00")

    # G5: Segundo pedido para a mesma requisição ativa deve falhar com ConflictError
    with pytest.raises(ConflictError):
        compras_service.criar_pedido_compra(
            obra_a["id"],
            forn["id"],
            itens,
            date(2026, 5, 2),
            "Pedido duplicado indevido",
            actor_admin,
            requisicao_id=req["id"],
        )

    # Cancelar o Pedido 1 libera a requisição APROVADA_COMPRA para emitir novo pedido
    pedido1_canc = compras_service.cancelar_pedido_compra(pedido1["id"], actor_admin)
    assert pedido1_canc["status"] == "CANCELADO"

    itens_novo = [{"insumo_id": cimento["id"], "quantidade": Decimal("30.000"), "preco_unitario": Decimal("35.50")}]
    pedido2 = compras_service.criar_pedido_compra(
        obra_a["id"],
        forn["id"],
        itens_novo,
        date(2026, 5, 3),
        "Pedido substituto #2",
        actor_admin,
        requisicao_id=req["id"],
    )
    assert pedido2["status"] == "ABERTO"
    assert to_money(pedido2["valor_total"]) == Decimal("1065.00")


def test_recebimento_atomico_pedido_multi_itens(actor_admin, actor_financeiro):
    """
    RFC-03 Seção 6 (RN10 + RN09 + G2 + G8):
    Receber pedido com 2 itens atualiza status para RECEBIDO, incrementa estoque_obra
    com custo médio ponderado correto, cria 2 ENTRADA_COMPRA e 1 DESPESA
    (COMPRA_MATERIAL, EXTERNO, PENDENTE). Perfil FINANCEIRO também pode receber.
    """
    env = _setup_ambiente_base(actor_admin)
    obra_a = env["obra_a"]
    forn = env["fornecedor"]
    cimento = env["cimento"]
    aco = env["aco"]

    # Obra A já possui 10 sacos de cimento @ R$ 25,00 (para validar RN09 ponderado)
    with transaction() as cur:
        estoque_service.registrar_entrada_compra_tx(
            cur,
            obra_id=obra_a["id"],
            insumo_id=cimento["id"],
            quantidade=Decimal("10.000"),
            preco_unitario=Decimal("25.0000"),
            pedido_compra_id=7700,
            usuario_id=actor_admin["id"],
        )

    # Cria pedido com 2 itens:
    # Cimento: 10 * 35.00 = 350.00 -> novo custo médio = (250 + 350) / 20 = 30.0000
    # Aço:     5 * 120.00 = 600.00 -> novo saldo = 5 @ 120.0000
    # Total = R$ 950.00
    itens = [
        {"insumo_id": aco["id"], "quantidade": Decimal("5.000"), "preco_unitario": Decimal("120.00")},
        {"insumo_id": cimento["id"], "quantidade": Decimal("10.000"), "preco_unitario": Decimal("35.00")},
    ]
    dt_pedido = date(2026, 6, 1)
    dt_receb = date(2026, 6, 5)
    dt_venc = date(2026, 7, 5)

    pedido = compras_service.criar_pedido_compra(
        obra_a["id"], forn["id"], itens, dt_pedido, "Pedido multi-itens", actor_admin
    )
    assert to_money(pedido["valor_total"]) == Decimal("950.00")

    itens_db = compras_service.listar_itens_pedido(pedido["id"])
    assert len(itens_db) == 2

    # Recebimento executado por FINANCEIRO (permitido na RFC-03 Seção 4.2)
    recebido = compras_service.receber_pedido_compra(
        pedido["id"], dt_receb, dt_venc, actor_financeiro
    )
    assert recebido["status"] == "RECEBIDO"
    assert recebido["data_recebimento"] == dt_receb.isoformat()

    # Estoque atualizado com custo médio correto (RN09)
    estoque_por_insumo = {
        row["insumo_id"]: row
        for row in estoque_service.listar_estoque_por_obra(obra_a["id"])
    }
    assert to_qty(estoque_por_insumo[cimento["id"]]["quantidade_atual"]) == Decimal("20.000")
    assert to_unit_cost(estoque_por_insumo[cimento["id"]]["custo_medio_unitario"]) == Decimal("30.0000")
    assert to_qty(estoque_por_insumo[aco["id"]]["quantidade_atual"]) == Decimal("5.000")
    assert to_unit_cost(estoque_por_insumo[aco["id"]]["custo_medio_unitario"]) == Decimal("120.0000")

    # 2 movimentações ENTRADA_COMPRA vinculadas ao pedido (mais 1 inicial do setup = 3 no total)
    movs_pedido = [
        m for m in estoque_service.listar_movimentacoes(obra_id=obra_a["id"], tipo="ENTRADA_COMPRA")
        if m["referencia_tabela"] == "pedidos_compra" and m["referencia_id"] == pedido["id"]
    ]
    assert len(movs_pedido) == 2

    # 1 lançamento financeiro DESPESA / EXTERNO / COMPRA_MATERIAL / PENDENTE
    lancs = financeiro_service.listar_lancamentos(obra_id=obra_a["id"])
    assert len(lancs) == 1
    desp = lancs[0]
    assert desp["tipo"] == "DESPESA"
    assert desp["natureza"] == "EXTERNO"
    assert desp["categoria"] == "COMPRA_MATERIAL"
    assert desp["status"] == "PENDENTE"
    assert to_money(desp["valor"]) == Decimal("950.00")
    assert desp["data_competencia"] == dt_receb.isoformat()
    assert desp["data_vencimento"] == dt_venc.isoformat()
    assert desp["origem_tabela"] == "pedidos_compra"
    assert desp["origem_id"] == pedido["id"]
    assert forn["nome_razao_social"] in desp["descricao"]


def test_recebimento_duplo_e_data_invalida(actor_admin):
    """
    RFC-03 Seção 6:
    - data_recebimento < data_pedido lança ValidationError (chk_pedido_datas) e preserva ABERTO.
    - Segundo recebimento do mesmo pedido lança ConflictError.
    - Cancelamento de pedido já RECEBIDO lança ConflictError.
    """
    env = _setup_ambiente_base(actor_admin)
    obra_a = env["obra_a"]
    forn = env["fornecedor"]
    cimento = env["cimento"]

    dt_pedido = date(2026, 6, 10)
    pedido = compras_service.criar_pedido_compra(
        obra_a["id"],
        forn["id"],
        [{"insumo_id": cimento["id"], "quantidade": Decimal("15.000"), "preco_unitario": Decimal("40.00")}],
        dt_pedido,
        None,
        actor_admin,
    )

    # Data anterior à data do pedido -> ValidationError
    with pytest.raises(ValidationError):
        compras_service.receber_pedido_compra(
            pedido["id"], date(2026, 6, 9), date(2026, 7, 9), actor_admin
        )

    # Confirma que não alterou status nem gerou estoque/financeiro
    assert estoque_service.listar_estoque_por_obra(obra_a["id"]) == []
    assert financeiro_service.listar_lancamentos(obra_id=obra_a["id"]) == []

    # Primeiro recebimento válido
    recebido = compras_service.receber_pedido_compra(
        pedido["id"], date(2026, 6, 12), date(2026, 7, 12), actor_admin
    )
    assert recebido["status"] == "RECEBIDO"

    # Segundo recebimento -> ConflictError
    with pytest.raises(ConflictError):
        compras_service.receber_pedido_compra(
            pedido["id"], date(2026, 6, 13), date(2026, 7, 13), actor_admin
        )

    # Cancelamento após RECEBIDO -> ConflictError
    with pytest.raises(ConflictError):
        compras_service.cancelar_pedido_compra(pedido["id"], actor_admin)


def test_g4_validacao_cruzada_e_duplicidade_itens_pedido(actor_admin, actor_encarregado):
    """Valida G4 (etapa de outra obra), insumo inativo, itens duplicados no pedido e obra divergente."""
    env = _setup_ambiente_base(actor_admin)
    obra_a = env["obra_a"]
    etapa_b = env["etapa_b"]
    cimento = env["cimento"]
    forn = env["fornecedor"]

    # G4: etapa_b pertence à obra_b, não obra_a
    with pytest.raises(ValidationError, match="G4"):
        compras_service.analisar_requisicao(
            obra_a["id"], etapa_b["id"], cimento["id"], Decimal("5.000")
        )

    with pytest.raises(ValidationError, match="G4"):
        compras_service.criar_requisicao(
            obra_a["id"], etapa_b["id"], cimento["id"], Decimal("5.000"), None, actor_encarregado
        )

    # Itens com insumo_id duplicado no mesmo pedido (inclusive tipos mistos int/str) -> ValidationError
    itens_dup = [
        {"insumo_id": cimento["id"], "quantidade": Decimal("5.000"), "preco_unitario": Decimal("30.00")},
        {"insumo_id": cimento["id"], "quantidade": Decimal("3.000"), "preco_unitario": Decimal("32.00")},
    ]
    with pytest.raises(ValidationError):
        compras_service.criar_pedido_compra(
            obra_a["id"], forn["id"], itens_dup, date(2026, 6, 1), None, actor_admin
        )

    itens_dup_misto = [
        {"insumo_id": cimento["id"], "quantidade": Decimal("5.000"), "preco_unitario": Decimal("30.00")},
        {"insumo_id": str(cimento["id"]), "quantidade": Decimal("2.000"), "preco_unitario": Decimal("30.00")},
    ]
    with pytest.raises(ValidationError):
        compras_service.criar_pedido_compra(
            obra_a["id"], forn["id"], itens_dup_misto, date(2026, 6, 1), None, actor_admin
        )

    # Insumo inativo não pode ser requisitado nem compor pedido de compra
    aco = env["aco"]
    cadastros_service.definir_status_insumo(aco["id"], False, actor_admin)
    with pytest.raises(ValidationError, match="inativo"):
        compras_service.criar_requisicao(
            obra_a["id"], env["etapa_a"]["id"], aco["id"], Decimal("5.000"), None, actor_encarregado
        )
    with pytest.raises(ValidationError, match="inativo"):
        compras_service.criar_pedido_compra(
            obra_a["id"],
            forn["id"],
            [{"insumo_id": aco["id"], "quantidade": Decimal("5.000"), "preco_unitario": Decimal("45.00")}],
            date(2026, 6, 1),
            None,
            actor_admin,
        )

    # Fornecedor inativo não pode receber pedido de compra
    forn_inativo = cadastros_service.criar_fornecedor(
        "Fornecedor Inativo LTDA",
        "22.333.444/0001-55",
        "Diversos",
        "(87) 3762-9999",
        "inativo@forn.com",
        actor=actor_admin,
    )
    cadastros_service.definir_status_fornecedor(forn_inativo["id"], False, actor_admin)
    with pytest.raises(ValidationError, match="inativo"):
        compras_service.criar_pedido_compra(
            obra_a["id"],
            forn_inativo["id"],
            [{"insumo_id": cimento["id"], "quantidade": Decimal("5.000"), "preco_unitario": Decimal("38.00")}],
            date(2026, 6, 1),
            None,
            actor_admin,
        )

    # Requisição de obra_b usada para criar pedido na obra_a -> ValidationError
    cadastros_service.salvar_insumo_previsto(
        etapa_b["id"], cimento["id"], Decimal("20.000"), actor=actor_admin
    )
    req_b = compras_service.criar_requisicao(
        env["obra_b"]["id"], etapa_b["id"], cimento["id"], Decimal("10.000"), None, actor_encarregado
    )
    compras_service.aprovar_requisicao_compra(req_b["id"], Decimal("10.000"), None, actor_admin)

    with pytest.raises(ValidationError):
        compras_service.criar_pedido_compra(
            obra_a["id"],
            forn["id"],
            [{"insumo_id": cimento["id"], "quantidade": Decimal("10.000"), "preco_unitario": Decimal("35.00")}],
            date(2026, 6, 1),
            None,
            actor_admin,
            requisicao_id=req_b["id"],
        )


def test_rbac_suprimentos_rejeicao_listagens_e_rollback(
    actor_admin, actor_encarregado, actor_financeiro, monkeypatch
):
    """
    Valida RBAC (G7) em todo o ciclo de compras, rejeição, filtros de listagem
    e rollback atômico quando ocorre erro após dar entrada no estoque durante recebimento.
    """
    env = _setup_ambiente_base(actor_admin)
    obra_a = env["obra_a"]
    etapa_a = env["etapa_a"]
    cimento = env["cimento"]
    forn = env["fornecedor"]

    cadastros_service.salvar_insumo_previsto(
        etapa_a["id"], cimento["id"], Decimal("50.000"), actor=actor_admin
    )

    # FINANCEIRO não pode criar requisição
    with pytest.raises(AuthorizationError):
        compras_service.criar_requisicao(
            obra_a["id"], etapa_a["id"], cimento["id"], Decimal("5.000"), None, actor_financeiro
        )

    req = compras_service.criar_requisicao(
        obra_a["id"], etapa_a["id"], cimento["id"], Decimal("5.000"), "Urgente", actor_encarregado
    )

    # ENCARREGADO não pode aprovar, atender transferência, rejeitar nem criar/receber/cancelar pedido
    with pytest.raises(AuthorizationError):
        compras_service.aprovar_requisicao_compra(
            req["id"], Decimal("5.000"), None, actor_encarregado
        )
    with pytest.raises(AuthorizationError):
        compras_service.atender_requisicao_transferencia(
            req["id"], env["obra_b"]["id"], Decimal("5.000"), None, actor_encarregado
        )
    with pytest.raises(AuthorizationError):
        compras_service.rejeitar_requisicao(req["id"], "Motivo inválido", actor_encarregado)

    # Rejeição exige justificativa >= 5 chars
    with pytest.raises(ValidationError):
        compras_service.rejeitar_requisicao(req["id"], "Nao", actor_admin)

    rejeitada = compras_service.rejeitar_requisicao(
        req["id"], "Material substituído no projeto", actor_admin
    )
    assert rejeitada["status"] == "REJEITADA"
    assert to_qty(rejeitada["quantidade_aprovada"]) == Decimal("0.000")

    assert len(compras_service.listar_requisicoes(obra_id=obra_a["id"], status="REJEITADA")) == 1
    assert compras_service.listar_requisicoes(obra_id=obra_a["id"], status="PENDENTE") == []

    # Pedido para testar RBAC e rollback atômico no recebimento
    pedido = compras_service.criar_pedido_compra(
        obra_a["id"],
        forn["id"],
        [{"insumo_id": cimento["id"], "quantidade": Decimal("8.000"), "preco_unitario": Decimal("40.00")}],
        date(2026, 6, 15),
        None,
        actor_admin,
    )
    assert len(compras_service.listar_pedidos_compra(obra_id=obra_a["id"], status="ABERTO")) == 1

    with pytest.raises(AuthorizationError):
        compras_service.receber_pedido_compra(
            pedido["id"], date(2026, 6, 16), date(2026, 7, 16), actor_encarregado
        )
    with pytest.raises(AuthorizationError):
        compras_service.cancelar_pedido_compra(pedido["id"], actor_financeiro)

    # Simula falha no motor financeiro após movimentar estoque no recebimento -> rollback total
    def _falhar_financeiro(*args, **kwargs):
        raise RuntimeError("Falha simulada no lançamento financeiro do recebimento")

    monkeypatch.setattr(financeiro_service, "criar_lancamento_tx", _falhar_financeiro)

    with pytest.raises(RuntimeError, match="Falha simulada"):
        compras_service.receber_pedido_compra(
            pedido["id"], date(2026, 6, 16), date(2026, 7, 16), actor_admin
        )

    # Pedido deve voltar para ABERTO, estoque e movimentações zerados
    pedidos_abertos = compras_service.listar_pedidos_compra(obra_id=obra_a["id"], status="ABERTO")
    assert len(pedidos_abertos) == 1
    assert pedidos_abertos[0]["data_recebimento"] is None
    assert estoque_service.listar_estoque_por_obra(obra_a["id"]) == []
    assert estoque_service.listar_movimentacoes(obra_id=obra_a["id"]) == []
    assert financeiro_service.listar_lancamentos(obra_id=obra_a["id"]) == []


def test_g8_sincronizacao_valor_total_e_recebimento_bonificado(actor_admin, actor_financeiro):
    """
    Valida RFC-00 G8 + RN10:
    1. Se pedidos_compra.valor_total divergir da soma dos subtotais dos itens, o recebimento
       recalcula e sincroniza valor_total usando total_itens, respeitando VARCHAR(255) da descrição.
    2. Recebimento de pedido bonificado (preco_unitario = 0.00) movimenta estoque sem criar título R$ 0,00.
    """
    env = _setup_ambiente_base(actor_admin)
    obra_a = env["obra_a"]
    cimento = env["cimento"]

    forn_longo = cadastros_service.criar_fornecedor(
        "Fornecedor " + ("X" * 245),
        "33.444.555/0001-66",
        "Materiais",
        "(87) 3761-1111",
        "longo@forn.com",
        actor=actor_admin,
    )

    pedido = compras_service.criar_pedido_compra(
        obra_a["id"],
        forn_longo["id"],
        [{"insumo_id": cimento["id"], "quantidade": Decimal("10.000"), "preco_unitario": Decimal("40.00")}],
        date(2026, 6, 1),
        None,
        actor_admin,
    )
    # Simula dessincronização no cabeçalho do pedido antes do recebimento (G8)
    with transaction() as cur:
        compras_repo.atualizar_valor_total_pedido(cur, pedido["id"], Decimal("999.99"))

    recebido = compras_service.receber_pedido_compra(
        pedido["id"], date(2026, 6, 2), date(2026, 7, 2), actor_financeiro
    )
    assert recebido["status"] == "RECEBIDO"
    assert to_money(recebido["valor_total"]) == Decimal("400.00")

    lancs = financeiro_service.listar_lancamentos(obra_id=obra_a["id"])
    assert len(lancs) == 1
    assert to_money(lancs[0]["valor"]) == Decimal("400.00")
    assert len(lancs[0]["descricao"]) <= 255

    # Pedido bonificado (preço 0.00): entra no estoque e não gera lançamento financeiro <= 0
    pedido_bonif = compras_service.criar_pedido_compra(
        obra_a["id"],
        env["fornecedor"]["id"],
        [{"insumo_id": env["aco"]["id"], "quantidade": Decimal("5.000"), "preco_unitario": Decimal("0.00")}],
        date(2026, 6, 3),
        "Amostra bonificada",
        actor_admin,
    )
    assert to_money(pedido_bonif["valor_total"]) == Decimal("0.00")
    compras_service.receber_pedido_compra(
        pedido_bonif["id"], date(2026, 6, 4), date(2026, 6, 4), actor_admin
    )
    pos_aco = [
        item for item in estoque_service.listar_estoque_por_obra(obra_a["id"])
        if item["insumo_id"] == env["aco"]["id"]
    ]
    assert len(pos_aco) == 1
    assert to_qty(pos_aco[0]["quantidade_atual"]) == Decimal("5.000")
    assert to_unit_cost(pos_aco[0]["custo_medio_unitario"]) == Decimal("0.0000")
    assert len(financeiro_service.listar_lancamentos(obra_id=obra_a["id"])) == 1


def test_rn06_reavaliacao_apos_consumo_e_transferencia_com_alerta(actor_admin, actor_encarregado):
    """
    Valida RN06 na aprovação após mudança de avanço físico entre solicitação e aprovação,
    fronteira de 9 vs 10 caracteres, validação fail-fast de PO parcial e transferência com RN06/rollback.
    """
    env = _setup_ambiente_base(actor_admin)
    obra_a = env["obra_a"]
    obra_b = env["obra_b"]
    etapa_a = env["etapa_a"]
    cimento = env["cimento"]

    cadastros_service.salvar_insumo_previsto(
        etapa_a["id"], cimento["id"], Decimal("100.000"), actor=actor_admin
    )
    # 10 consumidos e 0 saldo com P=50%: proj_rest = 10, limite 110% = 11 -> pedido 10 entra SEM alerta
    _seed_consumo_e_saldo(
        actor_admin,
        actor_encarregado,
        obra_a["id"],
        etapa_a["id"],
        cimento["id"],
        qtd_entrada=Decimal("10.000"),
        custo_unit=Decimal("38.0000"),
        qtd_consumo=Decimal("10.000"),
    )
    operacional_service.atualizar_avanco_fisico_etapa(actor_encarregado, etapa_a["id"], "50.00")

    req = compras_service.criar_requisicao(
        obra_a["id"], etapa_a["id"], cimento["id"], Decimal("10.000"), None, actor_encarregado
    )
    assert bool(req["alerta_estouro"]) is False

    # Antes da aprovação, a etapa avança para 80% -> proj_rest = 2.5, limite = 2.750!
    operacional_service.atualizar_avanco_fisico_etapa(actor_encarregado, etapa_a["id"], "80.00")

    # Fail-fast: informar apenas fornecedor_id sem preco_unitario ou preço negativo não altera status
    with pytest.raises(ValidationError):
        compras_service.aprovar_requisicao_compra(
            req["id"],
            Decimal("10.000"),
            "Justificativa técnica válida suficiente",
            actor_admin,
            fornecedor_id=env["fornecedor"]["id"],
        )
    with pytest.raises(ValidationError):
        compras_service.aprovar_requisicao_compra(
            req["id"],
            Decimal("10.000"),
            "Justificativa técnica válida suficiente",
            actor_admin,
            fornecedor_id=env["fornecedor"]["id"],
            preco_unitario=Decimal("-1.00"),
        )
    assert compras_service.listar_requisicoes(obra_id=obra_a["id"], status="PENDENTE")[0]["id"] == req["id"]

    # Reavaliação RN06 na aprovação exige justificativa >= 10 chars (9 chars falha, 10 chars passa)
    with pytest.raises(ValidationError):
        compras_service.aprovar_requisicao_compra(
            req["id"], Decimal("10.000"), "123456789", actor_admin
        )

    # Atendimento por transferência com alerta ativo: também exige >= 10 chars e faz rollback sem saldo
    with pytest.raises(ValidationError):
        compras_service.atender_requisicao_transferencia(
            req["id"], obra_b["id"], Decimal("10.000"), "Curta", actor_admin
        )
    with pytest.raises(InsufficientStockError):
        compras_service.atender_requisicao_transferencia(
            req["id"],
            obra_b["id"],
            Decimal("10.000"),
            "Justificativa >= 10 chars para transferência sem saldo.",
            actor_admin,
        )
    assert compras_service.listar_requisicoes(obra_id=obra_a["id"], status="PENDENTE")[0]["id"] == req["id"]

    # Com saldo suficiente na obra B e exatamente 10 caracteres, conclui com alerta atualizado
    with transaction() as cur:
        estoque_service.registrar_entrada_compra_tx(
            cur,
            obra_id=obra_b["id"],
            insumo_id=cimento["id"],
            quantidade=Decimal("15.000"),
            preco_unitario=Decimal("35.0000"),
            pedido_compra_id=9902,
            usuario_id=actor_admin["id"],
        )
    atendida = compras_service.atender_requisicao_transferencia(
        req["id"], obra_b["id"], Decimal("10.000"), "1234567890", actor_admin
    )
    assert atendida["status"] == "ATENDIDA_TRANSFERENCIA"
    assert bool(atendida["alerta_estouro"]) is True
    assert "RN05" in atendida["detalhe_alerta"]


def test_assinaturas_legadas_ids_invalidos_e_actor_malformado(actor_admin, actor_encarregado):
    """
    Testes de regressão da auditoria:
    - Rejeição limpa de IDs inválidos (bool, float, str não numérica, <= 0) com ValidationError.
    - Normalização de IDs numéricos em string sem falso positivo de G4.
    - Actor vazio ({}) ou não-Mapping ('ADMIN') rejeitado com AuthorizationError (sem AttributeError).
    - Assinatura legada de 6 args em criar_requisicao propaga `cur` na mesma transação.
    - Bloqueio de ENCARREGADO ao criar ou cancelar pedido de compra.
    """
    env = _setup_ambiente_base(actor_admin)
    obra_a = env["obra_a"]
    etapa_a = env["etapa_a"]
    cimento = env["cimento"]
    forn = env["fornecedor"]

    cadastros_service.salvar_insumo_previsto(
        etapa_a["id"], cimento["id"], Decimal("50.000"), actor=actor_admin
    )

    # Normalização de IDs em string sem falso G4
    diag_str = compras_service.analisar_requisicao(
        str(obra_a["id"]), str(etapa_a["id"]), str(cimento["id"]), Decimal("5.000")
    )
    assert diag_str["alerta_estouro"] is False

    # IDs inválidos -> ValidationError
    for bad_id in (True, 1.5, "abc", 0, -3):
        with pytest.raises(ValidationError):
            compras_service.analisar_requisicao(bad_id, etapa_a["id"], cimento["id"], Decimal("1.000"))
        with pytest.raises(ValidationError):
            compras_service.listar_pedidos_compra(obra_id=bad_id)

    # Actor vazio ({}) e não-Mapping ('ADMIN') -> AuthorizationError (sem AttributeError)
    for bad_actor in ({}, "ADMIN", None):
        with pytest.raises(AuthorizationError):
            compras_service.criar_requisicao(
                bad_actor, obra_a["id"], etapa_a["id"], cimento["id"], "5.000"
            )
        with pytest.raises(AuthorizationError):
            compras_service.criar_requisicao(
                obra_a["id"], etapa_a["id"], cimento["id"], Decimal("5.000"), None, bad_actor
            )
        with pytest.raises(AuthorizationError):
            compras_service.rejeitar_requisicao(bad_actor, 1, "Motivo longo suficiente")
        with pytest.raises(AuthorizationError):
            compras_service.criar_pedido_compra(
                bad_actor,
                obra_a["id"],
                forn["id"],
                [{"insumo_id": cimento["id"], "quantidade": Decimal("1.000"), "preco_unitario": Decimal("10.00")}],
            )
        with pytest.raises(AuthorizationError):
            compras_service.receber_pedido_compra(1, date(2026, 6, 1), date(2026, 7, 1), bad_actor)

    # ENCARREGADO não pode criar nem cancelar pedido de compra
    with pytest.raises(AuthorizationError):
        compras_service.criar_pedido_compra(
            obra_a["id"],
            forn["id"],
            [{"insumo_id": cimento["id"], "quantidade": Decimal("2.000"), "preco_unitario": Decimal("38.00")}],
            date(2026, 6, 1),
            None,
            actor_encarregado,
        )
    pedido = compras_service.criar_pedido_compra(
        obra_a["id"],
        forn["id"],
        [{"insumo_id": cimento["id"], "quantidade": Decimal("2.000"), "preco_unitario": Decimal("38.00")}],
        date(2026, 6, 1),
        None,
        actor_admin,
    )
    with pytest.raises(AuthorizationError):
        compras_service.cancelar_pedido_compra(pedido["id"], actor_encarregado)

    # Assinatura legada de 6 argumentos com cursor posicional (`cur`) compartilha transação e sofre rollback
    class _AbortTx(RuntimeError):
        pass

    with pytest.raises(_AbortTx):
        with transaction() as cur:
            req_tx = compras_service.criar_requisicao(
                actor_encarregado, obra_a["id"], etapa_a["id"], cimento["id"], "4.000", cur
            )
            assert req_tx["obra_id"] == obra_a["id"]
            raise _AbortTx("Força rollback para provar compartilhamento de cur")

    assert compras_service.listar_requisicoes(obra_id=obra_a["id"]) == []
