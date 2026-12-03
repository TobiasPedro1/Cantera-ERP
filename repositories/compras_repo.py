"""
Repositório de Compras: Diagnóstico Preventivo (RN04/RN05/RN07),
Requisições de Material, Pedidos de Compra e Itens de Pedido.
Apenas consultas SQL parametrizadas. Zero regra de negócio.
"""
from datetime import date
from typing import Any, Optional

from repositories.pg_errors import handle_db_errors


# ==============================================================================
# DIAGNÓSTICO DE REQUISIÇÕES E SOBRAS (RN04 / RN05 / RN07)
# ==============================================================================

def buscar_metricas_diagnostico_requisicao(
    cur: Any,
    obra_id: int,
    etapa_id: int,
    insumo_id: int,
) -> Optional[dict[str, Any]]:
    """
    Consulta agregada única para o motor de análise (RN04/RN05):
    - percentual_concluido e obra_id da etapa (para validação cruzada G4)
    - quantidade_prevista em etapa_insumos_previstos (None se não prevista)
    - quantidade_consumida (soma de SAIDA_CONSUMO na obra/etapa/insumo)
    - saldo_atual_obra em estoque_obra (0 se não houver linha)
    """
    query = """
        SELECT
            e.id AS etapa_id,
            e.obra_id AS etapa_obra_id,
            e.status AS etapa_status,
            e.percentual_concluido,
            (
                SELECT eip.quantidade_prevista
                FROM etapa_insumos_previstos eip
                WHERE eip.etapa_id = e.id
                  AND eip.insumo_id = %s
            ) AS quantidade_prevista,
            COALESCE((
                SELECT SUM(me.quantidade)
                FROM movimentacoes_estoque me
                WHERE me.obra_id = %s
                  AND me.etapa_id = e.id
                  AND me.insumo_id = %s
                  AND me.tipo = 'SAIDA_CONSUMO'
            ), 0) AS quantidade_consumida,
            COALESCE((
                SELECT eo.quantidade_atual
                FROM estoque_obra eo
                WHERE eo.obra_id = %s
                  AND eo.insumo_id = %s
            ), 0) AS saldo_atual_obra
        FROM etapas_obra e
        WHERE e.id = %s;
    """
    cur.execute(query, (insumo_id, obra_id, insumo_id, obra_id, insumo_id, etapa_id))
    row = cur.fetchone()
    return dict(row) if row else None


def buscar_sobras_outras_obras(
    cur: Any,
    obra_id: int,
    insumo_id: int,
) -> list[dict[str, Any]]:
    """
    RN07: Lista outras obras com saldo positivo do insumo, ordenadas por maior saldo disponível.
    Segue RFC-03 Seção 3: obras em EM_ANDAMENTO, PAUSADA ou CONCLUIDA.
    """
    query = """
        SELECT
            eo.obra_id,
            o.nome AS obra_nome,
            o.status AS obra_status,
            eo.quantidade_atual,
            eo.custo_medio_unitario
        FROM estoque_obra eo
        JOIN obras o ON o.id = eo.obra_id
        WHERE eo.obra_id <> %s
          AND eo.insumo_id = %s
          AND eo.quantidade_atual > 0
          AND o.status IN ('EM_ANDAMENTO', 'PAUSADA', 'CONCLUIDA')
        ORDER BY eo.quantidade_atual DESC, o.id ASC;
    """
    cur.execute(query, (obra_id, insumo_id))
    rows = cur.fetchall()
    return [dict(r) for r in rows] if rows else []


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
    justificativa: Optional[str] = None,
) -> dict[str, Any]:
    with handle_db_errors("Requisição de Material"):
        query = """
            INSERT INTO requisicoes_material (
                obra_id, etapa_id, insumo_id, quantidade_solicitada,
                alerta_estouro, detalhe_alerta, justificativa, status, solicitante_id
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, 'PENDENTE', %s)
            RETURNING *;
        """
        cur.execute(
            query,
            (
                obra_id,
                etapa_id,
                insumo_id,
                quantidade_solicitada,
                alerta_estouro,
                detalhe_alerta,
                justificativa,
                solicitante_id,
            ),
        )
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
    conditions: list[str] = []
    params: list[Any] = []

    if obra_id is not None:
        conditions.append("rm.obra_id = %s")
        params.append(obra_id)
    if status is not None:
        conditions.append("rm.status = %s")
        params.append(status)

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    query = f"""
        SELECT rm.*, o.nome AS obra_nome, e.nome AS etapa_nome,
               i.codigo_sku, i.nome AS insumo_nome, i.unidade_medida,
               u_sol.nome AS solicitante_nome, u_apr.nome AS aprovador_nome
        FROM requisicoes_material rm
        JOIN obras o ON o.id = rm.obra_id
        JOIN etapas_obra e ON e.id = rm.etapa_id
        JOIN insumos i ON i.id = rm.insumo_id
        JOIN usuarios u_sol ON u_sol.id = rm.solicitante_id
        LEFT JOIN usuarios u_apr ON u_apr.id = rm.aprovador_id
        {where_clause}
        ORDER BY rm.created_at DESC, rm.id DESC;
    """
    cur.execute(query, tuple(params))
    rows = cur.fetchall()
    return [dict(r) for r in rows] if rows else []


def aprovar_requisicao(
    cur: Any,
    requisicao_id: int,
    quantidade_aprovada: Any,
    status: str,
    justificativa: Optional[str],
    aprovador_id: str,
    alerta_estouro: Optional[bool] = None,
    detalhe_alerta: Optional[str] = None,
    atualizar_alerta: bool = False,
) -> Optional[dict[str, Any]]:
    with handle_db_errors("Requisição de Material"):
        if atualizar_alerta:
            query = """
                UPDATE requisicoes_material
                SET quantidade_aprovada = %s,
                    status = %s,
                    justificativa = %s,
                    aprovador_id = %s,
                    alerta_estouro = %s,
                    detalhe_alerta = %s
                WHERE id = %s
                RETURNING *;
            """
            cur.execute(
                query,
                (
                    quantidade_aprovada,
                    status,
                    justificativa,
                    aprovador_id,
                    bool(alerta_estouro),
                    detalhe_alerta,
                    requisicao_id,
                ),
            )
        else:
            query = """
                UPDATE requisicoes_material
                SET quantidade_aprovada = %s,
                    status = %s,
                    justificativa = %s,
                    aprovador_id = %s
                WHERE id = %s
                RETURNING *;
            """
            cur.execute(
                query,
                (quantidade_aprovada, status, justificativa, aprovador_id, requisicao_id),
            )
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
    data_pedido: Optional[str] = None,
) -> dict[str, Any]:
    with handle_db_errors("Pedido de Compra"):
        dt_pedido = data_pedido or date.today().isoformat()
        query = """
            INSERT INTO pedidos_compra (
                obra_id, fornecedor_id, requisicao_id, valor_total,
                data_pedido, observacao, usuario_id, status
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, 'ABERTO')
            RETURNING *;
        """
        cur.execute(
            query,
            (
                obra_id,
                fornecedor_id,
                requisicao_id,
                valor_total,
                dt_pedido,
                observacao,
                usuario_id,
            ),
        )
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
    query = (
        "SELECT * FROM pedidos_compra "
        "WHERE requisicao_id = %s AND status <> 'CANCELADO' "
        "ORDER BY id DESC LIMIT 1;"
    )
    cur.execute(query, (requisicao_id,))
    row = cur.fetchone()
    return dict(row) if row else None


def listar_pedidos_compra(
    cur: Any,
    obra_id: Optional[int] = None,
    status: Optional[str] = None,
) -> list[dict[str, Any]]:
    conditions: list[str] = []
    params: list[Any] = []

    if obra_id is not None:
        conditions.append("pc.obra_id = %s")
        params.append(obra_id)
    if status is not None:
        conditions.append("pc.status = %s")
        params.append(status)

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    query = f"""
        SELECT pc.*, o.nome AS obra_nome, f.nome_razao_social AS fornecedor_nome, u.nome AS usuario_nome
        FROM pedidos_compra pc
        JOIN obras o ON o.id = pc.obra_id
        JOIN fornecedores f ON f.id = pc.fornecedor_id
        JOIN usuarios u ON u.id = pc.usuario_id
        {where_clause}
        ORDER BY pc.created_at DESC, pc.id DESC;
    """
    cur.execute(query, tuple(params))
    rows = cur.fetchall()
    return [dict(r) for r in rows] if rows else []


def atualizar_status_pedido_compra(
    cur: Any,
    pedido_id: int,
    novo_status: str,
    data_recebimento: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    with handle_db_errors("Pedido de Compra"):
        if novo_status == "RECEBIDO":
            dt_rec = data_recebimento or date.today().isoformat()
            query = """
                UPDATE pedidos_compra
                SET status = %s,
                    data_recebimento = %s
                WHERE id = %s
                RETURNING *;
            """
            cur.execute(query, (novo_status, dt_rec, pedido_id))
        else:
            query = """
                UPDATE pedidos_compra
                SET status = %s
                WHERE id = %s
                RETURNING *;
            """
            cur.execute(query, (novo_status, pedido_id))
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
        ORDER BY i.nome ASC, ipc.id ASC;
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
