"""
Testes Comerciais / Vendas e Medições:
- RN14: Faturamento de medições, trava do valor de contrato e geração de receita
"""
from decimal import Decimal
import pytest
from services import cadastros_service, comercial_service, financeiro_service
from services.exceptions import ConflictError, ValidationError


def _setup_comercial_cenario(actor_admin):
    cliente = cadastros_service.criar_cliente(actor_admin, "Cliente Comercial", "888.999.000-11")
    obra = cadastros_service.criar_obra(
        actor_admin, cliente["id"], "Residencial Jardins", "Rua Verde",
        valor_contrato="100000.00", orcamento_custo_previsto="70000.00"
    )
    return cliente, obra


def test_rn14_faturamento_medicoes(actor_admin):
    _, obra = _setup_comercial_cenario(actor_admin)

    # 1. Obra nasce em ORCAMENTO: Não é permitido emitir/faturar medições
    with pytest.raises(ValidationError):
        comercial_service.emitir_medicao(
            actor_admin, obra["id"], "Medição 1", "30.00", "30000.00", "2026-03-01", "2026-03-15"
        )

    # Aprova o contrato da obra (status muda para EM_ANDAMENTO)
    comercial_service.aprovar_contrato_obra(actor_admin, obra["id"])

    # 2. Emite Medição 1: R$ 60.000 (60% do contrato de 100k)
    med1 = comercial_service.emitir_medicao(
        actor_admin, obra["id"], "Fundação e Estrutura", "60.00", "60000.00", "2026-03-01", "2026-03-15"
    )
    assert med1["status"] == "RASCUNHO"
    assert med1["numero_medicao"] == 1

    # Aprova Medição 1
    comercial_service.aprovar_medicao(actor_admin, med1["id"])

    # 3. Tenta emitir Medição 2 com R$ 50.000:
    # 60.000 + 50.000 = 110.000 > 100.000 (teto do contrato) -> Deve falhar!
    with pytest.raises(ValidationError):
        comercial_service.emitir_medicao(
            actor_admin, obra["id"], "Acabamento Excedente", "50.00", "50000.00", "2026-04-01", "2026-04-15"
        )

    # 4. Emite Medição 2 dentro do saldo: R$ 40.000 (40%)
    med2 = comercial_service.emitir_medicao(
        actor_admin, obra["id"], "Acabamento Final", "40.00", "40000.00", "2026-04-01", "2026-04-15"
    )

    # 5. Fatura a Medição 1 (RN14 atômica)
    faturada = comercial_service.faturar_medicao(actor_admin, med1["id"])
    assert faturada["status"] == "FATURADA"

    # Verifica lançamento de RECEITA PENDENTE no financeiro
    lancamentos = financeiro_service.listar_lancamentos(obra_id=obra["id"], categoria="MEDICAO_CLIENTE")
    assert len(lancamentos) == 1
    assert lancamentos[0]["tipo"] == "RECEITA"
    assert lancamentos[0]["natureza"] == "EXTERNO"
    assert lancamentos[0]["valor"] == 60000.0
    assert lancamentos[0]["status"] == "PENDENTE"
