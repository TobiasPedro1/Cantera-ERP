"""
Testes Operacionais:
- RN12: Avanço físico com histórico append-only
- RN13: Apontamento de mão de obra com reflexo em contas a pagar
- RFC-00 G4: Validação cruzada etapa.obra_id == obra_id
"""
from decimal import Decimal
import pytest
from services import cadastros_service, financeiro_service, operacional_service
from services.exceptions import ValidationError


def _setup_operacional_cenario(actor_admin):
    cliente = cadastros_service.criar_cliente(actor_admin, "Cliente Operacional", "555.666.777-88")
    obra1 = cadastros_service.criar_obra(actor_admin, cliente["id"], "Obra 1", "Rua 1", "300000.00")
    obra2 = cadastros_service.criar_obra(actor_admin, cliente["id"], "Obra 2", "Rua 2", "400000.00")
    etapa1 = cadastros_service.criar_etapa(actor_admin, obra1["id"], "Estrutura", 1, "40000.00")
    func = cadastros_service.criar_funcionario(actor_admin, "José Carpinteiro", "Carpinteiro", "150.00")
    return obra1, obra2, etapa1, func


def test_rn12_avanco_fisico_e_historico(actor_admin, actor_encarregado):
    obra1, _, etapa1, _ = _setup_operacional_cenario(actor_admin)

    # Rejeita avanço inválido (> 100 ou < 0)
    with pytest.raises(ValidationError):
        operacional_service.atualizar_avanco_fisico_etapa(actor_encarregado, etapa1["id"], "105.00")

    # Atualiza avanço para 40%
    etapa_up = operacional_service.atualizar_avanco_fisico_etapa(
        actor_encarregado, etapa1["id"], "40.00", observacao="Pilares concretados"
    )
    assert etapa_up["percentual_concluido"] == 40.0
    assert etapa_up["status"] == "EM_ANDAMENTO"

    # Rejeita avanço igual ao anterior
    with pytest.raises(ValidationError):
        operacional_service.atualizar_avanco_fisico_etapa(actor_encarregado, etapa1["id"], "40.00")

    # Atualiza para 100% -> Deve mudar status para CONCLUIDA
    etapa_100 = operacional_service.atualizar_avanco_fisico_etapa(
        actor_encarregado, etapa1["id"], "100.00", observacao="Etapa finalizada com laje"
    )
    assert etapa_100["percentual_concluido"] == 100.0
    assert etapa_100["status"] == "CONCLUIDA"

    # Verifica histórico imutável (deve conter 2 registros)
    historico = operacional_service.listar_historico_avanco(etapa1["id"])
    assert len(historico) == 2
    assert historico[0]["percentual_novo"] == 100.0
    assert historico[1]["percentual_novo"] == 40.0


def test_rn13_apontamento_mao_de_obra_e_reflexo_financeiro(actor_admin, actor_encarregado):
    obra1, _, etapa1, func = _setup_operacional_cenario(actor_admin)

    # Diária do funcionário é R$ 150,00. Aponta 2.5 diárias = R$ 375,00.
    apontamento = operacional_service.apontar_mao_de_obra(
        actor_encarregado,
        obra_id=obra1["id"],
        etapa_id=etapa1["id"],
        funcionario_id=func["id"],
        qtd_diarias="2.50",
        observacao="Formas da viga",
    )
    assert apontamento["qtd_diarias"] == 2.5
    assert apontamento["valor_diaria_snapshot"] == 150.0
    assert apontamento["valor_total"] == 375.0

    # Verifica reflexo automático em contas a pagar
    lancamentos = financeiro_service.listar_lancamentos(obra_id=obra1["id"], categoria="MAO_DE_OBRA")
    assert len(lancamentos) == 1
    assert lancamentos[0]["tipo"] == "DESPESA"
    assert lancamentos[0]["natureza"] == "EXTERNO"
    assert lancamentos[0]["valor"] == 375.0
    assert lancamentos[0]["status"] == "PENDENTE"


def test_rfc00_g4_validacao_cruzada_etapa_obra(actor_admin, actor_encarregado):
    obra1, obra2, etapa1, func = _setup_operacional_cenario(actor_admin)

    # Tenta apontar na obra2 passando a etapa da obra1 -> Deve ser rejeitado (G4)
    with pytest.raises(ValidationError):
        operacional_service.apontar_mao_de_obra(
            actor_encarregado,
            obra_id=obra2["id"],
            etapa_id=etapa1["id"],
            funcionario_id=func["id"],
            qtd_diarias="1.00",
        )
