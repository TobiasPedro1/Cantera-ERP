"""F0 — Página Inicial (Visão Geral) do Cantera ERP."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from config.auth import require_auth
from services import cadastros_service, compras_service, financeiro_service
from services.exceptions import CanteraError
from ui.helpers import (
    empty_state,
    fmt_brl,
    fmt_date,
    fmt_qty,
    page_header,
    render_badge,
)

actor = require_auth(render_sidebar=False)
perfil = actor["perfil"]

page_header(
    "Visão Geral — Cantera ERP",
    f"Bem-vindo(a), {actor['nome']}. Acompanhe seus centros de custo, suprimentos e indicadores operacionais.",
)

col_badge, _ = st.columns([1, 3])
with col_badge:
    variant_map = {
        "ENGENHEIRO_ADMIN": "info",
        "ENCARREGADO": "warning",
        "FINANCEIRO": "success",
    }
    render_badge(f"Perfil ativo: {perfil}", variant_map.get(perfil, "neutral"))

st.write("")

# Carregamento seguro dos dados resumidos
try:
    obras = cadastros_service.listar_obras(actor=actor)
    requisicoes_pendentes = compras_service.listar_requisicoes(status="PENDENTE")
    pedidos_abertos = compras_service.listar_pedidos_compra(status="EMITIDO")
    fluxo_empresa = (
        financeiro_service.obter_fluxo_caixa_consolidado(actor=actor)
        if perfil in ("ENGENHEIRO_ADMIN", "FINANCEIRO")
        else None
    )
except CanteraError as exc:
    st.error(str(exc))
    st.stop()

obras_ativas = [o for o in obras if o.get("status") == "ATIVA"]
obras_orcamento = [o for o in obras if o.get("status") == "ORCAMENTO"]
reqs_com_alerta = [r for r in requisicoes_pendentes if r.get("alerta_desperdicio")]

# Cards de KPI
if fluxo_empresa is not None:
    c1, c2, c3, c4 = st.columns(4)
else:
    c1, c2, c3 = st.columns(3)

with c1:
    with st.container(border=True):
        st.metric(
            "Obras Ativas",
            len(obras_ativas),
            delta=f"{len(obras_orcamento)} em orçamento" if obras_orcamento else None,
        )

with c2:
    with st.container(border=True):
        st.metric(
            "Requisições Pendentes",
            len(requisicoes_pendentes),
            delta=f"{len(reqs_com_alerta)} com alerta RN04/RN05" if reqs_com_alerta else "Sem alertas",
            delta_color="inverse" if reqs_com_alerta else "normal",
        )

with c3:
    with st.container(border=True):
        st.metric("Pedidos Emitidos (Aguardando)", len(pedidos_abertos))

if fluxo_empresa is not None:
    with c4:
        with st.container(border=True):
            saldo_real = fluxo_empresa.get("saldo_realizado", 0)
            st.metric("Saldo Caixa Consolidado", fmt_brl(saldo_real))

st.write("")

# Atalhos rápidos por perfil
st.subheader("Acesso Rápido")
if perfil == "ENGENHEIRO_ADMIN":
    sc1, sc2, sc3, sc4 = st.columns(4)
    with sc1:
        with st.container(border=True):
            st.markdown("**📋 Obras & Planejamento**")
            st.caption("Estruture etapas e insumos previstos.")
            st.page_link("views/cadastros_planejamento.py", label="Abrir Cadastros", icon="📋")
    with sc2:
        with st.container(border=True):
            st.markdown("**🛒 Fila de Compras**")
            st.caption("Aprove requisições e analise alertas.")
            st.page_link("views/compras_requisicoes.py", label="Abrir Compras", icon="🛒")
    with sc3:
        with st.container(border=True):
            st.markdown("**👷 Diário de Obra**")
            st.caption("Consumo, avanço físico e diárias.")
            st.page_link("views/operacional_diario.py", label="Abrir Operacional", icon="👷")
    with sc4:
        with st.container(border=True):
            st.markdown("**💰 Financeiro**")
            st.caption("Contas a pagar/receber e fluxo.")
            st.page_link("views/financeiro.py", label="Abrir Financeiro", icon="💰")
elif perfil == "ENCARREGADO":
    sc1, sc2, sc3 = st.columns(3)
    with sc1:
        with st.container(border=True):
            st.markdown("**🛒 Solicitar Material**")
            st.caption("Crie requisições para suas etapas.")
            st.page_link("views/compras_requisicoes.py", label="Ir para Compras", icon="🛒")
    with sc2:
        with st.container(border=True):
            st.markdown("**📦 Estoque da Obra**")
            st.caption("Consulte saldos e solicite transferências.")
            st.page_link("views/estoque_transferencias.py", label="Ir para Estoque", icon="📦")
    with sc3:
        with st.container(border=True):
            st.markdown("**👷 Diário Operacional**")
            st.caption("Aponte consumo, avanço e mão de obra.")
            st.page_link("views/operacional_diario.py", label="Ir para Operacional", icon="👷")
else:
    sc1, sc2, sc3 = st.columns(3)
    with sc1:
        with st.container(border=True):
            st.markdown("**📑 Medições & Faturamento**")
            st.caption("Fature medições aprovadas de obras.")
            st.page_link("views/comercial_medicoes.py", label="Ir para Comercial", icon="📑")
    with sc2:
        with st.container(border=True):
            st.markdown("**🛒 Recebimento de Compras**")
            st.caption("Confira pedidos emitidos e recebimentos.")
            st.page_link("views/compras_requisicoes.py", label="Ir para Compras", icon="🛒")
    with sc3:
        with st.container(border=True):
            st.markdown("**💰 Controladoria Financeira**")
            st.caption("Liquide títulos e acompanhe o caixa.")
            st.page_link("views/financeiro.py", label="Ir para Financeiro", icon="💰")

st.write("")

# Painel de Atenção Imediata: Requisições Pendentes
st.subheader("Requisições Pendentes de Análise")
if not requisicoes_pendentes:
    empty_state(
        "Nenhuma requisição pendente",
        "Todas as solicitações de material foram tratadas até o momento.",
        icon="✅",
    )
else:
    rows = []
    for req in requisicoes_pendentes[:10]:
        rows.append(
            {
                "ID": f"#{req['id']}",
                "Obra": req.get("obra_nome") or f"Obra #{req.get('obra_id')}",
                "Etapa": req.get("etapa_nome") or f"Etapa #{req.get('etapa_id')}",
                "Insumo": req.get("insumo_nome") or f"Insumo #{req.get('insumo_id')}",
                "Qtd. Solicitada": fmt_qty(
                    req.get("quantidade_solicitada"),
                    req.get("unidade_medida", ""),
                ),
                "Alerta": "⚠️ ALERTA DESPERDÍCIO" if req.get("alerta_desperdicio") else "Normal",
                "Data": fmt_date(req.get("created_at")),
            }
        )
    st.dataframe(
        pd.DataFrame(rows),
        use_container_width=True,
        hide_index=True,
    )
