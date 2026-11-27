-- =============================================================================
-- ERP DE GESTÃO DE OBRAS E ENGENHARIA
-- Banco: PostgreSQL
-- =============================================================================

-- Extensão para geração de UUIDs
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- =============================================================================
-- FUNÇÃO AUXILIAR DE AUDITORIA (updated_at)
-- =============================================================================
CREATE OR REPLACE FUNCTION fn_set_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- =============================================================================
-- 1. ACESSO E CADASTROS BASE
-- =============================================================================

CREATE TABLE usuarios (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    nome VARCHAR(150) NOT NULL,
    email VARCHAR(255) NOT NULL UNIQUE,
    perfil VARCHAR(30) NOT NULL DEFAULT 'ENCARREGADO'
        CHECK (perfil IN ('ENGENHEIRO_ADMIN', 'ENCARREGADO', 'FINANCEIRO')),
    ativo BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE clientes (
    id BIGSERIAL PRIMARY KEY,
    nome_razao_social VARCHAR(180) NOT NULL,
    cpf_cnpj VARCHAR(20) NOT NULL UNIQUE,
    telefone VARCHAR(30),
    email VARCHAR(255),
    ativo BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE fornecedores (
    id BIGSERIAL PRIMARY KEY,
    nome_razao_social VARCHAR(180) NOT NULL,
    cnpj VARCHAR(20) NOT NULL UNIQUE,
    categoria VARCHAR(100),
    telefone VARCHAR(30),
    email VARCHAR(255),
    ativo BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE insumos (
    id BIGSERIAL PRIMARY KEY,
    codigo_sku VARCHAR(50) NOT NULL UNIQUE,
    nome VARCHAR(180) NOT NULL,
    categoria VARCHAR(100) NOT NULL,
    unidade_medida VARCHAR(20) NOT NULL
        CHECK (unidade_medida IN (
            'un', 'kg', 'g', 't', 'm', 'm2', 'm3',
            'l', 'saco', 'barra', 'caixa', 'rolo', 'milheiro'
        )),
    custo_referencia NUMERIC(14, 2) NOT NULL DEFAULT 0
        CHECK (custo_referencia >= 0),
    ativo BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE funcionarios (
    id BIGSERIAL PRIMARY KEY,
    nome VARCHAR(150) NOT NULL,
    funcao VARCHAR(100) NOT NULL,
    valor_diaria_atual NUMERIC(12, 2) NOT NULL
        CHECK (valor_diaria_atual >= 0),
    ativo BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE obras (
    id BIGSERIAL PRIMARY KEY,
    cliente_id BIGINT NOT NULL REFERENCES clientes(id) ON DELETE RESTRICT,
    responsavel_id UUID NOT NULL REFERENCES usuarios(id) ON DELETE RESTRICT,
    nome VARCHAR(180) NOT NULL,
    endereco TEXT,
    status VARCHAR(25) NOT NULL DEFAULT 'ORCAMENTO'
        CHECK (status IN ('ORCAMENTO', 'EM_ANDAMENTO', 'PAUSADA', 'CONCLUIDA', 'CANCELADA')),
    valor_contrato NUMERIC(14, 2) NOT NULL DEFAULT 0
        CHECK (valor_contrato >= 0),
    orcamento_custo_previsto NUMERIC(14, 2) NOT NULL DEFAULT 0
        CHECK (orcamento_custo_previsto >= 0),
    data_inicio DATE,
    data_previsao_fim DATE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_obras_datas CHECK (
        data_previsao_fim IS NULL OR data_inicio IS NULL OR data_previsao_fim >= data_inicio
    )
);

-- =============================================================================
-- 2. PLANEJAMENTO E OPERACIONAL (CONTROLE DE AVANÇO E DESPERDÍCIO)
-- =============================================================================

CREATE TABLE etapas_obra (
    id BIGSERIAL PRIMARY KEY,
    obra_id BIGINT NOT NULL REFERENCES obras(id) ON DELETE CASCADE,
    nome VARCHAR(150) NOT NULL,
    ordem INTEGER NOT NULL DEFAULT 1 CHECK (ordem > 0),
    percentual_concluido NUMERIC(5, 2) NOT NULL DEFAULT 0
        CHECK (percentual_concluido >= 0 AND percentual_concluido <= 100),
    custo_mao_obra_previsto NUMERIC(14, 2) NOT NULL DEFAULT 0
        CHECK (custo_mao_obra_previsto >= 0),
    status VARCHAR(25) NOT NULL DEFAULT 'NAO_INICIADA'
        CHECK (status IN ('NAO_INICIADA', 'EM_ANDAMENTO', 'CONCLUIDA', 'CANCELADA')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_etapas_obra_nome UNIQUE (obra_id, nome)
);

CREATE TABLE etapa_insumos_previstos (
    id BIGSERIAL PRIMARY KEY,
    etapa_id BIGINT NOT NULL REFERENCES etapas_obra(id) ON DELETE CASCADE,
    insumo_id BIGINT NOT NULL REFERENCES insumos(id) ON DELETE RESTRICT,
    quantidade_prevista NUMERIC(14, 3) NOT NULL CHECK (quantidade_prevista > 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_etapa_insumo UNIQUE (etapa_id, insumo_id)
);

-- Log imutável (append-only) para série temporal de evolução física na 2ª VA
CREATE TABLE historico_avanco_etapa (
    id BIGSERIAL PRIMARY KEY,
    etapa_id BIGINT NOT NULL REFERENCES etapas_obra(id) ON DELETE RESTRICT,
    percentual_anterior NUMERIC(5, 2) NOT NULL
        CHECK (percentual_anterior >= 0 AND percentual_anterior <= 100),
    percentual_novo NUMERIC(5, 2) NOT NULL
        CHECK (percentual_novo >= 0 AND percentual_novo <= 100),
    observacao TEXT,
    usuario_id UUID NOT NULL REFERENCES usuarios(id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_avanco_diferente CHECK (percentual_novo <> percentual_anterior)
);

CREATE TABLE apontamentos_mao_obra (
    id BIGSERIAL PRIMARY KEY,
    obra_id BIGINT NOT NULL REFERENCES obras(id) ON DELETE RESTRICT,
    etapa_id BIGINT NOT NULL REFERENCES etapas_obra(id) ON DELETE RESTRICT,
    funcionario_id BIGINT NOT NULL REFERENCES funcionarios(id) ON DELETE RESTRICT,
    data_trabalho DATE NOT NULL DEFAULT CURRENT_DATE,
    qtd_diarias NUMERIC(6, 2) NOT NULL CHECK (qtd_diarias > 0),
    valor_diaria_snapshot NUMERIC(12, 2) NOT NULL CHECK (valor_diaria_snapshot >= 0),
    valor_total NUMERIC(14, 2) GENERATED ALWAYS AS (ROUND(qtd_diarias * valor_diaria_snapshot, 2)) STORED,
    observacao TEXT,
    usuario_id UUID NOT NULL REFERENCES usuarios(id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- =============================================================================
-- 3. COMPRAS E REQUISIÇÕES DE MATERIAL
-- =============================================================================

CREATE TABLE requisicoes_material (
    id BIGSERIAL PRIMARY KEY,
    obra_id BIGINT NOT NULL REFERENCES obras(id) ON DELETE RESTRICT,
    etapa_id BIGINT NOT NULL REFERENCES etapas_obra(id) ON DELETE RESTRICT,
    insumo_id BIGINT NOT NULL REFERENCES insumos(id) ON DELETE RESTRICT,
    quantidade_solicitada NUMERIC(14, 3) NOT NULL CHECK (quantidade_solicitada > 0),
    quantidade_aprovada NUMERIC(14, 3) CHECK (quantidade_aprovada IS NULL OR quantidade_aprovada >= 0),
    alerta_estouro BOOLEAN NOT NULL DEFAULT FALSE,
    detalhe_alerta TEXT,
    justificativa TEXT,
    status VARCHAR(30) NOT NULL DEFAULT 'PENDENTE'
        CHECK (status IN ('PENDENTE', 'APROVADA_COMPRA', 'ATENDIDA_TRANSFERENCIA', 'REJEITADA')),
    solicitante_id UUID NOT NULL REFERENCES usuarios(id) ON DELETE RESTRICT,
    aprovador_id UUID REFERENCES usuarios(id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE pedidos_compra (
    id BIGSERIAL PRIMARY KEY,
    obra_id BIGINT NOT NULL REFERENCES obras(id) ON DELETE RESTRICT,
    fornecedor_id BIGINT NOT NULL REFERENCES fornecedores(id) ON DELETE RESTRICT,
    requisicao_id BIGINT REFERENCES requisicoes_material(id) ON DELETE SET NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'ABERTO'
        CHECK (status IN ('ABERTO', 'RECEBIDO', 'CANCELADO')),
    valor_total NUMERIC(14, 2) NOT NULL DEFAULT 0 CHECK (valor_total >= 0),
    data_pedido DATE NOT NULL DEFAULT CURRENT_DATE,
    data_recebimento TIMESTAMPTZ,
    observacao TEXT,
    usuario_id UUID NOT NULL REFERENCES usuarios(id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE itens_pedido_compra (
    id BIGSERIAL PRIMARY KEY,
    pedido_compra_id BIGINT NOT NULL REFERENCES pedidos_compra(id) ON DELETE CASCADE,
    insumo_id BIGINT NOT NULL REFERENCES insumos(id) ON DELETE RESTRICT,
    quantidade NUMERIC(14, 3) NOT NULL CHECK (quantidade > 0),
    preco_unitario NUMERIC(14, 2) NOT NULL CHECK (preco_unitario >= 0),
    subtotal NUMERIC(14, 2) GENERATED ALWAYS AS (ROUND(quantidade * preco_unitario, 2)) STORED,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_item_pedido_insumo UNIQUE (pedido_compra_id, insumo_id)
);

-- =============================================================================
-- 4. ESTOQUE MULTI-OBRA E TRANSFERÊNCIAS ("UMA OBRA COMPRA A OUTRA")
-- =============================================================================

CREATE TABLE estoque_obra (
    id BIGSERIAL PRIMARY KEY,
    obra_id BIGINT NOT NULL REFERENCES obras(id) ON DELETE RESTRICT,
    insumo_id BIGINT NOT NULL REFERENCES insumos(id) ON DELETE RESTRICT,
    quantidade_atual NUMERIC(14, 3) NOT NULL DEFAULT 0 CHECK (quantidade_atual >= 0),
    custo_medio_unitario NUMERIC(14, 4) NOT NULL DEFAULT 0 CHECK (custo_medio_unitario >= 0),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_estoque_obra_insumo UNIQUE (obra_id, insumo_id)
);

-- Log imutável (append-only) de toda entrada/saída de material
CREATE TABLE movimentacoes_estoque (
    id BIGSERIAL PRIMARY KEY,
    obra_id BIGINT NOT NULL REFERENCES obras(id) ON DELETE RESTRICT,
    insumo_id BIGINT NOT NULL REFERENCES insumos(id) ON DELETE RESTRICT,
    etapa_id BIGINT REFERENCES etapas_obra(id) ON DELETE RESTRICT,
    tipo VARCHAR(30) NOT NULL CHECK (tipo IN (
        'ENTRADA_COMPRA',
        'SAIDA_CONSUMO',
        'ENTRADA_TRANSFERENCIA',
        'SAIDA_TRANSFERENCIA',
        'AJUSTE_INVENTARIO'
    )),
    quantidade NUMERIC(14, 3) NOT NULL,
    custo_unitario_snapshot NUMERIC(14, 4) NOT NULL DEFAULT 0 CHECK (custo_unitario_snapshot >= 0),
    valor_total NUMERIC(14, 2) GENERATED ALWAYS AS (ROUND(ABS(quantidade) * custo_unitario_snapshot, 2)) STORED,
    referencia_tabela VARCHAR(50),
    referencia_id BIGINT,
    observacao TEXT,
    usuario_id UUID NOT NULL REFERENCES usuarios(id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_mov_estoque_qtd CHECK (
        (tipo = 'AJUSTE_INVENTARIO' AND quantidade <> 0) OR
        (tipo <> 'AJUSTE_INVENTARIO' AND quantidade > 0)
    )
);

CREATE TABLE transferencias_obras (
    id BIGSERIAL PRIMARY KEY,
    obra_origem_id BIGINT NOT NULL REFERENCES obras(id) ON DELETE RESTRICT,
    obra_destino_id BIGINT NOT NULL REFERENCES obras(id) ON DELETE RESTRICT,
    insumo_id BIGINT NOT NULL REFERENCES insumos(id) ON DELETE RESTRICT,
    requisicao_id BIGINT REFERENCES requisicoes_material(id) ON DELETE SET NULL,
    quantidade NUMERIC(14, 3) NOT NULL CHECK (quantidade > 0),
    custo_unitario NUMERIC(14, 4) NOT NULL CHECK (custo_unitario >= 0),
    valor_total NUMERIC(14, 2) GENERATED ALWAYS AS (ROUND(quantidade * custo_unitario, 2)) STORED,
    status VARCHAR(20) NOT NULL DEFAULT 'PENDENTE'
        CHECK (status IN ('PENDENTE', 'CONCLUIDA', 'CANCELADA')),
    observacao TEXT,
    solicitado_por UUID NOT NULL REFERENCES usuarios(id) ON DELETE RESTRICT,
    aprovado_por UUID REFERENCES usuarios(id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_transferencia_obras_distintas CHECK (obra_origem_id <> obra_destino_id)
);

-- =============================================================================
-- 5. COMERCIAL (VENDAS / MEDIÇÕES) E FINANCEIRO
-- =============================================================================

CREATE TABLE medicoes_venda (
    id BIGSERIAL PRIMARY KEY,
    obra_id BIGINT NOT NULL REFERENCES obras(id) ON DELETE RESTRICT,
    numero_medicao INTEGER NOT NULL CHECK (numero_medicao > 0),
    descricao VARCHAR(255) NOT NULL,
    percentual_medido NUMERIC(5, 2) NOT NULL CHECK (percentual_medido > 0 AND percentual_medido <= 100),
    valor_medicao NUMERIC(14, 2) NOT NULL CHECK (valor_medicao > 0),
    data_medicao DATE NOT NULL DEFAULT CURRENT_DATE,
    data_vencimento DATE NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'RASCUNHO'
        CHECK (status IN ('RASCUNHO', 'APROVADA', 'FATURADA', 'CANCELADA')),
    usuario_id UUID NOT NULL REFERENCES usuarios(id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_obra_numero_medicao UNIQUE (obra_id, numero_medicao)
);

CREATE TABLE lancamentos_financeiros (
    id BIGSERIAL PRIMARY KEY,
    obra_id BIGINT REFERENCES obras(id) ON DELETE RESTRICT,
    tipo VARCHAR(30) NOT NULL CHECK (tipo IN (
        'RECEITA',
        'DESPESA',
        'TRANSFERENCIA_CREDITO',
        'TRANSFERENCIA_DEBITO'
    )),
    natureza VARCHAR(15) NOT NULL CHECK (natureza IN ('EXTERNO', 'INTERNO')),
    categoria VARCHAR(40) NOT NULL CHECK (categoria IN (
        'MEDICAO_CLIENTE',
        'COMPRA_MATERIAL',
        'MAO_DE_OBRA',
        'TRANSFERENCIA_OBRA',
        'DESPESA_ADMIN',
        'OUTROS'
    )),
    descricao VARCHAR(255) NOT NULL,
    valor NUMERIC(14, 2) NOT NULL CHECK (valor > 0),
    data_competencia DATE NOT NULL DEFAULT CURRENT_DATE,
    data_vencimento DATE NOT NULL,
    data_pagamento DATE,
    status VARCHAR(20) NOT NULL DEFAULT 'PENDENTE'
        CHECK (status IN ('PENDENTE', 'LIQUIDADO', 'CANCELADO')),
    origem_tabela VARCHAR(50),
    origem_id BIGINT,
    usuario_id UUID NOT NULL REFERENCES usuarios(id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_lancamento_natureza_tipo CHECK (
        (natureza = 'INTERNO' AND tipo IN ('TRANSFERENCIA_CREDITO', 'TRANSFERENCIA_DEBITO') AND obra_id IS NOT NULL) OR
        (natureza = 'EXTERNO' AND tipo IN ('RECEITA', 'DESPESA'))
    ),
    CONSTRAINT ck_lancamento_liquidado_data CHECK (
        status <> 'LIQUIDADO' OR data_pagamento IS NOT NULL
    )
);

-- =============================================================================
-- 6. TRIGGERS DE updated_at
-- =============================================================================

CREATE TRIGGER trg_usuarios_updated_at BEFORE UPDATE ON usuarios FOR EACH ROW EXECUTE FUNCTION fn_set_updated_at();
CREATE TRIGGER trg_clientes_updated_at BEFORE UPDATE ON clientes FOR EACH ROW EXECUTE FUNCTION fn_set_updated_at();
CREATE TRIGGER trg_fornecedores_updated_at BEFORE UPDATE ON fornecedores FOR EACH ROW EXECUTE FUNCTION fn_set_updated_at();
CREATE TRIGGER trg_insumos_updated_at BEFORE UPDATE ON insumos FOR EACH ROW EXECUTE FUNCTION fn_set_updated_at();
CREATE TRIGGER trg_funcionarios_updated_at BEFORE UPDATE ON funcionarios FOR EACH ROW EXECUTE FUNCTION fn_set_updated_at();
CREATE TRIGGER trg_obras_updated_at BEFORE UPDATE ON obras FOR EACH ROW EXECUTE FUNCTION fn_set_updated_at();
CREATE TRIGGER trg_etapas_obra_updated_at BEFORE UPDATE ON etapas_obra FOR EACH ROW EXECUTE FUNCTION fn_set_updated_at();
CREATE TRIGGER trg_etapa_insumos_updated_at BEFORE UPDATE ON etapa_insumos_previstos FOR EACH ROW EXECUTE FUNCTION fn_set_updated_at();
CREATE TRIGGER trg_requisicoes_updated_at BEFORE UPDATE ON requisicoes_material FOR EACH ROW EXECUTE FUNCTION fn_set_updated_at();
CREATE TRIGGER trg_pedidos_compra_updated_at BEFORE UPDATE ON pedidos_compra FOR EACH ROW EXECUTE FUNCTION fn_set_updated_at();
CREATE TRIGGER trg_estoque_obra_updated_at BEFORE UPDATE ON estoque_obra FOR EACH ROW EXECUTE FUNCTION fn_set_updated_at();
CREATE TRIGGER trg_transferencias_updated_at BEFORE UPDATE ON transferencias_obras FOR EACH ROW EXECUTE FUNCTION fn_set_updated_at();
CREATE TRIGGER trg_medicoes_venda_updated_at BEFORE UPDATE ON medicoes_venda FOR EACH ROW EXECUTE FUNCTION fn_set_updated_at();
CREATE TRIGGER trg_lancamentos_updated_at BEFORE UPDATE ON lancamentos_financeiros FOR EACH ROW EXECUTE FUNCTION fn_set_updated_at();

-- =============================================================================
-- 7. ÍNDICES PARA PERFORMANCE OPERACIONAL E BI (2ª VA)
-- =============================================================================

CREATE INDEX idx_obras_cliente ON obras(cliente_id);
CREATE INDEX idx_obras_status ON obras(status);

CREATE INDEX idx_etapas_obra_id ON etapas_obra(obra_id);
CREATE INDEX idx_hist_avanco_etapa_data ON historico_avanco_etapa(etapa_id, created_at);

CREATE INDEX idx_apontamentos_obra_data ON apontamentos_mao_obra(obra_id, data_trabalho);
CREATE INDEX idx_apontamentos_etapa ON apontamentos_mao_obra(etapa_id);

CREATE INDEX idx_requisicoes_obra_status ON requisicoes_material(obra_id, status);
CREATE INDEX idx_requisicoes_created_at ON requisicoes_material(created_at);

CREATE INDEX idx_pedidos_obra_status ON pedidos_compra(obra_id, status);
CREATE INDEX idx_pedidos_fornecedor ON pedidos_compra(fornecedor_id);

CREATE INDEX idx_mov_estoque_obra_insumo_data ON movimentacoes_estoque(obra_id, insumo_id, created_at);
CREATE INDEX idx_mov_estoque_etapa ON movimentacoes_estoque(etapa_id);
CREATE INDEX idx_mov_estoque_tipo_data ON movimentacoes_estoque(tipo, created_at);

CREATE INDEX idx_transferencias_origem_destino ON transferencias_obras(obra_origem_id, obra_destino_id, status);

CREATE INDEX idx_medicoes_obra_status ON medicoes_venda(obra_id, status);

CREATE INDEX idx_financeiro_obra_natureza ON lancamentos_financeiros(obra_id, natureza, status);
CREATE INDEX idx_financeiro_competencia ON lancamentos_financeiros(data_competencia);
CREATE INDEX idx_financeiro_vencimento ON lancamentos_financeiros(data_vencimento, status);

-- =============================================================================
-- 8. VIEWS ANALÍTICAS BASE (APOIO À 1ª VA E BI DA 2ª VA)
-- =============================================================================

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
