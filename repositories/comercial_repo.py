"""
Repositório Comercial: Contratos de Obras e Medições de Venda (RN14).
Apenas consultas SQL parametrizadas. Zero regra de negócio.
"""
from datetime import date, datetime
from typing import Any, Optional, Sequence

from repositories.pg_errors import handle_db_errors


def _normalize_date_param(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    return value


# ==============================================================================
# CONTRATOS DE OBRAS (COMERCIAL)
# ==============================================================================

def listar_obras_comercial(
    cur: Any,
    status_filtro: Optional[Sequence[str] | str] = None,
) -> list[dict[str, Any]]:
    """Lista obras com dados do cliente e agregados de medições (faturado, aprovado, rascunho)."""
    conditions: list[str] = []
    params: list[Any] = []

    if status_filtro is not None:
        if isinstance(status_filtro, str):
            statuses = [status_filtro]
        else:
            statuses = list(status_filtro)
        if not statuses:
            return []
        placeholders = ", ".join(["%s"] * len(statuses))
        conditions.append(f"o.status IN ({placeholders})")
        params.extend(statuses)

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    query = f"""
        SELECT
            o.*,
            c.nome_razao_social AS cliente_nome,
            c.cpf_cnpj AS cliente_cpf_cnpj,
            c.telefone AS cliente_telefone,
            c.email AS cliente_email,
            u.nome AS responsavel_nome,
            COALESCE(m.total_faturado, 0) AS total_faturado,
            COALESCE(m.total_aprovado, 0) AS total_aprovado,
            COALESCE(m.total_rascunho, 0) AS total_rascunho,
            COALESCE(m.total_medido_ativo, 0) AS total_medido_ativo,
            COALESCE(m.pct_faturado, 0) AS pct_faturado,
            COALESCE(m.pct_comprometido, 0) AS pct_comprometido,
            COALESCE(m.qtd_medicoes_ativas, 0) AS qtd_medicoes_ativas
        FROM obras o
        JOIN clientes c ON c.id = o.cliente_id
        LEFT JOIN usuarios u ON u.id = o.responsavel_id
        LEFT JOIN (
            SELECT
                obra_id,
                COALESCE(SUM(CASE WHEN status = 'FATURADA' THEN valor_medicao ELSE 0 END), 0) AS total_faturado,
                COALESCE(SUM(CASE WHEN status = 'APROVADA' THEN valor_medicao ELSE 0 END), 0) AS total_aprovado,
                COALESCE(SUM(CASE WHEN status = 'RASCUNHO' THEN valor_medicao ELSE 0 END), 0) AS total_rascunho,
                COALESCE(SUM(CASE WHEN status <> 'CANCELADA' THEN valor_medicao ELSE 0 END), 0) AS total_medido_ativo,
                COALESCE(SUM(CASE WHEN status = 'FATURADA' THEN percentual_medido ELSE 0 END), 0) AS pct_faturado,
                COALESCE(SUM(CASE WHEN status <> 'CANCELADA' THEN percentual_medido ELSE 0 END), 0) AS pct_comprometido,
                COALESCE(SUM(CASE WHEN status <> 'CANCELADA' THEN 1 ELSE 0 END), 0) AS qtd_medicoes_ativas
            FROM medicoes_venda
            GROUP BY obra_id
        ) m ON m.obra_id = o.id
        {where_clause}
        ORDER BY o.created_at DESC, o.id DESC;
    """
    cur.execute(query, tuple(params))
    rows = cur.fetchall()
    return [dict(r) for r in rows] if rows else []


def buscar_obra_com_lock(cur: Any, obra_id: int) -> Optional[dict[str, Any]]:
    query = "SELECT * FROM obras WHERE id = %s FOR UPDATE;"
    cur.execute(query, (obra_id,))
    row = cur.fetchone()
    return dict(row) if row else None


def atualizar_dados_contrato_obra(
    cur: Any,
    obra_id: int,
    valor_contrato: Any,
    data_inicio: date | str,
    data_previsao_fim: Optional[date | str],
    novo_status: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    with handle_db_errors("Obra"):
        dt_ini = _normalize_date_param(data_inicio)
        dt_fim = _normalize_date_param(data_previsao_fim)
        if novo_status is not None:
            query = """
                UPDATE obras
                SET valor_contrato = %s,
                    data_inicio = %s::date,
                    data_previsao_fim = %s::date,
                    status = %s
                WHERE id = %s
                RETURNING *;
            """
            cur.execute(query, (valor_contrato, dt_ini, dt_fim, novo_status, obra_id))
        else:
            query = """
                UPDATE obras
                SET valor_contrato = %s,
                    data_inicio = %s::date,
                    data_previsao_fim = %s::date
                WHERE id = %s
                RETURNING *;
            """
            cur.execute(query, (valor_contrato, dt_ini, dt_fim, obra_id))
        row = cur.fetchone()
        return dict(row) if row else None


def verificar_bloqueio_cancelamento_obra(cur: Any, obra_id: int) -> dict[str, Any]:
    """Verifica existência de medições FATURADA ou lançamentos financeiros LIQUIDADO para a obra."""
    query = """
        SELECT
            (SELECT COUNT(*) FROM medicoes_venda WHERE obra_id = %s AND status = 'FATURADA') AS medicoes_faturadas,
            (SELECT COUNT(*) FROM lancamentos_financeiros WHERE obra_id = %s AND status = 'LIQUIDADO') AS lancamentos_liquidados;
    """
    cur.execute(query, (obra_id, obra_id))
    row = cur.fetchone()
    med_fat = int(row["medicoes_faturadas"]) if row and row["medicoes_faturadas"] is not None else 0
    lanc_liq = int(row["lancamentos_liquidados"]) if row and row["lancamentos_liquidados"] is not None else 0
    return {
        "medicoes_faturadas": med_fat,
        "lancamentos_liquidados": lanc_liq,
        "bloqueado": (med_fat > 0 or lanc_liq > 0),
    }


# ==============================================================================
# MEDIÇÕES DE VENDA (RN14)
# ==============================================================================

def inserir_medicao(
    cur: Any,
    obra_id: int,
    numero_medicao: int,
    descricao: str,
    percentual_medido: Any,
    valor_medicao: Any,
    data_medicao: date | str,
    data_vencimento: date | str,
    usuario_id: str,
) -> dict[str, Any]:
    with handle_db_errors("Medição de Venda"):
        dt_med = _normalize_date_param(data_medicao)
        dt_venc = _normalize_date_param(data_vencimento)
        query = """
            INSERT INTO medicoes_venda (
                obra_id, numero_medicao, descricao, percentual_medido,
                valor_medicao, data_medicao, data_vencimento, status, usuario_id
            )
            VALUES (%s, %s, %s, %s, %s, %s::date, %s::date, 'RASCUNHO', %s)
            RETURNING *;
        """
        cur.execute(
            query,
            (
                obra_id,
                numero_medicao,
                descricao.strip(),
                percentual_medido,
                valor_medicao,
                dt_med,
                dt_venc,
                usuario_id,
            ),
        )
        return dict(cur.fetchone())


def buscar_medicao_por_id(cur: Any, medicao_id: int) -> Optional[dict[str, Any]]:
    query = """
        SELECT
            mv.*,
            o.nome AS obra_nome,
            o.status AS obra_status,
            o.valor_contrato,
            c.id AS cliente_id,
            c.nome_razao_social AS cliente_nome,
            c.cpf_cnpj AS cliente_cpf_cnpj,
            u.nome AS usuario_nome
        FROM medicoes_venda mv
        JOIN obras o ON o.id = mv.obra_id
        JOIN clientes c ON c.id = o.cliente_id
        JOIN usuarios u ON u.id = mv.usuario_id
        WHERE mv.id = %s;
    """
    cur.execute(query, (medicao_id,))
    row = cur.fetchone()
    return dict(row) if row else None


def buscar_medicao_com_lock(cur: Any, medicao_id: int) -> Optional[dict[str, Any]]:
    query = "SELECT * FROM medicoes_venda WHERE id = %s FOR UPDATE;"
    cur.execute(query, (medicao_id,))
    row = cur.fetchone()
    return dict(row) if row else None


def listar_medicoes(
    cur: Any,
    obra_id: Optional[int] = None,
    status: Optional[Sequence[str] | str] = None,
) -> list[dict[str, Any]]:
    conditions: list[str] = []
    params: list[Any] = []

    if obra_id is not None:
        conditions.append("mv.obra_id = %s")
        params.append(obra_id)

    if status is not None:
        if isinstance(status, str):
            statuses = [status]
        else:
            statuses = list(status)
        if not statuses:
            return []
        placeholders = ", ".join(["%s"] * len(statuses))
        conditions.append(f"mv.status IN ({placeholders})")
        params.extend(statuses)

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    query = f"""
        SELECT
            mv.*,
            o.nome AS obra_nome,
            o.status AS obra_status,
            o.valor_contrato,
            c.nome_razao_social AS cliente_nome,
            u.nome AS usuario_nome
        FROM medicoes_venda mv
        JOIN obras o ON o.id = mv.obra_id
        JOIN clientes c ON c.id = o.cliente_id
        JOIN usuarios u ON u.id = mv.usuario_id
        {where_clause}
        ORDER BY mv.obra_id ASC, mv.numero_medicao ASC, mv.id ASC;
    """
    cur.execute(query, tuple(params))
    rows = cur.fetchall()
    return [dict(r) for r in rows] if rows else []


def listar_medicoes_obra(cur: Any, obra_id: int) -> list[dict[str, Any]]:
    return listar_medicoes(cur, obra_id=obra_id)


def obter_proximo_numero_medicao(cur: Any, obra_id: int) -> int:
    query = "SELECT COALESCE(MAX(numero_medicao), 0) + 1 AS proximo FROM medicoes_venda WHERE obra_id = %s;"
    cur.execute(query, (obra_id,))
    row = cur.fetchone()
    return int(row["proximo"]) if row else 1


def somar_medicoes_ativas(
    cur: Any,
    obra_id: int,
    exceto_medicao_id: Optional[int] = None,
) -> dict[str, Any]:
    """RN14: Soma percentual e valor de medições ativas (status <> 'CANCELADA')."""
    params: list[Any] = [obra_id]
    extra_clause = ""
    if exceto_medicao_id is not None:
        extra_clause = "AND id <> %s"
        params.append(exceto_medicao_id)
    query = f"""
        SELECT
            COALESCE(SUM(percentual_medido), 0) AS total_percentual,
            COALESCE(SUM(valor_medicao), 0) AS total_valor
        FROM medicoes_venda
        WHERE obra_id = %s
          AND status <> 'CANCELADA'
          {extra_clause};
    """
    cur.execute(query, tuple(params))
    row = cur.fetchone()
    return dict(row) if row else {"total_percentual": 0, "total_valor": 0}


def somar_medicoes_faturadas_e_aprovadas(
    cur: Any,
    obra_id: int,
    exceto_medicao_id: Optional[int] = None,
) -> Any:
    """RN14 (legado): Soma valor_medicao de medições APROVADAS ou FATURADAS."""
    params: list[Any] = [obra_id]
    extra_clause = ""
    if exceto_medicao_id is not None:
        extra_clause = "AND id <> %s"
        params.append(exceto_medicao_id)
    query = f"""
        SELECT COALESCE(SUM(valor_medicao), 0) AS total_medido
        FROM medicoes_venda
        WHERE obra_id = %s
          AND status IN ('APROVADA', 'FATURADA')
          {extra_clause};
    """
    cur.execute(query, tuple(params))
    row = cur.fetchone()
    return row["total_medido"] if row else 0


def atualizar_status_medicao(cur: Any, medicao_id: int, novo_status: str) -> Optional[dict[str, Any]]:
    with handle_db_errors("Medição de Venda"):
        query = """
            UPDATE medicoes_venda
            SET status = %s
            WHERE id = %s
            RETURNING *;
        """
        cur.execute(query, (novo_status, medicao_id))
        row = cur.fetchone()
        return dict(row) if row else None


def obter_resumo_faturamento_obra(cur: Any, obra_id: int) -> Optional[dict[str, Any]]:
    """Retorna totais contratuais e de medições (faturado, aprovado, rascunho) para uma obra."""
    query = """
        SELECT
            o.id AS obra_id,
            o.nome AS obra_nome,
            o.status AS obra_status,
            o.valor_contrato,
            COALESCE(SUM(CASE WHEN mv.status = 'FATURADA' THEN mv.valor_medicao ELSE 0 END), 0) AS total_faturado,
            COALESCE(SUM(CASE WHEN mv.status = 'APROVADA' THEN mv.valor_medicao ELSE 0 END), 0) AS total_aprovado,
            COALESCE(SUM(CASE WHEN mv.status = 'RASCUNHO' THEN mv.valor_medicao ELSE 0 END), 0) AS total_rascunho,
            COALESCE(SUM(CASE WHEN mv.status <> 'CANCELADA' THEN mv.valor_medicao ELSE 0 END), 0) AS total_medido,
            COALESCE(SUM(CASE WHEN mv.status = 'FATURADA' THEN mv.percentual_medido ELSE 0 END), 0) AS pct_faturado,
            COALESCE(SUM(CASE WHEN mv.status = 'APROVADA' THEN mv.percentual_medido ELSE 0 END), 0) AS pct_aprovado,
            COALESCE(SUM(CASE WHEN mv.status = 'RASCUNHO' THEN mv.percentual_medido ELSE 0 END), 0) AS pct_rascunho,
            COALESCE(SUM(CASE WHEN mv.status <> 'CANCELADA' THEN mv.percentual_medido ELSE 0 END), 0) AS pct_medido
        FROM obras o
        LEFT JOIN medicoes_venda mv ON mv.obra_id = o.id
        WHERE o.id = %s
        GROUP BY o.id, o.nome, o.status, o.valor_contrato;
    """
    cur.execute(query, (obra_id,))
    row = cur.fetchone()
    return dict(row) if row else None
