"""Controladoria Financeira, Centro de Custo e Fluxo de Caixa Consolidado."""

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
    clean_msg,
    empty_state,
    fmt_brl,
    fmt_date,
    get_active_obra_id,
    map_status_variant,
    page_header,
    paginate_records,
    num_html,
    render_badge,
    render_html,
    render_density_toggle,
    render_filter_chips,
    render_structured_error,
    resolve_obra_default_index,
    run_action,
    section_label,
)

_TIPO_LABEL = {"TODOS": "Todos", "DESPESA": "A pagar (despesa)", "RECEITA": "A receber (receita)"}

actor = require_roles("ENGENHEIRO_ADMIN", "FINANCEIRO", render_sidebar=False)
active_obra_id = get_active_obra_id()

page_header(
    "Financeiro e controladoria",
    "Controle contas a pagar/receber, resultado por centro de custo e fluxo de caixa consolidado (apenas natureza EXTERNO).",
    breadcrumb="Início / Controladoria / Financeiro",
)

try:
    obras = cadastros_service.listar_obras(actor=actor)
except CanteraError as exc:
    render_structured_error(
        what=clean_msg(exc),
        impact="Não foi possível carregar os centros de custo.",
        action="Verifique suas permissões e tente novamente.",
    )
    st.stop()

tab_contas, tab_cc, tab_fluxo, tab_novo = st.tabs(
    [
        "Contas a pagar e receber",
        "Centro de custo (Obra)",
        "Fluxo consolidado (Empresa)",
        "Novo lançamento manual",
    ]
)

# ==============================================================================
# ABA 1: CONTAS A PAGAR / RECEBER
# ==============================================================================
with tab_contas:
    @st.dialog("Liquidar título financeiro")
    def _dialog_liquidar(lanc: dict) -> None:
        st.markdown(f"**#{lanc['id']} — {lanc.get('descricao')}**")
        st.markdown(f"Valor: **{fmt_brl(lanc.get('valor'))}** ({lanc.get('tipo')})")
        dt_pag = st.date_input("Data do pagamento / recebimento *", value=date.today(), key=f"dlg_liq_dt_{lanc['id']}")
        if st.button("Confirmar liquidação", type="primary", use_container_width=True):
            run_action(
                financeiro_service.liquidar_lancamento,
                f"Título #{lanc['id']} liquidado.",
                lancamento_id=lanc["id"],
                data_pagamento=dt_pag,
                actor=actor,
            )

    @st.dialog("Cancelar lançamento manual")
    def _dialog_cancelar_lanc(lanc_id: int, desc: str) -> None:
        st.warning(f"Confirma o cancelamento irreversível do lançamento #{lanc_id} — {desc}?")
        if st.button("Confirmar cancelamento", type="primary", use_container_width=True):
            run_action(
                financeiro_service.cancelar_lancamento_manual,
                f"Lançamento #{lanc_id} cancelado.",
                lancamento_id=lanc_id,
                actor=actor,
            )

    obra_opts = {"Todas as obras": None} | {f"#{o['id']} — {o['nome']}": int(o["id"]) for o in obras}
    f1, f2, f3, f4, f5 = st.columns([2, 1.2, 1.2, 1.2, 1.1])
    with f1:
        f_obra = st.selectbox(
            "Obra",
            options=list(obra_opts.keys()),
            index=resolve_obra_default_index(obra_opts, active_obra_id),
            key="f6_obra",
        )
    with f2:
        f_tipo = st.selectbox(
            "Tipo",
            options=["TODOS", "DESPESA", "RECEITA"],
            format_func=lambda t: _TIPO_LABEL.get(t, t),
            key="f6_tipo",
        )
    with f3:
        f_nat = st.selectbox("Natureza", options=["TODAS", "EXTERNO", "INTERNO"], key="f6_nat")
    with f4:
        f_status = st.selectbox("Situação", options=["PENDENTE", "TODOS", "LIQUIDADO", "CANCELADO"], key="f6_status")
    with f5:
        st.write("")
        render_density_toggle("f6_density")

    busca_fin = st.text_input(
        "Buscar lançamento",
        placeholder="Buscar por descrição, categoria ou obra",
        key="f6_busca",
    )

    render_filter_chips(
        {
            "Obra": f_obra if obra_opts[f_obra] is not None else "",
            "Tipo": _TIPO_LABEL[f_tipo] if f_tipo != "TODOS" else "",
            "Natureza": f_nat if f_nat != "TODAS" else "",
            "Situação": f_status if f_status != "PENDENTE" else "",
            "Busca": busca_fin.strip(),
        },
        clear_button_key="f6_clear",
        reset_keys=("f6_tipo", "f6_nat", "f6_status", "f6_busca"),
    )

    try:
        lancamentos = financeiro_service.listar_lancamentos(
            obra_id=obra_opts[f_obra],
            tipo=None if f_tipo == "TODOS" else f_tipo,
            natureza=None if f_nat == "TODAS" else f_nat,
            status=None if f_status == "TODOS" else f_status,
            actor=actor,
        )
    except CanteraError as exc:
        st.error(clean_msg(exc))
        lancamentos = []

    if busca_fin.strip():
        termo_fin = busca_fin.strip().lower()
        lancamentos = [
            l
            for l in lancamentos
            if termo_fin in str(l.get("descricao", "")).lower()
            or termo_fin in str(l.get("categoria", "")).lower()
            or termo_fin in str(l.get("obra_nome", "")).lower()
            or termo_fin in str(l.get("id", ""))
        ]

    if not lancamentos:
        empty_state(
            "Nenhum lançamento corresponde aos filtros",
            "Ajuste o filtro de obra, situação ou crie um novo lançamento manual na última aba.",
            eyebrow="Contas",
        )
    else:
        hoje = date.today()
        lancs_page = paginate_records(lancamentos, key="f6_lanc_list", page_size=12)
        for l in lancs_page:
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
                        f"{l.get('tipo')} • {l.get('categoria')} • Obra: {l.get('obra_nome') or 'Corporativo (Sem obra)'} • "
                        f"Vencimento: {fmt_date(dt_venc)}"
                    )
                with c2:
                    render_html(num_html(fmt_brl(l.get("valor"))))
                    render_badge(l.get("natureza", "EXTERNO"), map_status_variant(l.get("natureza")))
                with c3:
                    if vencido:
                        render_badge("VENCIDO", "danger")
                    else:
                        render_badge(l["status"], map_status_variant(l["status"]))

                if l["status"] == "PENDENTE":
                    b1, b2, _ = st.columns([1.4, 1.4, 2.5])
                    with b1:
                        if st.button("Liquidar título", key=f"f6_liq_{l['id']}", type="primary", use_container_width=True):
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
        empty_state(
            "Nenhuma obra cadastrada",
            "Cadastre uma obra em Cadastros e Obras para acompanhar o resultado do centro de custo.",
            eyebrow="Centro de custo",
        )
    else:
        cc_map = {f"#{o['id']} — {o['nome']}": int(o["id"]) for o in obras}
        cc_lbl = st.selectbox(
            "Selecione o centro de custo (Obra)",
            options=list(cc_map.keys()),
            index=resolve_obra_default_index(cc_map, active_obra_id),
            key="f6_cc_obra",
        )
        cc_id = cc_map[cc_lbl]

        try:
            res_obra = financeiro_service.obter_resultado_centro_custo_obra(cc_id, actor=actor)
            resumo_todas = financeiro_service.listar_resumo_todas_obras(actor=actor)
        except CanteraError as exc:
            st.error(clean_msg(exc))
            res_obra, resumo_todas = {}, []

        k1, k2, k3 = st.columns(3)
        with k1:
            with st.container(border=True):
                st.metric("Receitas da obra", fmt_brl(res_obra.get("total_receitas")))
        with k2:
            with st.container(border=True):
                st.metric("Despesas da obra", fmt_brl(res_obra.get("total_despesas")))
        with k3:
            with st.container(border=True):
                st.metric("Resultado líquido (Obra)", fmt_brl(res_obra.get("resultado_liquido")))

        if resumo_todas:
            st.write("")
            section_label("Comparativo entre centros de custo")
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
        "Segregação contábil estrita: transferências internas (natureza INTERNO) "
        "têm efeito líquido zero e não entram no fluxo de caixa consolidado da empresa."
    )
    regime = st.radio("Regime de visualização", options=["COMPETENCIA", "CAIXA"], horizontal=True)

    try:
        fluxo = financeiro_service.obter_fluxo_caixa_consolidado(actor=actor)
        mensal = financeiro_service.listar_fluxo_mensal_consolidado(regime=regime, actor=actor)
    except CanteraError as exc:
        st.error(clean_msg(exc))
        fluxo, mensal = {}, []

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        with st.container(border=True):
            st.metric("Entradas realizadas", fmt_brl(fluxo.get("entradas_realizadas")))
    with c2:
        with st.container(border=True):
            st.metric("Saídas realizadas", fmt_brl(fluxo.get("saidas_realizadas")))
    with c3:
        with st.container(border=True):
            st.metric("Saldo realizado", fmt_brl(fluxo.get("saldo_realizado")))
    with c4:
        with st.container(border=True):
            st.metric("Saldo projetado", fmt_brl(fluxo.get("saldo_projetado")))

    if not mensal:
        empty_state(
            "Sem movimentação externa no fluxo mensal",
            "Liquide títulos ou crie lançamentos externos para visualizar a série mensal.",
            eyebrow="Fluxo consolidado",
        )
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
            title=f"Fluxo mensal consolidado ({regime})",
            color_discrete_map={"Entradas": "#287A52", "Saídas": "#B53A3A"},
        )
        fig.update_layout(
            plot_bgcolor="#FFFFFF",
            paper_bgcolor="#FFFFFF",
            font=dict(family="Inter", color="#637080"),
            margin=dict(t=40, b=20, l=20, r=20),
            legend_title_text="",
        )
        fig.update_yaxes(gridcolor="#DCE2E8", tickprefix="R$ ")
        st.plotly_chart(fig, use_container_width=True)

# ==============================================================================
# ABA 4: NOVO LANÇAMENTO MANUAL
# ==============================================================================
with tab_novo:
    with st.form("form_lancamento_manual", clear_on_submit=True):
        obra_lanc_opts = {"Corporativo (Sem obra)": None} | {f"#{o['id']} — {o['nome']}": int(o["id"]) for o in obras}
        lc1, lc2, lc3 = st.columns(3)
        with lc1:
            l_obra = st.selectbox(
                "Centro de custo",
                options=list(obra_lanc_opts.keys()),
                index=resolve_obra_default_index(obra_lanc_opts, active_obra_id),
            )
            l_tipo = st.selectbox(
                "Tipo *",
                options=["DESPESA", "RECEITA"],
                format_func=lambda t: _TIPO_LABEL.get(t, t),
            )
            l_cat = st.selectbox(
                "Categoria *",
                options=["DESPESA_ADMIN", "COMPRA_MATERIAL", "MAO_DE_OBRA", "MEDICAO_CLIENTE", "OUTROS"],
            )
        with lc2:
            l_desc = st.text_input("Descrição *")
            l_val = st.number_input("Valor (R$) *", min_value=0.01, value=100.0, step=50.0, format="%.2f")
        with lc3:
            l_comp = st.date_input("Data de competência *", value=date.today())
            l_venc = st.date_input("Data de vencimento *", value=date.today())
            l_liq = st.checkbox("Liquidar imediatamente?", value=False)
            l_pag = st.date_input("Data de pagamento (se liquidado)", value=date.today())

        if st.form_submit_button("Criar lançamento financeiro", type="primary"):
            run_action(
                financeiro_service.criar_lancamento_manual,
                "Lançamento financeiro criado com sucesso.",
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
