"""
Testes de Business Intelligence (2ª VA) e Autenticação/Usuários.
"""
from decimal import Decimal
import pytest
from services import auth_service, bi_service, cadastros_service, compras_service, estoque_service
from services.exceptions import NotFoundError, ValidationError


def test_auth_service(actor_admin):
    # Lista usuários já inseridos
    users = auth_service.listar_usuarios()
    assert len(users) >= 3

    # Busca por ID
    u1 = auth_service.obter_usuario_por_id(actor_admin["id"])
    assert u1["nome"] == "Engenheiro Chefe"

    # Busca por email
    u_email = auth_service.obter_usuario_por_email("engenheiro@cantera.com")
    assert u_email["id"] == actor_admin["id"]

    # Atualiza perfil
    u_mod = auth_service.atualizar_perfil_usuario(actor_admin, actor_admin["id"], "ENGENHEIRO_ADMIN")
    assert u_mod["perfil"] == "ENGENHEIRO_ADMIN"


def test_bi_service(actor_admin):
    # Cria cenário com Obra, Compra, Movimentação e Transferência
    cliente = cadastros_service.criar_cliente(actor_admin, "Cliente BI", "777.888.999-00")
    obra_a = cadastros_service.criar_obra(actor_admin, cliente["id"], "Obra Alpha BI", "Rua A", "100000.00", "70000.00")
    obra_b = cadastros_service.criar_obra(actor_admin, cliente["id"], "Obra Beta BI", "Rua B", "80000.00", "50000.00")
    insumo = cadastros_service.criar_insumo(actor_admin, "CIM-BI", "Cimento BI", "Cimento", "saco", "30.00")

    # Dá entrada, cria etapa e consome
    etapa = cadastros_service.criar_etapa(actor_admin, obra_a["id"], "Etapa BI", 1)
    estoque_service.registrar_ajuste_inventario(actor_admin, obra_a["id"], insumo["id"], "50.000", "30.00")
    estoque_service.registrar_saida_consumo(actor_admin, obra_a["id"], etapa["id"], insumo["id"], "10.000")
    estoque_service.transferir_entre_obras(actor_admin, obra_a["id"], obra_b["id"], insumo["id"], "20.000")

    # Consulta KPIs do BI
    econ = bi_service.obter_economia_transferencias()
    assert econ["total_transferencias"] >= 1
    assert econ["total_economizado"] == 600.0  # 20 * 30 = 600

    # Resumo das obras
    resumo = bi_service.obter_resumo_financeiro_obras()
    assert len(resumo) >= 2

    # Curva ABC
    abc = bi_service.obter_curva_abc_insumos()
    assert len(abc) >= 1
    assert abc[0]["codigo_sku"] == "CIM-BI"


def test_email_tem_acesso_lista_de_acesso():
    cfg = dict(
        admin_emails=["Admin@Obra.com"],
        allowed_emails=["  fulano@gmail.com "],
        allowed_domains=["@ufape.edu.br"],
    )
    # liberados: admin, e-mail permitido e domínio permitido (sem diferenciar maiúsculas)
    assert auth_service.email_tem_acesso("admin@obra.com", **cfg)
    assert auth_service.email_tem_acesso("FULANO@gmail.com", **cfg)
    assert auth_service.email_tem_acesso("aluno@ufape.edu.br", **cfg)
    # negados: qualquer outra conta Google
    assert not auth_service.email_tem_acesso("intruso@gmail.com", **cfg)
    assert not auth_service.email_tem_acesso("x@fake-ufape.edu.br", **cfg)
    assert not auth_service.email_tem_acesso("x@ufape.edu.br.evil.com", **cfg)
    # sem lista configurada, ninguém entra (nega por padrão)
    assert not auth_service.email_tem_acesso("qualquer@gmail.com")
    assert not auth_service.email_tem_acesso("")
    assert not auth_service.email_tem_acesso("sem-arroba")
    # usuário já cadastrado por um administrador entra mesmo fora da lista
    assert auth_service.email_tem_acesso("cadastrado@gmail.com", usuario_cadastrado=True)
