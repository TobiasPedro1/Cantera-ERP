"""
Repositório Financeiro: Lançamentos Financeiros, Conciliação e Segregação Contábil (RN15/RN16).
Apenas consultas SQL parametrizadas. Zero regra de negócio.
"""
from typing import Any, Optional

from repositories.pg_errors import handle_db_errors


def inserir_lancamento(
    cur: Any,
    obra_id: Optional[int],
    tipo: str,
    natureza: str,
    categoria: str,
    descricao: str,
    valor: Any,
    data_competencia: str,
    data_vencimento: str,
    data_pagamento: Optional[str],
    status: str,
    origem_tabela: Optional[str],
    origem_id: Optional[int],
    usuario_id: str,
) -> dict[str, Any]:
    with handle_db_errors("Lançamento Financeiro"):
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
                data_competencia,
                data_vencimento,
                data_pagamento,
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
    data_inicio: Optional[str] = None,
    data_fim: Optional[str] = None,
    apenas_sem_obra: bool = False,
) -> list[dict[str, Any]]:
    conditions: list[str] = []
    params: list[Any] = []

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
    if data_inicio is not None:
        conditions.append("lf.data_competencia >= %s::date")
        params.append(data_inicio)
    if data_fim is not None:
        conditions.append("lf.data_competencia <= %s::date")
        params.append(data_fim)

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


def liquidar_lancamento(cur: Any, lancamento_id: int, data_pagamento: str) -> Optional[dict[str, Any]]:
    """RN16: Baixa/liquidação de lançamento."""
    with handle_db_errors("Lançamento Financeiro"):
        query = """
            UPDATE lancamentos_financeiros
            SET status = 'LIQUIDADO',
                data_pagamento = %s
            WHERE id = %s
            RETURNING *;
        """
        cur.execute(query, (data_pagamento, lancamento_id))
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
