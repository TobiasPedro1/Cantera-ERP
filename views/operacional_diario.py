"""F5 — Diário Operacional de Obra (Consumo, Avanço Físico e Mão de Obra)."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pandas as pd
import streamlit as st

from config.auth import require_roles
from services import cadastros_service, operacional_service
from services.exceptions import CanteraError
from ui.helpers import (
    empty_state,
    fmt_brl,
    fmt_date,
    fmt_pct,
    fmt_qty,
    page_header,
    run_action,
)

actor = require_roles("ENGENHEIRO_ADMIN", "ENCARREGADO", render_sidebar=False)

page_header(
    "Diário Operacional de Obra",
    "Registre consumo de materiais em campo, evolução física por etapa (RN12) e apontamento de diárias (RN13).",
)

try:
    obras = cadastros_service.listar_obras(actor=actor)
    insumos = cadastros_service.listar_insumos(apenas_ativos=True, actor=actor)
    funcionarios = cadastros_service.listar_funcionarios(apenas_ativos=True, actor=actor)
except CanteraError as exc:
    st.error(str(exc))
    st.stop()

obras_op = [o for o in obras if o.get("status") in ("ATIVA", "EM_ANDAMENTO", "ORCAMENTO")]
if not obras_op:
    empty_state(
        "Nenhuma obra ativa disponível",
        "Cadastre ou ative uma obra em Cadastros & Planejamento para iniciar os apontamentos diários.",
        icon="👷",
    )
    st.stop()

obra_map = {f"#{o['id']} — {o['nome']} ({o['status']})": o for o in obras_op}
obra_lbl = st.selectbox("Obra Ativa Selecionada", options=list(obra_map.keys()), key="f5_obra_ativa")
obra_sel = obra_map[obra_lbl]

try:
    etapas = cadastros_service.listar_etapas_obra(obra_sel["id"], actor=actor)
except CanteraError as exc:
    st.error(str(exc))
    etapas = []

if not etapas:
    empty_state(
        "Obra sem etapas cadastradas",
        "Adicione etapas à obra em Cadastros & Planejamento antes de registrar operações de campo.",
        icon="🧱",
    )
    st.stop()

etapa_map = {f"{e['ordem']}. {e['nome']} (#{e['id']})": e for e in etapas}

tab_consumo, tab_avanco, tab_mo = st.tabs(
    ["🧱 Consumo de Materiais", "📈 Avanço Físico (RN12)", "👷 Mão de Obra / Diárias (RN13)"]
)

# ==============================================================================
# ABA 1: CONSUMO DE MATERIAIS
# ==============================================================================
with tab_consumo:
    etapa_cons_lbl = st.selectbox("Etapa para análise e consumo", options=list(etapa_map.keys()), key="f5_cons_etapa")
    etapa_cons = etapa_map[etapa_cons_lbl]

    try:
        comp = operacional_service.obter_comparativo_previsto_consumido(etapa_cons["id"])
        consumos = operacional_service.listar_consumos_etapa(obra_id=obra_sel["id"], etapa_id=etapa_cons["id"])
    except CanteraError as exc:
        st.error(str(exc))
        comp, consumos = [], []

    if insumos:
        with st.expander("➕ Registrar Consumo de Material (Baixa de Estoque)", expanded=True):
            with st.form("form_consumo_material", clear_on_submit=True):
                ins_map = {f"{i['codigo_sku']} — {i['nome']} ({i['unidade_medida']})": i["id"] for i in insumos}
                cc1, cc2 = st.columns([2, 1])
                with cc1:
                    ins_lbl = st.selectbox("Insumo *", options=list(ins_map.keys()))
                with cc2:
                    qtd_cons = st.number_input("Quantidade Consumida *", min_value=0.001, value=1.0, step=1.0, format="%.3f")
                obs_cons = st.text_input("Observação de Campo")
                if st.form_submit_button("Registrar Consumo", type="primary"):
                    run_action(
                        operacional_service.registrar_consumo_material,
                        "Consumo registrado e estoque atualizado!",
                        obra_id=obra_sel["id"],
                        etapa_id=etapa_cons["id"],
                        insumo_id=ins_map[ins_lbl],
                        quantidade=Decimal(str(qtd_cons)),
                        observacao=obs_cons or None,
                        actor=actor,
                    )

    st.subheader("Comparativo Previsto vs. Consumido")
    if not comp:
        empty_state(
            "Sem previsão ou consumo nesta etapa",
            "Associe insumos previstos à etapa ou registre o primeiro consumo acima.",
            icon="📐",
        )
    else:
        df_comp = pd.DataFrame(
            [
                {
                    "Insumo": c.get("insumo_nome") or f"#{c.get('insumo_id')}",
                    "Unidade": c.get("unidade_medida") or "",
                    "Previsto": fmt_qty(c.get("quantidade_prevista")),
                    "Consumido": fmt_qty(c.get("quantidade_consumida")),
                    "Saldo Restante": fmt_qty(c.get("saldo_restante")),
                }
                for c in comp
            ]
        )
        st.dataframe(df_comp, use_container_width=True, hide_index=True)

    if consumos:
        st.subheader("Histórico de Consumos da Etapa")
        df_hist_c = pd.DataFrame(
            [
                {
                    "Data": fmt_date(c.get("created_at")),
                    "Insumo": c.get("insumo_nome") or f"#{c.get('insumo_id')}",
                    "Quantidade": fmt_qty(c.get("quantidade"), c.get("unidade_medida", "")),
                    "Observação": c.get("observacao") or "—",
                }
                for c in consumos
            ]
        )
        st.dataframe(df_hist_c, use_container_width=True, hide_index=True)

# ==============================================================================
# ABA 2: AVANÇO FÍSICO (RN12)
# ==============================================================================
with tab_avanco:
    st.subheader("Progresso Atual das Etapas")
    for e in etapas:
        pct = float(e.get("percentual_concluido") or 0)
        with st.container(border=True):
            pc1, pc2 = st.columns([3, 1])
            with pc1:
                st.markdown(f"**{e['ordem']}. {e['nome']}**")
                st.progress(min(max(pct / 100.0, 0.0), 1.0))
            with pc2:
                st.metric("Avanço", fmt_pct(pct))

    st.subheader("Atualizar Avanço Físico")
    with st.form("form_avanco_etapa"):
        av_etapa_lbl = st.selectbox("Etapa *", options=list(etapa_map.keys()), key="f5_av_etapa")
        av_etapa = etapa_map[av_etapa_lbl]
        ac1, ac2 = st.columns([1, 2])
        with ac1:
            novo_pct = st.number_input(
                "Novo Percentual (%) *",
                min_value=0.0,
                max_value=100.0,
                value=float(av_etapa.get("percentual_concluido") or 0),
                step=5.0,
                format="%.2f",
            )
        with ac2:
            obs_av = st.text_input(
                "Observação / Justificativa",
                placeholder="Obrigatória (mín. 5 caracteres) em caso de redução do percentual.",
            )
        if st.form_submit_button("Salvar Avanço Físico", type="primary"):
            run_action(
                operacional_service.atualizar_avanco_etapa,
                "Avanço físico atualizado!",
                etapa_id=av_etapa["id"],
                percentual_novo=Decimal(str(novo_pct)),
                observacao=obs_av or None,
                actor=actor,
            )

    try:
        hist_av = operacional_service.listar_historico_avanco(obra_id=obra_sel["id"])
    except CanteraError as exc:
        st.error(str(exc))
        hist_av = []

    if hist_av:
        st.subheader("Histórico Imutável de Avanço")
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Data": fmt_date(h.get("created_at")),
                        "Etapa": h.get("etapa_nome") or f"#{h.get('etapa_id')}",
                        "Anterior": fmt_pct(h.get("percentual_anterior")),
                        "Novo": fmt_pct(h.get("percentual_novo")),
                        "Observação": h.get("observacao") or "—",
                    }
                    for h in hist_av
                ]
            ),
            use_container_width=True,
            hide_index=True,
        )

# ==============================================================================
# ABA 3: MÃO DE OBRA / DIÁRIAS (RN13)
# ==============================================================================
with tab_mo:
    try:
        resumo_mo = operacional_service.obter_resumo_mao_obra_obra(obra_sel["id"])
    except CanteraError as exc:
        st.error(str(exc))
        resumo_mo = {}

    k1, k2 = st.columns(2)
    with k1:
        with st.container(border=True):
            st.metric("Total de Diárias Apontadas", fmt_qty(resumo_mo.get("total_diarias"), "diárias"))
    with k2:
        with st.container(border=True):
            st.metric("Custo Acumulado de Mão de Obra", fmt_brl(resumo_mo.get("custo_total_mao_obra")))

    if not funcionarios:
        empty_state(
            "Nenhum funcionário ativo cadastrado",
            "Cadastre funcionários em Cadastros & Planejamento para lançar diárias.",
            icon="👷",
        )
    else:
        with st.expander("➕ Apontar Diária de Mão de Obra", expanded=True):
            with st.form("form_apontamento_mo", clear_on_submit=True):
                func_map = {
                    f"{f['nome']} ({f['funcao']} — {fmt_brl(f['valor_diaria_atual'])}/dia)": f["id"]
                    for f in funcionarios
                }
                mc1, mc2, mc3 = st.columns(3)
                with mc1:
                    mo_etapa_lbl = st.selectbox("Etapa *", options=list(etapa_map.keys()))
                    mo_func_lbl = st.selectbox("Funcionário *", options=list(func_map.keys()))
                with mc2:
                    mo_dt = st.date_input("Data do Trabalho *", value=date.today())
                    mo_qtd = st.number_input("Qtd. Diárias *", min_value=0.25, max_value=2.0, value=1.0, step=0.5, format="%.2f")
                with mc3:
                    mo_venc = st.date_input("Vencimento (Contas a Pagar)", value=date.today())
                    mo_obs = st.text_input("Observação")
                if st.form_submit_button("Registrar Apontamento", type="primary"):
                    run_action(
                        operacional_service.registrar_apontamento_mao_obra,
                        "Apontamento registrado e Conta a Pagar gerada!",
                        obra_id=obra_sel["id"],
                        etapa_id=etapa_map[mo_etapa_lbl]["id"],
                        funcionario_id=func_map[mo_func_lbl],
                        data_trabalho=mo_dt,
                        qtd_diarias=Decimal(str(mo_qtd)),
                        actor=actor,
                        data_vencimento=mo_venc,
                        observacao=mo_obs or None,
                    )

    try:
        apontamentos = operacional_service.listar_apontamentos_mao_obra(
            obra_id=obra_sel["id"],
            data_inicio=date.today() - timedelta(days=30),
            data_fim=date.today(),
        )
    except CanteraError as exc:
        st.error(str(exc))
        apontamentos = []

    if not apontamentos:
        empty_state(
            "Nenhum apontamento nos últimos 30 dias",
            "Registre a primeira diária de mão de obra acima.",
            icon="📋",
        )
    else:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Data": fmt_date(a.get("data_trabalho")),
                        "Funcionário": a.get("funcionario_nome") or f"#{a.get('funcionario_id')}",
                        "Etapa": a.get("etapa_nome") or f"#{a.get('etapa_id')}",
                        "Diárias": float(a.get("qtd_diarias") or 0),
                        "Valor Diária": float(a.get("valor_diaria_snapshot") or 0),
                        "Valor Total": float(a.get("valor_total") or 0),
                    }
                    for a in apontamentos
                ]
            ),
            use_container_width=True,
            hide_index=True,
            column_config={
                "Valor Diária": st.column_config.NumberColumn("Valor Diária", format="R$ %.2f"),
                "Valor Total": st.column_config.NumberColumn("Valor Total", format="R$ %.2f"),
            },
        )
