-- =============================================================================
-- 003_alinhar_schema_producao.sql
-- Alinha um banco criado com uma versão anterior do schema (ex.: Supabase de produção)
-- ao estado atual de 001_schema.sql. Idempotente (pode rodar mais de uma vez) e NÃO destrutivo:
-- não apaga tabelas nem linhas; se houver dados incompatíveis, a transação inteira é revertida.
--
-- Corrige:
--   1. coluna requisicoes_material.detalhe_alerta (criação de requisições falhava sem ela);
--   2. coluna itens_pedido_compra.created_at;
--   3. CHECK de categoria em lancamentos_financeiros (DESPESA_ADMIN em vez de ADMINISTRATIVO);
--   4. CHECK de quantidade em movimentacoes_estoque (permite ajuste de inventário negativo);
--   5. CHECK de unidade_medida em insumos (lista oficial, inclui caixa/g/t/rolo/milheiro);
--   6. insumos.categoria obrigatória;
--   7. views analíticas usadas pelo Dashboard/Financeiro (vw_*).
-- Diferenças de precisão numérica (ex.: NUMERIC(12,3) x (14,3)) e data_recebimento DATE x TIMESTAMPTZ
-- não afetam o funcionamento e foram deixadas como estão de propósito.
-- =============================================================================

BEGIN;

ALTER TABLE requisicoes_material ADD COLUMN IF NOT EXISTS detalhe_alerta TEXT;
ALTER TABLE itens_pedido_compra ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

-- 3. Categoria dos lançamentos financeiros
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM lancamentos_financeiros
               WHERE categoria NOT IN ('MEDICAO_CLIENTE','COMPRA_MATERIAL','MAO_DE_OBRA','TRANSFERENCIA_OBRA','DESPESA_ADMIN','OUTROS')) THEN
        RAISE EXCEPTION 'Existem lançamentos com categoria fora da lista oficial; migração abortada (nada foi alterado).';
    END IF;
END $$;
ALTER TABLE lancamentos_financeiros DROP CONSTRAINT IF EXISTS chk_fin_categoria;
ALTER TABLE lancamentos_financeiros DROP CONSTRAINT IF EXISTS lancamentos_financeiros_categoria_check;
ALTER TABLE lancamentos_financeiros ADD CONSTRAINT lancamentos_financeiros_categoria_check
    CHECK (categoria IN ('MEDICAO_CLIENTE','COMPRA_MATERIAL','MAO_DE_OBRA','TRANSFERENCIA_OBRA','DESPESA_ADMIN','OUTROS'));

-- 4. Quantidade das movimentações de estoque (ajuste de inventário pode ser negativo)
ALTER TABLE movimentacoes_estoque DROP CONSTRAINT IF EXISTS chk_mov_qtd;
ALTER TABLE movimentacoes_estoque DROP CONSTRAINT IF EXISTS ck_mov_estoque_qtd;
ALTER TABLE movimentacoes_estoque ADD CONSTRAINT ck_mov_estoque_qtd CHECK (
    (tipo = 'AJUSTE_INVENTARIO' AND quantidade <> 0) OR
    (tipo <> 'AJUSTE_INVENTARIO' AND quantidade > 0)
);

-- 5. Unidades de medida dos insumos
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM insumos
               WHERE unidade_medida NOT IN ('un','kg','g','t','m','m2','m3','l','saco','barra','caixa','rolo','milheiro')) THEN
        RAISE EXCEPTION 'Existem insumos com unidade_medida fora da lista oficial; migração abortada (nada foi alterado).';
    END IF;
END $$;
ALTER TABLE insumos DROP CONSTRAINT IF EXISTS chk_insumos_unidade;
ALTER TABLE insumos DROP CONSTRAINT IF EXISTS insumos_unidade_medida_check;
ALTER TABLE insumos ADD CONSTRAINT insumos_unidade_medida_check
    CHECK (unidade_medida IN ('un','kg','g','t','m','m2','m3','l','saco','barra','caixa','rolo','milheiro'));

-- 6. Categoria obrigatória (falha de forma explícita se houver insumo sem categoria)
ALTER TABLE insumos ALTER COLUMN categoria SET NOT NULL;

-- 7. Views analíticas
-- 8.1 Resumo Financeiro por Centro de Custo (Obra)
-- Inclui lançamentos EXTERNOS e INTERNOS (transferências entre obras)
CREATE OR REPLACE VIEW vw_resumo_financeiro_obra AS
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

-- 8.2 Fluxo de Caixa Consolidado da Empresa (Apenas movimentações EXTERNAS)
-- Garante que transferências internas entre obras nunca inflem faturamento ou despesa global
CREATE OR REPLACE VIEW vw_fluxo_caixa_consolidado_empresa AS
SELECT
    DATE_TRUNC('month', data_competencia)::DATE AS mes_referencia,
    COALESCE(SUM(CASE WHEN tipo = 'RECEITA' THEN valor ELSE 0 END), 0) AS total_receitas,
    COALESCE(SUM(CASE WHEN tipo = 'DESPESA' THEN valor ELSE 0 END), 0) AS total_despesas,
    COALESCE(SUM(CASE WHEN tipo = 'RECEITA' THEN valor ELSE -valor END), 0) AS saldo_mensal
FROM lancamentos_financeiros
WHERE natureza = 'EXTERNO'
  AND status <> 'CANCELADO'
GROUP BY DATE_TRUNC('month', data_competencia)::DATE
ORDER BY mes_referencia;

-- 8.3 Controle de Consumo Previsto vs. Realizado por Etapa e Insumo
-- Base para o alerta contra "pedir para sobrar" (1ª VA) e Índice de Desperdício (2ª VA)
CREATE OR REPLACE VIEW vw_desvio_consumo_etapa AS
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

COMMIT;
