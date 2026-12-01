"""
Repositório Financeiro: Lançamentos Financeiros, Conciliação e Segregação Contábil (RN15/RN16).
Apenas consultas SQL parametrizadas. Zero regra de negócio.
"""
from datetime import date, datetime
from typing import Any, Optional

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


def inserir_lancamento(
    cur: Any,
    obra_id: Optional[int],
    tipo: str,
    natureza: str,
    categoria: str,
    descricao: str,
    valor: Any,
    data_competencia: date | str,
    data_vencimento: date | str,
    data_pagamento: Optional[date | str],
    status: str,
    origem_tabela: Optional[str],
    origem_id: Optional[int],
    usuario_id: str,
) -> dict[str, Any]:
    with handle_db_errors("Lançamento Financeiro"):
        dt_comp = _normalize_date_param(data_competencia)
        dt_venc = _normalize_date_param(data_vencimento)
        dt_pag = _normalize_date_param(data_pagamento)
        query = """
            INSERT INTO lancamentos_financeiros (
                obra_id, tipo, natureza, categoria, descricao, valor,
                data_competencia, data_vencimento, data_pagamento, status,
                origem_tabela, origem_id, usuario_id
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING *;
        """
        cur.execute(
            query,
            (
                obra_id,
                tipo,
                natureza,
                categoria,
                descricao.strip(),
                valor,
                dt_comp,
                dt_venc,
                dt_pag,
                status,
                origem_tabela,
                origem_id,
                usuario_id,
            ),
        )
        return dict(cur.fetchone())


def buscar_lancamento_por_id(cur: Any, lancamento_id: int) -> Optional[dict[str, Any]]:
    query = """
        SELECT lf.*, o.nome AS obra_nome, u.nome AS usuario_nome
        FROM lancamentos_financeiros lf
        LEFT JOIN obras o ON o.id = lf.obra_id
        JOIN usuarios u ON u.id = lf.usuario_id
        WHERE lf.id = %s;
    """
    cur.execute(query, (lancamento_id,))
    row = cur.fetchone()
    return dict(row) if row else None


def buscar_lancamento_com_lock(cur: Any, lancamento_id: int) -> Optional[dict[str, Any]]:
    query = "SELECT * FROM lancamentos_financeiros WHERE id = %s FOR UPDATE;"
    cur.execute(query, (lancamento_id,))
    row = cur.fetchone()
    return dict(row) if row else None


def buscar_lancamentos_por_origem_com_lock(
    cur: Any,
    origem_tabela: str,
    origem_id: int,
) -> list[dict[str, Any]]:
    query = """
        SELECT * FROM lancamentos_financeiros
        WHERE origem_tabela = %s AND origem_id = %s
        ORDER BY id ASC
        FOR UPDATE;
    """
    cur.execute(query, (origem_tabela, origem_id))
    rows = cur.fetchall()
    return [dict(r) for r in rows] if rows else []


def listar_lancamentos(
    cur: Any,
    obra_id: Optional[int] = None,
    natureza: Optional[str] = None,
    status: Optional[str] = None,
    tipo: Optional[str] = None,
    categoria: Optional[str] = None,
    data_inicio: Optional[date | str] = None,
    data_fim: Optional[date | str] = None,
    apenas_sem_obra: bool = False,
) -> list[dict[str, Any]]:
    conditions: list[str] = []
    params: list[Any] = []
    dt_ini = _normalize_date_param(data_inicio)
    dt_fim = _normalize_date_param(data_fim)

    if apenas_sem_obra:
        conditions.append("lf.obra_id IS NULL")
    elif obra_id is not None:
        conditions.append("lf.obra_id = %s")
        params.append(obra_id)

    if natureza is not None:
        conditions.append("lf.natureza = %s")
        params.append(natureza)
    if status is not None:
        conditions.append("lf.status = %s")
        params.append(status)
    if tipo is not None:
        conditions.append("lf.tipo = %s")
        params.append(tipo)
    if categoria is not None:
        conditions.append("lf.categoria = %s")
        params.append(categoria)
    if dt_ini is not None:
        conditions.append("lf.data_competencia >= %s::date")
        params.append(dt_ini)
    if dt_fim is not None:
        conditions.append("lf.data_competencia <= %s::date")
        params.append(dt_fim)

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    query = f"""
        SELECT lf.*, o.nome AS obra_nome, u.nome AS usuario_nome
        FROM lancamentos_financeiros lf
        LEFT JOIN obras o ON o.id = lf.obra_id
        JOIN usuarios u ON u.id = lf.usuario_id
        {where_clause}
        ORDER BY lf.data_vencimento ASC, lf.id ASC;
    """
    cur.execute(query, tuple(params))
    rows = cur.fetchall()
    return [dict(r) for r in rows] if rows else []


def liquidar_lancamento(cur: Any, lancamento_id: int, data_pagamento: date | str) -> Optional[dict[str, Any]]:
    """RN16: Baixa/liquidação de lançamento."""
    with handle_db_errors("Lançamento Financeiro"):
        dt_pag = _normalize_date_param(data_pagamento)
        query = """
            UPDATE lancamentos_financeiros
            SET status = 'LIQUIDADO',
                data_pagamento = %s
            WHERE id = %s
            RETURNING *;
        """
        cur.execute(query, (dt_pag, lancamento_id))
        row = cur.fetchone()
        return dict(row) if row else None


def cancelar_lancamento(cur: Any, lancamento_id: int) -> Optional[dict[str, Any]]:
    with handle_db_errors("Lançamento Financeiro"):
        query = """
            UPDATE lancamentos_financeiros
            SET status = 'CANCELADO'
            WHERE id = %s
            RETURNING *;
        """
        cur.execute(query, (lancamento_id,))
        row = cur.fetchone()
        return dict(row) if row else None


def cancelar_lancamentos_pendentes_por_origem(
    cur: Any,
    origem_tabela: str,
    origem_id: int,
) -> int:
    with handle_db_errors("Lançamento Financeiro"):
        query = """
            UPDATE lancamentos_financeiros
            SET status = 'CANCELADO'
            WHERE origem_tabela = %s
              AND origem_id = %s
              AND status = 'PENDENTE'
            RETURNING id;
        """
        cur.execute(query, (origem_tabela, origem_id))
        rows = cur.fetchall()
        return len(rows) if rows else 0


def calcular_resultado_obra(cur: Any, obra_id: int) -> dict[str, Any]:
    """
    RN15: Resultado da obra (Centro de Custo):
    Resultado = Receitas + Transferências Crédito - Despesas - Transferências Débito
    (Considerando lançamentos não cancelados).
    """
    query = """
        SELECT
            COALESCE(SUM(CASE WHEN tipo = 'RECEITA' AND status <> 'CANCELADO' THEN valor ELSE 0 END), 0) AS total_receitas,
            COALESCE(SUM(CASE WHEN tipo = 'DESPESA' AND status <> 'CANCELADO' THEN valor ELSE 0 END), 0) AS total_despesas,
            COALESCE(SUM(CASE WHEN tipo = 'TRANSFERENCIA_CREDITO' AND status <> 'CANCELADO' THEN valor ELSE 0 END), 0) AS creditos_transferencia,
            COALESCE(SUM(CASE WHEN tipo = 'TRANSFERENCIA_DEBITO' AND status <> 'CANCELADO' THEN valor ELSE 0 END), 0) AS debitos_transferencia
        FROM lancamentos_financeiros
        WHERE obra_id = %s;
    """
    cur.execute(query, (obra_id,))
    row = dict(cur.fetchone())
    resultado = (
        row["total_receitas"]
        + row["creditos_transferencia"]
        - row["total_despesas"]
        - row["debitos_transferencia"]
    )
    row["resultado_liquido"] = resultado
    return row


def calcular_resultado_consolidado_empresa(cur: Any) -> dict[str, Any]:
    """
    RN15: Fluxo de Caixa e Resultado Consolidado da Empresa:
    Filtra estritamente WHERE natureza = 'EXTERNO' AND status <> 'CANCELADO'.
    Resultado = Receitas Externas - Despesas Externas.
    """
    query = """
        SELECT
            COALESCE(SUM(CASE WHEN tipo = 'RECEITA' THEN valor ELSE 0 END), 0) AS total_receitas_externas,
            COALESCE(SUM(CASE WHEN tipo = 'DESPESA' THEN valor ELSE 0 END), 0) AS total_despesas_externas,
            COALESCE(SUM(CASE WHEN tipo = 'RECEITA' THEN valor ELSE -valor END), 0) AS resultado_consolidado
        FROM lancamentos_financeiros
        WHERE natureza = 'EXTERNO'
          AND status <> 'CANCELADO';
    """
    cur.execute(query)
    return dict(cur.fetchone())


# ==============================================================================
# CONSOLIDAÇÃO FINANCEIRA (RFC-05 — RN15)
# ==============================================================================

def _consultar_resumo_obras(cur: Any, obra_id: Optional[int] = None) -> list[dict[str, Any]]:
    """
    Agrega lançamentos não cancelados (EXTERNO + INTERNO) por obra/centro de custo.
    Obras sem lançamentos retornam com totais zerados.
    """
    params: list[Any] = []
    where_clause = ""
    if obra_id is not None:
        where_clause = "WHERE o.id = %s"
        params.append(obra_id)
    query = f"""
        SELECT
            o.id AS obra_id,
            o.nome AS obra_nome,
            o.status AS obra_status,
            c.nome_razao_social AS cliente_nome,
            o.valor_contrato,
            o.orcamento_custo_previsto,
            COALESCE(SUM(CASE WHEN lf.natureza = 'EXTERNO' AND lf.tipo = 'RECEITA' THEN lf.valor ELSE 0 END), 0) AS receitas_externas,
            COALESCE(SUM(CASE WHEN lf.natureza = 'EXTERNO' AND lf.tipo = 'DESPESA' AND lf.categoria = 'COMPRA_MATERIAL' THEN lf.valor ELSE 0 END), 0) AS despesas_materiais,
            COALESCE(SUM(CASE WHEN lf.natureza = 'EXTERNO' AND lf.tipo = 'DESPESA' AND lf.categoria = 'MAO_DE_OBRA' THEN lf.valor ELSE 0 END), 0) AS despesas_mao_obra,
            COALESCE(SUM(CASE WHEN lf.natureza = 'EXTERNO' AND lf.tipo = 'DESPESA' AND lf.categoria NOT IN ('COMPRA_MATERIAL', 'MAO_DE_OBRA') THEN lf.valor ELSE 0 END), 0) AS outras_despesas,
            COALESCE(SUM(CASE WHEN lf.natureza = 'INTERNO' AND lf.tipo = 'TRANSFERENCIA_CREDITO' THEN lf.valor ELSE 0 END), 0) AS creditos_internos,
            COALESCE(SUM(CASE WHEN lf.natureza = 'INTERNO' AND lf.tipo = 'TRANSFERENCIA_DEBITO' THEN lf.valor ELSE 0 END), 0) AS debitos_internos
        FROM obras o
        JOIN clientes c ON c.id = o.cliente_id
        LEFT JOIN lancamentos_financeiros lf
            ON lf.obra_id = o.id
           AND lf.status <> 'CANCELADO'
        {where_clause}
        GROUP BY o.id, o.nome, o.status, c.nome_razao_social, o.valor_contrato, o.orcamento_custo_previsto
        ORDER BY o.nome ASC, o.id ASC;
    """
    cur.execute(query, tuple(params))
    rows = cur.fetchall()
    return [dict(r) for r in rows] if rows else []


def obter_resumo_centro_custo(cur: Any, obra_id: int) -> Optional[dict[str, Any]]:
    rows = _consultar_resumo_obras(cur, obra_id=obra_id)
    return rows[0] if rows else None


def listar_resumo_todas_obras(cur: Any) -> list[dict[str, Any]]:
    return _consultar_resumo_obras(cur, obra_id=None)


def obter_fluxo_caixa_consolidado(
    cur: Any,
    data_inicio: Optional[date | str] = None,
    data_fim: Optional[date | str] = None,
    data_referencia: Optional[date | str] = None,
) -> dict[str, Any]:
    """
    RN15: Fluxo de Caixa Consolidado da Empresa.
    Filtra incondicionalmente WHERE natureza = 'EXTERNO' AND status <> 'CANCELADO'.
    """
    dt_ref = _normalize_date_param(data_referencia) or date.today().isoformat()
    dt_ini = _normalize_date_param(data_inicio)
    dt_fim = _normalize_date_param(data_fim)
    conditions = [
        "natureza = 'EXTERNO'",
        "status <> 'CANCELADO'",
    ]
    params: list[Any] = [dt_ref, dt_ref]

    if dt_ini is not None:
        conditions.append("data_competencia >= %s::date")
        params.append(dt_ini)
    if dt_fim is not None:
        conditions.append("data_competencia <= %s::date")
        params.append(dt_fim)

    where_clause = " AND ".join(conditions)
    query = f"""
        SELECT
            COALESCE(SUM(CASE WHEN tipo = 'RECEITA' AND status = 'LIQUIDADO' THEN valor ELSE 0 END), 0) AS receitas_liquidadas,
            COALESCE(SUM(CASE WHEN tipo = 'DESPESA' AND status = 'LIQUIDADO' THEN valor ELSE 0 END), 0) AS despesas_liquidadas,
            COALESCE(SUM(CASE WHEN tipo = 'RECEITA' AND status = 'PENDENTE' THEN valor ELSE 0 END), 0) AS contas_a_receber_aberto,
            COALESCE(SUM(CASE WHEN tipo = 'DESPESA' AND status = 'PENDENTE' THEN valor ELSE 0 END), 0) AS contas_a_pagar_aberto,
            COALESCE(SUM(CASE WHEN tipo = 'DESPESA' AND status = 'PENDENTE' AND data_vencimento < %s::date THEN valor ELSE 0 END), 0) AS contas_vencidas_pagar,
            COALESCE(SUM(CASE WHEN tipo = 'RECEITA' AND status = 'PENDENTE' AND data_vencimento < %s::date THEN valor ELSE 0 END), 0) AS contas_vencidas_receber,
            COALESCE(SUM(CASE WHEN tipo = 'DESPESA' AND obra_id IS NULL THEN valor ELSE 0 END), 0) AS despesas_administrativas_sede
        FROM lancamentos_financeiros
        WHERE {where_clause};
    """
    cur.execute(query, tuple(params))
    row = cur.fetchone()
    return dict(row) if row else {}


def listar_fluxo_mensal_consolidado(
    cur: Any,
    regime: str = "COMPETENCIA",
    data_inicio: Optional[date | str] = None,
    data_fim: Optional[date | str] = None,
) -> list[dict[str, Any]]:
    """
    RN15: Série temporal mensal do consolidado da empresa (apenas natureza = 'EXTERNO').
    Compatível com PostgreSQL e SQLite via expressão portável SUBSTR(CAST(... AS TEXT), 1, 7) || '-01'.
    """
    regime_norm = str(regime or "COMPETENCIA").strip().upper()
    if regime_norm == "CAIXA":
        date_col = "data_pagamento"
        conditions = [
            "natureza = 'EXTERNO'",
            "status = 'LIQUIDADO'",
            "data_pagamento IS NOT NULL",
        ]
    else:
        date_col = "data_competencia"
        conditions = [
            "natureza = 'EXTERNO'",
            "status <> 'CANCELADO'",
        ]

    dt_ini = _normalize_date_param(data_inicio)
    dt_fim = _normalize_date_param(data_fim)
    params: list[Any] = []
    if dt_ini is not None:
        conditions.append(f"{date_col} >= %s::date")
        params.append(dt_ini)
    if dt_fim is not None:
        conditions.append(f"{date_col} <= %s::date")
        params.append(dt_fim)

    where_clause = " AND ".join(conditions)
    mes_expr = f"(SUBSTR(CAST({date_col} AS TEXT), 1, 7) || '-01')"
    query = f"""
        SELECT
            {mes_expr} AS mes,
            COALESCE(SUM(CASE WHEN tipo = 'RECEITA' THEN valor ELSE 0 END), 0) AS receitas,
            COALESCE(SUM(CASE WHEN tipo = 'DESPESA' THEN valor ELSE 0 END), 0) AS despesas,
            COALESCE(SUM(CASE WHEN tipo = 'RECEITA' THEN valor WHEN tipo = 'DESPESA' THEN -valor ELSE 0 END), 0) AS saldo_mes
        FROM lancamentos_financeiros
        WHERE {where_clause}
        GROUP BY {mes_expr}
        ORDER BY mes ASC;
    """
    cur.execute(query, tuple(params))
    rows = cur.fetchall()
    return [dict(r) for r in rows] if rows else []
