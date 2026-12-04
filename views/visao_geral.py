"""Visão Geral — Central de Operações e Inteligência Gerencial do Cantera ERP."""

from __future__ import annotations

from decimal import Decimal

import pandas as pd
import plotly.express as px
import streamlit as st

from config.auth import require_auth
from services import bi_service, cadastros_service, compras_service, financeiro_service
from services.exceptions import CanteraError
from ui.helpers import (
    clean_msg,
    empty_state,
    fmt_brl,
    fmt_date,
    fmt_qty,
    get_active_obra_id,
    page_header,
    render_badge,
    render_structured_error,
    section_label,
)

actor = require_auth(render_sidebar=False)
perfil = actor["perfil"]
is_gestor_financeiro = perfil in ("ENGENHEIRO_ADMIN", "FINANCEIRO")
active_obra_id = get_active_obra_id()

page_header(
    "Visão geral",
    f"Bem-vindo(a), {actor['nome']}. Acompanhe centros de custo, suprimentos e sinais de atenção em tempo real.",
    breadcrumb="Início / Visão geral",
    status_label="Operação ao vivo",
    status_variant="info",
)

try:
    with st.spinner("Carregando indicadores operacionais…"):
        obras = cadastros_service.listar_obras(actor=actor)
        requisicoes_pendentes = compras_service.listar_requisicoes(
            obra_id=active_obra_id,
            status="PENDENTE",
        )
        pedidos_abertos = compras_service.listar_pedidos_compra(
            obra_id=active_obra_id,
            status="ABERTO",
        )
        if is_gestor_financeiro:
            fluxo_empresa = financeiro_service.obter_fluxo_caixa_consolidado(actor=actor)
            economia_bi = bi_service.obter_economia_transferencias()
        else:
            fluxo_empresa, economia_bi = None, {}
except CanteraError as exc:
    render_structured_error(
        what=clean_msg(exc),
        impact="Não foi possível carregar os indicadores da Visão Geral.",
        action="Verifique suas permissões ou recarregue a página.",
    )
    st.stop()
except Exception:
    render_structured_error(
        what="Falha ao consultar os dados operacionais.",
        impact="Os indicadores e alertas estão temporariamente indisponíveis.",
        action="Verifique a conexão com o banco de dados e tente novamente.",
    )
    st.stop()

resumos_bi: list[dict] = []
desvios_bi: list[dict] = []
if is_gestor_financeiro:
    try:
        resumos_bi = bi_service.obter_resumo_financeiro_obras(obra_id=active_obra_id)
    except Exception:
        try:
            resumo_fin = financeiro_service.listar_resumo_todas_obras(actor=actor)
            resumos_bi = [
                {
                    "obra_id": r["obra_id"],
                    "obra_nome": r["obra_nome"],
                    "orcamento_custo_previsto": r.get("orcamento_custo_previsto") or 0,
                    "despesas_externas": r.get("despesas_externas_total") or 0,
                }
                for r in resumo_fin
                if active_obra_id is None or r["obra_id"] == active_obra_id
            ]
        except Exception:
            resumos_bi = []

    try:
        desvios_bi = bi_service.obter_desvios_consumo_etapas(obra_id=active_obra_id)
    except Exception:
        desvios_bi = []

obras_escopo = [o for o in obras if active_obra_id is None or o["id"] == active_obra_id]
obras_ativas = [o for o in obras_escopo if o.get("status") in ("ATIVA", "EM_ANDAMENTO")]
obras_orcamento = [o for o in obras_escopo if o.get("status") == "ORCAMENTO"]
reqs_com_alerta = [r for r in requisicoes_pendentes if r.get("alerta_estouro")]

if active_obra_id is not None and obras_escopo:
    render_badge(f"Contexto filtrado: {obras_escopo[0]['nome']}", "info")
    st.write("")

# ------------------------------------------------------------------------------
# 1. INDICADORES PRINCIPAIS
# ------------------------------------------------------------------------------
section_label("Indicadores principais")
if is_gestor_financeiro:
    c1, c2, c3, c4, c5 = st.columns(5)
else:
    c1, c2, c3 = st.columns(3)

with c1:
    with st.container(border=True):
        st.metric(
            "Obras ativas",
            len(obras_ativas),
            delta=f"{len(obras_orcamento)} em orçamento" if obras_orcamento else "Sem obras em orçamento",
        )

with c2:
    with st.container(border=True):
        st.metric(
            "Requisições pendentes",
            len(requisicoes_pendentes),
            delta=f"{len(reqs_com_alerta)} com alerta" if reqs_com_alerta else "Dentro do previsto",
            delta_color="inverse" if reqs_com_alerta else "normal",
        )

with c3:
    with st.container(border=True):
        total_pedidos_abertos = sum(Decimal(str(p.get("valor_total") or 0)) for p in pedidos_abertos)
        st.metric(
            "Pedidos em aberto",
            len(pedidos_abertos),
            delta=fmt_brl(total_pedidos_abertos) if is_gestor_financeiro and pedidos_abertos else None,
        )

if is_gestor_financeiro:
    with c4:
        with st.container(border=True):
            saldo_real = fluxo_empresa.get("saldo_realizado", 0) if fluxo_empresa else 0
            saldo_proj = fluxo_empresa.get("saldo_projetado", 0) if fluxo_empresa else 0
            st.metric(
                "Saldo caixa consolidado",
                fmt_brl(saldo_real),
                delta=f"Projetado: {fmt_brl(saldo_proj)}",
            )

    with c5:
        with st.container(border=True):
            total_econ = economia_bi.get("total_economizado", 0)
            qtd_transf = int(economia_bi.get("total_transferencias") or 0)
            st.metric(
                "Economia em realocações",
                fmt_brl(total_econ),
                delta=f"{qtd_transf} transferência(s) concluída(s)",
            )

# ------------------------------------------------------------------------------
# 2. BI GERENCIAL E CENTRAL DE ATENÇÃO (ENGENHEIRO_ADMIN e FINANCEIRO)
# ------------------------------------------------------------------------------
if is_gestor_financeiro:
    st.write("")
    chart_col, attention_col = st.columns([1.7, 1], gap="large")

    with chart_col:
        section_label("Orçamento previsto vs. despesas por obra")
        if not resumos_bi:
            empty_state(
                "Sem dados financeiros de obras",
                "Cadastre uma obra e registre pedidos ou lançamentos para acompanhar o comparativo.",
                eyebrow="Financeiro por obra",
            )
        else:
            chart_df = pd.DataFrame(
                {
                    "Obra": [row["obra_nome"] for row in resumos_bi],
                    "Orçamento": [float(row.get("orcamento_custo_previsto") or 0) for row in resumos_bi],
                    "Despesas": [float(row.get("despesas_externas") or 0) for row in resumos_bi],
                }
            )
            chart_long = chart_df.melt("Obra", var_name="Indicador", value_name="Valor")
            fig = px.bar(
                chart_long,
                x="Obra",
                y="Valor",
                color="Indicador",
                barmode="group",
                color_discrete_map={"Orçamento": "#176B87", "Despesas": "#D97706"},
            )
            fig.update_layout(
                height=340,
                margin=dict(l=10, r=10, t=16, b=10),
                paper_bgcolor="#FFFFFF",
                plot_bgcolor="#FFFFFF",
                font=dict(family="Inter", color="#637080"),
                legend_title_text="",
                yaxis_title=None,
                xaxis_title=None,
                hovermode="x unified",
            )
            fig.update_yaxes(gridcolor="#DCE2E8", tickprefix="R$ ")
            with st.container(border=True):
                st.plotly_chart(figure_or_data=fig, use_container_width=True)

    with attention_col:
        section_label("Central de atenção")
        alertas_orc = [
            row
            for row in resumos_bi
            if Decimal(str(row.get("despesas_externas") or 0))
            > Decimal(str(row.get("orcamento_custo_previsto") or 0))
            and Decimal(str(row.get("orcamento_custo_previsto") or 0)) > 0
        ]
        desvios_pos = [
            d for d in desvios_bi if Decimal(str(d.get("desvio_consumo") or 0)) > 0
        ]

        if not alertas_orc and not desvios_pos and not reqs_com_alerta:
            empty_state(
                "Nenhum desvio crítico identificado",
                "Orçamentos, consumo por etapa e requisições estão dentro dos limites previstos.",
                eyebrow="Monitoramento",
            )
        else:
            for row in alertas_orc[:3]:
                with st.container(border=True):
                    render_badge("Orçamento excedido", "danger")
                    st.markdown(f"**{row['obra_nome']}**")
                    st.caption(
                        f"Despesas: {fmt_brl(row.get('despesas_externas'))} "
                        f"de {fmt_brl(row.get('orcamento_custo_previsto'))} previstos"
                    )
                    st.page_link(
                        "views/financeiro.py",
                        label="Analisar no Financeiro",
                        icon=":material/arrow_forward:",
                    )

            for d in desvios_pos[:3]:
                with st.container(border=True):
                    render_badge("Desvio de consumo", "warning")
                    st.markdown(f"**{d.get('obra_nome')} — {d.get('etapa_nome')}**")
                    st.caption(
                        f"{d.get('insumo_nome')}: excesso de "
                        f"{fmt_qty(d.get('desvio_consumo'), d.get('unidade_medida', ''))}"
                    )
                    st.page_link(
                        "views/operacional_diario.py",
                        label="Verificar no Operacional",
                        icon=":material/arrow_forward:",
                    )

            if reqs_com_alerta:
                with st.container(border=True):
                    render_badge(f"{len(reqs_com_alerta)} requisição(ões) com alerta", "warning")
                    st.caption("Solicitações acima do avanço físico ou da previsão da etapa aguardando análise.")
                    st.page_link(
                        "views/compras_requisicoes.py",
                        label="Abrir fila de aprovação",
                        icon=":material/arrow_forward:",
                    )

# ------------------------------------------------------------------------------
# 3. ACESSO RÁPIDO POR PERFIL
# ------------------------------------------------------------------------------
st.write("")
section_label("Acesso rápido")
if perfil == "ENGENHEIRO_ADMIN":
    sc1, sc2, sc3, sc4 = st.columns(4)
    shortcuts = [
        (sc1, "Obras e Planejamento", "Estruture etapas e insumos previstos.", "views/cadastros_planejamento.py", "Abrir Cadastros", ":material/domain:"),
        (sc2, "Fila de Compras", "Aprove requisições e analise alertas de desperdício.", "views/compras_requisicoes.py", "Abrir Compras", ":material/shopping_cart:"),
        (sc3, "Diário de Obra", "Consumo, avanço físico e diárias.", "views/operacional_diario.py", "Abrir Operacional", ":material/engineering:"),
        (sc4, "Controladoria Financeira", "Contas a pagar/receber e fluxo.", "views/financeiro.py", "Abrir Financeiro", ":material/account_balance_wallet:"),
    ]
elif perfil == "ENCARREGADO":
    sc1, sc2, sc3 = st.columns(3)
    shortcuts = [
        (sc1, "Solicitar Material", "Crie requisições com prévia preventiva.", "views/compras_requisicoes.py", "Ir para Compras", ":material/shopping_cart:"),
        (sc2, "Estoque da Obra", "Consulte saldos e solicite transferências.", "views/estoque_transferencias.py", "Ir para Estoque", ":material/inventory_2:"),
        (sc3, "Diário Operacional", "Aponte consumo, avanço e mão de obra.", "views/operacional_diario.py", "Ir para Operacional", ":material/engineering:"),
    ]
else:
    sc1, sc2, sc3 = st.columns(3)
    shortcuts = [
        (sc1, "Medições e Faturamento", "Fature medições aprovadas de obras.", "views/comercial_medicoes.py", "Ir para Comercial", ":material/handshake:"),
        (sc2, "Recebimento de Compras", "Confira pedidos abertos e recebimentos.", "views/compras_requisicoes.py", "Ir para Compras", ":material/shopping_cart:"),
        (sc3, "Controladoria Financeira", "Liquide títulos e acompanhe o caixa.", "views/financeiro.py", "Ir para Financeiro", ":material/account_balance_wallet:"),
    ]

for col, title_s, desc_s, target_page, link_label, icon_s in shortcuts:
    with col:
        with st.container(border=True):
            st.markdown(f"**{title_s}**")
            st.caption(desc_s)
            st.page_link(target_page, label=link_label, icon=icon_s)

# ------------------------------------------------------------------------------
# 4. REQUISIÇÕES PENDENTES DE ANÁLISE
# ------------------------------------------------------------------------------
st.write("")
section_label("Requisições pendentes de análise")
if not requisicoes_pendentes:
    empty_state(
        "Nenhuma requisição pendente",
        "Todas as solicitações de material no contexto selecionado foram tratadas.",
        eyebrow="Suprimentos",
    )
else:
    rows = [
        {
            "ID": f"#{req['id']}",
            "Obra": req.get("obra_nome") or f"Obra #{req.get('obra_id')}",
            "Etapa": req.get("etapa_nome") or f"Etapa #{req.get('etapa_id')}",
            "Insumo": req.get("insumo_nome") or f"Insumo #{req.get('insumo_id')}",
            "Quantidade": fmt_qty(req.get("quantidade_solicitada"), req.get("unidade_medida", "")),
            "Situação Preventiva": "Alerta de excesso" if req.get("alerta_estouro") else "Dentro do previsto",
            "Data": fmt_date(req.get("created_at")),
        }
        for req in requisicoes_pendentes[:10]
    ]
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
    if len(requisicoes_pendentes) > 10:
        st.caption(f"Exibindo as 10 mais recentes de {len(requisicoes_pendentes)} requisições pendentes.")
