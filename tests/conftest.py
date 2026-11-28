"""
Configuração global de testes pytest com fixture de banco em memória.
Garante isolamento absoluto e testabilidade 100% autônoma sem depender de rede externa.
"""
from decimal import Decimal
import re
import sqlite3
import uuid
from typing import Any, Mapping
import pytest

from config.database import set_test_connection_provider


class SQLiteCursorWrapper:
    """Wrapper sobre sqlite3.Cursor que traduz sintaxe PostgreSQL (%s, FOR UPDATE, ::date) para SQLite."""

    def __init__(self, raw_cursor: sqlite3.Cursor):
        self._raw = raw_cursor

    def execute(self, sql: str, params: Any = None):
        cleaned_sql = self._translate_sql(sql)
        cleaned_params = self._translate_params(params)
        return self._raw.execute(cleaned_sql, cleaned_params)

    def executemany(self, sql: str, params: Any = None):
        cleaned_sql = self._translate_sql(sql)
        return self._raw.executemany(cleaned_sql, params)

    def fetchone(self):
        row = self._raw.fetchone()
        return dict(row) if row is not None else None

    def fetchall(self):
        rows = self._raw.fetchall()
        return [dict(r) for r in rows] if rows else []

    @property
    def rowcount(self):
        return self._raw.rowcount

    def _translate_sql(self, sql: str) -> str:
        s = sql
        # Remove FOR UPDATE
        s = re.sub(r"\bFOR\s+UPDATE\b", "", s, flags=re.IGNORECASE)
        # Remove type casts como ::date, ::timestamptz
        s = re.sub(r"::\w+", "", s)
        # Substitui NOW() e CURRENT_DATE por datetime('now') e date('now')
        s = re.sub(r"\bNOW\(\)", "datetime('now')", s, flags=re.IGNORECASE)
        s = re.sub(r"\bCURRENT_DATE\b", "date('now')", s, flags=re.IGNORECASE)
        # Substitui %s por ? para SQLite
        s = s.replace("%s", "?")
        return s

    def _translate_params(self, params: Any) -> tuple:
        if params is None:
            return ()
        if isinstance(params, (list, tuple)):
            clean = []
            for p in params:
                if isinstance(p, uuid.UUID):
                    clean.append(str(p))
                elif isinstance(p, Decimal):
                    clean.append(float(p))
                elif isinstance(p, bool):
                    clean.append(1 if p else 0)
                else:
                    clean.append(p)
            return tuple(clean)
        return params

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        pass


class SQLiteConnectionWrapper:
    """Wrapper sobre sqlite3.Connection com interface similar ao psycopg2."""

    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    def cursor(self):
        raw_cur = self._conn.cursor()
        return SQLiteCursorWrapper(raw_cur)

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        self._conn.close()


def criar_schema_sqlite(conn: sqlite3.Connection):
    """Cria o schema relacional em SQLite compatível com o PostgreSQL 001_schema.sql."""
    cur = conn.cursor()
    cur.executescript("""
        CREATE TABLE IF NOT EXISTS usuarios (
            id TEXT PRIMARY KEY,
            nome TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            perfil TEXT NOT NULL DEFAULT 'ENCARREGADO',
            ativo INTEGER NOT NULL DEFAULT 1,
            created_at TEXT DEFAULT (datetime('now')),
            updated_at TEXT DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS clientes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nome_razao_social TEXT NOT NULL,
            cpf_cnpj TEXT NOT NULL UNIQUE,
            telefone TEXT,
            email TEXT,
            ativo INTEGER NOT NULL DEFAULT 1,
            created_at TEXT DEFAULT (datetime('now')),
            updated_at TEXT DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS fornecedores (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nome_razao_social TEXT NOT NULL,
            cnpj TEXT NOT NULL UNIQUE,
            categoria TEXT,
            telefone TEXT,
            email TEXT,
            ativo INTEGER NOT NULL DEFAULT 1,
            created_at TEXT DEFAULT (datetime('now')),
            updated_at TEXT DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS insumos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            codigo_sku TEXT NOT NULL UNIQUE,
            nome TEXT NOT NULL,
            categoria TEXT NOT NULL,
            unidade_medida TEXT NOT NULL,
            custo_referencia NUMERIC NOT NULL DEFAULT 0,
            ativo INTEGER NOT NULL DEFAULT 1,
            created_at TEXT DEFAULT (datetime('now')),
            updated_at TEXT DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS funcionarios (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nome TEXT NOT NULL,
            funcao TEXT NOT NULL,
            valor_diaria_atual NUMERIC NOT NULL,
            ativo INTEGER NOT NULL DEFAULT 1,
            created_at TEXT DEFAULT (datetime('now')),
            updated_at TEXT DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS obras (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            cliente_id INTEGER NOT NULL REFERENCES clientes(id),
            responsavel_id TEXT NOT NULL REFERENCES usuarios(id),
            nome TEXT NOT NULL,
            endereco TEXT,
            status TEXT NOT NULL DEFAULT 'ORCAMENTO',
            valor_contrato NUMERIC NOT NULL DEFAULT 0,
            orcamento_custo_previsto NUMERIC NOT NULL DEFAULT 0,
            data_inicio TEXT,
            data_previsao_fim TEXT,
            created_at TEXT DEFAULT (datetime('now')),
            updated_at TEXT DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS etapas_obra (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            obra_id INTEGER NOT NULL REFERENCES obras(id),
            nome TEXT NOT NULL,
            ordem INTEGER NOT NULL DEFAULT 1,
            percentual_concluido NUMERIC NOT NULL DEFAULT 0,
            custo_mao_obra_previsto NUMERIC NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'NAO_INICIADA',
            created_at TEXT DEFAULT (datetime('now')),
            updated_at TEXT DEFAULT (datetime('now')),
            UNIQUE (obra_id, nome)
        );

        CREATE TABLE IF NOT EXISTS etapa_insumos_previstos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            etapa_id INTEGER NOT NULL REFERENCES etapas_obra(id),
            insumo_id INTEGER NOT NULL REFERENCES insumos(id),
            quantidade_prevista NUMERIC NOT NULL,
            created_at TEXT DEFAULT (datetime('now')),
            updated_at TEXT DEFAULT (datetime('now')),
            UNIQUE (etapa_id, insumo_id)
        );

        CREATE TABLE IF NOT EXISTS historico_avanco_etapa (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            etapa_id INTEGER NOT NULL REFERENCES etapas_obra(id),
            percentual_anterior NUMERIC NOT NULL,
            percentual_novo NUMERIC NOT NULL,
            observacao TEXT,
            usuario_id TEXT NOT NULL REFERENCES usuarios(id),
            created_at TEXT DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS apontamentos_mao_obra (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            obra_id INTEGER NOT NULL REFERENCES obras(id),
            etapa_id INTEGER NOT NULL REFERENCES etapas_obra(id),
            funcionario_id INTEGER NOT NULL REFERENCES funcionarios(id),
            data_trabalho TEXT NOT NULL DEFAULT (date('now')),
            qtd_diarias NUMERIC NOT NULL,
            valor_diaria_snapshot NUMERIC NOT NULL,
            valor_total NUMERIC GENERATED ALWAYS AS (ROUND(qtd_diarias * valor_diaria_snapshot, 2)) STORED,
            observacao TEXT,
            usuario_id TEXT NOT NULL REFERENCES usuarios(id),
            created_at TEXT DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS requisicoes_material (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            obra_id INTEGER NOT NULL REFERENCES obras(id),
            etapa_id INTEGER NOT NULL REFERENCES etapas_obra(id),
            insumo_id INTEGER NOT NULL REFERENCES insumos(id),
            quantidade_solicitada NUMERIC NOT NULL,
            quantidade_aprovada NUMERIC,
            alerta_estouro INTEGER NOT NULL DEFAULT 0,
            detalhe_alerta TEXT,
            justificativa TEXT,
            status TEXT NOT NULL DEFAULT 'PENDENTE',
            solicitante_id TEXT NOT NULL REFERENCES usuarios(id),
            aprovador_id TEXT REFERENCES usuarios(id),
            created_at TEXT DEFAULT (datetime('now')),
            updated_at TEXT DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS pedidos_compra (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            obra_id INTEGER NOT NULL REFERENCES obras(id),
            fornecedor_id INTEGER NOT NULL REFERENCES fornecedores(id),
            requisicao_id INTEGER REFERENCES requisicoes_material(id),
            status TEXT NOT NULL DEFAULT 'ABERTO',
            valor_total NUMERIC NOT NULL DEFAULT 0,
            data_pedido TEXT NOT NULL DEFAULT (date('now')),
            data_recebimento TEXT,
            observacao TEXT,
            usuario_id TEXT NOT NULL REFERENCES usuarios(id),
            created_at TEXT DEFAULT (datetime('now')),
            updated_at TEXT DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS itens_pedido_compra (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            pedido_compra_id INTEGER NOT NULL REFERENCES pedidos_compra(id),
            insumo_id INTEGER NOT NULL REFERENCES insumos(id),
            quantidade NUMERIC NOT NULL,
            preco_unitario NUMERIC NOT NULL,
            subtotal NUMERIC GENERATED ALWAYS AS (ROUND(quantidade * preco_unitario, 2)) STORED,
            created_at TEXT DEFAULT (datetime('now')),
            UNIQUE (pedido_compra_id, insumo_id)
        );

        CREATE TABLE IF NOT EXISTS estoque_obra (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            obra_id INTEGER NOT NULL REFERENCES obras(id),
            insumo_id INTEGER NOT NULL REFERENCES insumos(id),
            quantidade_atual NUMERIC NOT NULL DEFAULT 0,
            custo_medio_unitario NUMERIC NOT NULL DEFAULT 0,
            updated_at TEXT DEFAULT (datetime('now')),
            UNIQUE (obra_id, insumo_id)
        );

        CREATE TABLE IF NOT EXISTS movimentacoes_estoque (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            obra_id INTEGER NOT NULL REFERENCES obras(id),
            insumo_id INTEGER NOT NULL REFERENCES insumos(id),
            etapa_id INTEGER REFERENCES etapas_obra(id),
            tipo TEXT NOT NULL,
            quantidade NUMERIC NOT NULL,
            custo_unitario_snapshot NUMERIC NOT NULL DEFAULT 0,
            valor_total NUMERIC GENERATED ALWAYS AS (ROUND(abs(quantidade) * custo_unitario_snapshot, 2)) STORED,
            referencia_tabela TEXT,
            referencia_id INTEGER,
            observacao TEXT,
            usuario_id TEXT NOT NULL REFERENCES usuarios(id),
            created_at TEXT DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS transferencias_obras (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            obra_origem_id INTEGER NOT NULL REFERENCES obras(id),
            obra_destino_id INTEGER NOT NULL REFERENCES obras(id),
            insumo_id INTEGER NOT NULL REFERENCES insumos(id),
            requisicao_id INTEGER REFERENCES requisicoes_material(id),
            quantidade NUMERIC NOT NULL,
            custo_unitario NUMERIC NOT NULL,
            valor_total NUMERIC GENERATED ALWAYS AS (ROUND(quantidade * custo_unitario, 2)) STORED,
            status TEXT NOT NULL DEFAULT 'PENDENTE',
            observacao TEXT,
            solicitado_por TEXT NOT NULL REFERENCES usuarios(id),
            aprovado_por TEXT REFERENCES usuarios(id),
            created_at TEXT DEFAULT (datetime('now')),
            updated_at TEXT DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS medicoes_venda (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            obra_id INTEGER NOT NULL REFERENCES obras(id),
            numero_medicao INTEGER NOT NULL,
            descricao TEXT NOT NULL,
            percentual_medido NUMERIC NOT NULL,
            valor_medicao NUMERIC NOT NULL,
            data_medicao TEXT NOT NULL DEFAULT (date('now')),
            data_vencimento TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'RASCUNHO',
            usuario_id TEXT NOT NULL REFERENCES usuarios(id),
            created_at TEXT DEFAULT (datetime('now')),
            updated_at TEXT DEFAULT (datetime('now')),
            UNIQUE (obra_id, numero_medicao)
        );

        CREATE TABLE IF NOT EXISTS lancamentos_financeiros (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            obra_id INTEGER REFERENCES obras(id),
            tipo TEXT NOT NULL,
            natureza TEXT NOT NULL,
            categoria TEXT NOT NULL,
            descricao TEXT NOT NULL,
            valor NUMERIC NOT NULL,
            data_competencia TEXT NOT NULL DEFAULT (date('now')),
            data_vencimento TEXT NOT NULL,
            data_pagamento TEXT,
            status TEXT NOT NULL DEFAULT 'PENDENTE',
            origem_tabela TEXT,
            origem_id INTEGER,
            usuario_id TEXT NOT NULL REFERENCES usuarios(id),
            created_at TEXT DEFAULT (datetime('now')),
            updated_at TEXT DEFAULT (datetime('now'))
        );

        -- Views Analíticas
        CREATE VIEW IF NOT EXISTS vw_resumo_financeiro_obra AS
        SELECT
            o.id AS obra_id,
            o.nome AS obra_nome,
            o.status AS obra_status,
            o.valor_contrato,
            o.orcamento_custo_previsto,
            COALESCE(SUM(CASE WHEN lf.tipo = 'RECEITA' AND lf.status <> 'CANCELADO' THEN lf.valor ELSE 0 END), 0) AS receitas_clientes,
            COALESCE(SUM(CASE WHEN lf.tipo = 'DESPESA' AND lf.status <> 'CANCELADO' THEN lf.valor ELSE 0 END), 0) AS despesas_externas,
            COALESCE(SUM(CASE WHEN lf.tipo = 'TRANSFERENCIA_CREDITO' AND lf.status <> 'CANCELADO' THEN lf.valor ELSE 0 END), 0) AS creditos_transferencia,
            COALESCE(SUM(CASE WHEN lf.tipo = 'TRANSFERENCIA_DEBITO' AND lf.status <> 'CANCELADO' THEN lf.valor ELSE 0 END), 0) AS debitos_transferencia,
            (
                COALESCE(SUM(CASE WHEN lf.tipo = 'DESPESA' AND lf.status <> 'CANCELADO' THEN lf.valor ELSE 0 END), 0)
                + COALESCE(SUM(CASE WHEN lf.tipo = 'TRANSFERENCIA_DEBITO' AND lf.status <> 'CANCELADO' THEN lf.valor ELSE 0 END), 0)
                - COALESCE(SUM(CASE WHEN lf.tipo = 'TRANSFERENCIA_CREDITO' AND lf.status <> 'CANCELADO' THEN lf.valor ELSE 0 END), 0)
            ) AS custo_liquido_realizado,
            (
                COALESCE(SUM(CASE WHEN lf.tipo = 'RECEITA' AND lf.status <> 'CANCELADO' THEN lf.valor ELSE 0 END), 0)
                + COALESCE(SUM(CASE WHEN lf.tipo = 'TRANSFERENCIA_CREDITO' AND lf.status <> 'CANCELADO' THEN lf.valor ELSE 0 END), 0)
                - COALESCE(SUM(CASE WHEN lf.tipo = 'DESPESA' AND lf.status <> 'CANCELADO' THEN lf.valor ELSE 0 END), 0)
                - COALESCE(SUM(CASE WHEN lf.tipo = 'TRANSFERENCIA_DEBITO' AND lf.status <> 'CANCELADO' THEN lf.valor ELSE 0 END), 0)
            ) AS resultado_liquido_obra
        FROM obras o
        LEFT JOIN lancamentos_financeiros lf ON lf.obra_id = o.id
        GROUP BY o.id, o.nome, o.status, o.valor_contrato, o.orcamento_custo_previsto;

        -- Insere usuários base para os testes
        INSERT OR IGNORE INTO usuarios (id, nome, email, perfil, ativo)
        VALUES
            ('11111111-1111-1111-1111-111111111111', 'Engenheiro Chefe', 'engenheiro@cantera.com', 'ENGENHEIRO_ADMIN', 1),
            ('22222222-2222-2222-2222-222222222222', 'Encarregado Mestre', 'encarregado@cantera.com', 'ENCARREGADO', 1),
            ('33333333-3333-3333-3333-333333333333', 'Analista Financeiro', 'financeiro@cantera.com', 'FINANCEIRO', 1);

        CREATE VIEW IF NOT EXISTS vw_fluxo_caixa_consolidado_empresa AS
        SELECT
            strftime('%Y-%m-01', data_competencia) AS mes_referencia,
            COALESCE(SUM(CASE WHEN tipo = 'RECEITA' THEN valor ELSE 0 END), 0) AS total_receitas,
            COALESCE(SUM(CASE WHEN tipo = 'DESPESA' THEN valor ELSE 0 END), 0) AS total_despesas,
            COALESCE(SUM(CASE WHEN tipo = 'RECEITA' THEN valor ELSE -valor END), 0) AS saldo_mensal
        FROM lancamentos_financeiros
        WHERE natureza = 'EXTERNO'
          AND status <> 'CANCELADO'
        GROUP BY strftime('%Y-%m-01', data_competencia);

        CREATE VIEW IF NOT EXISTS vw_desvio_consumo_etapa AS
        SELECT
            o.id AS obra_id,
            o.nome AS obra_nome,
            e.id AS etapa_id,
            e.nome AS etapa_nome,
            e.percentual_concluido,
            i.id AS insumo_id,
            i.codigo_sku,
            i.nome AS insumo_nome,
            i.unidade_medida,
            eip.quantidade_prevista,
            ROUND(eip.quantidade_prevista * (e.percentual_concluido / 100.0), 3) AS quantidade_esperada_avanco,
            COALESCE(cons.qtd_consumida, 0) AS quantidade_consumida,
            COALESCE(eo.quantidade_atual, 0) AS saldo_atual_obra,
            ROUND(COALESCE(cons.qtd_consumida, 0) - (eip.quantidade_prevista * (e.percentual_concluido / 100.0)), 3) AS desvio_consumo
        FROM etapa_insumos_previstos eip
        JOIN etapas_obra e ON e.id = eip.etapa_id
        JOIN obras o ON o.id = e.obra_id
        JOIN insumos i ON i.id = eip.insumo_id
        LEFT JOIN (
            SELECT
                etapa_id,
                insumo_id,
                SUM(quantidade) AS qtd_consumida
            FROM movimentacoes_estoque
            WHERE tipo = 'SAIDA_CONSUMO'
            GROUP BY etapa_id, insumo_id
        ) cons ON cons.etapa_id = e.id AND cons.insumo_id = i.id
        LEFT JOIN estoque_obra eo ON eo.obra_id = o.id AND eo.insumo_id = i.id;
    """)
    conn.commit()


@pytest.fixture(autouse=True)
def db_session():
    """Cria banco isolado em memória para cada teste."""
    raw_conn = sqlite3.connect(":memory:")
    raw_conn.row_factory = sqlite3.Row
    criar_schema_sqlite(raw_conn)

    wrapped = SQLiteConnectionWrapper(raw_conn)
    set_test_connection_provider(lambda: wrapped)

    yield wrapped

    set_test_connection_provider(None)
    raw_conn.close()


@pytest.fixture
def actor_admin() -> Mapping[str, Any]:
    return {
        "id": "11111111-1111-1111-1111-111111111111",
        "nome": "Engenheiro Chefe",
        "email": "engenheiro@cantera.com",
        "perfil": "ENGENHEIRO_ADMIN",
    }


@pytest.fixture
def actor_encarregado() -> Mapping[str, Any]:
    return {
        "id": "22222222-2222-2222-2222-222222222222",
        "nome": "Encarregado Mestre",
        "email": "encarregado@cantera.com",
        "perfil": "ENCARREGADO",
    }


@pytest.fixture
def actor_financeiro() -> Mapping[str, Any]:
    return {
        "id": "33333333-3333-3333-3333-333333333333",
        "nome": "Analista Financeiro",
        "email": "financeiro@cantera.com",
        "perfil": "FINANCEIRO",
    }


@pytest.fixture
def admin_actor(actor_admin):
    return actor_admin


@pytest.fixture
def encarregado_actor(actor_encarregado):
    return actor_encarregado


@pytest.fixture
def financeiro_actor(actor_financeiro):
    return actor_financeiro
