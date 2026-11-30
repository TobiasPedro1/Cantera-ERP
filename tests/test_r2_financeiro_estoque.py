"""
Suíte de Testes de Integração da Rodada 2 (RFC-02):
Core Transacional — Financeiro (Escrita/Liquidação) & Estoque Multi-Obra e Transferências.

Cobre rigorosamente os 9 casos obrigatórios da Seção 5 da RFC-02:
  1. test_custo_medio_ponderado_multiplas_entradas
  2. test_proibicao_estoque_negativo
  3. test_transferencia_atomica_entre_obras
  4. test_transferencia_mesma_obra_bloqueada
  5. test_transferencia_custo_zero_nao_quebra_financeiro
  6. test_fluxo_solicitacao_encarregado_aprovacao_admin
  7. test_ajuste_inventario_positivo_e_negativo
  8. test_financeiro_manual_liquidacao_e_bloqueio_cancelamento_automatico
  9. test_rollback_atomico_em_falha_simulada
"""
from datetime import date, timedelta
from decimal import Decimal
import pytest

from config.database import transaction
from repositories import compras_repo
from services import cadastros_service, compras_service, estoque_service, financeiro_service
from services.exceptions import (
    AuthorizationError,
    ConflictError,
    InsufficientStockError,
    ValidationError,
)
from services.money import to_money, to_qty, to_unit_cost


def _setup_obras_e_insumo(actor_admin, custo_referencia: str = "35.00"):
    cli = cadastros_service.criar_cliente(
        "Construtora Cantera Teste R2",
        "12.345.678/0001-90",
        "(87) 3761-1000",
        "r2@cantera.com",
        actor=actor_admin,
    )
    obra_a = cadastros_service.criar_obra(
        cli["id"],
        "Obra A - Residencial Sul",
        "Av. Sul, 100",
        "800000.00",
        "550000.00",
        None,
        None,
        actor=actor_admin,
    )
    obra_b = cadastros_service.criar_obra(
        cli["id"],
        "Obra B - Galpão Norte",
        "Rodovia Norte, Km 12",
        "600000.00",
        "420000.00",
        None,
        None,
        actor=actor_admin,
    )
    insumo = cadastros_service.criar_insumo(
        "CIM-R2",
        "Cimento CP-II 50kg",
        "Cimento",
        "saco",
        custo_referencia,
        actor=actor_admin,
    )
    return cli, obra_a, obra_b, insumo


def test_custo_medio_ponderado_multiplas_entradas(actor_admin):
    """
    Entrada de 10 un a R$ 30,00 + entrada de 20 un a R$ 45,00
    -> saldo = 30.000, custo médio = 40.0000 (exato em Decimal).
    """
    _, obra_a, _, insumo = _setup_obras_e_insumo(actor_admin)

    with transaction() as cur:
        mov1 = estoque_service.registrar_entrada_compra_tx(
            cur,
            obra_id=obra_a["id"],
            insumo_id=insumo["id"],
            quantidade=Decimal("10.000"),
            preco_unitario=Decimal("30.0000"),
            pedido_compra_id=1001,
            usuario_id=actor_admin["id"],
        )
        mov2 = estoque_service.registrar_entrada_compra_tx(
            cur,
            obra_id=obra_a["id"],
            insumo_id=insumo["id"],
            quantidade=Decimal("20.000"),
            preco_unitario=Decimal("45.0000"),
            pedido_compra_id=1002,
            usuario_id=actor_admin["id"],
        )

    assert mov1["tipo"] == "ENTRADA_COMPRA"
    assert mov2["tipo"] == "ENTRADA_COMPRA"

    estoque = estoque_service.listar_estoque_por_obra(obra_id=obra_a["id"])
    assert len(estoque) == 1
    assert to_qty(estoque[0]["quantidade_atual"]) == Decimal("30.000")
    assert to_unit_cost(estoque[0]["custo_medio_unitario"]) == Decimal("40.0000")

    movs = estoque_service.listar_movimentacoes(
        obra_id=obra_a["id"],
        insumo_id=insumo["id"],
        tipo="ENTRADA_COMPRA",
        data_inicio=date.today() - timedelta(days=1),
        data_fim=date.today() + timedelta(days=1),
    )
    assert len(movs) == 2


def test_proibicao_estoque_negativo(actor_admin, actor_encarregado):
    """
    Saída ou transferência maior que saldo lança InsufficientStockError
    sem criar linha em movimentacoes_estoque. Também valida G4 (etapa de outra obra).
    """
    _, obra_a, obra_b, insumo = _setup_obras_e_insumo(actor_admin)
    etapa_a = cadastros_service.criar_etapa_obra(obra_a["id"], "Fundação A", 1, "25000.00", actor=actor_admin)
    etapa_b = cadastros_service.criar_etapa_obra(obra_b["id"], "Fundação B", 1, "20000.00", actor=actor_admin)

    # Sem saldo na Obra A -> consumo e transferência bloqueados
    with pytest.raises(InsufficientStockError):
        estoque_service.registrar_saida_consumo(
            actor_encarregado, obra_a["id"], etapa_a["id"], insumo["id"], Decimal("1.000")
        )

    # Entrada de 5.000 unidades na Obra A
    estoque_service.realizar_ajuste_inventario(
        obra_a["id"], insumo["id"], "ENTRADA", Decimal("5.000"), "Saldo inicial de obra", actor_admin
    )

    # Tentativa de consumo acima do saldo (6 > 5)
    with pytest.raises(InsufficientStockError):
        estoque_service.registrar_saida_consumo(
            actor_encarregado, obra_a["id"], etapa_a["id"], insumo["id"], Decimal("6.000")
        )

    # Tentativa de transferência acima do saldo (6 > 5)
    with pytest.raises(InsufficientStockError):
        estoque_service.executar_transferencia_direta(
            obra_a["id"], obra_b["id"], insumo["id"], Decimal("6.000"), "Excesso", actor_admin
        )

    # G4: Etapa pertencente à Obra B não pode ser consumida na Obra A
    with pytest.raises(ValidationError):
        estoque_service.registrar_saida_consumo(
            actor_encarregado, obra_a["id"], etapa_b["id"], insumo["id"], Decimal("2.000")
        )

    # Apenas 1 movimentação (o ajuste inicial) deve existir e saldo segue intacto em 5.000
    movs = estoque_service.listar_movimentacoes(obra_id=obra_a["id"])
    assert len(movs) == 1
    assert movs[0]["tipo"] == "AJUSTE_INVENTARIO"

    pos = estoque_service.listar_estoque_por_obra(obra_id=obra_a["id"])
    assert len(pos) == 1
    assert to_qty(pos[0]["quantidade_atual"]) == Decimal("5.000")


def test_transferencia_atomica_entre_obras(actor_admin):
    """
    Transfere 5 un da Obra A (custo médio R$ 40) para Obra B (já tinha 5 un a R$ 60):
    - Obra A cai para 5 un (custo médio 40.0000);
    - Obra B sobe para 10 un com custo médio 50.0000;
    - Gera SAIDA_TRANSFERENCIA + ENTRADA_TRANSFERENCIA;
    - Gera TRANSFERENCIA_CREDITO R$ 200 (Obra A) e TRANSFERENCIA_DEBITO R$ 200 (Obra B),
      ambos INTERNO e LIQUIDADO com data_pagamento.
    """
    _, obra_a, obra_b, insumo = _setup_obras_e_insumo(actor_admin)

    with transaction() as cur:
        estoque_service.registrar_entrada_compra_tx(
            cur,
            obra_id=obra_a["id"],
            insumo_id=insumo["id"],
            quantidade=Decimal("10.000"),
            preco_unitario=Decimal("40.0000"),
            pedido_compra_id=2001,
            usuario_id=actor_admin["id"],
        )
        estoque_service.registrar_entrada_compra_tx(
            cur,
            obra_id=obra_b["id"],
            insumo_id=insumo["id"],
            quantidade=Decimal("5.000"),
            preco_unitario=Decimal("60.0000"),
            pedido_compra_id=2002,
            usuario_id=actor_admin["id"],
        )

    transf = estoque_service.executar_transferencia_direta(
        obra_a["id"],
        obra_b["id"],
        insumo["id"],
        Decimal("5.000"),
        "Remanejamento de estoque excedente",
        actor_admin,
    )

    assert transf["status"] == "CONCLUIDA"
    assert to_qty(transf["quantidade"]) == Decimal("5.000")
    assert to_unit_cost(transf["custo_unitario"]) == Decimal("40.0000")
    assert to_money(transf["valor_total"]) == Decimal("200.00")

    pos_a = estoque_service.listar_estoque_por_obra(obra_id=obra_a["id"])
    pos_b = estoque_service.listar_estoque_por_obra(obra_id=obra_b["id"])
    assert to_qty(pos_a[0]["quantidade_atual"]) == Decimal("5.000")
    assert to_unit_cost(pos_a[0]["custo_medio_unitario"]) == Decimal("40.0000")
    assert to_qty(pos_b[0]["quantidade_atual"]) == Decimal("10.000")
    assert to_unit_cost(pos_b[0]["custo_medio_unitario"]) == Decimal("50.0000")

    movs_saida = estoque_service.listar_movimentacoes(obra_id=obra_a["id"], tipo="SAIDA_TRANSFERENCIA")
    movs_entrada = estoque_service.listar_movimentacoes(obra_id=obra_b["id"], tipo="ENTRADA_TRANSFERENCIA")
    assert len(movs_saida) == 1
    assert to_qty(movs_saida[0]["quantidade"]) == Decimal("5.000")
    assert to_unit_cost(movs_saida[0]["custo_unitario_snapshot"]) == Decimal("40.0000")
    assert len(movs_entrada) == 1
    assert to_qty(movs_entrada[0]["quantidade"]) == Decimal("5.000")
    assert to_unit_cost(movs_entrada[0]["custo_unitario_snapshot"]) == Decimal("40.0000")

    lanc_a = financeiro_service.listar_lancamentos(obra_id=obra_a["id"])
    assert len(lanc_a) == 1
    assert lanc_a[0]["tipo"] == "TRANSFERENCIA_CREDITO"
    assert lanc_a[0]["natureza"] == "INTERNO"
    assert lanc_a[0]["categoria"] == "TRANSFERENCIA_OBRA"
    assert lanc_a[0]["status"] == "LIQUIDADO"
    assert lanc_a[0]["data_pagamento"] is not None
    assert lanc_a[0]["origem_tabela"] == "transferencias_obras"
    assert lanc_a[0]["origem_id"] == transf["id"]
    assert to_money(lanc_a[0]["valor"]) == Decimal("200.00")

    lanc_b = financeiro_service.listar_lancamentos(obra_id=obra_b["id"])
    assert len(lanc_b) == 1
    assert lanc_b[0]["tipo"] == "TRANSFERENCIA_DEBITO"
    assert lanc_b[0]["natureza"] == "INTERNO"
    assert lanc_b[0]["categoria"] == "TRANSFERENCIA_OBRA"
    assert lanc_b[0]["status"] == "LIQUIDADO"
    assert lanc_b[0]["data_pagamento"] is not None
    assert lanc_b[0]["origem_tabela"] == "transferencias_obras"
    assert lanc_b[0]["origem_id"] == transf["id"]
    assert to_money(lanc_b[0]["valor"]) == Decimal("200.00")

    # Efeito líquido zero no consolidado da empresa (RN15)
    consolidado = financeiro_service.obter_resultado_consolidado_empresa()
    assert to_money(consolidado["resultado_consolidado"]) == Decimal("0.00")

    # Transferência no sentido inverso (obra_maior -> obra_menor) valida ordenação determinística de locks (G2)
    transf_volta = estoque_service.executar_transferencia_direta(
        obra_b["id"],
        obra_a["id"],
        insumo["id"],
        Decimal("2.000"),
        "Retorno parcial para Obra A",
        actor_admin,
    )
    assert transf_volta["status"] == "CONCLUIDA"
    assert to_money(transf_volta["valor_total"]) == Decimal("100.00")  # 2 * 50.00


def test_transferencia_mesma_obra_bloqueada(actor_admin, actor_encarregado):
    """obra_origem_id == obra_destino_id lança ValidationError."""
    _, obra_a, _, insumo = _setup_obras_e_insumo(actor_admin)
    estoque_service.realizar_ajuste_inventario(
        obra_a["id"], insumo["id"], "ENTRADA", Decimal("10.000"), "Estoque inicial", actor_admin
    )

    with pytest.raises(ValidationError):
        estoque_service.executar_transferencia_direta(
            obra_a["id"], obra_a["id"], insumo["id"], Decimal("2.000"), "Mesma obra", actor_admin
        )

    with pytest.raises(ValidationError):
        estoque_service.solicitar_transferencia(
            obra_a["id"], obra_a["id"], insumo["id"], Decimal("2.000"), "Mesma obra", actor_encarregado
        )


def test_transferencia_custo_zero_nao_quebra_financeiro(actor_admin):
    """
    Insumo com custo médio 0.0000 transfere estoque com sucesso sem tentar inserir
    valor = 0 em lancamentos_financeiros (que possui CHECK valor > 0).
    """
    _, obra_a, obra_b, insumo = _setup_obras_e_insumo(actor_admin, custo_referencia="0.00")

    estoque_service.realizar_ajuste_inventario(
        obra_a["id"],
        insumo["id"],
        "ENTRADA",
        Decimal("10.000"),
        "Doação de material sem custo contábil",
        actor_admin,
        custo_unitario_override="0.0000",
    )

    transf = estoque_service.executar_transferencia_direta(
        obra_a["id"],
        obra_b["id"],
        insumo["id"],
        Decimal("4.000"),
        "Transferência a custo zero",
        actor_admin,
    )

    assert transf["status"] == "CONCLUIDA"
    assert to_unit_cost(transf["custo_unitario"]) == Decimal("0.0000")
    assert to_money(transf["valor_total"]) == Decimal("0.00")

    pos_a = estoque_service.listar_estoque_por_obra(obra_id=obra_a["id"])
    pos_b = estoque_service.listar_estoque_por_obra(obra_id=obra_b["id"])
    assert to_qty(pos_a[0]["quantidade_atual"]) == Decimal("6.000")
    assert to_qty(pos_b[0]["quantidade_atual"]) == Decimal("4.000")
    assert to_unit_cost(pos_b[0]["custo_medio_unitario"]) == Decimal("0.0000")

    # Nenhum lançamento financeiro deve ser gerado quando valor_total == 0.00
    assert financeiro_service.listar_lancamentos() == []


def test_fluxo_solicitacao_encarregado_aprovacao_admin(actor_admin, actor_encarregado, actor_financeiro):
    """
    ENCARREGADO cria transferência PENDENTE;
    ENCARREGADO tentando aprovar recebe AuthorizationError;
    ENGENHEIRO_ADMIN aprova e efetiva.
    """
    _, obra_a, obra_b, insumo = _setup_obras_e_insumo(actor_admin)

    estoque_service.realizar_ajuste_inventario(
        obra_a["id"], insumo["id"], "ENTRADA", Decimal("20.000"), "Entrada inicial", actor_admin, "30.00"
    )

    # FINANCEIRO não pode solicitar transferência
    with pytest.raises(AuthorizationError):
        estoque_service.solicitar_transferencia(
            obra_a["id"], obra_b["id"], insumo["id"], Decimal("5.000"), "Tentativa financeiro", actor_financeiro
        )

    # ENCARREGADO solicita transferência -> nasce PENDENTE sem movimentar estoque
    sol = estoque_service.solicitar_transferencia(
        obra_a["id"],
        obra_b["id"],
        insumo["id"],
        Decimal("8.000"),
        "Necessário na frente de serviço B",
        actor_encarregado,
    )
    assert sol["status"] == "PENDENTE"
    assert sol["solicitado_por"] == actor_encarregado["id"]
    assert sol["aprovado_por"] is None
    assert to_qty(estoque_service.listar_estoque_por_obra(obra_id=obra_a["id"])[0]["quantidade_atual"]) == Decimal("20.000")
    assert estoque_service.listar_estoque_por_obra(obra_id=obra_b["id"]) == []

    # ENCARREGADO tentando aprovar ou executar diretamente -> AuthorizationError
    with pytest.raises(AuthorizationError):
        estoque_service.aprovar_transferencia_pendente(sol["id"], actor_encarregado)

    with pytest.raises(AuthorizationError):
        estoque_service.executar_transferencia_direta(
            obra_a["id"], obra_b["id"], insumo["id"], Decimal("8.000"), "Direta encarregado", actor_encarregado
        )

    # ENGENHEIRO_ADMIN aprova e efetiva
    aprovada = estoque_service.aprovar_transferencia_pendente(sol["id"], actor_admin)
    assert aprovada["status"] == "CONCLUIDA"
    assert aprovada["aprovado_por"] == actor_admin["id"]
    assert to_money(aprovada["valor_total"]) == Decimal("240.00")

    assert to_qty(estoque_service.listar_estoque_por_obra(obra_id=obra_a["id"])[0]["quantidade_atual"]) == Decimal("12.000")
    assert to_qty(estoque_service.listar_estoque_por_obra(obra_id=obra_b["id"])[0]["quantidade_atual"]) == Decimal("8.000")

    # Reaprovação ou cancelamento de transferência já concluída lança ConflictError
    with pytest.raises(ConflictError):
        estoque_service.aprovar_transferencia_pendente(sol["id"], actor_admin)
    with pytest.raises(ConflictError):
        estoque_service.cancelar_transferencia(sol["id"], actor_admin)

    # Fluxo de cancelamento de transferência pendente
    sol2 = estoque_service.solicitar_transferencia(
        obra_a["id"], obra_b["id"], insumo["id"], Decimal("2.000"), "Pedido duplicado", actor_encarregado
    )
    cancelada = estoque_service.cancelar_transferencia(sol2["id"], actor_admin)
    assert cancelada["status"] == "CANCELADA"
    pendentes = estoque_service.listar_transferencias(obra_id=obra_a["id"], status="PENDENTE")
    assert pendentes == []

    # Vinculada a uma requisição: aprovação da transferência atualiza requisição para ATENDIDA_TRANSFERENCIA
    etapa_b = cadastros_service.criar_etapa_obra(obra_b["id"], "Estrutura B", 1, "30000.00", actor=actor_admin)
    req = compras_service.criar_requisicao(actor_encarregado, obra_b["id"], etapa_b["id"], insumo["id"], Decimal("3.000"))
    sol_req = estoque_service.solicitar_transferencia(
        obra_a["id"],
        obra_b["id"],
        insumo["id"],
        Decimal("3.000"),
        "Atendimento da requisição via realocação",
        actor_encarregado,
        requisicao_id=req["id"],
    )
    transf_req = estoque_service.aprovar_transferencia_pendente(sol_req["id"], actor_admin)
    assert transf_req["status"] == "CONCLUIDA"
    with transaction() as cur:
        req_atualizada = compras_repo.buscar_requisicao_por_id(cur, req["id"])
    assert req_atualizada["status"] == "ATENDIDA_TRANSFERENCIA"


def test_ajuste_inventario_positivo_e_negativo(actor_admin, actor_encarregado):
    """
    Valida prefixo '[AJUSTE +]' / '[AJUSTE -]', exigência de justificativa (>= 5 chars)
    e bloqueio de ajuste negativo acima do saldo.
    """
    _, obra_a, _, insumo = _setup_obras_e_insumo(actor_admin, custo_referencia="42.00")

    # RBAC: Encarregado não pode realizar ajuste de inventário
    with pytest.raises(AuthorizationError):
        estoque_service.realizar_ajuste_inventario(
            obra_a["id"], insumo["id"], "ENTRADA", Decimal("5.000"), "Ajuste indevido", actor_encarregado
        )

    # Direção inválida ou justificativa curta (< 5 chars)
    with pytest.raises(ValidationError):
        estoque_service.realizar_ajuste_inventario(
            obra_a["id"], insumo["id"], "INVALIDA", Decimal("5.000"), "Justificativa valida", actor_admin
        )
    with pytest.raises(ValidationError):
        estoque_service.realizar_ajuste_inventario(
            obra_a["id"], insumo["id"], "ENTRADA", Decimal("5.000"), "abc", actor_admin
        )

    # Entrada sem override em saldo zero usa insumos.custo_referencia (42.00)
    mov_ent = estoque_service.realizar_ajuste_inventario(
        obra_a["id"], insumo["id"], "ENTRADA", Decimal("10.000"), "Contagem física inicial", actor_admin
    )
    assert mov_ent["tipo"] == "AJUSTE_INVENTARIO"
    assert mov_ent["observacao"] == "[AJUSTE +] Contagem física inicial"
    assert to_unit_cost(mov_ent["custo_unitario_snapshot"]) == Decimal("42.0000")

    # Tentativa de ajuste negativo maior que o saldo (11 > 10) -> InsufficientStockError
    with pytest.raises(InsufficientStockError):
        estoque_service.realizar_ajuste_inventario(
            obra_a["id"], insumo["id"], "SAIDA", Decimal("11.000"), "Perda por avaria", actor_admin
        )

    # Ajuste negativo válido
    mov_sai = estoque_service.realizar_ajuste_inventario(
        obra_a["id"], insumo["id"], "SAIDA", Decimal("3.500"), "Sacos rasgados no transporte", actor_admin
    )
    assert mov_sai["tipo"] == "AJUSTE_INVENTARIO"
    assert mov_sai["observacao"] == "[AJUSTE -] Sacos rasgados no transporte"

    pos = estoque_service.listar_estoque_por_obra(obra_id=obra_a["id"])
    assert len(pos) == 1
    assert to_qty(pos[0]["quantidade_atual"]) == Decimal("6.500")
    assert to_unit_cost(pos[0]["custo_medio_unitario"]) == Decimal("42.0000")


def test_financeiro_manual_liquidacao_e_bloqueio_cancelamento_automatico(
    actor_admin, actor_encarregado, actor_financeiro
):
    """
    Cria despesa da sede (obra_id=None), liquida com data_pagamento,
    impede liquidação dupla (ConflictError) e impede cancelar lançamento
    vindo de transferência (origem_tabela IS NOT NULL).
    """
    _, obra_a, obra_b, insumo = _setup_obras_e_insumo(actor_admin)

    # RBAC: Encarregado bloqueado no financeiro (criação, liquidação e cancelamento)
    with pytest.raises(AuthorizationError):
        financeiro_service.criar_lancamento_manual(
            None, "DESPESA", "DESPESA_ADMIN", "Aluguel sede", "1500.00", date(2026, 4, 1), date(2026, 4, 5), actor_encarregado
        )

    # Cria despesa manual da sede (obra_id=None)
    desp_sede = financeiro_service.criar_lancamento_manual(
        None,
        "DESPESA",
        "DESPESA_ADMIN",
        "Aluguel do escritório central",
        Decimal("1500.00"),
        date(2026, 4, 1),
        date(2026, 4, 10),
        actor_financeiro,
    )
    assert desp_sede["obra_id"] is None
    assert desp_sede["natureza"] == "EXTERNO"
    assert desp_sede["status"] == "PENDENTE"
    assert desp_sede["origem_tabela"] is None

    with pytest.raises(AuthorizationError):
        financeiro_service.liquidar_lancamento(desp_sede["id"], date(2026, 4, 8), actor_encarregado)
    with pytest.raises(AuthorizationError):
        financeiro_service.cancelar_lancamento_manual(desp_sede["id"], actor_encarregado)

    sede_list = financeiro_service.listar_lancamentos(apenas_sem_obra=True)
    assert len(sede_list) == 1
    assert sede_list[0]["id"] == desp_sede["id"]

    # Liquida com data_pagamento explícita
    liquidado = financeiro_service.liquidar_lancamento(desp_sede["id"], date(2026, 4, 8), actor_financeiro)
    assert liquidado["status"] == "LIQUIDADO"
    assert liquidado["data_pagamento"] == "2026-04-08"

    # Liquidação dupla -> ConflictError
    with pytest.raises(ConflictError):
        financeiro_service.liquidar_lancamento(desp_sede["id"], date(2026, 4, 9), actor_financeiro)

    # Cancelar manual já liquidado -> ConflictError
    with pytest.raises(ConflictError):
        financeiro_service.cancelar_lancamento_manual(desp_sede["id"], actor_admin)

    # Cria outro lançamento manual pendente e cancela com sucesso
    rec_manual = financeiro_service.criar_lancamento_manual(
        obra_a["id"],
        "RECEITA",
        "OUTROS",
        "Venda de sucata",
        "300.00",
        date(2026, 4, 2),
        date(2026, 4, 12),
        actor_financeiro,
    )
    cancelado = financeiro_service.cancelar_lancamento_manual(rec_manual["id"], actor_financeiro)
    assert cancelado["status"] == "CANCELADO"

    # Lançamento automático vindo de transferência não pode ser cancelado manualmente
    estoque_service.realizar_ajuste_inventario(
        obra_a["id"], insumo["id"], "ENTRADA", Decimal("10.000"), "Estoque para transf", actor_admin, "50.00"
    )
    transf = estoque_service.executar_transferencia_direta(
        obra_a["id"], obra_b["id"], insumo["id"], Decimal("2.000"), "Transf teste", actor_admin
    )
    lancs_transf = financeiro_service.listar_lancamentos(obra_id=obra_a["id"], natureza="INTERNO")
    assert len(lancs_transf) == 1
    assert lancs_transf[0]["origem_tabela"] == "transferencias_obras"
    assert lancs_transf[0]["origem_id"] == transf["id"]

    with pytest.raises(ValidationError):
        financeiro_service.cancelar_lancamento_manual(lancs_transf[0]["id"], actor_admin)

    # Validação de coerência (chk_fin_coerencia_natureza) e cancelar_lancamento_por_origem_tx
    with transaction() as cur:
        with pytest.raises(ValidationError):
            financeiro_service.criar_lancamento_tx(
                cur,
                obra_id=None,
                tipo="TRANSFERENCIA_CREDITO",
                natureza="INTERNO",
                categoria="TRANSFERENCIA_OBRA",
                descricao="Interno sem obra inválido",
                valor=Decimal("100.00"),
                data_competencia=date(2026, 4, 1),
                data_vencimento=date(2026, 4, 1),
                usuario_id=actor_admin["id"],
                status="LIQUIDADO",
                data_pagamento=date(2026, 4, 1),
            )
        with pytest.raises(ValidationError):
            financeiro_service.criar_lancamento_tx(
                cur,
                obra_id=obra_a["id"],
                tipo="DESPESA",
                natureza="EXTERNO",
                categoria="OUTROS",
                descricao="Liquidado sem data_pagamento",
                valor=Decimal("100.00"),
                data_competencia=date(2026, 4, 1),
                data_vencimento=date(2026, 4, 1),
                usuario_id=actor_admin["id"],
                status="LIQUIDADO",
                data_pagamento=None,
            )

        pend_origem = financeiro_service.criar_lancamento_tx(
            cur,
            obra_id=obra_a["id"],
            tipo="DESPESA",
            natureza="EXTERNO",
            categoria="COMPRA_MATERIAL",
            descricao="Título vinculado a pedido",
            valor=Decimal("250.00"),
            data_competencia=date(2026, 4, 1),
            data_vencimento=date(2026, 4, 15),
            usuario_id=actor_admin["id"],
            origem_tabela="pedidos_compra",
            origem_id=777,
        )
        assert pend_origem["status"] == "PENDENTE"
        qtd_cancelados = financeiro_service.cancelar_lancamento_por_origem_tx(cur, "pedidos_compra", 777)
        assert qtd_cancelados == 1


def test_rollback_atomico_em_falha_simulada(actor_admin, monkeypatch):
    """
    Simula exceção após decrementar estoque na transferência (monkeypatch em criar_lancamento_tx)
    e prova que o saldo da Obra A e Obra B permanecem intactos no banco.
    """
    _, obra_a, obra_b, insumo = _setup_obras_e_insumo(actor_admin)

    with transaction() as cur:
        estoque_service.registrar_entrada_compra_tx(
            cur,
            obra_id=obra_a["id"],
            insumo_id=insumo["id"],
            quantidade=Decimal("15.000"),
            preco_unitario=Decimal("50.0000"),
            pedido_compra_id=3001,
            usuario_id=actor_admin["id"],
        )
        estoque_service.registrar_entrada_compra_tx(
            cur,
            obra_id=obra_b["id"],
            insumo_id=insumo["id"],
            quantidade=Decimal("5.000"),
            preco_unitario=Decimal("70.0000"),
            pedido_compra_id=3002,
            usuario_id=actor_admin["id"],
        )

    def _falhar_financeiro(*args, **kwargs):
        raise RuntimeError("Falha simulada no motor financeiro após movimentar estoques")

    monkeypatch.setattr(financeiro_service, "criar_lancamento_tx", _falhar_financeiro)

    with pytest.raises(RuntimeError, match="Falha simulada"):
        estoque_service.executar_transferencia_direta(
            obra_a["id"],
            obra_b["id"],
            insumo["id"],
            Decimal("6.000"),
            "Transferência que deve sofrer rollback",
            actor_admin,
        )

    # Saldos de ambas as obras devem estar exatamente como antes da transferência
    pos_a = estoque_service.listar_estoque_por_obra(obra_id=obra_a["id"])
    pos_b = estoque_service.listar_estoque_por_obra(obra_id=obra_b["id"])
    assert len(pos_a) == 1
    assert to_qty(pos_a[0]["quantidade_atual"]) == Decimal("15.000")
    assert to_unit_cost(pos_a[0]["custo_medio_unitario"]) == Decimal("50.0000")

    assert len(pos_b) == 1
    assert to_qty(pos_b[0]["quantidade_atual"]) == Decimal("5.000")
    assert to_unit_cost(pos_b[0]["custo_medio_unitario"]) == Decimal("70.0000")

    # Nenhuma transferência, movimentação de transferência ou lançamento financeiro deve ter sido persistido
    assert estoque_service.listar_transferencias() == []
    movs = estoque_service.listar_movimentacoes()
    assert len(movs) == 2
    assert all(m["tipo"] == "ENTRADA_COMPRA" for m in movs)
    assert financeiro_service.listar_lancamentos() == []


def test_transferencia_destino_menor_id_sem_saldo_inicial(actor_admin):
    """
    Testa transferência de obra com ID maior para obra com ID menor (destino < origem)
    onde a obra destino ainda não possui linha em estoque_obra (G2 lock determinístico).
    """
    _, obra_1, obra_2, insumo = _setup_obras_e_insumo(actor_admin)
    obra_menor, obra_maior = (obra_1, obra_2) if obra_1["id"] < obra_2["id"] else (obra_2, obra_1)

    # Obra maior recebe estoque
    with transaction() as cur:
        estoque_service.registrar_entrada_compra_tx(
            cur,
            obra_id=obra_maior["id"],
            insumo_id=insumo["id"],
            quantidade=Decimal("8.000"),
            preco_unitario=Decimal("25.0000"),
            pedido_compra_id=9001,
            usuario_id=actor_admin["id"],
        )

    # Obra maior transfere para obra menor (obra_destino_id < obra_origem_id), destino sem linha prévia
    transf = estoque_service.executar_transferencia_direta(
        obra_origem_id=obra_maior["id"],
        obra_destino_id=obra_menor["id"],
        insumo_id=insumo["id"],
        quantidade=Decimal("3.000"),
        observacao="Transferência para menor ID sem saldo inicial",
        actor=actor_admin,
    )
    assert transf["status"] == "CONCLUIDA"
    pos_menor = estoque_service.listar_estoque_por_obra(obra_id=obra_menor["id"])
    pos_maior = estoque_service.listar_estoque_por_obra(obra_id=obra_maior["id"])
    assert to_qty(pos_menor[0]["quantidade_atual"]) == Decimal("3.000")
    assert to_unit_cost(pos_menor[0]["custo_medio_unitario"]) == Decimal("25.0000")
    assert to_qty(pos_maior[0]["quantidade_atual"]) == Decimal("5.000")


def test_cancelar_titulo_bloqueia_origem_automatica(actor_admin):
    """Garante que a interface legada cancelar_titulo bloqueia cancelamento de lançamentos automáticos."""
    _, obra_a, _, _ = _setup_obras_e_insumo(actor_admin)

    with transaction() as cur:
        auto_lanc = financeiro_service.criar_lancamento_tx(
            cur,
            obra_id=obra_a["id"],
            tipo="DESPESA",
            natureza="EXTERNO",
            categoria="COMPRA_MATERIAL",
            descricao="Título automático de pedido de compra",
            valor=Decimal("150.00"),
            data_competencia=date(2026, 4, 1),
            data_vencimento=date(2026, 4, 15),
            usuario_id=actor_admin["id"],
            origem_tabela="pedidos_compra",
            origem_id=888,
        )

    with pytest.raises(ValidationError, match="origem automática"):
        financeiro_service.cancelar_titulo(actor_admin, auto_lanc["id"])

