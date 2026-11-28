"""
Testes de Cadastros Base e Exclusão Lógica (RN03).
"""
from decimal import Decimal
import pytest
from services import cadastros_service
from services.exceptions import AuthorizationError, NotFoundError, ValidationError


def test_crud_cliente_com_exclusao_logica(actor_admin, actor_encarregado):
    # Apenas ENGENHEIRO_ADMIN pode criar
    with pytest.raises(AuthorizationError):
        cadastros_service.criar_cliente(actor_encarregado, "Cliente 1", "11122233344")

    # Criar cliente
    cliente = cadastros_service.criar_cliente(actor_admin, "Construtora Alfa", "12.345.678/0001-90", "8799999999", "contato@alfa.com")
    assert cliente["id"] is not None
    assert cliente["ativo"] == 1

    # Atualizar cliente
    atualizado = cadastros_service.atualizar_cliente(actor_admin, cliente["id"], "Construtora Alfa Atualizada", "8788888888", "novo@alfa.com")
    assert atualizado["nome_razao_social"] == "Construtora Alfa Atualizada"

    # RN03: Inativação lógica (ativo = FALSE, sem DELETE físico)
    inativado = cadastros_service.inativar_cliente(actor_admin, cliente["id"])
    assert inativado["ativo"] == 0

    # Registro continua existindo no banco
    consultado = cadastros_service.obter_cliente(cliente["id"])
    assert consultado["ativo"] == 0


def test_crud_insumo_e_unidades_validas(actor_admin):
    # Unidade permitida
    insumo = cadastros_service.criar_insumo(
        actor_admin, "CIM-CP2", "Cimento CP-II", "Cimento e Agregados", "saco", "35.50"
    )
    assert insumo["id"] is not None
    assert insumo["unidade_medida"] == "saco"

    # Unidade inválida é rejeitada
    with pytest.raises(ValidationError):
        cadastros_service.criar_insumo(
            actor_admin, "XYZ-01", "Item Desconhecido", "Outros", "unidade_invalida", "10.00"
        )


def test_crud_funcionario_e_obra(actor_admin):
    # Funcionário
    func = cadastros_service.criar_funcionario(actor_admin, "Manoel Pedreiro", "Pedreiro", "180.00")
    assert func["id"] is not None

    # Cliente para a obra
    cliente = cadastros_service.criar_cliente(actor_admin, "Cliente Obra 1", "99.888.777/0001-11")

    # Obra nasce como ORCAMENTO
    obra = cadastros_service.criar_obra(
        actor_admin, cliente["id"], "Residencial Bela Vista", "Rua 1, 100", "500000.00", "350000.00"
    )
    assert obra["status"] == "ORCAMENTO"

    # Etapa da Obra
    etapa = cadastros_service.criar_etapa(actor_admin, obra["id"], "Fundação", 1, "50000.00")
    assert etapa["id"] is not None
    assert etapa["percentual_concluido"] == 0

    # Insumo previsto na etapa
    insumo = cadastros_service.criar_insumo(actor_admin, "AREIA-M3", "Areia Média", "Agregados", "m3", "120.00")
    prev = cadastros_service.configurar_previsao_insumo(actor_admin, etapa["id"], insumo["id"], "25.000")
    assert prev["quantidade_prevista"] == 25.0
