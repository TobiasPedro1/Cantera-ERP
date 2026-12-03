"""F6 — Controladoria Financeira, Centro de Custo e Fluxo de Caixa Consolidado."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pandas as pd
import plotly.express as px
import streamlit as st

from config.auth import require_roles
from services import cadastros_service, financeiro_service
from services.exceptions import CanteraError
from ui.helpers import (
    empty_state,
    fmt_brl,
    fmt_date,
    map_status_variant,
    page_header,
    render_badge,
    run_action,
)

actor = require_roles("ENGENHEIRO_ADMIN", "FINANCEIRO", render_sidebar=False)

page_header(
    "Financeiro & Controladoria",
    "Contas a pagar/receber, resultado por centro de custo (obra) e fluxo de caixa consolidado (apenas natureza EXTERNO).",
)

try:
    obras = cadastros_service.listar_obras(actor=actor)
except CanteraError as exc:
    st.error(str(exc))
    st.stop()

tab_contas, tab_cc, tab_fluxo, tab_novo = st.tabs(
    [
        "💳 Contas a Pagar / Receber",
        "🏗️ Centro de Custo (Obra)",
        "📈 Fluxo Consolidado (Empresa)",
        "➕ Novo Lançamento Manual",
    ]
)

# ==============================================================================
# ABA 1: CONTAS A PAGAR / RECEBER
# ==============================================================================
with tab_contas:
    @st.dialog("Liquidar Título Financeiro")
    def _dialog_liquidar(lanc: dict) -> None:
        st.markdown(f"**#{lanc['id']} — {lanc.get('descricao')}**")
        st.markdown(f"Valor: **{fmt_brl(lanc.get('valor'))}** ({lanc.get('tipo')})")
        dt_pag = st.date_input("Data do Pagamento / Recebimento *", value=date.today(), key=f"dlg_liq_dt_{lanc['id']}")
        if st.button("Confirmar Liquidação", type="primary", use_container_width=True):
            run_action(
                financeiro_service.liquidar_lancamento,
                f"Título #{lanc['id']} liquidado!",
                lancamento_id=lanc["id"],
                data_pagamento=dt_pag,
                actor=actor,
            )

    @st.dialog("Cancelar Lançamento Manual")
    def _dialog_cancelar_lanc(lanc_id: int, desc: str) -> None:
        st.warning(f"Confirma o cancelamento do lançamento **#{lanc_id} — {desc}**?")
        if st.button("Confirmar Cancelamento", type="primary", use_container_width=True):
            run_action(
                financeiro_service.cancelar_lancamento_manual,
                f"Lançamento #{lanc_id} cancelado.",
                lancamento_id=lanc_id,
                actor=actor,
            )

    f1, f2, f3, f4 = st.columns(4)
    obra_opts = {"TODAS": None} | {f"#{o['id']} — {o['nome']}": o["id"] for o in obras}
    with f1:
        f_obra = st.selectbox("Obra", options=list(obra_opts.keys()), key="f6_obra")
    with f2:
        f_tipo = st.selectbox("Tipo", options=["TODOS", "PAGAR", "RECEBER"], key="f6_tipo")
    with f3:
        f_nat = st.selectbox("Natureza", options=["TODAS", "EXTERNO", "INTERNO"], key="f6_nat")
    with f4:
        f_status = st.selectbox("Status", options=["PENDENTE", "TODOS", "PAGO", "CANCELADO"], key="f6_status")

    try:
        lancamentos = financeiro_service.listar_lancamentos(
            obra_id=obra_opts[f_obra],
            tipo=None if f_tipo == "TODOS" else f_tipo,
            natureza=None if f_nat == "TODAS" else f_nat,
            status=None if f_status == "TODOS" else f_status,
            actor=actor,
        )
    except CanteraError as exc:
        st.error(str(exc))
        lancamentos = []

    if not lancamentos:
        empty_state(
            "Nenhum lançamento encontrado",
            "Ajuste os filtros ou crie um novo lançamento manual.",
            icon="💳",
        )
    else:
        hoje = date.today()
        for l in lancamentos:
            dt_venc_raw = l.get("data_vencimento")
            if isinstance(dt_venc_raw, str):
                try:
                    dt_venc = date.fromisoformat(dt_venc_raw[:10])
                except ValueError:
                    dt_venc = hoje
            elif isinstance(dt_venc_raw, date):
                dt_venc = dt_venc_raw
            else:
                dt_venc = hoje

            vencido = l["status"] == "PENDENTE" and dt_venc < hoje
            with st.container(border=True):
                c1, c2, c3 = st.columns([4, 2, 1.8])
                with c1:
                    st.markdown(f"**#{l['id']} • {l.get('descricao')}**")
                    st.caption(
                        f"{l.get('tipo')} • {l.get('categoria')} • Obra: {l.get('obra_nome') or 'Corporativo (Sem Obra)'} • "
                        f"Vencimento: {fmt_date(dt_venc)}"
                    )
                with c2:
                    st.markdown(f"**{fmt_brl(l.get('valor'))}**")
                    render_badge(l.get("natureza", "EXTERNO"), map_status_variant(l.get("natureza")))
                with c3:
                    if vencido:
                        render_badge("VENCIDO", "danger")
                    else:
                        render_badge(l["status"], map_status_variant(l["status"]))

                if l["status"] == "PENDENTE":
                    b1, b2, _ = st.columns([1.4, 1.4, 2.5])
                    with b1:
                        if st.button("Liquidar", key=f"f6_liq_{l['id']}", type="primary", use_container_width=True):
                            _dialog_liquidar(l)
                    with b2:
                        if not l.get("origem_tabela"):
                            if st.button("Cancelar", key=f"f6_can_{l['id']}", use_container_width=True):
                                _dialog_cancelar_lanc(l["id"], l["descricao"])

# ==============================================================================
# ABA 2: EXTRATO POR CENTRO DE CUSTO (OBRA)
# ==============================================================================
with tab_cc:
    if not obras:
        empty_state("Nenhuma obra cadastrada", "Cadastre uma obra para visualizar seu centro de custo.", icon="🏗️")
    else:
        cc_map = {f"#{o['id']} — {o['nome']}": o["id"] for o in obras}
        cc_lbl = st.selectbox("Selecione o Centro de Custo (Obra)", options=list(cc_map.keys()), key="f6_cc_obra")
        cc_id = cc_map[cc_lbl]

        try:
            res_obra = financeiro_service.obter_resultado_centro_custo_obra(cc_id, actor=actor)
            resumo_todas = financeiro_service.listar_resumo_todas_obras(actor=actor)
        except CanteraError as exc:
            st.error(str(exc))
            res_obra, resumo_todas = {}, []

        k1, k2, k3 = st.columns(3)
        with k1:
            with st.container(border=True):
                st.metric("Receitas da Obra", fmt_brl(res_obra.get("total_receitas")))
        with k2:
            with st.container(border=True):
                st.metric("Despesas da Obra", fmt_brl(res_obra.get("total_despesas")))
        with k3:
            with st.container(border=True):
                st.metric("Resultado Líquido (Obra)", fmt_brl(res_obra.get("resultado_liquido")))

        if resumo_todas:
            st.subheader("Comparativo entre Centros de Custo")
            df_cc = pd.DataFrame(
                [
                    {
                        "Obra": r.get("obra_nome") or f"Obra #{r.get('obra_id')}",
                        "Receitas": float(r.get("total_receitas") or 0),
                        "Despesas": float(r.get("total_despesas") or 0),
                        "Resultado": float(r.get("resultado_liquido") or 0),
                    }
                    for r in resumo_todas
                ]
            )
            st.dataframe(
                df_cc,
                use_container_width=True,
                hide_index=True,
                column_config={
                    "Receitas": st.column_config.NumberColumn("Receitas", format="R$ %.2f"),
                    "Despesas": st.column_config.NumberColumn("Despesas", format="R$ %.2f"),
                    "Resultado": st.column_config.NumberColumn("Resultado", format="R$ %.2f"),
                },
            )

# ==============================================================================
# ABA 3: FLUXO DE CAIXA CONSOLIDADO (EMPRESA - APENAS EXTERNO)
# ==============================================================================
with tab_fluxo:
    st.info(
        "Segregação Contábil Estrita (RN16): Transferências internas (`natureza = 'INTERNO'`) "
        "têm efeito líquido zero e **não** entram no Fluxo de Caixa Consolidado da empresa."
    )
    regime = st.radio("Regime de Visualização", options=["COMPETENCIA", "CAIXA"], horizontal=True)

    try:
        fluxo = financeiro_service.obter_fluxo_caixa_consolidado(actor=actor)
        mensal = financeiro_service.listar_fluxo_mensal_consolidado(regime=regime, actor=actor)
    except CanteraError as exc:
        st.error(str(exc))
        fluxo, mensal = {}, []

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        with st.container(border=True):
            st.metric("Entradas Realizadas", fmt_brl(fluxo.get("entradas_realizadas")))
    with c2:
        with st.container(border=True):
            st.metric("Saídas Realizadas", fmt_brl(fluxo.get("saidas_realizadas")))
    with c3:
        with st.container(border=True):
            st.metric("Saldo Realizado", fmt_brl(fluxo.get("saldo_realizado")))
    with c4:
        with st.container(border=True):
            st.metric("Saldo Projetado", fmt_brl(fluxo.get("saldo_projetado")))

    if not mensal:
        empty_state("Sem movimentação externa para o gráfico mensal", "Liquide ou crie lançamentos externos.", icon="📈")
    else:
        df_m = pd.DataFrame(
            [
                {
                    "Mês": str(m.get("mes") or m.get("competencia")),
                    "Entradas": float(m.get("entradas") or 0),
                    "Saídas": float(m.get("saidas") or 0),
                    "Saldo": float(m.get("saldo") or 0),
                }
                for m in mensal
            ]
        )
        fig = px.bar(
            df_m,
            x="Mês",
            y=["Entradas", "Saídas"],
            barmode="group",
            title=f"Fluxo Mensal Consolidado ({regime})",
            color_discrete_map={"Entradas": "#16A34A", "Saídas": "#DC2626"},
        )
        fig.update_layout(plot_bgcolor="#FFFFFF", paper_bgcolor="#FFFFFF", margin=dict(t=40, b=20, l=20, r=20))
        st.plotly_chart(fig, use_container_width=True)

# ==============================================================================
# ABA 4: NOVO LANÇAMENTO MANUAL
# ==============================================================================
with tab_novo:
    with st.form("form_lancamento_manual", clear_on_submit=True):
        obra_lanc_opts = {"Corporativo (Sem Obra)": None} | {f"#{o['id']} — {o['nome']}": o["id"] for o in obras}
        lc1, lc2, lc3 = st.columns(3)
        with lc1:
            l_obra = st.selectbox("Centro de Custo", options=list(obra_lanc_opts.keys()))
            l_tipo = st.selectbox("Tipo *", options=["PAGAR", "RECEBER"])
            l_cat = st.selectbox(
                "Categoria *",
                options=["DESPESA_ADMIN", "COMPRA_MATERIAL", "MAO_DE_OBRA", "MEDICAO_RECEITA", "OUTROS"],
            )
        with lc2:
            l_desc = st.text_input("Descrição *")
            l_val = st.number_input("Valor (R$) *", min_value=0.01, value=100.0, step=50.0, format="%.2f")
        with lc3:
            l_comp = st.date_input("Data de Competência *", value=date.today())
            l_venc = st.date_input("Data de Vencimento *", value=date.today())
            l_liq = st.checkbox("Liquidar imediatamente?", value=False)
            l_pag = st.date_input("Data de Pagamento (se liquidado)", value=date.today())

        if st.form_submit_button("Salvar Lançamento Manual", type="primary"):
            run_action(
                financeiro_service.criar_lancamento_manual,
                "Lançamento financeiro criado com sucesso!",
                obra_id=obra_lanc_opts[l_obra],
                tipo=l_tipo,
                categoria=l_cat,
                descricao=l_desc,
                valor=Decimal(str(l_val)),
                data_competencia=l_comp,
                data_vencimento=l_venc,
                actor=actor,
                liquidar_agora=l_liq,
                data_pagamento=l_pag if l_liq else None,
            )
