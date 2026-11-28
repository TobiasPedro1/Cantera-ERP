"""
Repositório Financeiro: Lançamentos Financeiros, Conciliação e Segregação Contábil (RN15/RN16).
Apenas consultas SQL parametrizadas.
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
        cur.execute(query, (
            obra_id, tipo, natureza, categoria, descricao.strip(), valor,
            data_competencia, data_vencimento, data_pagamento, status,
            origem_tabela, origem_id, usuario_id
        ))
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


def listar_lancamentos(
    cur: Any,
    obra_id: Optional[int] = None,
    natureza: Optional[str] = None,
    status: Optional[str] = None,
    tipo: Optional[str] = None,
    categoria: Optional[str] = None,
    data_inicio: Optional[str] = None,
    data_fim: Optional[str] = None,
) -> list[dict[str, Any]]:
    query = """
        SELECT lf.*, o.nome AS obra_nome, u.nome AS usuario_nome
        FROM lancamentos_financeiros lf
        LEFT JOIN obras o ON o.id = lf.obra_id
        JOIN usuarios u ON u.id = lf.usuario_id
        WHERE (%s IS NULL OR lf.obra_id = %s)
          AND (%s IS NULL OR lf.natureza = %s)
          AND (%s IS NULL OR lf.status = %s)
          AND (%s IS NULL OR lf.tipo = %s)
          AND (%s IS NULL OR lf.categoria = %s)
          AND (%s IS NULL OR lf.data_competencia >= %s::date)
          AND (%s IS NULL OR lf.data_competencia <= %s::date)
        ORDER BY lf.data_vencimento ASC, lf.id ASC;
    """
    cur.execute(query, (
        obra_id, obra_id, natureza, natureza, status, status,
        tipo, tipo, categoria, categoria,
        data_inicio, data_inicio, data_fim, data_fim
    ))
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
        row["total_receitas"] + row["creditos_transferencia"]
        - row["total_despesas"] - row["debitos_transferencia"]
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
