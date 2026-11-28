"""
Repositório de Estoque, Movimentações e Transferências entre Obras.
Apenas consultas SQL parametrizadas.
"""
from typing import Any, Optional
from repositories.pg_errors import handle_db_errors


# ==============================================================================
# ESTOQUE POR OBRA
# ==============================================================================

def buscar_estoque(cur: Any, obra_id: int, insumo_id: int) -> Optional[dict[str, Any]]:
    query = """
        SELECT eo.*, i.codigo_sku, i.nome AS insumo_nome, i.unidade_medida
        FROM estoque_obra eo
        JOIN insumos i ON i.id = eo.insumo_id
        WHERE eo.obra_id = %s AND eo.insumo_id = %s;
    """
    cur.execute(query, (obra_id, insumo_id))
    row = cur.fetchone()
    return dict(row) if row else None


def buscar_estoque_com_lock(cur: Any, obra_id: int, insumo_id: int) -> Optional[dict[str, Any]]:
    query = "SELECT * FROM estoque_obra WHERE obra_id = %s AND insumo_id = %s FOR UPDATE;"
    cur.execute(query, (obra_id, insumo_id))
    row = cur.fetchone()
    return dict(row) if row else None


def buscar_estoque_multiplo_com_lock(cur: Any, pares: list[tuple[int, int]]) -> dict[tuple[int, int], dict[str, Any]]:
    """
    RFC-00 G2: Adquire locks FOR UPDATE em estoque_obra em ordem determinística
    (obra_id ASC, insumo_id ASC) para evitar deadlocks em transferências cruzadas.
    """
    if not pares:
        return {}

    pares_ordenados = sorted(set(pares), key=lambda x: (x[0], x[1]))
    resultados: dict[tuple[int, int], dict[str, Any]] = {}

    for obra_id, insumo_id in pares_ordenados:
        query = "SELECT * FROM estoque_obra WHERE obra_id = %s AND insumo_id = %s FOR UPDATE;"
        cur.execute(query, (obra_id, insumo_id))
        row = cur.fetchone()
        if row:
            resultados[(obra_id, insumo_id)] = dict(row)

    return resultados


def upsert_estoque(cur: Any, obra_id: int, insumo_id: int, quantidade_atual: Any, custo_medio_unitario: Any) -> dict[str, Any]:
    with handle_db_errors("Estoque da Obra"):
        query = """
            INSERT INTO estoque_obra (obra_id, insumo_id, quantidade_atual, custo_medio_unitario)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (obra_id, insumo_id) DO UPDATE
                SET quantidade_atual = EXCLUDED.quantidade_atual,
                    custo_medio_unitario = EXCLUDED.custo_medio_unitario
            RETURNING *;
        """
        cur.execute(query, (obra_id, insumo_id, quantidade_atual, custo_medio_unitario))
        return dict(cur.fetchone())


def atualizar_saldo_e_custo(cur: Any, estoque_id: int, nova_quantidade: Any, novo_custo_medio: Any) -> Optional[dict[str, Any]]:
    with handle_db_errors("Estoque da Obra"):
        query = """
            UPDATE estoque_obra
            SET quantidade_atual = %s,
                custo_medio_unitario = %s
            WHERE id = %s
            RETURNING *;
        """
        cur.execute(query, (nova_quantidade, novo_custo_medio, estoque_id))
        row = cur.fetchone()
        return dict(row) if row else None


def listar_estoque_obra(cur: Any, obra_id: int) -> list[dict[str, Any]]:
    query = """
        SELECT eo.*, i.codigo_sku, i.nome AS insumo_nome, i.categoria, i.unidade_medida,
               ROUND(eo.quantidade_atual * eo.custo_medio_unitario, 2) AS valor_total_estoque
        FROM estoque_obra eo
        JOIN insumos i ON i.id = eo.insumo_id
        WHERE eo.obra_id = %s
        ORDER BY i.nome ASC;
    """
    cur.execute(query, (obra_id,))
    rows = cur.fetchall()
    return [dict(r) for r in rows] if rows else []


def buscar_outras_obras_com_saldo(cur: Any, insumo_id: int, obra_excluida_id: int) -> list[dict[str, Any]]:
    """RN07: Lista obras com saldo disponível para o insumo, ordenadas pelo maior saldo."""
    query = """
        SELECT eo.obra_id, o.nome AS obra_nome, eo.quantidade_atual AS saldo_disponivel,
               eo.custo_medio_unitario,
               ROUND(eo.quantidade_atual * eo.custo_medio_unitario, 2) AS valor_estoque
        FROM estoque_obra eo
        JOIN obras o ON o.id = eo.obra_id
        WHERE eo.insumo_id = %s
          AND eo.obra_id <> %s
          AND eo.quantidade_atual > 0
          AND o.status IN ('ORCAMENTO', 'EM_ANDAMENTO', 'PAUSADA')
        ORDER BY eo.quantidade_atual DESC;
    """
    cur.execute(query, (insumo_id, obra_excluida_id))
    rows = cur.fetchall()
    return [dict(r) for r in rows] if rows else []


# ==============================================================================
# MOVIMENTAÇÕES DE ESTOQUE (Extrato Imutável)
# ==============================================================================

def inserir_movimentacao(
    cur: Any,
    obra_id: int,
    insumo_id: int,
    etapa_id: Optional[int],
    tipo: str,
    quantidade: Any,
    custo_unitario_snapshot: Any,
    referencia_tabela: Optional[str],
    referencia_id: Optional[int],
    observacao: Optional[str],
    usuario_id: str,
) -> dict[str, Any]:
    with handle_db_errors("Movimentação de Estoque"):
        query = """
            INSERT INTO movimentacoes_estoque (
                obra_id, insumo_id, etapa_id, tipo, quantidade,
                custo_unitario_snapshot, referencia_tabela, referencia_id,
                observacao, usuario_id
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING *;
        """
        cur.execute(query, (
            obra_id, insumo_id, etapa_id, tipo, quantidade,
            custo_unitario_snapshot, referencia_tabela, referencia_id,
            observacao, usuario_id
        ))
        return dict(cur.fetchone())


def listar_movimentacoes_obra(
    cur: Any,
    obra_id: int,
    insumo_id: Optional[int] = None,
    etapa_id: Optional[int] = None,
) -> list[dict[str, Any]]:
    query = """
        SELECT me.*, i.codigo_sku, i.nome AS insumo_nome, i.unidade_medida,
               e.nome AS etapa_nome, u.nome AS usuario_nome
        FROM movimentacoes_estoque me
        JOIN insumos i ON i.id = me.insumo_id
        LEFT JOIN etapas_obra e ON e.id = me.etapa_id
        JOIN usuarios u ON u.id = me.usuario_id
        WHERE me.obra_id = %s
          AND (%s IS NULL OR me.insumo_id = %s)
          AND (%s IS NULL OR me.etapa_id = %s)
        ORDER BY me.created_at DESC;
    """
    cur.execute(query, (obra_id, insumo_id, insumo_id, etapa_id, etapa_id))
    rows = cur.fetchall()
    return [dict(r) for r in rows] if rows else []


def somar_consumo_etapa_insumo(cur: Any, etapa_id: int, insumo_id: int) -> Any:
    query = """
        SELECT COALESCE(SUM(quantidade), 0) AS consumo_total
        FROM movimentacoes_estoque
        WHERE etapa_id = %s AND insumo_id = %s AND tipo = 'SAIDA_CONSUMO';
    """
    cur.execute(query, (etapa_id, insumo_id))
    row = cur.fetchone()
    return row["consumo_total"] if row else 0


# ==============================================================================
# TRANSFERÊNCIAS ENTRE OBRAS
# ==============================================================================

def inserir_transferencia(
    cur: Any,
    obra_origem_id: int,
    obra_destino_id: int,
    insumo_id: int,
    requisicao_id: Optional[int],
    quantidade: Any,
    custo_unitario: Any,
    status: str,
    observacao: Optional[str],
    solicitado_por: str,
    aprovado_por: Optional[str],
) -> dict[str, Any]:
    with handle_db_errors("Transferência entre Obras"):
        query = """
            INSERT INTO transferencias_obras (
                obra_origem_id, obra_destino_id, insumo_id, requisicao_id,
                quantidade, custo_unitario, status, observacao,
                solicitado_por, aprovado_por
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING *;
        """
        cur.execute(query, (
            obra_origem_id, obra_destino_id, insumo_id, requisicao_id,
            quantidade, custo_unitario, status, observacao,
            solicitado_por, aprovado_por
        ))
        return dict(cur.fetchone())


def buscar_transferencia_por_id(cur: Any, transferencia_id: int) -> Optional[dict[str, Any]]:
    query = """
        SELECT t.*, o_orig.nome AS obra_origem_nome, o_dest.nome AS obra_destino_nome,
               i.codigo_sku, i.nome AS insumo_nome, i.unidade_medida,
               u_sol.nome AS solicitado_por_nome, u_apr.nome AS aprovado_por_nome
        FROM transferencias_obras t
        JOIN obras o_orig ON o_orig.id = t.obra_origem_id
        JOIN obras o_dest ON o_dest.id = t.obra_destino_id
        JOIN insumos i ON i.id = t.insumo_id
        JOIN usuarios u_sol ON u_sol.id = t.solicitado_por
        LEFT JOIN usuarios u_apr ON u_apr.id = t.aprovado_por
        WHERE t.id = %s;
    """
    cur.execute(query, (transferencia_id,))
    row = cur.fetchone()
    return dict(row) if row else None


def buscar_transferencia_com_lock(cur: Any, transferencia_id: int) -> Optional[dict[str, Any]]:
    query = "SELECT * FROM transferencias_obras WHERE id = %s FOR UPDATE;"
    cur.execute(query, (transferencia_id,))
    row = cur.fetchone()
    return dict(row) if row else None


def listar_transferencias(
    cur: Any,
    obra_id: Optional[int] = None,
    status: Optional[str] = None,
) -> list[dict[str, Any]]:
    query = """
        SELECT t.*, o_orig.nome AS obra_origem_nome, o_dest.nome AS obra_destino_nome,
               i.codigo_sku, i.nome AS insumo_nome, i.unidade_medida,
               u_sol.nome AS solicitado_por_nome, u_apr.nome AS aprovado_por_nome
        FROM transferencias_obras t
        JOIN obras o_orig ON o_orig.id = t.obra_origem_id
        JOIN obras o_dest ON o_dest.id = t.obra_destino_id
        JOIN insumos i ON i.id = t.insumo_id
        JOIN usuarios u_sol ON u_sol.id = t.solicitado_por
        LEFT JOIN usuarios u_apr ON u_apr.id = t.aprovado_por
        WHERE (%s IS NULL OR t.obra_origem_id = %s OR t.obra_destino_id = %s)
          AND (%s IS NULL OR t.status = %s)
        ORDER BY t.created_at DESC;
    """
    cur.execute(query, (obra_id, obra_id, obra_id, status, status))
    rows = cur.fetchall()
    return [dict(r) for r in rows] if rows else []


def atualizar_status_transferencia(
    cur: Any,
    transferencia_id: int,
    novo_status: str,
    aprovado_por: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    with handle_db_errors("Transferência entre Obras"):
        query = """
            UPDATE transferencias_obras
            SET status = %s,
                aprovado_por = COALESCE(%s, aprovado_por)
            WHERE id = %s
            RETURNING *;
        """
        cur.execute(query, (novo_status, aprovado_por, transferencia_id))
        row = cur.fetchone()
        return dict(row) if row else None
