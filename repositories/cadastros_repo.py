"""
Repositório de Cadastros Base: Clientes, Fornecedores, Insumos e Funcionários.
Apenas consultas SQL parametrizadas e mapeamento.
"""
from typing import Any, Optional
from repositories.pg_errors import handle_db_errors


# ==============================================================================
# CLIENTES
# ==============================================================================

def inserir_cliente(cur: Any, nome_razao_social: str, cpf_cnpj: str, telefone: Optional[str] = None, email: Optional[str] = None) -> dict[str, Any]:
    with handle_db_errors("Cliente"):
        query = """
            INSERT INTO clientes (nome_razao_social, cpf_cnpj, telefone, email)
            VALUES (%s, %s, %s, %s)
            RETURNING id, nome_razao_social, cpf_cnpj, telefone, email, ativo, created_at, updated_at;
        """
        cur.execute(query, (nome_razao_social.strip(), cpf_cnpj.strip(), telefone, email))
        return dict(cur.fetchone())


def atualizar_cliente(cur: Any, cliente_id: int, nome_razao_social: str, telefone: Optional[str], email: Optional[str], ativo: bool) -> Optional[dict[str, Any]]:
    with handle_db_errors("Cliente"):
        query = """
            UPDATE clientes
            SET nome_razao_social = %s,
                telefone = %s,
                email = %s,
                ativo = %s
            WHERE id = %s
            RETURNING id, nome_razao_social, cpf_cnpj, telefone, email, ativo, created_at, updated_at;
        """
        cur.execute(query, (nome_razao_social.strip(), telefone, email, ativo, cliente_id))
        row = cur.fetchone()
        return dict(row) if row else None


def inativar_cliente(cur: Any, cliente_id: int) -> Optional[dict[str, Any]]:
    query = """
        UPDATE clientes
        SET ativo = FALSE
        WHERE id = %s
        RETURNING id, nome_razao_social, ativo;
    """
    cur.execute(query, (cliente_id,))
    row = cur.fetchone()
    return dict(row) if row else None


def buscar_cliente_por_id(cur: Any, cliente_id: int) -> Optional[dict[str, Any]]:
    query = "SELECT * FROM clientes WHERE id = %s;"
    cur.execute(query, (cliente_id,))
    row = cur.fetchone()
    return dict(row) if row else None


def listar_clientes(cur: Any, apenas_ativos: bool = True) -> list[dict[str, Any]]:
    query = """
        SELECT * FROM clientes
        WHERE (%s = FALSE OR ativo = TRUE)
        ORDER BY nome_razao_social ASC;
    """
    cur.execute(query, (apenas_ativos,))
    rows = cur.fetchall()
    return [dict(r) for r in rows] if rows else []


# ==============================================================================
# FORNECEDORES
# ==============================================================================

def inserir_fornecedor(cur: Any, nome_razao_social: str, cnpj: str, categoria: Optional[str] = None, telefone: Optional[str] = None, email: Optional[str] = None) -> dict[str, Any]:
    with handle_db_errors("Fornecedor"):
        query = """
            INSERT INTO fornecedores (nome_razao_social, cnpj, categoria, telefone, email)
            VALUES (%s, %s, %s, %s, %s)
            RETURNING id, nome_razao_social, cnpj, categoria, telefone, email, ativo, created_at, updated_at;
        """
        cur.execute(query, (nome_razao_social.strip(), cnpj.strip(), categoria, telefone, email))
        return dict(cur.fetchone())


def atualizar_fornecedor(cur: Any, fornecedor_id: int, nome_razao_social: str, categoria: Optional[str], telefone: Optional[str], email: Optional[str], ativo: bool) -> Optional[dict[str, Any]]:
    with handle_db_errors("Fornecedor"):
        query = """
            UPDATE fornecedores
            SET nome_razao_social = %s,
                categoria = %s,
                telefone = %s,
                email = %s,
                ativo = %s
            WHERE id = %s
            RETURNING id, nome_razao_social, cnpj, categoria, telefone, email, ativo, created_at, updated_at;
        """
        cur.execute(query, (nome_razao_social.strip(), categoria, telefone, email, ativo, fornecedor_id))
        row = cur.fetchone()
        return dict(row) if row else None


def inativar_fornecedor(cur: Any, fornecedor_id: int) -> Optional[dict[str, Any]]:
    query = """
        UPDATE fornecedores
        SET ativo = FALSE
        WHERE id = %s
        RETURNING id, nome_razao_social, ativo;
    """
    cur.execute(query, (fornecedor_id,))
    row = cur.fetchone()
    return dict(row) if row else None


def buscar_fornecedor_por_id(cur: Any, fornecedor_id: int) -> Optional[dict[str, Any]]:
    query = "SELECT * FROM fornecedores WHERE id = %s;"
    cur.execute(query, (fornecedor_id,))
    row = cur.fetchone()
    return dict(row) if row else None


def listar_fornecedores(cur: Any, apenas_ativos: bool = True) -> list[dict[str, Any]]:
    query = """
        SELECT * FROM fornecedores
        WHERE (%s = FALSE OR ativo = TRUE)
        ORDER BY nome_razao_social ASC;
    """
    cur.execute(query, (apenas_ativos,))
    rows = cur.fetchall()
    return [dict(r) for r in rows] if rows else []


# ==============================================================================
# INSUMOS
# ==============================================================================

def inserir_insumo(cur: Any, codigo_sku: str, nome: str, categoria: str, unidade_medida: str, custo_referencia: Any) -> dict[str, Any]:
    with handle_db_errors("Insumo"):
        query = """
            INSERT INTO insumos (codigo_sku, nome, categoria, unidade_medida, custo_referencia)
            VALUES (%s, %s, %s, %s, %s)
            RETURNING id, codigo_sku, nome, categoria, unidade_medida, custo_referencia, ativo, created_at, updated_at;
        """
        cur.execute(query, (codigo_sku.strip(), nome.strip(), categoria.strip(), unidade_medida.strip(), custo_referencia))
        return dict(cur.fetchone())


def atualizar_insumo(cur: Any, insumo_id: int, nome: str, categoria: str, unidade_medida: str, custo_referencia: Any, ativo: bool) -> Optional[dict[str, Any]]:
    with handle_db_errors("Insumo"):
        query = """
            UPDATE insumos
            SET nome = %s,
                categoria = %s,
                unidade_medida = %s,
                custo_referencia = %s,
                ativo = %s
            WHERE id = %s
            RETURNING id, codigo_sku, nome, categoria, unidade_medida, custo_referencia, ativo, created_at, updated_at;
        """
        cur.execute(query, (nome.strip(), categoria.strip(), unidade_medida.strip(), custo_referencia, ativo, insumo_id))
        row = cur.fetchone()
        return dict(row) if row else None


def inativar_insumo(cur: Any, insumo_id: int) -> Optional[dict[str, Any]]:
    query = """
        UPDATE insumos
        SET ativo = FALSE
        WHERE id = %s
        RETURNING id, codigo_sku, nome, ativo;
    """
    cur.execute(query, (insumo_id,))
    row = cur.fetchone()
    return dict(row) if row else None


def buscar_insumo_por_id(cur: Any, insumo_id: int) -> Optional[dict[str, Any]]:
    query = "SELECT * FROM insumos WHERE id = %s;"
    cur.execute(query, (insumo_id,))
    row = cur.fetchone()
    return dict(row) if row else None


def buscar_insumo_por_sku(cur: Any, sku: str) -> Optional[dict[str, Any]]:
    query = "SELECT * FROM insumos WHERE LOWER(codigo_sku) = LOWER(%s);"
    cur.execute(query, (sku.strip(),))
    row = cur.fetchone()
    return dict(row) if row else None


def listar_insumos(cur: Any, apenas_ativos: bool = True) -> list[dict[str, Any]]:
    query = """
        SELECT * FROM insumos
        WHERE (%s = FALSE OR ativo = TRUE)
        ORDER BY nome ASC;
    """
    cur.execute(query, (apenas_ativos,))
    rows = cur.fetchall()
    return [dict(r) for r in rows] if rows else []


# ==============================================================================
# FUNCIONÁRIOS
# ==============================================================================

def inserir_funcionario(cur: Any, nome: str, funcao: str, valor_diaria_atual: Any) -> dict[str, Any]:
    with handle_db_errors("Funcionário"):
        query = """
            INSERT INTO funcionarios (nome, funcao, valor_diaria_atual)
            VALUES (%s, %s, %s)
            RETURNING id, nome, funcao, valor_diaria_atual, ativo, created_at, updated_at;
        """
        cur.execute(query, (nome.strip(), funcao.strip(), valor_diaria_atual))
        return dict(cur.fetchone())


def atualizar_funcionario(cur: Any, funcionario_id: int, nome: str, funcao: str, valor_diaria_atual: Any, ativo: bool) -> Optional[dict[str, Any]]:
    with handle_db_errors("Funcionário"):
        query = """
            UPDATE funcionarios
            SET nome = %s,
                funcao = %s,
                valor_diaria_atual = %s,
                ativo = %s
            WHERE id = %s
            RETURNING id, nome, funcao, valor_diaria_atual, ativo, created_at, updated_at;
        """
        cur.execute(query, (nome.strip(), funcao.strip(), valor_diaria_atual, ativo, funcionario_id))
        row = cur.fetchone()
        return dict(row) if row else None


def inativar_funcionario(cur: Any, funcionario_id: int) -> Optional[dict[str, Any]]:
    query = """
        UPDATE funcionarios
        SET ativo = FALSE
        WHERE id = %s
        RETURNING id, nome, ativo;
    """
    cur.execute(query, (funcionario_id,))
    row = cur.fetchone()
    return dict(row) if row else None


def buscar_funcionario_por_id(cur: Any, funcionario_id: int) -> Optional[dict[str, Any]]:
    query = "SELECT * FROM funcionarios WHERE id = %s;"
    cur.execute(query, (funcionario_id,))
    row = cur.fetchone()
    return dict(row) if row else None


def listar_funcionarios(cur: Any, apenas_ativos: bool = True) -> list[dict[str, Any]]:
    query = """
        SELECT * FROM funcionarios
        WHERE (%s = FALSE OR ativo = TRUE)
        ORDER BY nome ASC;
    """
    cur.execute(query, (apenas_ativos,))
    rows = cur.fetchall()
    return [dict(r) for r in rows] if rows else []
