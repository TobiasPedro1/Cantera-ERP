"""
Repositório unificado de Cadastros Base e Planejamento de Obras.
Atende aos requisitos da RFC-01:
Tabelas gerenciadas:
  1. clientes
  2. fornecedores
  3. insumos
  4. funcionarios
  5. obras
  6. etapas_obra
  7. etapa_insumos_previstos
Auxiliar: leitura de usuarios.
Apenas consultas SQL parametrizadas e tratamento via handle_db_errors.
"""
from typing import Any, Optional, Sequence
from repositories.pg_errors import handle_db_errors


# ==============================================================================
# 0. USUÁRIOS (Leitura para selects)
# ==============================================================================

def buscar_usuario_por_id(cur: Any, usuario_id: str) -> Optional[dict[str, Any]]:
    query = """
        SELECT id, nome, email, perfil, ativo, created_at, updated_at
        FROM usuarios
        WHERE id = %s;
    """
    cur.execute(query, (usuario_id,))
    row = cur.fetchone()
    return dict(row) if row else None


def listar_usuarios_ativos(cur: Any) -> list[dict[str, Any]]:
    query = """
        SELECT id, nome, email, perfil, ativo, created_at, updated_at
        FROM usuarios
        WHERE ativo = TRUE
        ORDER BY nome ASC;
    """
    cur.execute(query)
    rows = cur.fetchall()
    return [dict(r) for r in rows] if rows else []


# ==============================================================================
# 1. CLIENTES
# ==============================================================================

def inserir_cliente(
    cur: Any,
    nome_razao_social: str,
    cpf_cnpj: str,
    telefone: Optional[str] = None,
    email: Optional[str] = None,
) -> dict[str, Any]:
    with handle_db_errors("Cliente"):
        query = """
            INSERT INTO clientes (nome_razao_social, cpf_cnpj, telefone, email)
            VALUES (%s, %s, %s, %s)
            RETURNING id, nome_razao_social, cpf_cnpj, telefone, email, ativo, created_at, updated_at;
        """
        cur.execute(query, (nome_razao_social.strip(), cpf_cnpj.strip(), telefone, email))
        return dict(cur.fetchone())


def atualizar_cliente(
    cur: Any,
    cliente_id: int,
    nome_razao_social: str,
    cpf_cnpj: Optional[str] = None,
    telefone: Optional[str] = None,
    email: Optional[str] = None,
    ativo: bool = True,
) -> Optional[dict[str, Any]]:
    with handle_db_errors("Cliente"):
        if cpf_cnpj is not None:
            query = """
                UPDATE clientes
                SET nome_razao_social = %s,
                    cpf_cnpj = %s,
                    telefone = %s,
                    email = %s,
                    ativo = %s
                WHERE id = %s
                RETURNING id, nome_razao_social, cpf_cnpj, telefone, email, ativo, created_at, updated_at;
            """
            cur.execute(query, (nome_razao_social.strip(), cpf_cnpj.strip(), telefone, email, ativo, cliente_id))
        else:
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


def definir_status_cliente(cur: Any, cliente_id: int, ativo: bool) -> Optional[dict[str, Any]]:
    query = """
        UPDATE clientes
        SET ativo = %s
        WHERE id = %s
        RETURNING id, nome_razao_social, cpf_cnpj, ativo;
    """
    cur.execute(query, (ativo, cliente_id))
    row = cur.fetchone()
    return dict(row) if row else None


def inativar_cliente(cur: Any, cliente_id: int) -> Optional[dict[str, Any]]:
    return definir_status_cliente(cur, cliente_id, False)


def buscar_cliente_por_id(cur: Any, cliente_id: int) -> Optional[dict[str, Any]]:
    query = "SELECT * FROM clientes WHERE id = %s;"
    cur.execute(query, (cliente_id,))
    row = cur.fetchone()
    return dict(row) if row else None


def buscar_cliente_por_cpf_cnpj(cur: Any, cpf_cnpj: str) -> Optional[dict[str, Any]]:
    query = "SELECT * FROM clientes WHERE cpf_cnpj = %s;"
    cur.execute(query, (cpf_cnpj.strip(),))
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
# 2. FORNECEDORES
# ==============================================================================

def inserir_fornecedor(
    cur: Any,
    nome_razao_social: str,
    cnpj: str,
    categoria: Optional[str] = None,
    telefone: Optional[str] = None,
    email: Optional[str] = None,
) -> dict[str, Any]:
    with handle_db_errors("Fornecedor"):
        query = """
            INSERT INTO fornecedores (nome_razao_social, cnpj, categoria, telefone, email)
            VALUES (%s, %s, %s, %s, %s)
            RETURNING id, nome_razao_social, cnpj, categoria, telefone, email, ativo, created_at, updated_at;
        """
        cur.execute(query, (nome_razao_social.strip(), cnpj.strip(), categoria, telefone, email))
        return dict(cur.fetchone())


def atualizar_fornecedor(
    cur: Any,
    fornecedor_id: int,
    nome_razao_social: str,
    cnpj: Optional[str] = None,
    categoria: Optional[str] = None,
    telefone: Optional[str] = None,
    email: Optional[str] = None,
    ativo: bool = True,
) -> Optional[dict[str, Any]]:
    with handle_db_errors("Fornecedor"):
        if cnpj is not None:
            query = """
                UPDATE fornecedores
                SET nome_razao_social = %s,
                    cnpj = %s,
                    categoria = %s,
                    telefone = %s,
                    email = %s,
                    ativo = %s
                WHERE id = %s
                RETURNING id, nome_razao_social, cnpj, categoria, telefone, email, ativo, created_at, updated_at;
            """
            cur.execute(query, (nome_razao_social.strip(), cnpj.strip(), categoria, telefone, email, ativo, fornecedor_id))
        else:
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


def definir_status_fornecedor(cur: Any, fornecedor_id: int, ativo: bool) -> Optional[dict[str, Any]]:
    query = """
        UPDATE fornecedores
        SET ativo = %s
        WHERE id = %s
        RETURNING id, nome_razao_social, cnpj, ativo;
    """
    cur.execute(query, (ativo, fornecedor_id))
    row = cur.fetchone()
    return dict(row) if row else None


def inativar_fornecedor(cur: Any, fornecedor_id: int) -> Optional[dict[str, Any]]:
    return definir_status_fornecedor(cur, fornecedor_id, False)


def buscar_fornecedor_por_id(cur: Any, fornecedor_id: int) -> Optional[dict[str, Any]]:
    query = "SELECT * FROM fornecedores WHERE id = %s;"
    cur.execute(query, (fornecedor_id,))
    row = cur.fetchone()
    return dict(row) if row else None


def buscar_fornecedor_por_cnpj(cur: Any, cnpj: str) -> Optional[dict[str, Any]]:
    query = "SELECT * FROM fornecedores WHERE cnpj = %s;"
    cur.execute(query, (cnpj.strip(),))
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
# 3. INSUMOS
# ==============================================================================

def inserir_insumo(
    cur: Any,
    codigo_sku: str,
    nome: str,
    categoria: Optional[str],
    unidade_medida: str,
    custo_referencia: Any,
) -> dict[str, Any]:
    with handle_db_errors("Insumo"):
        query = """
            INSERT INTO insumos (codigo_sku, nome, categoria, unidade_medida, custo_referencia)
            VALUES (%s, %s, %s, %s, %s)
            RETURNING id, codigo_sku, nome, categoria, unidade_medida, custo_referencia, ativo, created_at, updated_at;
        """
        cat = categoria.strip() if categoria else ""
        cur.execute(query, (codigo_sku.strip(), nome.strip(), cat, unidade_medida.strip(), custo_referencia))
        return dict(cur.fetchone())


def atualizar_insumo(
    cur: Any,
    insumo_id: int,
    nome: str,
    categoria: Optional[str],
    unidade_medida: str,
    custo_referencia: Any,
    ativo: bool = True,
    codigo_sku: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    with handle_db_errors("Insumo"):
        cat = categoria.strip() if categoria else ""
        if codigo_sku is not None:
            query = """
                UPDATE insumos
                SET codigo_sku = %s,
                    nome = %s,
                    categoria = %s,
                    unidade_medida = %s,
                    custo_referencia = %s,
                    ativo = %s
                WHERE id = %s
                RETURNING id, codigo_sku, nome, categoria, unidade_medida, custo_referencia, ativo, created_at, updated_at;
            """
            cur.execute(query, (codigo_sku.strip(), nome.strip(), cat, unidade_medida.strip(), custo_referencia, ativo, insumo_id))
        else:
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
            cur.execute(query, (nome.strip(), cat, unidade_medida.strip(), custo_referencia, ativo, insumo_id))
        row = cur.fetchone()
        return dict(row) if row else None


def definir_status_insumo(cur: Any, insumo_id: int, ativo: bool) -> Optional[dict[str, Any]]:
    query = """
        UPDATE insumos
        SET ativo = %s
        WHERE id = %s
        RETURNING id, codigo_sku, nome, ativo;
    """
    cur.execute(query, (ativo, insumo_id))
    row = cur.fetchone()
    return dict(row) if row else None


def inativar_insumo(cur: Any, insumo_id: int) -> Optional[dict[str, Any]]:
    return definir_status_insumo(cur, insumo_id, False)


def buscar_insumo_por_id(cur: Any, insumo_id: int) -> Optional[dict[str, Any]]:
    query = "SELECT * FROM insumos WHERE id = %s;"
    cur.execute(query, (insumo_id,))
    row = cur.fetchone()
    return dict(row) if row else None


def buscar_insumo_por_sku(cur: Any, sku: str) -> Optional[dict[str, Any]]:
    query = "SELECT * FROM insumos WHERE UPPER(codigo_sku) = UPPER(%s);"
    cur.execute(query, (sku.strip(),))
    row = cur.fetchone()
    return dict(row) if row else None


def listar_insumos(cur: Any, apenas_ativos: bool = True, categoria: Optional[str] = None) -> list[dict[str, Any]]:
    if categoria:
        query = """
            SELECT * FROM insumos
            WHERE (%s = FALSE OR ativo = TRUE)
              AND LOWER(categoria) = LOWER(%s)
            ORDER BY nome ASC;
        """
        cur.execute(query, (apenas_ativos, categoria.strip()))
    else:
        query = """
            SELECT * FROM insumos
            WHERE (%s = FALSE OR ativo = TRUE)
            ORDER BY nome ASC;
        """
        cur.execute(query, (apenas_ativos,))
    rows = cur.fetchall()
    return [dict(r) for r in rows] if rows else []


# ==============================================================================
# 4. FUNCIONÁRIOS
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


def atualizar_funcionario(
    cur: Any,
    funcionario_id: int,
    nome: str,
    funcao: str,
    valor_diaria_atual: Any,
    ativo: bool = True,
) -> Optional[dict[str, Any]]:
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


def definir_status_funcionario(cur: Any, funcionario_id: int, ativo: bool) -> Optional[dict[str, Any]]:
    query = """
        UPDATE funcionarios
        SET ativo = %s
        WHERE id = %s
        RETURNING id, nome, funcao, ativo;
    """
    cur.execute(query, (ativo, funcionario_id))
    row = cur.fetchone()
    return dict(row) if row else None


def inativar_funcionario(cur: Any, funcionario_id: int) -> Optional[dict[str, Any]]:
    return definir_status_funcionario(cur, funcionario_id, False)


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


# ==============================================================================
# 5. OBRAS
# ==============================================================================

def inserir_obra(
    cur: Any,
    cliente_id: int,
    responsavel_id: str,
    nome: str,
    endereco: Optional[str],
    status: str,
    valor_contrato: Any,
    orcamento_custo_previsto: Any,
    data_inicio: Optional[str],
    data_previsao_fim: Optional[str],
) -> dict[str, Any]:
    with handle_db_errors("Obra"):
        query = """
            INSERT INTO obras (
                cliente_id, responsavel_id, nome, endereco, status,
                valor_contrato, orcamento_custo_previsto, data_inicio, data_previsao_fim
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING *;
        """
        cur.execute(query, (
            cliente_id, responsavel_id, nome.strip(), endereco, status,
            valor_contrato, orcamento_custo_previsto, data_inicio, data_previsao_fim
        ))
        return dict(cur.fetchone())


def atualizar_obra(
    cur: Any,
    obra_id: int,
    nome: str,
    endereco: Optional[str],
    valor_contrato: Any,
    orcamento_custo_previsto: Any,
    data_inicio: Optional[str],
    data_previsao_fim: Optional[str],
    responsavel_id: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    with handle_db_errors("Obra"):
        if responsavel_id is not None:
            query = """
                UPDATE obras
                SET nome = %s,
                    endereco = %s,
                    valor_contrato = %s,
                    orcamento_custo_previsto = %s,
                    data_inicio = %s,
                    data_previsao_fim = %s,
                    responsavel_id = %s
                WHERE id = %s
                RETURNING *;
            """
            cur.execute(query, (
                nome.strip(), endereco, valor_contrato, orcamento_custo_previsto,
                data_inicio, data_previsao_fim, responsavel_id, obra_id
            ))
        else:
            query = """
                UPDATE obras
                SET nome = %s,
                    endereco = %s,
                    valor_contrato = %s,
                    orcamento_custo_previsto = %s,
                    data_inicio = %s,
                    data_previsao_fim = %s
                WHERE id = %s
                RETURNING *;
            """
            cur.execute(query, (
                nome.strip(), endereco, valor_contrato, orcamento_custo_previsto,
                data_inicio, data_previsao_fim, obra_id
            ))
        row = cur.fetchone()
        return dict(row) if row else None


def buscar_obra_por_id(cur: Any, obra_id: int) -> Optional[dict[str, Any]]:
    query = """
        SELECT o.*, c.nome_razao_social AS cliente_nome, u.nome AS responsavel_nome
        FROM obras o
        JOIN clientes c ON c.id = o.cliente_id
        LEFT JOIN usuarios u ON u.id = o.responsavel_id
        WHERE o.id = %s;
    """
    cur.execute(query, (obra_id,))
    row = cur.fetchone()
    return dict(row) if row else None


def listar_obras(cur: Any, status_filtro: Any = None) -> list[dict[str, Any]]:
    if status_filtro is None:
        query = """
            SELECT o.*, c.nome_razao_social AS cliente_nome, u.nome AS responsavel_nome
            FROM obras o
            JOIN clientes c ON c.id = o.cliente_id
            LEFT JOIN usuarios u ON u.id = o.responsavel_id
            ORDER BY o.created_at DESC;
        """
        cur.execute(query)
    elif isinstance(status_filtro, (list, tuple, set)):
        status_list = list(status_filtro)
        if not status_list:
            return []
        placeholders = ", ".join(["%s"] * len(status_list))
        query = f"""
            SELECT o.*, c.nome_razao_social AS cliente_nome, u.nome AS responsavel_nome
            FROM obras o
            JOIN clientes c ON c.id = o.cliente_id
            LEFT JOIN usuarios u ON u.id = o.responsavel_id
            WHERE o.status IN ({placeholders})
            ORDER BY o.created_at DESC;
        """
        cur.execute(query, tuple(status_list))
    else:
        query = """
            SELECT o.*, c.nome_razao_social AS cliente_nome, u.nome AS responsavel_nome
            FROM obras o
            JOIN clientes c ON c.id = o.cliente_id
            LEFT JOIN usuarios u ON u.id = o.responsavel_id
            WHERE o.status = %s
            ORDER BY o.created_at DESC;
        """
        cur.execute(query, (str(status_filtro),))

    rows = cur.fetchall()
    return [dict(r) for r in rows] if rows else []


# ==============================================================================
# 6. ETAPAS DA OBRA
# ==============================================================================

def inserir_etapa_obra(
    cur: Any,
    obra_id: int,
    nome: str,
    ordem: int,
    custo_mao_obra_previsto: Any,
    status: str = "NAO_INICIADA",
) -> dict[str, Any]:
    with handle_db_errors("Etapa da Obra"):
        query = """
            INSERT INTO etapas_obra (obra_id, nome, ordem, custo_mao_obra_previsto, status)
            VALUES (%s, %s, %s, %s, %s)
            RETURNING *;
        """
        cur.execute(query, (obra_id, nome.strip(), ordem, custo_mao_obra_previsto, status))
        return dict(cur.fetchone())


# Alias compatível com código existente
inserir_etapa = inserir_etapa_obra


def atualizar_etapa_obra(
    cur: Any,
    etapa_id: int,
    nome: str,
    ordem: int,
    custo_mao_obra_previsto: Any,
) -> Optional[dict[str, Any]]:
    with handle_db_errors("Etapa da Obra"):
        query = """
            UPDATE etapas_obra
            SET nome = %s,
                ordem = %s,
                custo_mao_obra_previsto = %s
            WHERE id = %s
            RETURNING *;
        """
        cur.execute(query, (nome.strip(), ordem, custo_mao_obra_previsto, etapa_id))
        row = cur.fetchone()
        return dict(row) if row else None


# Alias compatível
atualizar_etapa = atualizar_etapa_obra


def buscar_etapa_por_id(cur: Any, etapa_id: int) -> Optional[dict[str, Any]]:
    query = "SELECT * FROM etapas_obra WHERE id = %s;"
    cur.execute(query, (etapa_id,))
    row = cur.fetchone()
    return dict(row) if row else None


def listar_etapas_obra(cur: Any, obra_id: int) -> list[dict[str, Any]]:
    query = """
        SELECT * FROM etapas_obra
        WHERE obra_id = %s
        ORDER BY ordem ASC, id ASC;
    """
    cur.execute(query, (obra_id,))
    rows = cur.fetchall()
    return [dict(r) for r in rows] if rows else []


# ==============================================================================
# 7. ETAPA INSUMOS PREVISTOS (Gabarito de Consumo)
# ==============================================================================

def salvar_insumo_previsto(cur: Any, etapa_id: int, insumo_id: int, quantidade_prevista: Any) -> dict[str, Any]:
    """
    Cadastra ou atualiza (upsert) a quantidade prevista de insumo na etapa.
    """
    with handle_db_errors("Previsão de Insumo na Etapa"):
        query = """
            INSERT INTO etapa_insumos_previstos (etapa_id, insumo_id, quantidade_prevista)
            VALUES (%s, %s, %s)
            ON CONFLICT (etapa_id, insumo_id) DO UPDATE
                SET quantidade_prevista = EXCLUDED.quantidade_prevista
            RETURNING *;
        """
        cur.execute(query, (etapa_id, insumo_id, quantidade_prevista))
        return dict(cur.fetchone())


# Alias compatível com código existente
inserir_previsao = salvar_insumo_previsto


def buscar_insumo_previsto_por_id(cur: Any, previsto_id: int) -> Optional[dict[str, Any]]:
    query = """
        SELECT eip.*, i.codigo_sku, i.nome AS insumo_nome, i.unidade_medida, i.custo_referencia, i.ativo AS insumo_ativo
        FROM etapa_insumos_previstos eip
        JOIN insumos i ON i.id = eip.insumo_id
        WHERE eip.id = %s;
    """
    cur.execute(query, (previsto_id,))
    row = cur.fetchone()
    return dict(row) if row else None


def buscar_insumo_previsto(cur: Any, etapa_id: int, insumo_id: int) -> Optional[dict[str, Any]]:
    query = """
        SELECT eip.*, i.codigo_sku, i.nome AS insumo_nome, i.unidade_medida, i.custo_referencia, i.ativo AS insumo_ativo
        FROM etapa_insumos_previstos eip
        JOIN insumos i ON i.id = eip.insumo_id
        WHERE eip.etapa_id = %s AND eip.insumo_id = %s;
    """
    cur.execute(query, (etapa_id, insumo_id))
    row = cur.fetchone()
    return dict(row) if row else None


# Alias compatível
buscar_previsao = buscar_insumo_previsto


def listar_insumos_previstos_etapa(cur: Any, etapa_id: int) -> list[dict[str, Any]]:
    query = """
        SELECT eip.*, i.codigo_sku, i.nome AS insumo_nome, i.unidade_medida, i.custo_referencia, i.ativo AS insumo_ativo
        FROM etapa_insumos_previstos eip
        JOIN insumos i ON i.id = eip.insumo_id
        WHERE eip.etapa_id = %s
        ORDER BY i.nome ASC;
    """
    cur.execute(query, (etapa_id,))
    rows = cur.fetchall()
    return [dict(r) for r in rows] if rows else []


# Alias compatível
listar_previsoes_etapa = listar_insumos_previstos_etapa


def remover_insumo_previsto(cur: Any, previsto_id: int) -> bool:
    query = "DELETE FROM etapa_insumos_previstos WHERE id = %s;"
    cur.execute(query, (previsto_id,))
    return cur.rowcount > 0


def remover_insumo_previsto_por_etapa_e_insumo(cur: Any, etapa_id: int, insumo_id: int) -> bool:
    query = "DELETE FROM etapa_insumos_previstos WHERE etapa_id = %s AND insumo_id = %s;"
    cur.execute(query, (etapa_id, insumo_id))
    return cur.rowcount > 0


# Alias compatível
remover_previsao = remover_insumo_previsto_por_etapa_e_insumo


def checar_insumo_previsto_em_uso(cur: Any, etapa_id: int, insumo_id: int) -> bool:
    """Verifica se há requisições de material ou movimentações de estoque associadas ao par (etapa_id, insumo_id)."""
    cur.execute(
        "SELECT 1 FROM requisicoes_material WHERE etapa_id = %s AND insumo_id = %s LIMIT 1;",
        (etapa_id, insumo_id),
    )
    if cur.fetchone():
        return True

    cur.execute(
        "SELECT 1 FROM movimentacoes_estoque WHERE etapa_id = %s AND insumo_id = %s LIMIT 1;",
        (etapa_id, insumo_id),
    )
    if cur.fetchone():
        return True

    return False
