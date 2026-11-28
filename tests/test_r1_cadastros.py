"""
Suíte de Testes de Integração da Rodada 1 (RFC-01).
Cobre rigorosamente a matriz de testes descrita na Seção 7:
  1. test_crud_e_inativacao_logica_entidades
  2. test_normalizacao_cpf_cnpj_e_sku
  3. test_unidade_medida_e_valores_invalidos
  4. test_rbac_encarregado_bloqueado_escrita
  5. test_rbac_financeiro_pode_cliente_nao_pode_obra
  6. test_obra_datas_invalidas
  7. test_etapas_upsert_insumo_previsto_e_resumo
  8. test_remover_insumo_previsto_sem_movimentacao
"""
from decimal import Decimal
import pytest

from services import cadastros_service
from services.exceptions import (
    AuthorizationError,
    ConflictError,
    NotFoundError,
    ValidationError,
)


def test_crud_e_inativacao_logica_entidades(admin_actor):
    """
    Cria, edita e inativa cliente, fornecedor, insumo e funcionário;
    confirma que listar_*(apenas_ativos=True) oculta e apenas_ativos=False exibe.
    """
    # 1. CLIENTE
    cli = cadastros_service.criar_cliente(
        "Construtora Delta Real", "11.222.333/0001-81", "(87) 9999-1111", "delta@obra.com", actor=admin_actor
    )
    assert cli["id"] is not None
    assert cli["cpf_cnpj"] == "11222333000181"

    cli_up = cadastros_service.atualizar_cliente(
        cli["id"], "Construtora Delta Real Atualizada", "11.222.333/0001-81", "(87) 9999-2222", "delta2@obra.com", actor=admin_actor
    )
    assert cli_up["nome_razao_social"] == "Construtora Delta Real Atualizada"

    cadastros_service.definir_status_cliente(cli["id"], False, actor=admin_actor)
    ativos_cli = [c["id"] for c in cadastros_service.listar_clientes(apenas_ativos=True)]
    todos_cli = [c["id"] for c in cadastros_service.listar_clientes(apenas_ativos=False)]
    assert cli["id"] not in ativos_cli
    assert cli["id"] in todos_cli

    # 2. FORNECEDOR
    forn = cadastros_service.criar_fornecedor(
        "Fornecedor Alpha", "12.345.678/0001-95", "Agregados", "(87) 3700-1111", "alpha@forn.com", actor=admin_actor
    )
    assert forn["id"] is not None
    assert forn["cnpj"] == "12345678000195"

    forn_up = cadastros_service.atualizar_fornecedor(
        forn["id"], "Fornecedor Alpha Sul", "12.345.678/0001-95", "Agregados", "(87) 3700-2222", "alpha2@forn.com", actor=admin_actor
    )
    assert forn_up["nome_razao_social"] == "Fornecedor Alpha Sul"

    cadastros_service.definir_status_fornecedor(forn["id"], False, actor=admin_actor)
    ativos_forn = [f["id"] for f in cadastros_service.listar_fornecedores(apenas_ativos=True)]
    todos_forn = [f["id"] for f in cadastros_service.listar_fornecedores(apenas_ativos=False)]
    assert forn["id"] not in ativos_forn
    assert forn["id"] in todos_forn

    # 3. INSUMO
    insumo = cadastros_service.criar_insumo(
        "CIM-TESTE", "Cimento Teste", "Cimento", "saco", "35.00", actor=admin_actor
    )
    assert insumo["id"] is not None
    assert insumo["codigo_sku"] == "CIM-TESTE"

    insumo_up = cadastros_service.atualizar_insumo(
        insumo["id"], "CIM-TESTE", "Cimento Teste V2", "Cimento", "saco", "36.00", actor=admin_actor
    )
    assert insumo_up["nome"] == "Cimento Teste V2"

    cadastros_service.definir_status_insumo(insumo["id"], False, actor=admin_actor)
    ativos_ins = [i["id"] for i in cadastros_service.listar_insumos(apenas_ativos=True)]
    todos_ins = [i["id"] for i in cadastros_service.listar_insumos(apenas_ativos=False)]
    assert insumo["id"] not in ativos_ins
    assert insumo["id"] in todos_ins

    # 4. FUNCIONÁRIO
    func = cadastros_service.criar_funcionario(
        "Pedro Pedreiro", "Pedreiro", "180.00", actor=admin_actor
    )
    assert func["id"] is not None

    func_up = cadastros_service.atualizar_funcionario(
        func["id"], "Pedro Pedreiro Jr", "Pedreiro Especialista", "190.00", actor=admin_actor
    )
    assert func_up["nome"] == "Pedro Pedreiro Jr"

    cadastros_service.definir_status_funcionario(func["id"], False, actor=admin_actor)
    ativos_func = [fn["id"] for fn in cadastros_service.listar_funcionarios(apenas_ativos=True)]
    todos_func = [fn["id"] for fn in cadastros_service.listar_funcionarios(apenas_ativos=False)]
    assert func["id"] not in ativos_func
    assert func["id"] in todos_func


def test_normalizacao_cpf_cnpj_e_sku(admin_actor):
    """
    Entrada '12.345.678/0001-99' salva '12345678000199';
    ' cim-50 ' salva 'CIM-50';
    duplicidade lança ConflictError.
    """
    cli = cadastros_service.criar_cliente(
        "Cliente CNPJ Normalizado", "12.345.678/0001-99", None, None, actor=admin_actor
    )
    assert cli["cpf_cnpj"] == "12345678000199"

    insumo = cadastros_service.criar_insumo(
        "  cim-50  ", "Cimento CP-50", "Cimento", "saco", "42.00", actor=admin_actor
    )
    assert insumo["codigo_sku"] == "CIM-50"

    # Duplicidade em SKU -> ConflictError
    with pytest.raises(ConflictError):
        cadastros_service.criar_insumo(
            "CIM-50", "Cimento Duplicado", "Cimento", "saco", "42.00", actor=admin_actor
        )

    # Duplicidade em CPF/CNPJ -> ConflictError
    with pytest.raises(ConflictError):
        cadastros_service.criar_cliente(
            "Outro Cliente", "12.345.678/0001-99", None, None, actor=admin_actor
        )


def test_unidade_medida_e_valores_invalidos(admin_actor):
    """
    Unidade fora da lista, diária <= 0 ou custo negativo lançam ValidationError.
    """
    # Unidade fora da lista permitida
    with pytest.raises(ValidationError):
        cadastros_service.criar_insumo(
            "SKU-INV", "Item Invalido", "Categoria", "unidade_inventada", "10.00", actor=admin_actor
        )

    # Diária <= 0
    with pytest.raises(ValidationError):
        cadastros_service.criar_funcionario(
            "Func Diaria Zero", "Ajudante", "0.00", actor=admin_actor
        )
    with pytest.raises(ValidationError):
        cadastros_service.criar_funcionario(
            "Func Diaria Negativa", "Ajudante", "-50.00", actor=admin_actor
        )

    # Custo de referência negativo
    with pytest.raises(ValidationError):
        cadastros_service.criar_insumo(
            "SKU-NEG", "Item Custo Negativo", "Outros", "un", "-15.00", actor=admin_actor
        )

    # Comprimento de documento inválido
    with pytest.raises(ValidationError):
        cadastros_service.criar_cliente(
            "Cliente Doc Curto", "12345", None, None, actor=admin_actor
        )
    with pytest.raises(ValidationError):
        # Fornecedor exige 14 dígitos (CPF com 11 é inválido para fornecedor)
        cadastros_service.criar_fornecedor(
            "Fornecedor CPF Inválido", "12345678901", "Categoria", None, None, actor=admin_actor
        )


def test_rbac_encarregado_bloqueado_escrita(encarregado_actor, admin_actor):
    """
    ENCARREGADO tentando criar obra, insumo ou cliente recebe AuthorizationError.
    """
    cli = cadastros_service.criar_cliente(
        "Cliente Base Teste", "222.333.444-55", None, None, actor=admin_actor
    )

    with pytest.raises(AuthorizationError):
        cadastros_service.criar_obra(
            cli["id"], "Obra Bloqueada Encarregado", "Rua X", "100000.00", "70000.00", None, None, actor=encarregado_actor
        )

    with pytest.raises(AuthorizationError):
        cadastros_service.criar_insumo(
            "SKU-ENC", "Item", "Cat", "un", "10.00", actor=encarregado_actor
        )

    with pytest.raises(AuthorizationError):
        cadastros_service.criar_cliente(
            "Cliente Encarregado", "333.444.555-66", None, None, actor=encarregado_actor
        )

    with pytest.raises(AuthorizationError):
        cadastros_service.criar_funcionario(
            "Funcionario", "Funcao", "100.00", actor=encarregado_actor
        )


def test_rbac_financeiro_pode_cliente_nao_pode_obra(financeiro_actor):
    """
    FINANCEIRO cria cliente/fornecedor com sucesso, mas recebe AuthorizationError ao criar obra/insumo.
    """
    cli = cadastros_service.criar_cliente(
        "Cliente Criado por Financeiro", "444.555.666-77", "(87) 3761-0000", "fin@cliente.com", actor=financeiro_actor
    )
    assert cli["id"] is not None

    forn = cadastros_service.criar_fornecedor(
        "Fornecedor Criado por Financeiro", "44.555.666/0001-77", "Serviços", None, None, actor=financeiro_actor
    )
    assert forn["id"] is not None

    with pytest.raises(AuthorizationError):
        cadastros_service.criar_obra(
            cli["id"], "Obra Tentativa Financeiro", "Rua Y", "200000.00", "150000.00", None, None, actor=financeiro_actor
        )

    with pytest.raises(AuthorizationError):
        cadastros_service.criar_insumo(
            "SKU-FIN", "Insumo Tentativa Financeiro", "Cat", "un", "20.00", actor=financeiro_actor
        )

    with pytest.raises(AuthorizationError):
        cadastros_service.criar_funcionario(
            "Funcionario Tentativa Financeiro", "Assistente", "120.00", actor=financeiro_actor
        )


def test_obra_datas_invalidas(admin_actor):
    """
    data_previsao_fim < data_inicio lança ValidationError.
    """
    cli = cadastros_service.criar_cliente(
        "Cliente Para Obra Datas", "555.666.777-88", None, None, actor=admin_actor
    )

    with pytest.raises(ValidationError):
        cadastros_service.criar_obra(
            cli["id"],
            "Obra Com Datas Invertidas",
            "Av Principal, 100",
            "300000.00",
            "200000.00",
            data_inicio="2026-11-01",
            data_previsao_fim="2026-10-15",
            actor=admin_actor,
        )


def test_etapas_upsert_insumo_previsto_e_resumo(admin_actor):
    """
    Cria obra com 2 etapas, faz upsert no mesmo insumo previsto (atualiza sem duplicar)
    e valida calcular_resumo_orcamento_obra com precisão exata em Decimal.
    """
    cli = cadastros_service.criar_cliente(
        "Cliente Obra Planejamento", "666.777.888-99", None, None, actor=admin_actor
    )
    obra = cadastros_service.criar_obra(
        cli["id"],
        "Residencial Parque das Flores",
        "Rua das Acácias, 50",
        valor_contrato="500000.00",
        orcamento_custo_previsto="350000.00",
        data_inicio="2026-02-01",
        data_previsao_fim="2026-11-30",
        actor=admin_actor,
    )

    # 2 etapas com mão de obra prevista
    # Etapa 1 MO: R$ 20.000,00
    e1 = cadastros_service.criar_etapa_obra(obra["id"], "Etapa 1 - Fundação", 1, "20000.00", actor=admin_actor)
    # Etapa 2 MO: R$ 30.000,00
    e2 = cadastros_service.criar_etapa_obra(obra["id"], "Etapa 2 - Alvenaria", 2, "30000.00", actor=admin_actor)

    # Insumos com custo de referência
    # i1: R$ 40,00 por saco
    i1 = cadastros_service.criar_insumo("CIM-ORC", "Cimento Orçamento", "Cimento", "saco", "40.00", actor=admin_actor)
    # i2: R$ 100,00 por m3
    i2 = cadastros_service.criar_insumo("AREIA-ORC", "Areia Orçamento", "Agregados", "m3", "100.00", actor=admin_actor)

    # Inserção inicial: 50 sacos de cimento na Etapa 1
    cadastros_service.salvar_insumo_previsto(e1["id"], i1["id"], "50.000", actor=admin_actor)

    # Upsert: atualiza para 80 sacos na mesma etapa (deve atualizar sem duplicar linha)
    cadastros_service.salvar_insumo_previsto(e1["id"], i1["id"], "80.000", actor=admin_actor)

    prevs_e1 = cadastros_service.listar_insumos_previstos_etapa(e1["id"])
    assert len(prevs_e1) == 1
    assert Decimal(str(prevs_e1[0]["quantidade_prevista"])) == Decimal("80.000")

    # Previsão na Etapa 2: 15 m3 de areia @ R$ 100,00 = R$ 1.500,00
    cadastros_service.salvar_insumo_previsto(e2["id"], i2["id"], "15.000", actor=admin_actor)

    # Cálculos exatos:
    # Materiais previstos: (80 * 40.00) + (15 * 100.00) = 3200.00 + 1500.00 = 4700.00
    # Mão de obra prevista: 20000.00 + 30000.00 = 50000.00
    # Total planejado: 4700.00 + 50000.00 = 54700.00
    resumo = cadastros_service.calcular_resumo_orcamento_obra(obra["id"], actor=admin_actor)

    assert isinstance(resumo["custo_materiais_previsto"], Decimal)
    assert isinstance(resumo["custo_mao_obra_previsto"], Decimal)
    assert isinstance(resumo["custo_total_planejado"], Decimal)

    assert resumo["custo_materiais_previsto"] == Decimal("4700.00")
    assert resumo["custo_mao_obra_previsto"] == Decimal("50000.00")
    assert resumo["custo_total_planejado"] == Decimal("54700.00")


def test_remover_insumo_previsto_sem_movimentacao(admin_actor):
    """
    Permite remover item previsto sem uso; garante NotFoundError para ID inexistente.
    """
    cli = cadastros_service.criar_cliente(
        "Cliente Teste Remocao", "777.888.999-00", None, None, actor=admin_actor
    )
    obra = cadastros_service.criar_obra(
        cli["id"], "Obra Teste Remocao", "Rua Sem Saída", "150000.00", "100000.00", None, None, actor=admin_actor
    )
    etapa = cadastros_service.criar_etapa_obra(obra["id"], "Etapa Limpeza", 1, "5000.00", actor=admin_actor)
    insumo = cadastros_service.criar_insumo(
        "SKU-REM", "Insumo Para Remover", "Outros", "un", "10.00", actor=admin_actor
    )

    prev = cadastros_service.salvar_insumo_previsto(etapa["id"], insumo["id"], "10.000", actor=admin_actor)
    assert prev["id"] is not None

    # Remove com sucesso
    cadastros_service.remover_insumo_previsto(prev["id"], actor=admin_actor)
    assert len(cadastros_service.listar_insumos_previstos_etapa(etapa["id"])) == 0

    # ID inexistente lança NotFoundError
    with pytest.raises(NotFoundError):
        cadastros_service.remover_insumo_previsto(999999, actor=admin_actor)
