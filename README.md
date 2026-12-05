# Cantera ERP — Gestão de Obras e Engenharia Civil

O **Cantera ERP** é um sistema integrado de gestão para construtoras e empresas de engenharia civil de pequeno a médio porte que executam múltiplas obras simultaneamente, desenvolvido para a disciplina **Sistemas de Informação e Tecnologias (UFAPE — 2026.2)**.

## Principais Conceitos e Funcionalidades

- **Isolamento por Centro de Custo:** cada obra possui seu próprio centro de custo, orçamento por etapa e almoxarifado independente.
- **Controle Preventivo de Desperdício:** ao solicitar materiais por etapa, o sistema cruza o consumo acumulado, o estoque local e o avanço físico da etapa para alertar o engenheiro sobre excessos antes da aprovação.
- **Realocação Interna entre Obras:** sobras de material podem ser transferidas entre obras gerando movimentação nos dois estoques e compensação financeira interna (`natureza = 'INTERNO'`), sem distorcer o faturamento ou o caixa consolidado da empresa.
- **Integração Entre Módulos:** operações de compras, estoque, diário operacional, medições comerciais e financeiro atualizam os registros dependentes de forma transacional e preservam histórico imutável.
- **Autenticação Google + RBAC:** login obrigatório via Google OAuth (`st.login()`) com controle de acesso por perfil (`ENGENHEIRO_ADMIN`, `ENCARREGADO`, `FINANCEIRO`).

---

## Stack Tecnológica

- **Linguagem:** Python 3.11+
- **Interface Web:** Streamlit (`>=1.45.0`)
- **Banco de Dados:** PostgreSQL (hospedado no **Supabase**)
- **Driver / Acesso ao Banco:** `psycopg2-binary` com pool de conexões e transações atômicas (`config/database.py`)
- **Autenticação:** Google OIDC/OAuth nativo do Streamlit (`Authlib` + `httpx`)
- **Visualização e Dados:** `pandas` e `plotly`

---

## Estrutura do Projeto

```text
Cantera-ERP/
├── app.py                        # Entrypoint, autenticação Google e navegação por perfil
├── requirements.txt              # Dependências Python
├── .streamlit/
│   ├── config.toml               # Tema e configurações públicas do Streamlit
│   └── secrets.toml.example      # Modelo de credenciais locais (NÃO commitar secrets.toml)
├── config/
│   ├── auth.py                   # Login Google, sincronização de usuário e RBAC
│   └── database.py               # Pool PostgreSQL (Supabase) e context manager transacional
├── views/                        # Telas Streamlit (chamam apenas services/)
│   ├── visao_geral.py            # Painel inicial e resumo por obra
│   ├── cadastros_planejamento.py # Obras, etapas, insumos, fornecedores, clientes e equipe
│   ├── comercial_medicoes.py     # Contratos, medições e faturamento
│   ├── compras_requisicoes.py    # Requisições, alertas de desperdício e pedidos de compra
│   ├── estoque_transferencias.py # Almoxarifado por obra e transferências internas
│   ├── operacional_diario.py     # Avanço físico de etapas e apontamento de mão de obra
│   └── financeiro.py             # Lançamentos financeiros, baixas e fluxo de caixa
├── services/                     # Regras de negócio, validações e orquestração transacional
├── repositories/                 # Acesso a dados em SQL parametrizado (%s)
├── ui/                           # Tema visual e helpers de interface
├── sql/
│   ├── 001_schema.sql            # DDL oficial (tabelas, FKs, CHECKs, índices)
│   └── seed.sql                  # Dados iniciais de demonstração (idempotente)
├── docs/                         # Especificação técnica e RFCs de arquitetura
├── rules/                        # Regras de arquitetura e negócio
└── tests/                        # Suíte de testes unitários e de regras de negócio
```

---

## Perfis de Acesso (RBAC)

| Perfil | Acesso na Plataforma |
| :--- | :--- |
| `ENGENHEIRO_ADMIN` | Acesso total a todos os módulos, aprovações e seletor **"Perfil em visualização"** na barra lateral para testes/demonstração. |
| `ENCARREGADO` | Visão Geral, Cadastros (consulta), Compras & Requisições, Estoque & Transferências e Diário Operacional. |
| `FINANCEIRO` | Visão Geral, Cadastros, Comercial & Medições, Compras & Requisições, Estoque & Transferências e Financeiro. |

> **Como funciona a atribuição de perfil no login Google:**
> - **O acesso é restrito por lista.** Só entra quem estiver em `[app].admin_emails`, em `[app].allowed_emails`, em um domínio de `[app].allowed_domains`, ou já cadastrado na tabela `usuarios`. Qualquer outra conta Google vê "acesso não autorizado" e nada é gravado no banco.
> - Se o e-mail estiver em `[app].admin_emails`, o usuário recebe o perfil `ENGENHEIRO_ADMIN`.
> - Os demais liberados entram como `ENCARREGADO` (perfil ajustável pela administração).

---

## Como Rodar Localmente

### 1. Pré-requisitos

- **Python 3.11+** instalado
- Uma conta/projeto no **Supabase** (PostgreSQL)
- Credenciais **OAuth 2.0 (Google Cloud Console)** para autenticação

### 2. Clonar o repositório e instalar dependências

No PowerShell (Windows):

```powershell
git clone <URL_DO_REPOSITORIO>
cd Cantera-ERP

python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

No Linux/macOS:

```bash
git clone <URL_DO_REPOSITORIO>
cd Cantera-ERP

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 3. Configurar o Banco de Dados (Supabase)

1. Acesse o **SQL Editor** do seu projeto no Supabase.
2. Execute o script [`sql/001_schema.sql`](sql/001_schema.sql) para criar todas as tabelas, constraints e índices.
3. *(Opcional, recomendado para testes)* Execute o script [`sql/seed.sql`](sql/seed.sql) para popular obras, etapas, insumos, fornecedores, clientes, funcionários e usuários de exemplo.

### 4. Configurar o Login Google (Google Cloud Console)

1. No [Google Cloud Console](https://console.cloud.google.com/), crie ou selecione um projeto.
2. Configure a **Tela de permissão OAuth** (*OAuth consent screen*).
3. Em **Credenciais**, crie um **ID do cliente OAuth** do tipo **Aplicativo da Web**.
4. Em **URIs de redirecionamento autorizados**, adicione:
   - Local: `http://localhost:8501/oauth2callback`
   - Produção (Streamlit Cloud, se aplicável): `https://<seu-app>.streamlit.app/oauth2callback`
5. Copie o **Client ID** e o **Client Secret**.

### 5. Configurar os Segredos (`.streamlit/secrets.toml`)

Crie o arquivo `.streamlit/secrets.toml` a partir do modelo `.streamlit/secrets.toml.example`:

```toml
[database]
url = "postgresql://postgres.SEU_REF:SUA_SENHA@aws-0-sa-east-1.pooler.supabase.com:5432/postgres?sslmode=require"

[auth]
redirect_uri = "http://localhost:8501/oauth2callback"
cookie_secret = "coloque-uma-chave-aleatoria-com-mais-de-32-caracteres-aqui"
client_id = "SEU_CLIENT_ID.apps.googleusercontent.com"
client_secret = "SEU_CLIENT_SECRET"
server_metadata_url = "https://accounts.google.com/.well-known/openid-configuration"

[app]
admin_emails = ["seu.email@gmail.com"]
allowed_emails = []   # contas liberadas como ENCARREGADO
allowed_domains = []  # domínios liberados (opcional), ex.: ["ufape.edu.br"]
```

> **Importante:** nunca faça commit do arquivo `.streamlit/secrets.toml` (ele já está listado no `.gitignore`).

### 6. Executar a aplicação

Com o ambiente virtual ativado:

```powershell
streamlit run app.py
```

Acesse no navegador: `http://localhost:8501`

---

## Testes

Para executar a suíte de testes automatizados (requer `pytest` instalado no ambiente):

```powershell
pip install pytest
pytest
```

---

## Deploy no Streamlit Community Cloud

1. Suba o repositório para o GitHub (sem `.streamlit/secrets.toml`).
2. Crie um novo app no [Streamlit Community Cloud](https://share.streamlit.io/) apontando para `app.py`.
3. Nas configurações do app (**Settings → Secrets**), cole o mesmo conteúdo do `secrets.toml` atualizando `redirect_uri` para `https://<seu-app>.streamlit.app/oauth2callback`.
4. Adicione a URL de callback de produção nas **URIs de redirecionamento autorizados** do Google Cloud Console.
