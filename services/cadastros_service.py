"""
Serviço de Cadastros Base e Planejamento de Obras.
Concentra validações de domínio, RBAC e exclusão lógica (RN03).
"""
from typing import Any, Mapping, Optional
from config.database import transaction
from repositories import cadastros_repo, obras_repo
from services.exceptions import NotFoundError, ValidationError
from services.money import to_money, to_qty, to_pct, to_unit_cost
from services.rbac import assert_roles, get_actor_id, PerfilUsuario


# ==============================================================================
# CLIENTES
# ==============================================================================

def criar_cliente(actor: Mapping[str, Any], nome_razao_social: str, cpf_cnpj: str, telefone: Optional[str] = None, email: Optional[str] = None, cur: Optional[Any] = None) -> dict[str, Any]:
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    if not nome_razao_social or not nome_razao_social.strip():
        raise ValidationError("Nome/Razão Social do cliente é obrigatório.")
    if not cpf_cnpj or not cpf_cnpj.strip():
        raise ValidationError("CPF/CNPJ do cliente é obrigatório.")

    with transaction(cur) as c:
        return cadastros_repo.inserir_cliente(c, nome_razao_social, cpf_cnpj, telefone, email)


def atualizar_cliente(actor: Mapping[str, Any], cliente_id: int, nome_razao_social: str, telefone: Optional[str] = None, email: Optional[str] = None, ativo: bool = True, cur: Optional[Any] = None) -> dict[str, Any]:
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    if not nome_razao_social or not nome_razao_social.strip():
        raise ValidationError("Nome/Razão Social do cliente é obrigatório.")

    with transaction(cur) as c:
        cliente = cadastros_repo.atualizar_cliente(c, cliente_id, nome_razao_social, telefone, email, ativo)
        if not cliente:
            raise NotFoundError(f"Cliente #{cliente_id} não encontrado.")
        return cliente


def inativar_cliente(actor: Mapping[str, Any], cliente_id: int, cur: Optional[Any] = None) -> dict[str, Any]:
    """RN03: Exclusão lógica com ativo = FALSE."""
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    with transaction(cur) as c:
        cliente = cadastros_repo.inativar_cliente(c, cliente_id)
        if not cliente:
            raise NotFoundError(f"Cliente #{cliente_id} não encontrado.")
        return cliente


def obter_cliente(cliente_id: int, cur: Optional[Any] = None) -> dict[str, Any]:
    with transaction(cur) as c:
        cliente = cadastros_repo.buscar_cliente_por_id(c, cliente_id)
        if not cliente:
            raise NotFoundError(f"Cliente #{cliente_id} não encontrado.")
        return cliente


def listar_clientes(apenas_ativos: bool = True, cur: Optional[Any] = None) -> list[dict[str, Any]]:
    with transaction(cur) as c:
        return cadastros_repo.listar_clientes(c, apenas_ativos)


# ==============================================================================
# FORNECEDORES
# ==============================================================================

def criar_fornecedor(actor: Mapping[str, Any], nome_razao_social: str, cnpj: str, categoria: Optional[str] = None, telefone: Optional[str] = None, email: Optional[str] = None, cur: Optional[Any] = None) -> dict[str, Any]:
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    if not nome_razao_social or not nome_razao_social.strip():
        raise ValidationError("Nome/Razão Social do fornecedor é obrigatório.")
    if not cnpj or not cnpj.strip():
        raise ValidationError("CNPJ do fornecedor é obrigatório.")

    with transaction(cur) as c:
        return cadastros_repo.inserir_fornecedor(c, nome_razao_social, cnpj, categoria, telefone, email)


def atualizar_fornecedor(actor: Mapping[str, Any], fornecedor_id: int, nome_razao_social: str, categoria: Optional[str] = None, telefone: Optional[str] = None, email: Optional[str] = None, ativo: bool = True, cur: Optional[Any] = None) -> dict[str, Any]:
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    if not nome_razao_social or not nome_razao_social.strip():
        raise ValidationError("Nome/Razão Social do fornecedor é obrigatório.")

    with transaction(cur) as c:
        fornecedor = cadastros_repo.atualizar_fornecedor(c, fornecedor_id, nome_razao_social, categoria, telefone, email, ativo)
        if not fornecedor:
            raise NotFoundError(f"Fornecedor #{fornecedor_id} não encontrado.")
        return fornecedor


def inativar_fornecedor(actor: Mapping[str, Any], fornecedor_id: int, cur: Optional[Any] = None) -> dict[str, Any]:
    """RN03: Exclusão lógica com ativo = FALSE."""
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    with transaction(cur) as c:
        fornecedor = cadastros_repo.inativar_fornecedor(c, fornecedor_id)
        if not fornecedor:
            raise NotFoundError(f"Fornecedor #{fornecedor_id} não encontrado.")
        return fornecedor


def obter_fornecedor(fornecedor_id: int, cur: Optional[Any] = None) -> dict[str, Any]:
    with transaction(cur) as c:
        fornecedor = cadastros_repo.buscar_fornecedor_por_id(c, fornecedor_id)
        if not fornecedor:
            raise NotFoundError(f"Fornecedor #{fornecedor_id} não encontrado.")
        return fornecedor


def listar_fornecedores(apenas_ativos: bool = True, cur: Optional[Any] = None) -> list[dict[str, Any]]:
    with transaction(cur) as c:
        return cadastros_repo.listar_fornecedores(c, apenas_ativos)


# ==============================================================================
# INSUMOS
# ==============================================================================

UNIDADES_MEDIDA_VALIDAS = {
    'un', 'kg', 'g', 't', 'm', 'm2', 'm3',
    'l', 'saco', 'barra', 'caixa', 'rolo', 'milheiro'
}


def criar_insumo(actor: Mapping[str, Any], codigo_sku: str, nome: str, categoria: str, unidade_medida: str, custo_referencia: Any = 0, cur: Optional[Any] = None) -> dict[str, Any]:
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    if not codigo_sku or not codigo_sku.strip():
        raise ValidationError("Código SKU do insumo é obrigatório.")
    if not nome or not nome.strip():
        raise ValidationError("Nome do insumo é obrigatório.")
    if not categoria or not categoria.strip():
        raise ValidationError("Categoria do insumo é obrigatória.")

    unidade_norm = unidade_medida.strip().lower()
    if unidade_norm not in UNIDADES_MEDIDA_VALIDAS:
        raise ValidationError(f"Unidade de medida inválida: '{unidade_medida}'. Opções permitidas: {sorted(UNIDADES_MEDIDA_VALIDAS)}")

    custo_dec = to_money(custo_referencia, "Custo de referência")
    if custo_dec < 0:
        raise ValidationError("Custo de referência não pode ser negativo.")

    with transaction(cur) as c:
        return cadastros_repo.inserir_insumo(c, codigo_sku, nome, categoria, unidade_norm, custo_dec)


def atualizar_insumo(actor: Mapping[str, Any], insumo_id: int, nome: str, categoria: str, unidade_medida: str, custo_referencia: Any, ativo: bool = True, cur: Optional[Any] = None) -> dict[str, Any]:
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    if not nome or not nome.strip():
        raise ValidationError("Nome do insumo é obrigatório.")
    if not categoria or not categoria.strip():
        raise ValidationError("Categoria do insumo é obrigatória.")

    unidade_norm = unidade_medida.strip().lower()
    if unidade_norm not in UNIDADES_MEDIDA_VALIDAS:
        raise ValidationError(f"Unidade de medida inválida: '{unidade_medida}'.")

    custo_dec = to_money(custo_referencia, "Custo de referência")
    if custo_dec < 0:
        raise ValidationError("Custo de referência não pode ser negativo.")

    with transaction(cur) as c:
        insumo = cadastros_repo.atualizar_insumo(c, insumo_id, nome, categoria, unidade_norm, custo_dec, ativo)
        if not insumo:
            raise NotFoundError(f"Insumo #{insumo_id} não encontrado.")
        return insumo


def inativar_insumo(actor: Mapping[str, Any], insumo_id: int, cur: Optional[Any] = None) -> dict[str, Any]:
    """RN03: Exclusão lógica com ativo = FALSE."""
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    with transaction(cur) as c:
        insumo = cadastros_repo.inativar_insumo(c, insumo_id)
        if not insumo:
            raise NotFoundError(f"Insumo #{insumo_id} não encontrado.")
        return insumo


def obter_insumo(insumo_id: int, cur: Optional[Any] = None) -> dict[str, Any]:
    with transaction(cur) as c:
        insumo = cadastros_repo.buscar_insumo_por_id(c, insumo_id)
        if not insumo:
            raise NotFoundError(f"Insumo #{insumo_id} não encontrado.")
        return insumo


def listar_insumos(apenas_ativos: bool = True, cur: Optional[Any] = None) -> list[dict[str, Any]]:
    with transaction(cur) as c:
        return cadastros_repo.listar_insumos(c, apenas_ativos)


# ==============================================================================
# FUNCIONÁRIOS
# ==============================================================================

def criar_funcionario(actor: Mapping[str, Any], nome: str, funcao: str, valor_diaria_atual: Any, cur: Optional[Any] = None) -> dict[str, Any]:
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    if not nome or not nome.strip():
        raise ValidationError("Nome do funcionário é obrigatório.")
    if not funcao or not funcao.strip():
        raise ValidationError("Função do funcionário é obrigatória.")

    diaria_dec = to_money(valor_diaria_atual, "Valor da diária")
    if diaria_dec < 0:
        raise ValidationError("Valor da diária não pode ser negativo.")

    with transaction(cur) as c:
        return cadastros_repo.inserir_funcionario(c, nome, funcao, diaria_dec)


def atualizar_funcionario(actor: Mapping[str, Any], funcionario_id: int, nome: str, funcao: str, valor_diaria_atual: Any, ativo: bool = True, cur: Optional[Any] = None) -> dict[str, Any]:
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    if not nome or not nome.strip():
        raise ValidationError("Nome do funcionário é obrigatório.")
    if not funcao or not funcao.strip():
        raise ValidationError("Função do funcionário é obrigatória.")

    diaria_dec = to_money(valor_diaria_atual, "Valor da diária")
    if diaria_dec < 0:
        raise ValidationError("Valor da diária não pode ser negativo.")

    with transaction(cur) as c:
        func = cadastros_repo.atualizar_funcionario(c, funcionario_id, nome, funcao, diaria_dec, ativo)
        if not func:
            raise NotFoundError(f"Funcionário #{funcionario_id} não encontrado.")
        return func


def inativar_funcionario(actor: Mapping[str, Any], funcionario_id: int, cur: Optional[Any] = None) -> dict[str, Any]:
    """RN03: Exclusão lógica com ativo = FALSE."""
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    with transaction(cur) as c:
        func = cadastros_repo.inativar_funcionario(c, funcionario_id)
        if not func:
            raise NotFoundError(f"Funcionário #{funcionario_id} não encontrado.")
        return func


def obter_funcionario(funcionario_id: int, cur: Optional[Any] = None) -> dict[str, Any]:
    with transaction(cur) as c:
        func = cadastros_repo.buscar_funcionario_por_id(c, funcionario_id)
        if not func:
            raise NotFoundError(f"Funcionário #{funcionario_id} não encontrado.")
        return func


def listar_funcionarios(apenas_ativos: bool = True, cur: Optional[Any] = None) -> list[dict[str, Any]]:
    with transaction(cur) as c:
        return cadastros_repo.listar_funcionarios(c, apenas_ativos)


# ==============================================================================
# OBRAS
# ==============================================================================

STATUS_OBRA_VALIDOS = {'ORCAMENTO', 'EM_ANDAMENTO', 'PAUSADA', 'CONCLUIDA', 'CANCELADA'}


def criar_obra(
    actor: Mapping[str, Any],
    cliente_id: int,
    nome: str,
    endereco: Optional[str] = None,
    valor_contrato: Any = 0,
    orcamento_custo_previsto: Any = 0,
    data_inicio: Optional[str] = None,
    data_previsao_fim: Optional[str] = None,
    responsavel_id: Optional[str] = None,
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    if not nome or not nome.strip():
        raise ValidationError("Nome da obra é obrigatório.")

    resp_id = responsavel_id or get_actor_id(actor)
    contrato_dec = to_money(valor_contrato, "Valor do contrato")
    orcamento_dec = to_money(orcamento_custo_previsto, "Orçamento de custo previsto")

    if contrato_dec < 0:
        raise ValidationError("Valor do contrato não pode ser negativo.")
    if orcamento_dec < 0:
        raise ValidationError("Orçamento de custo previsto não pode ser negativo.")

    with transaction(cur) as c:
        cliente = cadastros_repo.buscar_cliente_por_id(c, cliente_id)
        if not cliente:
            raise NotFoundError(f"Cliente #{cliente_id} não existe.")

        return obras_repo.inserir_obra(
            c, cliente_id, resp_id, nome, endereco,
            status="ORCAMENTO",
            valor_contrato=contrato_dec,
            orcamento_custo_previsto=orcamento_dec,
            data_inicio=data_inicio,
            data_previsao_fim=data_previsao_fim,
        )


def atualizar_obra(
    actor: Mapping[str, Any],
    obra_id: int,
    nome: str,
    endereco: Optional[str] = None,
    valor_contrato: Any = 0,
    orcamento_custo_previsto: Any = 0,
    data_inicio: Optional[str] = None,
    data_previsao_fim: Optional[str] = None,
    responsavel_id: Optional[str] = None,
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    if not nome or not nome.strip():
        raise ValidationError("Nome da obra é obrigatório.")

    contrato_dec = to_money(valor_contrato, "Valor do contrato")
    orcamento_dec = to_money(orcamento_custo_previsto, "Orçamento de custo previsto")

    with transaction(cur) as c:
        obra_atual = obras_repo.buscar_obra_por_id(c, obra_id)
        if not obra_atual:
            raise NotFoundError(f"Obra #{obra_id} não encontrada.")

        resp_id = responsavel_id or obra_atual["responsavel_id"]
        obra = obras_repo.atualizar_obra(
            c, obra_id, nome, endereco, contrato_dec, orcamento_dec,
            data_inicio, data_previsao_fim, resp_id
        )
        return obra


def obter_obra(obra_id: int, cur: Optional[Any] = None) -> dict[str, Any]:
    with transaction(cur) as c:
        obra = obras_repo.buscar_obra_por_id(c, obra_id)
        if not obra:
            raise NotFoundError(f"Obra #{obra_id} não encontrada.")
        return obra


def listar_obras(status: Optional[str] = None, cur: Optional[Any] = None) -> list[dict[str, Any]]:
    with transaction(cur) as c:
        return obras_repo.listar_obras(c, status)


# ==============================================================================
# ETAPAS E PREVISÃO DE INSUMOS
# ==============================================================================

def criar_etapa(
    actor: Mapping[str, Any],
    obra_id: int,
    nome: str,
    ordem: int = 1,
    custo_mao_obra_previsto: Any = 0,
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    if not nome or not nome.strip():
        raise ValidationError("Nome da etapa é obrigatório.")
    if ordem <= 0:
        raise ValidationError("Ordem da etapa deve ser maior que zero.")

    custo_mo_dec = to_money(custo_mao_obra_previsto, "Custo previsto de mão de obra")
    if custo_mo_dec < 0:
        raise ValidationError("Custo previsto de mão de obra não pode ser negativo.")

    with transaction(cur) as c:
        obra = obras_repo.buscar_obra_por_id(c, obra_id)
        if not obra:
            raise NotFoundError(f"Obra #{obra_id} não encontrada.")

        return obras_repo.inserir_etapa(c, obra_id, nome, ordem, custo_mo_dec)


def atualizar_etapa(
    actor: Mapping[str, Any],
    etapa_id: int,
    nome: str,
    ordem: int,
    custo_mao_obra_previsto: Any,
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    if not nome or not nome.strip():
        raise ValidationError("Nome da etapa é obrigatório.")
    if ordem <= 0:
        raise ValidationError("Ordem da etapa deve ser maior que zero.")

    custo_mo_dec = to_money(custo_mao_obra_previsto, "Custo previsto de mão de obra")
    with transaction(cur) as c:
        etapa = obras_repo.atualizar_etapa(c, etapa_id, nome, ordem, custo_mo_dec)
        if not etapa:
            raise NotFoundError(f"Etapa #{etapa_id} não encontrada.")
        return etapa


def listar_etapas(obra_id: int, cur: Optional[Any] = None) -> list[dict[str, Any]]:
    with transaction(cur) as c:
        return obras_repo.listar_etapas_obra(c, obra_id)


def configurar_previsao_insumo(
    actor: Mapping[str, Any],
    etapa_id: int,
    insumo_id: int,
    quantidade_prevista: Any,
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    """Cadastra ou atualiza o gabarito de insumo previsto para uma etapa."""
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    qtd_dec = to_qty(quantidade_prevista, "Quantidade prevista")
    if qtd_dec <= 0:
        raise ValidationError("Quantidade prevista deve ser estritamente maior que zero.")

    with transaction(cur) as c:
        etapa = obras_repo.buscar_etapa_por_id(c, etapa_id)
        if not etapa:
            raise NotFoundError(f"Etapa #{etapa_id} não encontrada.")

        insumo = cadastros_repo.buscar_insumo_por_id(c, insumo_id)
        if not insumo:
            raise NotFoundError(f"Insumo #{insumo_id} não encontrado.")

        return obras_repo.inserir_previsao(c, etapa_id, insumo_id, qtd_dec)


def remover_previsao_insumo(actor: Mapping[str, Any], etapa_id: int, insumo_id: int, cur: Optional[Any] = None) -> bool:
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    with transaction(cur) as c:
        return obras_repo.remover_previsao(c, etapa_id, insumo_id)


def listar_previsoes_etapa(etapa_id: int, cur: Optional[Any] = None) -> list[dict[str, Any]]:
    with transaction(cur) as c:
        return obras_repo.listar_previsoes_etapa(c, etapa_id)
