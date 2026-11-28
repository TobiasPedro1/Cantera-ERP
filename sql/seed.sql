-- =============================================================================
-- SEED IDEMPOTENTE: CADASTROS BASE E PLANEJAMENTO HISTÓRICO (RFC-01)
-- Pode ser executado repetidas vezes sem duplicar nem falhar.
-- =============================================================================

-- 1. USUÁRIOS DEMONSTRAÇÃO (3)
INSERT INTO usuarios (id, nome, email, perfil, ativo)
VALUES
    ('11111111-1111-1111-1111-111111111111', 'Engenheiro Chefe', 'engenheiro@cantera.local', 'ENGENHEIRO_ADMIN', TRUE),
    ('22222222-2222-2222-2222-222222222222', 'Encarregado Mestre', 'mestre@cantera.local', 'ENCARREGADO', TRUE),
    ('33333333-3333-3333-3333-333333333333', 'Analista Financeiro', 'financeiro@cantera.local', 'FINANCEIRO', TRUE)
ON CONFLICT (email) DO NOTHING;

-- 2. CLIENTES (3)
INSERT INTO clientes (nome_razao_social, cpf_cnpj, telefone, email, ativo)
VALUES
    ('Incorporadora Horizonte Ltda', '10200300000140', '(87) 3761-0000', 'contato@horizonte.com', TRUE),
    ('Dr. Carlos Eduardo Silveira', '12345678901', '(87) 9988-1122', 'carlos.silveira@email.com', TRUE),
    ('Logística Agreste Express S.A.', '20300400000150', '(87) 3762-5500', 'financeiro@agresteexpress.com.br', TRUE)
ON CONFLICT (cpf_cnpj) DO NOTHING;

-- 3. FORNECEDORES (4)
INSERT INTO fornecedores (nome_razao_social, cnpj, categoria, telefone, email, ativo)
VALUES
    ('Votoran Agregados do Nordeste', '30400500000160', 'Cimento e Agregados', '(87) 3763-1000', 'vendas@votoran.com.br', TRUE),
    ('Gerdau Comercial de Aço', '40500600000170', 'Aço e Ferragens', '(81) 3456-2000', 'pedidos@gerdau.com.br', TRUE),
    ('Cerâmica Portobello e Tintas', '50600700000180', 'Acabamentos e Tintas', '(81) 3457-3000', 'comercial@portobello.com.br', TRUE),
    ('Eletrohidro Materiais de Construção', '60700800000190', 'Elétrica e Hidráulica', '(87) 3764-4000', 'contato@eletrohidro.com.br', TRUE)
ON CONFLICT (cnpj) DO NOTHING;

-- 4. INSUMOS (10)
INSERT INTO insumos (codigo_sku, nome, categoria, unidade_medida, custo_referencia, ativo)
VALUES
    ('CIM-CP2', 'Cimento CP-II 50kg', 'Cimento e Agregados', 'saco', 38.00, TRUE),
    ('AREIA-MED', 'Areia Média Lavada', 'Cimento e Agregados', 'm3', 120.00, TRUE),
    ('BRITA-01', 'Brita 1 Granítica', 'Cimento e Agregados', 'm3', 110.00, TRUE),
    ('TIJ-8F', 'Tijolo Cerâmico 8 Furos', 'Alvenaria', 'un', 1.20, TRUE),
    ('ACO-10MM', 'Vergalhão CA-50 10mm', 'Aço e Ferragens', 'barra', 55.00, TRUE),
    ('ARG-AC3', 'Argamassa AC-III 20kg', 'Argamassas e Revestimentos', 'saco', 32.00, TRUE),
    ('TIN-ACR18L', 'Tinta Acrílica 18L', 'Acabamentos e Pintura', 'un', 280.00, TRUE),
    ('CABO-FLEX25', 'Cabo Flexível 2,5mm', 'Elétrica', 'm', 3.50, TRUE),
    ('PVC-ESG100', 'Tubo PVC 100mm', 'Hidráulica', 'barra', 62.00, TRUE),
    ('PORC-80X80', 'Piso Porcelanato', 'Acabamentos', 'm2', 75.00, TRUE)
ON CONFLICT (codigo_sku) DO NOTHING;

-- 5. FUNCIONÁRIOS (5)
INSERT INTO funcionarios (nome, funcao, valor_diaria_atual, ativo)
SELECT 'José Silva - Mestre', 'Mestre de Obras', 280.00, TRUE
WHERE NOT EXISTS (SELECT 1 FROM funcionarios WHERE nome = 'José Silva - Mestre');

INSERT INTO funcionarios (nome, funcao, valor_diaria_atual, ativo)
SELECT 'Manoel Ferreira - Pedreiro', 'Pedreiro', 180.00, TRUE
WHERE NOT EXISTS (SELECT 1 FROM funcionarios WHERE nome = 'Manoel Ferreira - Pedreiro');

INSERT INTO funcionarios (nome, funcao, valor_diaria_atual, ativo)
SELECT 'Antônio Santos - Pedreiro', 'Pedreiro', 180.00, TRUE
WHERE NOT EXISTS (SELECT 1 FROM funcionarios WHERE nome = 'Antônio Santos - Pedreiro');

INSERT INTO funcionarios (nome, funcao, valor_diaria_atual, ativo)
SELECT 'Raimundo Lima - Servente', 'Servente de Obras', 120.00, TRUE
WHERE NOT EXISTS (SELECT 1 FROM funcionarios WHERE nome = 'Raimundo Lima - Servente');

INSERT INTO funcionarios (nome, funcao, valor_diaria_atual, ativo)
SELECT 'Carlos Alberto - Eletricista', 'Eletricista Predial', 220.00, TRUE
WHERE NOT EXISTS (SELECT 1 FROM funcionarios WHERE nome = 'Carlos Alberto - Eletricista');

-- 6. OBRAS (3)
-- Obra 1: Residencial Alto da Serra (EM_ANDAMENTO)
INSERT INTO obras (cliente_id, responsavel_id, nome, endereco, status, valor_contrato, orcamento_custo_previsto, data_inicio, data_previsao_fim)
SELECT
    c.id,
    '11111111-1111-1111-1111-111111111111'::uuid,
    'Residencial Alto da Serra',
    'Av. Agamenon Magalhães, 1200 - Garanhuns/PE',
    'EM_ANDAMENTO',
    1200000.00,
    850000.00,
    '2026-01-15'::date,
    '2026-12-20'::date
FROM clientes c
WHERE c.cpf_cnpj = '10200300000140'
  AND NOT EXISTS (SELECT 1 FROM obras WHERE nome = 'Residencial Alto da Serra');

-- Obra 2: Galpão Logístico Brisa (EM_ANDAMENTO)
INSERT INTO obras (cliente_id, responsavel_id, nome, endereco, status, valor_contrato, orcamento_custo_previsto, data_inicio, data_previsao_fim)
SELECT
    c.id,
    '11111111-1111-1111-1111-111111111111'::uuid,
    'Galpão Logístico Brisa',
    'Rodovia BR-423, Km 95 - Polo Industrial',
    'EM_ANDAMENTO',
    950000.00,
    650000.00,
    '2026-02-01'::date,
    '2026-08-30'::date
FROM clientes c
WHERE c.cpf_cnpj = '20300400000150'
  AND NOT EXISTS (SELECT 1 FROM obras WHERE nome = 'Galpão Logístico Brisa');

-- Obra 3: Reforma Clínica Central (ORCAMENTO)
INSERT INTO obras (cliente_id, responsavel_id, nome, endereco, status, valor_contrato, orcamento_custo_previsto, data_inicio, data_previsao_fim)
SELECT
    c.id,
    '11111111-1111-1111-1111-111111111111'::uuid,
    'Reforma Clínica Central',
    'Praça João Pessoa, 45 - Centro',
    'ORCAMENTO',
    250000.00,
    175000.00,
    '2026-04-01'::date,
    '2026-07-15'::date
FROM clientes c
WHERE c.cpf_cnpj = '12345678901'
  AND NOT EXISTS (SELECT 1 FROM obras WHERE nome = 'Reforma Clínica Central');

-- 7. ETAPAS DAS OBRAS
-- Etapas da Obra 1 (Residencial Alto da Serra - 4 etapas)
INSERT INTO etapas_obra (obra_id, nome, ordem, custo_mao_obra_previsto, status)
SELECT o.id, 'Fundação e Infraestrutura', 1, 80000.00, 'CONCLUIDA'
FROM obras o WHERE o.nome = 'Residencial Alto da Serra'
ON CONFLICT (obra_id, nome) DO NOTHING;

INSERT INTO etapas_obra (obra_id, nome, ordem, custo_mao_obra_previsto, status)
SELECT o.id, 'Estrutura e Alvenaria', 2, 150000.00, 'EM_ANDAMENTO'
FROM obras o WHERE o.nome = 'Residencial Alto da Serra'
ON CONFLICT (obra_id, nome) DO NOTHING;

INSERT INTO etapas_obra (obra_id, nome, ordem, custo_mao_obra_previsto, status)
SELECT o.id, 'Instalações Hidrossanitárias e Elétricas', 3, 90000.00, 'NAO_INICIADA'
FROM obras o WHERE o.nome = 'Residencial Alto da Serra'
ON CONFLICT (obra_id, nome) DO NOTHING;

INSERT INTO etapas_obra (obra_id, nome, ordem, custo_mao_obra_previsto, status)
SELECT o.id, 'Acabamentos e Pintura', 4, 70000.00, 'NAO_INICIADA'
FROM obras o WHERE o.nome = 'Residencial Alto da Serra'
ON CONFLICT (obra_id, nome) DO NOTHING;

-- Etapas da Obra 2 (Galpão Logístico Brisa - 3 etapas)
INSERT INTO etapas_obra (obra_id, nome, ordem, custo_mao_obra_previsto, status)
SELECT o.id, 'Terraplenagem e Pavimentação', 1, 60000.00, 'CONCLUIDA'
FROM obras o WHERE o.nome = 'Galpão Logístico Brisa'
ON CONFLICT (obra_id, nome) DO NOTHING;

INSERT INTO etapas_obra (obra_id, nome, ordem, custo_mao_obra_previsto, status)
SELECT o.id, 'Estrutura Pré-Moldada e Cobertura', 2, 110000.00, 'EM_ANDAMENTO'
FROM obras o WHERE o.nome = 'Galpão Logístico Brisa'
ON CONFLICT (obra_id, nome) DO NOTHING;

INSERT INTO etapas_obra (obra_id, nome, ordem, custo_mao_obra_previsto, status)
SELECT o.id, 'Instalações Industriais e Fechamento', 3, 75000.00, 'NAO_INICIADA'
FROM obras o WHERE o.nome = 'Galpão Logístico Brisa'
ON CONFLICT (obra_id, nome) DO NOTHING;

-- Etapas da Obra 3 (Reforma Clínica Central - 2 etapas)
INSERT INTO etapas_obra (obra_id, nome, ordem, custo_mao_obra_previsto, status)
SELECT o.id, 'Demolição e Alvenaria de Drywall', 1, 30000.00, 'NAO_INICIADA'
FROM obras o WHERE o.nome = 'Reforma Clínica Central'
ON CONFLICT (obra_id, nome) DO NOTHING;

INSERT INTO etapas_obra (obra_id, nome, ordem, custo_mao_obra_previsto, status)
SELECT o.id, 'Revestimentos e Pintura Hospitalar', 2, 45000.00, 'NAO_INICIADA'
FROM obras o WHERE o.nome = 'Reforma Clínica Central'
ON CONFLICT (obra_id, nome) DO NOTHING;

-- 8. INSUMOS PREVISTOS POR ETAPA
-- Obra 1 - Etapa 1 (Fundação e Infraestrutura)
INSERT INTO etapa_insumos_previstos (etapa_id, insumo_id, quantidade_prevista)
SELECT e.id, i.id, 500.000
FROM etapas_obra e
JOIN obras o ON o.id = e.obra_id
JOIN insumos i ON i.codigo_sku = 'CIM-CP2'
WHERE o.nome = 'Residencial Alto da Serra' AND e.nome = 'Fundação e Infraestrutura'
ON CONFLICT (etapa_id, insumo_id) DO NOTHING;

INSERT INTO etapa_insumos_previstos (etapa_id, insumo_id, quantidade_prevista)
SELECT e.id, i.id, 45.000
FROM etapas_obra e
JOIN obras o ON o.id = e.obra_id
JOIN insumos i ON i.codigo_sku = 'AREIA-MED'
WHERE o.nome = 'Residencial Alto da Serra' AND e.nome = 'Fundação e Infraestrutura'
ON CONFLICT (etapa_id, insumo_id) DO NOTHING;

INSERT INTO etapa_insumos_previstos (etapa_id, insumo_id, quantidade_prevista)
SELECT e.id, i.id, 40.000
FROM etapas_obra e
JOIN obras o ON o.id = e.obra_id
JOIN insumos i ON i.codigo_sku = 'BRITA-01'
WHERE o.nome = 'Residencial Alto da Serra' AND e.nome = 'Fundação e Infraestrutura'
ON CONFLICT (etapa_id, insumo_id) DO NOTHING;

INSERT INTO etapa_insumos_previstos (etapa_id, insumo_id, quantidade_prevista)
SELECT e.id, i.id, 250.000
FROM etapas_obra e
JOIN obras o ON o.id = e.obra_id
JOIN insumos i ON i.codigo_sku = 'ACO-10MM'
WHERE o.nome = 'Residencial Alto da Serra' AND e.nome = 'Fundação e Infraestrutura'
ON CONFLICT (etapa_id, insumo_id) DO NOTHING;

-- Obra 1 - Etapa 2 (Estrutura e Alvenaria)
INSERT INTO etapa_insumos_previstos (etapa_id, insumo_id, quantidade_prevista)
SELECT e.id, i.id, 12000.000
FROM etapas_obra e
JOIN obras o ON o.id = e.obra_id
JOIN insumos i ON i.codigo_sku = 'TIJ-8F'
WHERE o.nome = 'Residencial Alto da Serra' AND e.nome = 'Estrutura e Alvenaria'
ON CONFLICT (etapa_id, insumo_id) DO NOTHING;

INSERT INTO etapa_insumos_previstos (etapa_id, insumo_id, quantidade_prevista)
SELECT e.id, i.id, 300.000
FROM etapas_obra e
JOIN obras o ON o.id = e.obra_id
JOIN insumos i ON i.codigo_sku = 'CIM-CP2'
WHERE o.nome = 'Residencial Alto da Serra' AND e.nome = 'Estrutura e Alvenaria'
ON CONFLICT (etapa_id, insumo_id) DO NOTHING;

-- Obra 1 - Etapa 3 (Instalações Hidrossanitárias e Elétricas)
INSERT INTO etapa_insumos_previstos (etapa_id, insumo_id, quantidade_prevista)
SELECT e.id, i.id, 800.000
FROM etapas_obra e
JOIN obras o ON o.id = e.obra_id
JOIN insumos i ON i.codigo_sku = 'CABO-FLEX25'
WHERE o.nome = 'Residencial Alto da Serra' AND e.nome = 'Instalações Hidrossanitárias e Elétricas'
ON CONFLICT (etapa_id, insumo_id) DO NOTHING;

INSERT INTO etapa_insumos_previstos (etapa_id, insumo_id, quantidade_prevista)
SELECT e.id, i.id, 60.000
FROM etapas_obra e
JOIN obras o ON o.id = e.obra_id
JOIN insumos i ON i.codigo_sku = 'PVC-ESG100'
WHERE o.nome = 'Residencial Alto da Serra' AND e.nome = 'Instalações Hidrossanitárias e Elétricas'
ON CONFLICT (etapa_id, insumo_id) DO NOTHING;

-- Obra 1 - Etapa 4 (Acabamentos e Pintura)
INSERT INTO etapa_insumos_previstos (etapa_id, insumo_id, quantidade_prevista)
SELECT e.id, i.id, 25.000
FROM etapas_obra e
JOIN obras o ON o.id = e.obra_id
JOIN insumos i ON i.codigo_sku = 'TIN-ACR18L'
WHERE o.nome = 'Residencial Alto da Serra' AND e.nome = 'Acabamentos e Pintura'
ON CONFLICT (etapa_id, insumo_id) DO NOTHING;

INSERT INTO etapa_insumos_previstos (etapa_id, insumo_id, quantidade_prevista)
SELECT e.id, i.id, 350.000
FROM etapas_obra e
JOIN obras o ON o.id = e.obra_id
JOIN insumos i ON i.codigo_sku = 'PORC-80X80'
WHERE o.nome = 'Residencial Alto da Serra' AND e.nome = 'Acabamentos e Pintura'
ON CONFLICT (etapa_id, insumo_id) DO NOTHING;

INSERT INTO etapa_insumos_previstos (etapa_id, insumo_id, quantidade_prevista)
SELECT e.id, i.id, 100.000
FROM etapas_obra e
JOIN obras o ON o.id = e.obra_id
JOIN insumos i ON i.codigo_sku = 'ARG-AC3'
WHERE o.nome = 'Residencial Alto da Serra' AND e.nome = 'Acabamentos e Pintura'
ON CONFLICT (etapa_id, insumo_id) DO NOTHING;

-- Obra 2 - Etapa 1 (Terraplenagem e Pavimentação)
INSERT INTO etapa_insumos_previstos (etapa_id, insumo_id, quantidade_prevista)
SELECT e.id, i.id, 80.000
FROM etapas_obra e
JOIN obras o ON o.id = e.obra_id
JOIN insumos i ON i.codigo_sku = 'BRITA-01'
WHERE o.nome = 'Galpão Logístico Brisa' AND e.nome = 'Terraplenagem e Pavimentação'
ON CONFLICT (etapa_id, insumo_id) DO NOTHING;

-- Obra 2 - Etapa 2 (Estrutura Pré-Moldada e Cobertura)
INSERT INTO etapa_insumos_previstos (etapa_id, insumo_id, quantidade_prevista)
SELECT e.id, i.id, 400.000
FROM etapas_obra e
JOIN obras o ON o.id = e.obra_id
JOIN insumos i ON i.codigo_sku = 'ACO-10MM'
WHERE o.nome = 'Galpão Logístico Brisa' AND e.nome = 'Estrutura Pré-Moldada e Cobertura'
ON CONFLICT (etapa_id, insumo_id) DO NOTHING;

-- Obra 2 - Etapa 3 (Instalações Industriais e Fechamento)
INSERT INTO etapa_insumos_previstos (etapa_id, insumo_id, quantidade_prevista)
SELECT e.id, i.id, 1200.000
FROM etapas_obra e
JOIN obras o ON o.id = e.obra_id
JOIN insumos i ON i.codigo_sku = 'CABO-FLEX25'
WHERE o.nome = 'Galpão Logístico Brisa' AND e.nome = 'Instalações Industriais e Fechamento'
ON CONFLICT (etapa_id, insumo_id) DO NOTHING;

-- Obra 3 - Etapa 1 (Demolição e Alvenaria de Drywall)
INSERT INTO etapa_insumos_previstos (etapa_id, insumo_id, quantidade_prevista)
SELECT e.id, i.id, 50.000
FROM etapas_obra e
JOIN obras o ON o.id = e.obra_id
JOIN insumos i ON i.codigo_sku = 'ARG-AC3'
WHERE o.nome = 'Reforma Clínica Central' AND e.nome = 'Demolição e Alvenaria de Drywall'
ON CONFLICT (etapa_id, insumo_id) DO NOTHING;

-- Obra 3 - Etapa 2 (Revestimentos e Pintura Hospitalar)
INSERT INTO etapa_insumos_previstos (etapa_id, insumo_id, quantidade_prevista)
SELECT e.id, i.id, 15.000
FROM etapas_obra e
JOIN obras o ON o.id = e.obra_id
JOIN insumos i ON i.codigo_sku = 'TIN-ACR18L'
WHERE o.nome = 'Reforma Clínica Central' AND e.nome = 'Revestimentos e Pintura Hospitalar'
ON CONFLICT (etapa_id, insumo_id) DO NOTHING;

INSERT INTO etapa_insumos_previstos (etapa_id, insumo_id, quantidade_prevista)
SELECT e.id, i.id, 120.000
FROM etapas_obra e
JOIN obras o ON o.id = e.obra_id
JOIN insumos i ON i.codigo_sku = 'PORC-80X80'
WHERE o.nome = 'Reforma Clínica Central' AND e.nome = 'Revestimentos e Pintura Hospitalar'
ON CONFLICT (etapa_id, insumo_id) DO NOTHING;
