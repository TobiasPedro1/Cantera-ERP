"""
Repositório de Obras, Etapas e Insumos Previstos (Planejamento).
Apenas SQL parametrizado.
"""
from typing import Any, Optional
from repositories.pg_errors import handle_db_errors


# ==============================================================================
# OBRAS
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
    responsavel_id: str,
) -> Optional[dict[str, Any]]:
    with handle_db_errors("Obra"):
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
        row = cur.fetchone()
        return dict(row) if row else None


def atualizar_status_obra(cur: Any, obra_id: int, novo_status: str) -> Optional[dict[str, Any]]:
    with handle_db_errors("Obra"):
        query = """
            UPDATE obras
            SET status = %s
            WHERE id = %s
            RETURNING *;
        """
        cur.execute(query, (novo_status, obra_id))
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


def listar_obras(cur: Any, status: Optional[str] = None) -> list[dict[str, Any]]:
    query = """
        SELECT o.*, c.nome_razao_social AS cliente_nome, u.nome AS responsavel_nome
        FROM obras o
        JOIN clientes c ON c.id = o.cliente_id
        LEFT JOIN usuarios u ON u.id = o.responsavel_id
        WHERE (%s IS NULL OR o.status = %s)
        ORDER BY o.created_at DESC;
    """
    cur.execute(query, (status, status))
    rows = cur.fetchall()
    return [dict(r) for r in rows] if rows else []


# ==============================================================================
# ETAPAS DA OBRA
# ==============================================================================

def inserir_etapa(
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


def atualizar_etapa(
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


def atualizar_percentual_etapa(
    cur: Any,
    etapa_id: int,
    percentual_concluido: Any,
    novo_status: str,
) -> Optional[dict[str, Any]]:
    with handle_db_errors("Etapa da Obra"):
        query = """
            UPDATE etapas_obra
            SET percentual_concluido = %s,
                status = %s
            WHERE id = %s
            RETURNING *;
        """
        cur.execute(query, (percentual_concluido, novo_status, etapa_id))
        row = cur.fetchone()
        return dict(row) if row else None


def buscar_etapa_por_id(cur: Any, etapa_id: int) -> Optional[dict[str, Any]]:
    query = "SELECT * FROM etapas_obra WHERE id = %s;"
    cur.execute(query, (etapa_id,))
    row = cur.fetchone()
    return dict(row) if row else None


def buscar_etapa_com_lock(cur: Any, etapa_id: int) -> Optional[dict[str, Any]]:
    query = "SELECT * FROM etapas_obra WHERE id = %s FOR UPDATE;"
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
# ETAPA INSUMOS PREVISTOS (Gabarito de Consumo)
# ==============================================================================

def inserir_previsao(cur: Any, etapa_id: int, insumo_id: int, quantidade_prevista: Any) -> dict[str, Any]:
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


def buscar_previsao(cur: Any, etapa_id: int, insumo_id: int) -> Optional[dict[str, Any]]:
    query = """
        SELECT * FROM etapa_insumos_previstos
        WHERE etapa_id = %s AND insumo_id = %s;
    """
    cur.execute(query, (etapa_id, insumo_id))
    row = cur.fetchone()
    return dict(row) if row else None


def listar_previsoes_etapa(cur: Any, etapa_id: int) -> list[dict[str, Any]]:
    query = """
        SELECT eip.*, i.codigo_sku, i.nome AS insumo_nome, i.unidade_medida, i.custo_referencia
        FROM etapa_insumos_previstos eip
        JOIN insumos i ON i.id = eip.insumo_id
        WHERE eip.etapa_id = %s
        ORDER BY i.nome ASC;
    """
    cur.execute(query, (etapa_id,))
    rows = cur.fetchall()
    return [dict(r) for r in rows] if rows else []


def remover_previsao(cur: Any, etapa_id: int, insumo_id: int) -> bool:
    query = "DELETE FROM etapa_insumos_previstos WHERE etapa_id = %s AND insumo_id = %s;"
    cur.execute(query, (etapa_id, insumo_id))
    return cur.rowcount > 0
