"""
Repositório de Compras: Requisições de Material, Pedidos de Compra e Itens de Pedido.
Apenas consultas SQL parametrizadas.
"""
from typing import Any, Optional
from repositories.pg_errors import handle_db_errors


# ==============================================================================
# REQUISIÇÕES DE MATERIAL
# ==============================================================================

def inserir_requisicao(
    cur: Any,
    obra_id: int,
    etapa_id: int,
    insumo_id: int,
    quantidade_solicitada: Any,
    alerta_estouro: bool,
    detalhe_alerta: Optional[str],
    solicitante_id: str,
) -> dict[str, Any]:
    with handle_db_errors("Requisição de Material"):
        query = """
            INSERT INTO requisicoes_material (
                obra_id, etapa_id, insumo_id, quantidade_solicitada,
                alerta_estouro, detalhe_alerta, status, solicitante_id
            )
            VALUES (%s, %s, %s, %s, %s, %s, 'PENDENTE', %s)
            RETURNING *;
        """
        cur.execute(query, (
            obra_id, etapa_id, insumo_id, quantidade_solicitada,
            alerta_estouro, detalhe_alerta, solicitante_id
        ))
        return dict(cur.fetchone())


def buscar_requisicao_por_id(cur: Any, requisicao_id: int) -> Optional[dict[str, Any]]:
    query = """
        SELECT rm.*, o.nome AS obra_nome, e.nome AS etapa_nome,
               i.codigo_sku, i.nome AS insumo_nome, i.unidade_medida,
               u_sol.nome AS solicitante_nome, u_apr.nome AS aprovador_nome
        FROM requisicoes_material rm
        JOIN obras o ON o.id = rm.obra_id
        JOIN etapas_obra e ON e.id = rm.etapa_id
        JOIN insumos i ON i.id = rm.insumo_id
        JOIN usuarios u_sol ON u_sol.id = rm.solicitante_id
        LEFT JOIN usuarios u_apr ON u_apr.id = rm.aprovador_id
        WHERE rm.id = %s;
    """
    cur.execute(query, (requisicao_id,))
    row = cur.fetchone()
    return dict(row) if row else None


def buscar_requisicao_com_lock(cur: Any, requisicao_id: int) -> Optional[dict[str, Any]]:
    query = "SELECT * FROM requisicoes_material WHERE id = %s FOR UPDATE;"
    cur.execute(query, (requisicao_id,))
    row = cur.fetchone()
    return dict(row) if row else None


def listar_requisicoes(
    cur: Any,
    obra_id: Optional[int] = None,
    status: Optional[str] = None,
) -> list[dict[str, Any]]:
    query = """
        SELECT rm.*, o.nome AS obra_nome, e.nome AS etapa_nome,
               i.codigo_sku, i.nome AS insumo_nome, i.unidade_medida,
               u_sol.nome AS solicitante_nome, u_apr.nome AS aprovador_nome
        FROM requisicoes_material rm
        JOIN obras o ON o.id = rm.obra_id
        JOIN etapas_obra e ON e.id = rm.etapa_id
        JOIN insumos i ON i.id = rm.insumo_id
        JOIN usuarios u_sol ON u_sol.id = rm.solicitante_id
        LEFT JOIN usuarios u_apr ON u_apr.id = rm.aprovador_id
        WHERE (%s IS NULL OR rm.obra_id = %s)
          AND (%s IS NULL OR rm.status = %s)
        ORDER BY rm.created_at DESC;
    """
    cur.execute(query, (obra_id, obra_id, status, status))
    rows = cur.fetchall()
    return [dict(r) for r in rows] if rows else []


def aprovar_requisicao(
    cur: Any,
    requisicao_id: int,
    quantidade_aprovada: Any,
    status: str,
    justificativa: Optional[str],
    aprovador_id: str,
) -> Optional[dict[str, Any]]:
    with handle_db_errors("Requisição de Material"):
        query = """
            UPDATE requisicoes_material
            SET quantidade_aprovada = %s,
                status = %s,
                justificativa = %s,
                aprovador_id = %s
            WHERE id = %s
            RETURNING *;
        """
        cur.execute(query, (quantidade_aprovada, status, justificativa, aprovador_id, requisicao_id))
        row = cur.fetchone()
        return dict(row) if row else None


def atualizar_status_requisicao(cur: Any, requisicao_id: int, novo_status: str) -> Optional[dict[str, Any]]:
    with handle_db_errors("Requisição de Material"):
        query = """
            UPDATE requisicoes_material
            SET status = %s
            WHERE id = %s
            RETURNING *;
        """
        cur.execute(query, (novo_status, requisicao_id))
        row = cur.fetchone()
        return dict(row) if row else None


# ==============================================================================
# PEDIDOS DE COMPRA
# ==============================================================================

def inserir_pedido_compra(
    cur: Any,
    obra_id: int,
    fornecedor_id: int,
    requisicao_id: Optional[int],
    valor_total: Any,
    observacao: Optional[str],
    usuario_id: str,
) -> dict[str, Any]:
    with handle_db_errors("Pedido de Compra"):
        query = """
            INSERT INTO pedidos_compra (
                obra_id, fornecedor_id, requisicao_id, valor_total, observacao, usuario_id, status
            )
            VALUES (%s, %s, %s, %s, %s, %s, 'ABERTO')
            RETURNING *;
        """
        cur.execute(query, (obra_id, fornecedor_id, requisicao_id, valor_total, observacao, usuario_id))
        return dict(cur.fetchone())


def buscar_pedido_compra_por_id(cur: Any, pedido_id: int) -> Optional[dict[str, Any]]:
    query = """
        SELECT pc.*, o.nome AS obra_nome, f.nome_razao_social AS fornecedor_nome, u.nome AS usuario_nome
        FROM pedidos_compra pc
        JOIN obras o ON o.id = pc.obra_id
        JOIN fornecedores f ON f.id = pc.fornecedor_id
        JOIN usuarios u ON u.id = pc.usuario_id
        WHERE pc.id = %s;
    """
    cur.execute(query, (pedido_id,))
    row = cur.fetchone()
    return dict(row) if row else None


def buscar_pedido_compra_com_lock(cur: Any, pedido_id: int) -> Optional[dict[str, Any]]:
    query = "SELECT * FROM pedidos_compra WHERE id = %s FOR UPDATE;"
    cur.execute(query, (pedido_id,))
    row = cur.fetchone()
    return dict(row) if row else None


def buscar_pedido_aberto_por_requisicao(cur: Any, requisicao_id: int) -> Optional[dict[str, Any]]:
    query = "SELECT * FROM pedidos_compra WHERE requisicao_id = %s AND status <> 'CANCELADO' LIMIT 1;"
    cur.execute(query, (requisicao_id,))
    row = cur.fetchone()
    return dict(row) if row else None


def listar_pedidos_compra(
    cur: Any,
    obra_id: Optional[int] = None,
    status: Optional[str] = None,
) -> list[dict[str, Any]]:
    query = """
        SELECT pc.*, o.nome AS obra_nome, f.nome_razao_social AS fornecedor_nome, u.nome AS usuario_nome
        FROM pedidos_compra pc
        JOIN obras o ON o.id = pc.obra_id
        JOIN fornecedores f ON f.id = pc.fornecedor_id
        JOIN usuarios u ON u.id = pc.usuario_id
        WHERE (%s IS NULL OR pc.obra_id = %s)
          AND (%s IS NULL OR pc.status = %s)
        ORDER BY pc.created_at DESC;
    """
    cur.execute(query, (obra_id, obra_id, status, status))
    rows = cur.fetchall()
    return [dict(r) for r in rows] if rows else []


def atualizar_status_pedido_compra(
    cur: Any,
    pedido_id: int,
    novo_status: str,
    data_recebimento: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    with handle_db_errors("Pedido de Compra"):
        query = """
            UPDATE pedidos_compra
            SET status = %s,
                data_recebimento = CASE WHEN %s = 'RECEBIDO' THEN NOW() ELSE data_recebimento END
            WHERE id = %s
            RETURNING *;
        """
        cur.execute(query, (novo_status, novo_status, pedido_id))
        row = cur.fetchone()
        return dict(row) if row else None


def atualizar_valor_total_pedido(cur: Any, pedido_id: int, valor_total: Any) -> Optional[dict[str, Any]]:
    with handle_db_errors("Pedido de Compra"):
        query = """
            UPDATE pedidos_compra
            SET valor_total = %s
            WHERE id = %s
            RETURNING *;
        """
        cur.execute(query, (valor_total, pedido_id))
        row = cur.fetchone()
        return dict(row) if row else None


# ==============================================================================
# ITENS DO PEDIDO DE COMPRA
# ==============================================================================

def inserir_item_pedido(
    cur: Any,
    pedido_compra_id: int,
    insumo_id: int,
    quantidade: Any,
    preco_unitario: Any,
) -> dict[str, Any]:
    with handle_db_errors("Item do Pedido de Compra"):
        query = """
            INSERT INTO itens_pedido_compra (pedido_compra_id, insumo_id, quantidade, preco_unitario)
            VALUES (%s, %s, %s, %s)
            RETURNING *;
        """
        cur.execute(query, (pedido_compra_id, insumo_id, quantidade, preco_unitario))
        return dict(cur.fetchone())


def listar_itens_pedido(cur: Any, pedido_compra_id: int) -> list[dict[str, Any]]:
    query = """
        SELECT ipc.*, i.codigo_sku, i.nome AS insumo_nome, i.unidade_medida
        FROM itens_pedido_compra ipc
        JOIN insumos i ON i.id = ipc.insumo_id
        WHERE ipc.pedido_compra_id = %s
        ORDER BY i.nome ASC;
    """
    cur.execute(query, (pedido_compra_id,))
    rows = cur.fetchall()
    return [dict(r) for r in rows] if rows else []


def somar_itens_pedido(cur: Any, pedido_compra_id: int) -> dict[str, Any]:
    query = """
        SELECT COALESCE(SUM(subtotal), 0) AS total_calculado, COUNT(*) AS total_itens
        FROM itens_pedido_compra
        WHERE pedido_compra_id = %s;
    """
    cur.execute(query, (pedido_compra_id,))
    row = cur.fetchone()
    return dict(row) if row else {"total_calculado": 0, "total_itens": 0}
