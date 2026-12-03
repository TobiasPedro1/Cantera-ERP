"""
Serviço de Cadastros Base e Planejamento de Obras (RFC-01).
Implementa regras de negócio, validações determinísticas, invariantes e RBAC.
"""
from datetime import date
from decimal import Decimal
import re
from typing import Any, Mapping, Optional

from config.database import transaction
from repositories import cadastros_repo, obras_repo
from services.exceptions import (
    AuthorizationError,
    ConflictError,
    NotFoundError,
    ValidationError,
)
from services.money import to_money, to_qty
from services.rbac import assert_roles, get_actor_id, PerfilUsuario


# Unidades de medida estritas da RFC-01 (Seção 3.3)
UNIDADES_VALIDAS = frozenset({"saco", "m3", "kg", "un", "m2", "m", "l", "cx", "barra"})
# Unidades adicionais legadas aceitas pelo banco para compatibilidade
_UNIDADES_LEGADAS = frozenset({"caixa", "rolo", "milheiro", "g", "t"})
_TODAS_UNIDADES_ACEITAS = UNIDADES_VALIDAS | _UNIDADES_LEGADAS


def _is_actor(val: Any) -> bool:
    return isinstance(val, (dict, Mapping)) and ("perfil" in val or "id" in val)


def _parse_date(d: Any) -> Optional[date]:
    if d is None:
        return None
    if isinstance(d, date):
        return d
    if isinstance(d, str):
        val = d.strip()
        if not val:
            return None
        return date.fromisoformat(val)
    raise ValidationError(f"Formato de data inválido: {d}")


# ==============================================================================
# 0. USUÁRIOS
# ==============================================================================

def listar_usuarios_ativos(actor: Optional[Mapping[str, Any]] = None, cur: Optional[Any] = None) -> list[dict[str, Any]]:
    if actor:
        assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.ENCARREGADO, PerfilUsuario.FINANCEIRO)
    with transaction(cur) as c:
        return cadastros_repo.listar_usuarios_ativos(c)


# ==============================================================================
# 1. CLIENTES
# ==============================================================================

def listar_clientes(apenas_ativos: bool = True, actor: Optional[Mapping[str, Any]] = None, cur: Optional[Any] = None) -> list[dict[str, Any]]:
    if actor:
        assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.ENCARREGADO, PerfilUsuario.FINANCEIRO)
    with transaction(cur) as c:
        return cadastros_repo.listar_clientes(c, apenas_ativos)


def obter_cliente(cliente_id: int, actor: Optional[Mapping[str, Any]] = None, cur: Optional[Any] = None) -> dict[str, Any]:
    if actor:
        assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.ENCARREGADO, PerfilUsuario.FINANCEIRO)
    with transaction(cur) as c:
        cliente = cadastros_repo.buscar_cliente_por_id(c, cliente_id)
        if not cliente:
            raise NotFoundError(f"Cliente #{cliente_id} não encontrado.")
        return cliente


def criar_cliente(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """
    Assinatura canônica RFC-01:
        criar_cliente(nome_razao_social, cpf_cnpj, telefone, email, actor)
    Também aceita:
        criar_cliente(actor, nome_razao_social, cpf_cnpj, telefone, email)
    """
    cur = kwargs.pop("cur", None)
    actor = kwargs.pop("actor", None)

    pos_args = list(args)
    if pos_args and _is_actor(pos_args[0]):
        actor = pos_args.pop(0)

    if not actor and pos_args and _is_actor(pos_args[-1]):
        actor = pos_args.pop(-1)

    if not actor:
        raise AuthorizationError("Usuário não identificado para a operação.")
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.FINANCEIRO)

    # Resolve campos
    nome_razao_social = kwargs.get("nome_razao_social") or (pos_args[0] if len(pos_args) > 0 else "")
    cpf_cnpj = kwargs.get("cpf_cnpj") or (pos_args[1] if len(pos_args) > 1 else "")
    telefone = kwargs.get("telefone") if "telefone" in kwargs else (pos_args[2] if len(pos_args) > 2 else None)
    email = kwargs.get("email") if "email" in kwargs else (pos_args[3] if len(pos_args) > 3 else None)

    if not nome_razao_social or not str(nome_razao_social).strip():
        raise ValidationError("Nome/Razão Social do cliente é obrigatório.")
    if not cpf_cnpj or not str(cpf_cnpj).strip():
        raise ValidationError("CPF/CNPJ do cliente é obrigatório.")

    # Normalização determinística
    doc_clean = re.sub(r"\D", "", str(cpf_cnpj))
    if len(doc_clean) not in (11, 14):
        raise ValidationError(f"CPF/CNPJ inválido: '{cpf_cnpj}'. Deve possuir 11 (CPF) ou 14 (CNPJ) dígitos.")

    with transaction(cur) as c:
        return cadastros_repo.inserir_cliente(c, str(nome_razao_social).strip(), doc_clean, telefone, email)


def atualizar_cliente(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """
    Assinatura canônica RFC-01:
        atualizar_cliente(cliente_id, nome_razao_social, cpf_cnpj, telefone, email, actor)
    Também aceita:
        atualizar_cliente(actor, cliente_id, nome_razao_social, telefone, email, ativo)
    """
    cur = kwargs.pop("cur", None)
    actor = kwargs.pop("actor", None)
    ativo = kwargs.pop("ativo", True)

    pos_args = list(args)
    if pos_args and _is_actor(pos_args[0]):
        actor = pos_args.pop(0)

    if not actor and pos_args and _is_actor(pos_args[-1]):
        actor = pos_args.pop(-1)

    if not actor:
        raise AuthorizationError("Usuário não identificado para a operação.")
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.FINANCEIRO)

    cliente_id = kwargs.get("cliente_id") or (pos_args[0] if len(pos_args) > 0 else None)
    nome_razao_social = kwargs.get("nome_razao_social") or (pos_args[1] if len(pos_args) > 1 else "")

    if not nome_razao_social or not str(nome_razao_social).strip():
        raise ValidationError("Nome/Razão Social do cliente é obrigatório.")

    cpf_cnpj: Optional[str] = kwargs.get("cpf_cnpj")
    telefone: Optional[str] = kwargs.get("telefone")
    email: Optional[str] = kwargs.get("email")

    if len(pos_args) > 2:
        val2 = str(pos_args[2]).strip()
        # Se contiver pontuação de CPF/CNPJ ou tiver 11/14 dígitos, é cpf_cnpj
        digits_val2 = re.sub(r"\D", "", val2)
        if len(digits_val2) in (11, 14) and any(c in val2 for c in "./-"):
            cpf_cnpj = val2
            telefone = pos_args[3] if len(pos_args) > 3 else None
            email = pos_args[4] if len(pos_args) > 4 else None
        else:
            # Assinatura legada: (cliente_id, nome, telefone, email, ativo)
            telefone = pos_args[2]
            email = pos_args[3] if len(pos_args) > 3 else None
            if len(pos_args) > 4 and isinstance(pos_args[4], bool):
                ativo = pos_args[4]

    doc_clean: Optional[str] = None
    if cpf_cnpj is not None:
        doc_clean = re.sub(r"\D", "", str(cpf_cnpj))
        if len(doc_clean) not in (11, 14):
            raise ValidationError(f"CPF/CNPJ inválido: '{cpf_cnpj}'. Deve possuir 11 (CPF) ou 14 (CNPJ) dígitos.")

    with transaction(cur) as c:
        cliente = cadastros_repo.atualizar_cliente(
            c, cliente_id, str(nome_razao_social).strip(), doc_clean, telefone, email, ativo
        )
        if not cliente:
            raise NotFoundError(f"Cliente #{cliente_id} não encontrado.")
        return cliente


def definir_status_cliente(cliente_id: int, ativo: bool, actor: Mapping[str, Any], cur: Optional[Any] = None) -> dict[str, Any]:
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.FINANCEIRO)
    with transaction(cur) as c:
        cliente = cadastros_repo.definir_status_cliente(c, cliente_id, ativo)
        if not cliente:
            raise NotFoundError(f"Cliente #{cliente_id} não encontrado.")
        return cliente


def inativar_cliente(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """RN03: Exclusão lógica com ativo = FALSE."""
    cur = kwargs.get("cur")
    actor = kwargs.get("actor")
    cliente_id = kwargs.get("cliente_id")

    for a in args:
        if _is_actor(a):
            actor = a
        elif isinstance(a, int):
            cliente_id = a

    if not actor:
        raise AuthorizationError("Usuário não identificado para a operação.")
    if cliente_id is None:
        raise ValidationError("ID do cliente é obrigatório.")

    return definir_status_cliente(cliente_id, False, actor, cur=cur)


# ==============================================================================
# 2. FORNECEDORES
# ==============================================================================

def listar_fornecedores(apenas_ativos: bool = True, actor: Optional[Mapping[str, Any]] = None, cur: Optional[Any] = None) -> list[dict[str, Any]]:
    if actor:
        assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.ENCARREGADO, PerfilUsuario.FINANCEIRO)
    with transaction(cur) as c:
        return cadastros_repo.listar_fornecedores(c, apenas_ativos)


def obter_fornecedor(fornecedor_id: int, actor: Optional[Mapping[str, Any]] = None, cur: Optional[Any] = None) -> dict[str, Any]:
    if actor:
        assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.ENCARREGADO, PerfilUsuario.FINANCEIRO)
    with transaction(cur) as c:
        fornecedor = cadastros_repo.buscar_fornecedor_por_id(c, fornecedor_id)
        if not fornecedor:
            raise NotFoundError(f"Fornecedor #{fornecedor_id} não encontrado.")
        return fornecedor


def criar_fornecedor(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """
    Assinatura canônica RFC-01:
        criar_fornecedor(nome_razao_social, cnpj, categoria, telefone, email, actor)
    Também aceita:
        criar_fornecedor(actor, nome_razao_social, cnpj, categoria, telefone, email)
    """
    cur = kwargs.pop("cur", None)
    actor = kwargs.pop("actor", None)

    pos_args = list(args)
    if pos_args and _is_actor(pos_args[0]):
        actor = pos_args.pop(0)

    if not actor and pos_args and _is_actor(pos_args[-1]):
        actor = pos_args.pop(-1)

    if not actor:
        raise AuthorizationError("Usuário não identificado para a operação.")
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.FINANCEIRO)

    nome_razao_social = kwargs.get("nome_razao_social") or (pos_args[0] if len(pos_args) > 0 else "")
    cnpj = kwargs.get("cnpj") or (pos_args[1] if len(pos_args) > 1 else "")
    categoria = kwargs.get("categoria") if "categoria" in kwargs else (pos_args[2] if len(pos_args) > 2 else None)
    telefone = kwargs.get("telefone") if "telefone" in kwargs else (pos_args[3] if len(pos_args) > 3 else None)
    email = kwargs.get("email") if "email" in kwargs else (pos_args[4] if len(pos_args) > 4 else None)

    if not nome_razao_social or not str(nome_razao_social).strip():
        raise ValidationError("Nome/Razão Social do fornecedor é obrigatório.")
    if not cnpj or not str(cnpj).strip():
        raise ValidationError("CNPJ do fornecedor é obrigatório.")

    # Fornecedor exige exatamente 14 dígitos numéricos
    cnpj_clean = re.sub(r"\D", "", str(cnpj))
    if len(cnpj_clean) != 14:
        raise ValidationError(f"CNPJ inválido: '{cnpj}'. Fornecedor exige 14 dígitos numéricos.")

    with transaction(cur) as c:
        return cadastros_repo.inserir_fornecedor(c, str(nome_razao_social).strip(), cnpj_clean, categoria, telefone, email)


def atualizar_fornecedor(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """
    Assinatura canônica RFC-01:
        atualizar_fornecedor(fornecedor_id, nome_razao_social, cnpj, categoria, telefone, email, actor)
    Também aceita:
        atualizar_fornecedor(actor, fornecedor_id, nome_razao_social, categoria, telefone, email, ativo)
    """
    cur = kwargs.pop("cur", None)
    actor = kwargs.pop("actor", None)
    ativo = kwargs.pop("ativo", True)

    pos_args = list(args)
    if pos_args and _is_actor(pos_args[0]):
        actor = pos_args.pop(0)

    if not actor and pos_args and _is_actor(pos_args[-1]):
        actor = pos_args.pop(-1)

    if not actor:
        raise AuthorizationError("Usuário não identificado para a operação.")
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.FINANCEIRO)

    fornecedor_id = kwargs.get("fornecedor_id") or (pos_args[0] if len(pos_args) > 0 else None)
    nome_razao_social = kwargs.get("nome_razao_social") or (pos_args[1] if len(pos_args) > 1 else "")

    if not nome_razao_social or not str(nome_razao_social).strip():
        raise ValidationError("Nome/Razão Social do fornecedor é obrigatório.")

    cnpj: Optional[str] = kwargs.get("cnpj")
    categoria: Optional[str] = kwargs.get("categoria")
    telefone: Optional[str] = kwargs.get("telefone")
    email: Optional[str] = kwargs.get("email")

    if len(pos_args) > 2:
        val2 = str(pos_args[2]).strip()
        digits_val2 = re.sub(r"\D", "", val2)
        if len(digits_val2) == 14 and any(c in val2 for c in "./-"):
            cnpj = val2
            categoria = pos_args[3] if len(pos_args) > 3 else None
            telefone = pos_args[4] if len(pos_args) > 4 else None
            email = pos_args[5] if len(pos_args) > 5 else None
        else:
            categoria = pos_args[2]
            telefone = pos_args[3] if len(pos_args) > 3 else None
            email = pos_args[4] if len(pos_args) > 4 else None
            if len(pos_args) > 5 and isinstance(pos_args[5], bool):
                ativo = pos_args[5]

    cnpj_clean: Optional[str] = None
    if cnpj is not None:
        cnpj_clean = re.sub(r"\D", "", str(cnpj))
        if len(cnpj_clean) != 14:
            raise ValidationError(f"CNPJ inválido: '{cnpj}'. Fornecedor exige 14 dígitos numéricos.")

    with transaction(cur) as c:
        fornecedor = cadastros_repo.atualizar_fornecedor(
            c, fornecedor_id, str(nome_razao_social).strip(), cnpj_clean, categoria, telefone, email, ativo
        )
        if not fornecedor:
            raise NotFoundError(f"Fornecedor #{fornecedor_id} não encontrado.")
        return fornecedor


def definir_status_fornecedor(fornecedor_id: int, ativo: bool, actor: Mapping[str, Any], cur: Optional[Any] = None) -> dict[str, Any]:
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.FINANCEIRO)
    with transaction(cur) as c:
        fornecedor = cadastros_repo.definir_status_fornecedor(c, fornecedor_id, ativo)
        if not fornecedor:
            raise NotFoundError(f"Fornecedor #{fornecedor_id} não encontrado.")
        return fornecedor


def inativar_fornecedor(*args: Any, **kwargs: Any) -> dict[str, Any]:
    cur = kwargs.get("cur")
    actor = kwargs.get("actor")
    fornecedor_id = kwargs.get("fornecedor_id")

    for a in args:
        if _is_actor(a):
            actor = a
        elif isinstance(a, int):
            fornecedor_id = a

    if not actor:
        raise AuthorizationError("Usuário não identificado para a operação.")
    if fornecedor_id is None:
        raise ValidationError("ID do fornecedor é obrigatório.")

    return definir_status_fornecedor(fornecedor_id, False, actor, cur=cur)


# ==============================================================================
# 3. INSUMOS
# ==============================================================================

def listar_insumos(apenas_ativos: bool = True, categoria: Optional[str] = None, actor: Optional[Mapping[str, Any]] = None, cur: Optional[Any] = None) -> list[dict[str, Any]]:
    if actor:
        assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.ENCARREGADO, PerfilUsuario.FINANCEIRO)
    with transaction(cur) as c:
        return cadastros_repo.listar_insumos(c, apenas_ativos, categoria)


def obter_insumo(insumo_id: int, actor: Optional[Mapping[str, Any]] = None, cur: Optional[Any] = None) -> dict[str, Any]:
    if actor:
        assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.ENCARREGADO, PerfilUsuario.FINANCEIRO)
    with transaction(cur) as c:
        insumo = cadastros_repo.buscar_insumo_por_id(c, insumo_id)
        if not insumo:
            raise NotFoundError(f"Insumo #{insumo_id} não encontrado.")
        return insumo


def criar_insumo(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """
    Assinatura canônica RFC-01:
        criar_insumo(codigo_sku, nome, categoria, unidade_medida, custo_referencia, actor)
    Também aceita:
        criar_insumo(actor, codigo_sku, nome, categoria, unidade_medida, custo_referencia)
    """
    cur = kwargs.pop("cur", None)
    actor = kwargs.pop("actor", None)

    pos_args = list(args)
    if pos_args and _is_actor(pos_args[0]):
        actor = pos_args.pop(0)

    if not actor and pos_args and _is_actor(pos_args[-1]):
        actor = pos_args.pop(-1)

    if not actor:
        raise AuthorizationError("Usuário não identificado para a operação.")
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)

    codigo_sku = kwargs.get("codigo_sku") or (pos_args[0] if len(pos_args) > 0 else "")
    nome = kwargs.get("nome") or (pos_args[1] if len(pos_args) > 1 else "")
    categoria = kwargs.get("categoria") if "categoria" in kwargs else (pos_args[2] if len(pos_args) > 2 else None)
    unidade_medida = kwargs.get("unidade_medida") or (pos_args[3] if len(pos_args) > 3 else "")
    custo_referencia = kwargs.get("custo_referencia") if "custo_referencia" in kwargs else (pos_args[4] if len(pos_args) > 4 else 0)

    if not codigo_sku or not str(codigo_sku).strip():
        raise ValidationError("Código SKU do insumo é obrigatório.")
    if not nome or not str(nome).strip():
        raise ValidationError("Nome do insumo é obrigatório.")

    clean_sku = str(codigo_sku).strip().upper()
    unidade_norm = str(unidade_medida).strip().lower()

    if unidade_norm not in _TODAS_UNIDADES_ACEITAS:
        raise ValidationError(f"Unidade de medida inválida: '{unidade_medida}'. Opções permitidas: {sorted(UNIDADES_VALIDAS)}")

    custo_dec = to_money(custo_referencia, "Custo de referência")
    if custo_dec < 0:
        raise ValidationError("Custo de referência não pode ser negativo.")

    with transaction(cur) as c:
        return cadastros_repo.inserir_insumo(c, clean_sku, str(nome).strip(), categoria, unidade_norm, custo_dec)


def atualizar_insumo(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """
    Assinatura canônica RFC-01:
        atualizar_insumo(insumo_id, codigo_sku, nome, categoria, unidade_medida, custo_referencia, actor)
    Também aceita:
        atualizar_insumo(actor, insumo_id, nome, categoria, unidade_medida, custo_referencia, ativo)
    """
    cur = kwargs.pop("cur", None)
    actor = kwargs.pop("actor", None)
    ativo = kwargs.pop("ativo", True)

    pos_args = list(args)
    if pos_args and _is_actor(pos_args[0]):
        actor = pos_args.pop(0)

    if not actor and pos_args and _is_actor(pos_args[-1]):
        actor = pos_args.pop(-1)

    if not actor:
        raise AuthorizationError("Usuário não identificado para a operação.")
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)

    insumo_id = kwargs.get("insumo_id") or (pos_args[0] if len(pos_args) > 0 else None)
    codigo_sku = kwargs.get("codigo_sku")
    nome = kwargs.get("nome")
    categoria = kwargs.get("categoria")
    unidade_medida = kwargs.get("unidade_medida")
    custo_referencia = kwargs.get("custo_referencia")

    if len(pos_args) == 6:
        # Canonico: (insumo_id, codigo_sku, nome, categoria, unidade_medida, custo_referencia)
        codigo_sku = pos_args[1]
        nome = pos_args[2]
        categoria = pos_args[3]
        unidade_medida = pos_args[4]
        custo_referencia = pos_args[5]
    elif len(pos_args) >= 5:
        # Pode ser legado sem SKU: (insumo_id, nome, categoria, unidade_medida, custo_referencia, [ativo])
        nome = pos_args[1]
        categoria = pos_args[2]
        unidade_medida = pos_args[3]
        custo_referencia = pos_args[4]
        if len(pos_args) > 5 and isinstance(pos_args[5], bool):
            ativo = pos_args[5]

    if not nome or not str(nome).strip():
        raise ValidationError("Nome do insumo é obrigatório.")

    clean_sku = str(codigo_sku).strip().upper() if codigo_sku is not None else None
    unidade_norm = str(unidade_medida).strip().lower() if unidade_medida else ""

    if unidade_norm not in _TODAS_UNIDADES_ACEITAS:
        raise ValidationError(f"Unidade de medida inválida: '{unidade_medida}'. Opções permitidas: {sorted(UNIDADES_VALIDAS)}")

    custo_dec = to_money(custo_referencia, "Custo de referência")
    if custo_dec < 0:
        raise ValidationError("Custo de referência não pode ser negativo.")

    with transaction(cur) as c:
        insumo = cadastros_repo.atualizar_insumo(
            c, insumo_id, str(nome).strip(), categoria, unidade_norm, custo_dec, ativo, codigo_sku=clean_sku
        )
        if not insumo:
            raise NotFoundError(f"Insumo #{insumo_id} não encontrado.")
        return insumo


def definir_status_insumo(insumo_id: int, ativo: bool, actor: Mapping[str, Any], cur: Optional[Any] = None) -> dict[str, Any]:
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    with transaction(cur) as c:
        insumo = cadastros_repo.definir_status_insumo(c, insumo_id, ativo)
        if not insumo:
            raise NotFoundError(f"Insumo #{insumo_id} não encontrado.")
        return insumo


def inativar_insumo(*args: Any, **kwargs: Any) -> dict[str, Any]:
    cur = kwargs.get("cur")
    actor = kwargs.get("actor")
    insumo_id = kwargs.get("insumo_id")

    for a in args:
        if _is_actor(a):
            actor = a
        elif isinstance(a, int):
            insumo_id = a

    if not actor:
        raise AuthorizationError("Usuário não identificado para a operação.")
    if insumo_id is None:
        raise ValidationError("ID do insumo é obrigatório.")

    return definir_status_insumo(insumo_id, False, actor, cur=cur)


# ==============================================================================
# 4. FUNCIONÁRIOS
# ==============================================================================

def listar_funcionarios(apenas_ativos: bool = True, actor: Optional[Mapping[str, Any]] = None, cur: Optional[Any] = None) -> list[dict[str, Any]]:
    if actor:
        assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.ENCARREGADO, PerfilUsuario.FINANCEIRO)
    with transaction(cur) as c:
        return cadastros_repo.listar_funcionarios(c, apenas_ativos)


def obter_funcionario(funcionario_id: int, actor: Optional[Mapping[str, Any]] = None, cur: Optional[Any] = None) -> dict[str, Any]:
    if actor:
        assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.ENCARREGADO, PerfilUsuario.FINANCEIRO)
    with transaction(cur) as c:
        func = cadastros_repo.buscar_funcionario_por_id(c, funcionario_id)
        if not func:
            raise NotFoundError(f"Funcionário #{funcionario_id} não encontrado.")
        return func


def criar_funcionario(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """
    Assinatura canônica RFC-01:
        criar_funcionario(nome, funcao, valor_diaria_atual, actor)
    Também aceita:
        criar_funcionario(actor, nome, funcao, valor_diaria_atual)
    """
    cur = kwargs.pop("cur", None)
    actor = kwargs.pop("actor", None)

    pos_args = list(args)
    if pos_args and _is_actor(pos_args[0]):
        actor = pos_args.pop(0)

    if not actor and pos_args and _is_actor(pos_args[-1]):
        actor = pos_args.pop(-1)

    if not actor:
        raise AuthorizationError("Usuário não identificado para a operação.")
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)

    nome = kwargs.get("nome") or (pos_args[0] if len(pos_args) > 0 else "")
    funcao = kwargs.get("funcao") or (pos_args[1] if len(pos_args) > 1 else "")
    valor_diaria_atual = kwargs.get("valor_diaria_atual") if "valor_diaria_atual" in kwargs else (pos_args[2] if len(pos_args) > 2 else 0)

    if not nome or not str(nome).strip():
        raise ValidationError("Nome do funcionário é obrigatório.")
    if not funcao or not str(funcao).strip():
        raise ValidationError("Função do funcionário é obrigatória.")

    diaria_dec = to_money(valor_diaria_atual, "Valor da diária")
    if diaria_dec <= 0:
        raise ValidationError("Valor da diária deve ser estritamente maior que zero.")

    with transaction(cur) as c:
        return cadastros_repo.inserir_funcionario(c, str(nome).strip(), str(funcao).strip(), diaria_dec)


def atualizar_funcionario(*args: Any, **kwargs: Any) -> dict[str, Any]:
    cur = kwargs.pop("cur", None)
    actor = kwargs.pop("actor", None)
    ativo = kwargs.pop("ativo", True)

    pos_args = list(args)
    if pos_args and _is_actor(pos_args[0]):
        actor = pos_args.pop(0)

    if not actor and pos_args and _is_actor(pos_args[-1]):
        actor = pos_args.pop(-1)

    if not actor:
        raise AuthorizationError("Usuário não identificado para a operação.")
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)

    funcionario_id = kwargs.get("funcionario_id") or (pos_args[0] if len(pos_args) > 0 else None)
    nome = kwargs.get("nome") or (pos_args[1] if len(pos_args) > 1 else "")
    funcao = kwargs.get("funcao") or (pos_args[2] if len(pos_args) > 2 else "")
    valor_diaria_atual = kwargs.get("valor_diaria_atual") if "valor_diaria_atual" in kwargs else (pos_args[3] if len(pos_args) > 3 else 0)

    if len(pos_args) > 4 and isinstance(pos_args[4], bool):
        ativo = pos_args[4]

    if not nome or not str(nome).strip():
        raise ValidationError("Nome do funcionário é obrigatório.")
    if not funcao or not str(funcao).strip():
        raise ValidationError("Função do funcionário é obrigatória.")

    diaria_dec = to_money(valor_diaria_atual, "Valor da diária")
    if diaria_dec <= 0:
        raise ValidationError("Valor da diária deve ser estritamente maior que zero.")

    with transaction(cur) as c:
        func = cadastros_repo.atualizar_funcionario(c, funcionario_id, str(nome).strip(), str(funcao).strip(), diaria_dec, ativo)
        if not func:
            raise NotFoundError(f"Funcionário #{funcionario_id} não encontrado.")
        return func


def definir_status_funcionario(funcionario_id: int, ativo: bool, actor: Mapping[str, Any], cur: Optional[Any] = None) -> dict[str, Any]:
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    with transaction(cur) as c:
        func = cadastros_repo.definir_status_funcionario(c, funcionario_id, ativo)
        if not func:
            raise NotFoundError(f"Funcionário #{funcionario_id} não encontrado.")
        return func


def inativar_funcionario(*args: Any, **kwargs: Any) -> dict[str, Any]:
    cur = kwargs.get("cur")
    actor = kwargs.get("actor")
    funcionario_id = kwargs.get("funcionario_id")

    for a in args:
        if _is_actor(a):
            actor = a
        elif isinstance(a, int):
            funcionario_id = a

    if not actor:
        raise AuthorizationError("Usuário não identificado para a operação.")
    if funcionario_id is None:
        raise ValidationError("ID do funcionário é obrigatório.")

    return definir_status_funcionario(funcionario_id, False, actor, cur=cur)


# ==============================================================================
# 5. OBRAS
# ==============================================================================

def listar_obras(status_filtro: Any = None, actor: Optional[Mapping[str, Any]] = None, cur: Optional[Any] = None) -> list[dict[str, Any]]:
    if actor:
        assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.ENCARREGADO, PerfilUsuario.FINANCEIRO)
    with transaction(cur) as c:
        return cadastros_repo.listar_obras(c, status_filtro)


def obter_obra(obra_id: int, actor: Optional[Mapping[str, Any]] = None, cur: Optional[Any] = None) -> dict[str, Any]:
    if actor:
        assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.ENCARREGADO, PerfilUsuario.FINANCEIRO)
    with transaction(cur) as c:
        obra = cadastros_repo.buscar_obra_por_id(c, obra_id)
        if not obra:
            raise NotFoundError(f"Obra #{obra_id} não encontrada.")
        return obra


def criar_obra(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """
    Assinatura canônica RFC-01:
        criar_obra(cliente_id, nome, endereco, valor_contrato, orcamento_custo_previsto,
                   data_inicio, data_previsao_fim, actor, responsavel_id=None)
    Também aceita:
        criar_obra(actor, cliente_id, nome, endereco, valor_contrato, orcamento_custo_previsto, ...)
    """
    cur = kwargs.pop("cur", None)
    actor = kwargs.pop("actor", None)

    pos_args = list(args)
    if pos_args and _is_actor(pos_args[0]):
        actor = pos_args.pop(0)

    if not actor and pos_args and _is_actor(pos_args[-1]):
        actor = pos_args.pop(-1)

    if not actor:
        raise AuthorizationError("Usuário não identificado para a operação.")
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)

    cliente_id = kwargs.get("cliente_id") or (pos_args[0] if len(pos_args) > 0 else None)
    nome = kwargs.get("nome") or (pos_args[1] if len(pos_args) > 1 else "")
    endereco = kwargs.get("endereco") if "endereco" in kwargs else (pos_args[2] if len(pos_args) > 2 else None)
    valor_contrato = kwargs.get("valor_contrato") if "valor_contrato" in kwargs else (pos_args[3] if len(pos_args) > 3 else 0)
    orcamento_custo_previsto = kwargs.get("orcamento_custo_previsto") if "orcamento_custo_previsto" in kwargs else (pos_args[4] if len(pos_args) > 4 else 0)
    data_inicio_raw = kwargs.get("data_inicio") if "data_inicio" in kwargs else (pos_args[5] if len(pos_args) > 5 else None)
    data_fim_raw = kwargs.get("data_previsao_fim") if "data_previsao_fim" in kwargs else (pos_args[6] if len(pos_args) > 6 else None)
    responsavel_id = kwargs.get("responsavel_id") if "responsavel_id" in kwargs else (pos_args[7] if len(pos_args) > 7 else None)

    if not nome or not str(nome).strip():
        raise ValidationError("Nome da obra é obrigatório.")
    if cliente_id is None:
        raise ValidationError("Cliente da obra é obrigatório.")

    contrato_dec = to_money(valor_contrato, "Valor do contrato")
    orcamento_dec = to_money(orcamento_custo_previsto, "Orçamento de custo previsto")

    if contrato_dec < 0:
        raise ValidationError("Valor do contrato não pode ser negativo.")
    if orcamento_dec < 0:
        raise ValidationError("Orçamento de custo previsto não pode ser negativo.")

    dt_inicio = _parse_date(data_inicio_raw)
    dt_fim = _parse_date(data_fim_raw)

    if dt_inicio and dt_fim and dt_fim < dt_inicio:
        raise ValidationError("Data de previsão de término não pode ser anterior à data de início.")

    resp_id = str(responsavel_id) if responsavel_id else get_actor_id(actor)

    with transaction(cur) as c:
        cliente = cadastros_repo.buscar_cliente_por_id(c, int(cliente_id))
        if not cliente:
            raise NotFoundError(f"Cliente #{cliente_id} não existe.")
        if not cliente.get("ativo"):
            raise ValidationError(f"Cliente #{cliente_id} está inativo.")

        resp_user = cadastros_repo.buscar_usuario_por_id(c, resp_id)
        if not resp_user or not resp_user.get("ativo"):
            raise ValidationError(f"Usuário responsável #{resp_id} não encontrado ou inativo.")

        status_inicial = "ORCAMENTO"
        return cadastros_repo.inserir_obra(
            c,
            cliente_id=int(cliente_id),
            responsavel_id=resp_id,
            nome=str(nome).strip(),
            endereco=endereco,
            status=status_inicial,
            valor_contrato=contrato_dec,
            orcamento_custo_previsto=orcamento_dec,
            data_inicio=dt_inicio.isoformat() if dt_inicio else None,
            data_previsao_fim=dt_fim.isoformat() if dt_fim else None,
        )


def atualizar_obra(*args: Any, **kwargs: Any) -> dict[str, Any]:
    cur = kwargs.pop("cur", None)
    actor = kwargs.pop("actor", None)

    pos_args = list(args)
    if pos_args and _is_actor(pos_args[0]):
        actor = pos_args.pop(0)

    if not actor and pos_args and _is_actor(pos_args[-1]):
        actor = pos_args.pop(-1)

    if not actor:
        raise AuthorizationError("Usuário não identificado para a operação.")
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)

    obra_id = kwargs.get("obra_id") or (pos_args[0] if len(pos_args) > 0 else None)
    nome = kwargs.get("nome") or (pos_args[1] if len(pos_args) > 1 else "")
    endereco = kwargs.get("endereco") if "endereco" in kwargs else (pos_args[2] if len(pos_args) > 2 else None)
    valor_contrato = kwargs.get("valor_contrato") if "valor_contrato" in kwargs else (pos_args[3] if len(pos_args) > 3 else 0)
    orcamento_custo_previsto = kwargs.get("orcamento_custo_previsto") if "orcamento_custo_previsto" in kwargs else (pos_args[4] if len(pos_args) > 4 else 0)
    data_inicio_raw = kwargs.get("data_inicio") if "data_inicio" in kwargs else (pos_args[5] if len(pos_args) > 5 else None)
    data_fim_raw = kwargs.get("data_previsao_fim") if "data_previsao_fim" in kwargs else (pos_args[6] if len(pos_args) > 6 else None)
    responsavel_id = kwargs.get("responsavel_id") if "responsavel_id" in kwargs else (pos_args[7] if len(pos_args) > 7 else None)

    if not nome or not str(nome).strip():
        raise ValidationError("Nome da obra é obrigatório.")

    contrato_dec = to_money(valor_contrato, "Valor do contrato")
    orcamento_dec = to_money(orcamento_custo_previsto, "Orçamento de custo previsto")

    if contrato_dec < 0:
        raise ValidationError("Valor do contrato não pode ser negativo.")
    if orcamento_dec < 0:
        raise ValidationError("Orçamento de custo previsto não pode ser negativo.")

    dt_inicio = _parse_date(data_inicio_raw)
    dt_fim = _parse_date(data_fim_raw)

    if dt_inicio and dt_fim and dt_fim < dt_inicio:
        raise ValidationError("Data de previsão de término não pode ser anterior à data de início.")

    with transaction(cur) as c:
        obra_atual = cadastros_repo.buscar_obra_por_id(c, int(obra_id))
        if not obra_atual:
            raise NotFoundError(f"Obra #{obra_id} não encontrada.")

        resp_id = str(responsavel_id) if responsavel_id else obra_atual.get("responsavel_id")
        if resp_id:
            resp_user = cadastros_repo.buscar_usuario_por_id(c, resp_id)
            if not resp_user or not resp_user.get("ativo"):
                raise ValidationError(f"Usuário responsável #{resp_id} não encontrado ou inativo.")

        obra = cadastros_repo.atualizar_obra(
            c,
            obra_id=int(obra_id),
            nome=str(nome).strip(),
            endereco=endereco,
            valor_contrato=contrato_dec,
            orcamento_custo_previsto=orcamento_dec,
            data_inicio=dt_inicio.isoformat() if dt_inicio else None,
            data_previsao_fim=dt_fim.isoformat() if dt_fim else None,
            responsavel_id=resp_id,
        )
        return obra


# ==============================================================================
# 6. ETAPAS DA OBRA
# ==============================================================================

def listar_etapas_obra(obra_id: int, actor: Optional[Mapping[str, Any]] = None, cur: Optional[Any] = None) -> list[dict[str, Any]]:
    if actor:
        assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.ENCARREGADO, PerfilUsuario.FINANCEIRO)
    with transaction(cur) as c:
        return cadastros_repo.listar_etapas_obra(c, obra_id)


listar_etapas = listar_etapas_obra


def criar_etapa_obra(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """
    Assinatura canônica RFC-01:
        criar_etapa_obra(obra_id, nome, ordem, custo_mao_obra_previsto, actor)
    Também aceita:
        criar_etapa(actor, obra_id, nome, ordem, custo_mao_obra_previsto)
    """
    cur = kwargs.pop("cur", None)
    actor = kwargs.pop("actor", None)

    pos_args = list(args)
    if pos_args and _is_actor(pos_args[0]):
        actor = pos_args.pop(0)

    if not actor and pos_args and _is_actor(pos_args[-1]):
        actor = pos_args.pop(-1)

    if not actor:
        raise AuthorizationError("Usuário não identificado para a operação.")
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)

    obra_id = kwargs.get("obra_id") or (pos_args[0] if len(pos_args) > 0 else None)
    nome = kwargs.get("nome") or (pos_args[1] if len(pos_args) > 1 else "")
    ordem = kwargs.get("ordem") if "ordem" in kwargs else (pos_args[2] if len(pos_args) > 2 else 1)
    custo_mo = kwargs.get("custo_mao_obra_previsto") if "custo_mao_obra_previsto" in kwargs else (pos_args[3] if len(pos_args) > 3 else 0)

    if not nome or not str(nome).strip():
        raise ValidationError("Nome da etapa é obrigatório.")
    if int(ordem) <= 0:
        raise ValidationError("Ordem da etapa deve ser maior que zero.")

    custo_mo_dec = to_money(custo_mo, "Custo previsto de mão de obra")
    if custo_mo_dec < 0:
        raise ValidationError("Custo previsto de mão de obra não pode ser negativo.")

    with transaction(cur) as c:
        obra = cadastros_repo.buscar_obra_por_id(c, int(obra_id))
        if not obra:
            raise NotFoundError(f"Obra #{obra_id} não encontrada.")

        return cadastros_repo.inserir_etapa_obra(c, int(obra_id), str(nome).strip(), int(ordem), custo_mo_dec)


criar_etapa = criar_etapa_obra


def atualizar_etapa_obra(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """
    Assinatura canônica RFC-01:
        atualizar_etapa_obra(etapa_id, nome, ordem, custo_mao_obra_previsto, actor)
    """
    cur = kwargs.pop("cur", None)
    actor = kwargs.pop("actor", None)

    pos_args = list(args)
    if pos_args and _is_actor(pos_args[0]):
        actor = pos_args.pop(0)

    if not actor and pos_args and _is_actor(pos_args[-1]):
        actor = pos_args.pop(-1)

    if not actor:
        raise AuthorizationError("Usuário não identificado para a operação.")
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)

    etapa_id = kwargs.get("etapa_id") or (pos_args[0] if len(pos_args) > 0 else None)
    nome = kwargs.get("nome") or (pos_args[1] if len(pos_args) > 1 else "")
    ordem = kwargs.get("ordem") if "ordem" in kwargs else (pos_args[2] if len(pos_args) > 2 else 1)
    custo_mo = kwargs.get("custo_mao_obra_previsto") if "custo_mao_obra_previsto" in kwargs else (pos_args[3] if len(pos_args) > 3 else 0)

    if not nome or not str(nome).strip():
        raise ValidationError("Nome da etapa é obrigatório.")
    if int(ordem) <= 0:
        raise ValidationError("Ordem da etapa deve ser maior que zero.")

    custo_mo_dec = to_money(custo_mo, "Custo previsto de mão de obra")
    if custo_mo_dec < 0:
        raise ValidationError("Custo previsto de mão de obra não pode ser negativo.")

    with transaction(cur) as c:
        etapa = cadastros_repo.atualizar_etapa_obra(c, int(etapa_id), str(nome).strip(), int(ordem), custo_mo_dec)
        if not etapa:
            raise NotFoundError(f"Etapa #{etapa_id} não encontrada.")
        return etapa


atualizar_etapa = atualizar_etapa_obra


# ==============================================================================
# 7. ETAPA INSUMOS PREVISTOS
# ==============================================================================

def listar_insumos_previstos_etapa(etapa_id: int, actor: Optional[Mapping[str, Any]] = None, cur: Optional[Any] = None) -> list[dict[str, Any]]:
    if actor:
        assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.ENCARREGADO, PerfilUsuario.FINANCEIRO)
    with transaction(cur) as c:
        return cadastros_repo.listar_insumos_previstos_etapa(c, etapa_id)


listar_previsoes_etapa = listar_insumos_previstos_etapa


def salvar_insumo_previsto(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """
    Assinatura canônica RFC-01:
        salvar_insumo_previsto(etapa_id, insumo_id, quantidade_prevista, actor)
    Também aceita:
        configurar_previsao_insumo(actor, etapa_id, insumo_id, quantidade_prevista)
    """
    cur = kwargs.pop("cur", None)
    actor = kwargs.pop("actor", None)

    pos_args = list(args)
    if pos_args and _is_actor(pos_args[0]):
        actor = pos_args.pop(0)

    if not actor and pos_args and _is_actor(pos_args[-1]):
        actor = pos_args.pop(-1)

    if not actor:
        raise AuthorizationError("Usuário não identificado para a operação.")
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)

    etapa_id = kwargs.get("etapa_id") or (pos_args[0] if len(pos_args) > 0 else None)
    insumo_id = kwargs.get("insumo_id") or (pos_args[1] if len(pos_args) > 1 else None)
    quantidade_prevista = kwargs.get("quantidade_prevista") if "quantidade_prevista" in kwargs else (pos_args[2] if len(pos_args) > 2 else 0)

    qtd_dec = to_qty(quantidade_prevista, "Quantidade prevista")
    if qtd_dec <= 0:
        raise ValidationError("Quantidade prevista deve ser estritamente maior que zero.")

    with transaction(cur) as c:
        etapa = cadastros_repo.buscar_etapa_por_id(c, int(etapa_id))
        if not etapa:
            raise NotFoundError(f"Etapa #{etapa_id} não encontrada.")

        insumo = cadastros_repo.buscar_insumo_por_id(c, int(insumo_id))
        if not insumo:
            raise NotFoundError(f"Insumo #{insumo_id} não encontrado.")
        if not insumo.get("ativo"):
            raise ValidationError(f"Insumo #{insumo_id} está inativo e não pode ser previsto na etapa.")

        return cadastros_repo.salvar_insumo_previsto(c, int(etapa_id), int(insumo_id), qtd_dec)


configurar_previsao_insumo = salvar_insumo_previsto


def remover_insumo_previsto(*args: Any, **kwargs: Any) -> None:
    """
    Assinatura canônica RFC-01:
        remover_insumo_previsto(previsto_id, actor)
    """
    cur = kwargs.pop("cur", None)
    actor = kwargs.pop("actor", None)

    pos_args = list(args)
    if pos_args and _is_actor(pos_args[0]):
        actor = pos_args.pop(0)

    if not actor and pos_args and _is_actor(pos_args[-1]):
        actor = pos_args.pop(-1)

    if not actor:
        raise AuthorizationError("Usuário não identificado para a operação.")
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)

    previsto_id = kwargs.get("previsto_id") or (pos_args[0] if len(pos_args) > 0 else None)
    if previsto_id is None:
        raise ValidationError("ID do item previsto é obrigatório.")

    with transaction(cur) as c:
        previsto = cadastros_repo.buscar_insumo_previsto_por_id(c, int(previsto_id))
        if not previsto:
            raise NotFoundError(f"Insumo previsto #{previsto_id} não encontrado.")

        em_uso = cadastros_repo.checar_insumo_previsto_em_uso(c, previsto["etapa_id"], previsto["insumo_id"])
        if em_uso:
            raise ConflictError(
                f"Insumo previsto #{previsto_id} não pode ser removido pois já possui requisições de material ou movimentações de estoque associadas."
            )

        cadastros_repo.remover_insumo_previsto(c, int(previsto_id))


def remover_previsao_insumo(actor: Mapping[str, Any], etapa_id: int, insumo_id: int, cur: Optional[Any] = None) -> bool:
    """Suporte retrocompatível para remoção por (etapa_id, insumo_id)."""
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN)
    with transaction(cur) as c:
        previsto = cadastros_repo.buscar_insumo_previsto(c, etapa_id, insumo_id)
        if not previsto:
            return False

        em_uso = cadastros_repo.checar_insumo_previsto_em_uso(c, etapa_id, insumo_id)
        if em_uso:
            raise ConflictError("Insumo previsto não pode ser removido pois já possui requisições ou movimentações associadas.")

        return cadastros_repo.remover_insumo_previsto_por_etapa_e_insumo(c, etapa_id, insumo_id)


def calcular_resumo_orcamento_obra(obra_id: int, actor: Optional[Mapping[str, Any]] = None, cur: Optional[Any] = None) -> dict[str, Decimal]:
    """
    Calcula o resumo orçamentário previsto da obra utilizando Decimal puro:
        C_materiais_prev = sum(Q_prev * C_ref)
        C_mo_prev = sum(C_mo_prev_etapa)
        C_total_planejado = C_materiais_prev + C_mo_prev
    """
    if actor:
        assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.ENCARREGADO, PerfilUsuario.FINANCEIRO)

    with transaction(cur) as c:
        obra = cadastros_repo.buscar_obra_por_id(c, obra_id)
        if not obra:
            raise NotFoundError(f"Obra #{obra_id} não encontrada.")

        etapas = cadastros_repo.listar_etapas_obra(c, obra_id)

        custo_mo_prev = Decimal("0.00")
        custo_materiais_prev = Decimal("0.00")

        for e in etapas:
            custo_mo_prev += to_money(e.get("custo_mao_obra_previsto") or 0)
            previsoes = cadastros_repo.listar_insumos_previstos_etapa(c, e["id"])
            for p in previsoes:
                qtd = to_qty(p.get("quantidade_prevista") or 0)
                c_ref = to_money(p.get("custo_referencia") or 0)
                custo_materiais_prev += qtd * c_ref

        custo_materiais_prev = to_money(custo_materiais_prev)
        custo_mo_prev = to_money(custo_mo_prev)
        custo_total_planejado = to_money(custo_materiais_prev + custo_mo_prev)

        return {
            "custo_materiais_previsto": custo_materiais_prev,
            "custo_mao_obra_previsto": custo_mo_prev,
            "custo_total_planejado": custo_total_planejado,
        }
