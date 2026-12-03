"""F2 — Comercial, Contratos e Medições."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pandas as pd
import streamlit as st

from config.auth import require_roles
from services import cadastros_service, comercial_service
from services.exceptions import CanteraError
from ui.helpers import (
    empty_state,
    fmt_brl,
    fmt_date,
    fmt_pct,
    map_status_variant,
    page_header,
    render_badge,
    run_action,
)

actor = require_roles("ENGENHEIRO_ADMIN", "FINANCEIRO", render_sidebar=False)
is_admin = actor["perfil"] == "ENGENHEIRO_ADMIN"

page_header(
    "Comercial & Medições",
    "Gerencie contratos de obras, aprovações comerciais, medições de venda e faturamento.",
)

tab_contratos, tab_medicoes = st.tabs(["📑 Orçamentos & Contratos", "📊 Medições & Faturamento"])

# ==============================================================================
# ABA 1: ORÇAMENTOS & CONTRATOS
# ==============================================================================
with tab_contratos:
    col_f1, _ = st.columns([2, 3])
    with col_f1:
        status_opts = ["TODOS", "ORCAMENTO", "EM_ANDAMENTO", "ATIVA", "PAUSADA", "CONCLUIDA", "CANCELADA"]
        status_sel = st.selectbox("Filtrar por status da obra", options=status_opts, key="f2_contrato_status")

    try:
        contratos = comercial_service.listar_contratos_obras(
            status_filtro=None if status_sel == "TODOS" else status_sel,
            actor=actor,
        )
    except CanteraError as exc:
        st.error(str(exc))
        contratos = []

    if not contratos:
        empty_state(
            "Nenhum contrato encontrado",
            "Cadastre uma obra em Cadastros & Planejamento ou ajuste o filtro de status.",
            icon="📑",
        )
    else:
        df_contratos = pd.DataFrame(
            [
                {
                    "ID": c["id"],
                    "Obra": c["nome"],
                    "Cliente": c.get("cliente_nome") or f"#{c.get('cliente_id')}",
                    "Status": c["status"],
                    "Valor Contrato": float(c.get("valor_contrato") or 0),
                    "Início": fmt_date(c.get("data_inicio")),
                    "Prev. Fim": fmt_date(c.get("data_previsao_fim")),
                }
                for c in contratos
            ]
        )
        st.dataframe(
            df_contratos,
            use_container_width=True,
            hide_index=True,
            column_config={
                "ID": st.column_config.NumberColumn("ID", width="small"),
                "Valor Contrato": st.column_config.NumberColumn("Valor Contrato", format="R$ %.2f"),
            },
        )

        if is_admin:
            st.divider()
            st.subheader("Ações Comerciais na Obra")
            obra_map = {f"#{c['id']} — {c['nome']} ({c['status']})": c for c in contratos}
            obra_label = st.selectbox("Selecione a Obra", options=list(obra_map.keys()), key="f2_obra_acao")
            obra_sel = obra_map[obra_label]

            c_act1, c_act2 = st.columns(2)
            with c_act1:
                if obra_sel["status"] == "ORCAMENTO":
                    with st.form("form_aprovar_orcamento"):
                        st.markdown("**Aprovar Orçamento Comercial (ORCAMENTO → EM_ANDAMENTO)**")
                        val_cont = st.number_input(
                            "Valor do Contrato (R$) *",
                            min_value=0.01,
                            value=max(float(obra_sel.get("valor_contrato") or 1000.0), 0.01),
                            step=1000.0,
                            format="%.2f",
                        )
                        dt_ini = st.date_input("Data de Início *", value=date.today())
                        dt_fim = st.date_input("Previsão de Término", value=date.today())
                        if st.form_submit_button("Aprovar Orçamento", type="primary"):
                            run_action(
                                comercial_service.aprovar_orcamento_obra,
                                "Orçamento comercial aprovado!",
                                obra_id=obra_sel["id"],
                                valor_contrato=Decimal(str(val_cont)),
                                data_inicio=dt_ini,
                                data_previsao_fim=dt_fim,
                                actor=actor,
                            )
                else:
                    st.info(f"Obra está em `{obra_sel['status']}` (aprovação de orçamento disponível apenas para `ORCAMENTO`).")

            with c_act2:
                with st.form("form_status_obra"):
                    st.markdown("**Alterar Status da Obra**")
                    novo_status = st.selectbox(
                        "Novo Status",
                        options=["EM_ANDAMENTO", "ATIVA", "PAUSADA", "CONCLUIDA", "CANCELADA"],
                    )
                    if st.form_submit_button("Atualizar Status"):
                        run_action(
                            comercial_service.alterar_status_obra,
                            f"Status da obra atualizado para {novo_status}.",
                            obra_id=obra_sel["id"],
                            novo_status=novo_status,
                            actor=actor,
                        )

# ==============================================================================
# ABA 2: MEDIÇÕES & FATURAMENTO
# ==============================================================================
with tab_medicoes:
    try:
        todas_obras = cadastros_service.listar_obras(actor=actor)
    except CanteraError as exc:
        st.error(str(exc))
        todas_obras = []

    if not todas_obras:
        empty_state("Nenhuma obra cadastrada", "Cadastre uma obra antes de lançar medições.", icon="📊")
        st.stop()

    obra_med_map = {f"#{o['id']} — {o['nome']} ({o['status']})": o for o in todas_obras}
    col_m1, col_m2 = st.columns([3, 2])
    with col_m1:
        obra_med_label = st.selectbox("Obra", options=list(obra_med_map.keys()), key="f2_med_obra")
    with col_m2:
        med_status_sel = st.selectbox(
            "Status da Medição",
            options=["TODAS", "RASCUNHO", "APROVADA", "FATURADA", "CANCELADA"],
            key="f2_med_status",
        )

    obra_med = obra_med_map[obra_med_label]

    try:
        resumo_fat = comercial_service.obter_resumo_faturamento_obra(obra_med["id"], actor=actor)
        medicoes = comercial_service.listar_medicoes(
            obra_id=obra_med["id"],
            status=None if med_status_sel == "TODAS" else med_status_sel,
            actor=actor,
        )
    except CanteraError as exc:
        st.error(str(exc))
        st.stop()

    # KPIs de Faturamento da Obra
    k1, k2, k3, k4 = st.columns(4)
    with k1:
        with st.container(border=True):
            st.metric("Valor do Contrato", fmt_brl(resumo_fat.get("valor_contrato")))
    with k2:
        with st.container(border=True):
            st.metric("Percentual Medido", fmt_pct(resumo_fat.get("percentual_medido_acumulado")))
    with k3:
        with st.container(border=True):
            st.metric("Total Faturado", fmt_brl(resumo_fat.get("valor_faturado")))
    with k4:
        with st.container(border=True):
            st.metric("Saldo Contratual", fmt_brl(resumo_fat.get("saldo_contratual")))

    if is_admin:
        with st.expander("➕ Nova Medição (Rascunho)", expanded=False):
            with st.form("form_nova_medicao", clear_on_submit=True):
                mc1, mc2 = st.columns(2)
                with mc1:
                    desc_med = st.text_input("Descrição da Medição *", placeholder="Ex.: Medição #01 — Fundação e Estrutura")
                    pct_med = st.number_input("Percentual Medido (%) *", min_value=0.01, max_value=100.0, step=5.0, format="%.2f")
                with mc2:
                    dt_med = st.date_input("Data da Medição *", value=date.today())
                    dt_venc = st.date_input("Data de Vencimento *", value=date.today())
                if st.form_submit_button("Criar Medição", type="primary"):
                    run_action(
                        comercial_service.criar_medicao,
                        "Medição criada em RASCUNHO!",
                        obra_id=obra_med["id"],
                        descricao=desc_med,
                        percentual_medido=Decimal(str(pct_med)),
                        data_medicao=dt_med,
                        data_vencimento=dt_venc,
                        actor=actor,
                    )

    @st.dialog("Cancelar Medição")
    def _dialog_cancelar_medicao(med_id: int, desc: str) -> None:
        st.warning(f"Deseja cancelar a medição **#{med_id} — {desc}**?")
        st.caption("Se a medição já estiver FATURADA, a conta a receber pendente vinculada também será cancelada.")
        if st.button("Confirmar Cancelamento", type="primary", use_container_width=True):
            run_action(
                comercial_service.cancelar_medicao,
                f"Medição #{med_id} cancelada.",
                medicao_id=med_id,
                actor=actor,
            )

    if not medicoes:
        empty_state(
            "Nenhuma medição registrada",
            "Crie uma nova medição em rascunho acima para iniciar o faturamento desta obra.",
            icon="📊",
        )
    else:
        for m in medicoes:
            with st.container(border=True):
                hc1, hc2, hc3 = st.columns([4, 2, 1])
                with hc1:
                    st.markdown(f"**Medição #{m['id']} — {m['descricao']}**")
                    st.caption(
                        f"Medição: {fmt_date(m.get('data_medicao'))} • Vencimento: {fmt_date(m.get('data_vencimento'))}"
                    )
                with hc2:
                    st.markdown(f"**{fmt_brl(m.get('valor_medicao'))}** ({fmt_pct(m.get('percentual_medido'))})")
                with hc3:
                    render_badge(m["status"], map_status_variant(m["status"]))

                ac1, ac2, ac3, ac4 = st.columns(4)
                status_m = m["status"]
                with ac1:
                    if is_admin and status_m == "RASCUNHO":
                        if st.button("Aprovar", key=f"f2_apr_{m['id']}", type="primary", use_container_width=True):
                            run_action(
                                comercial_service.aprovar_medicao,
                                f"Medição #{m['id']} aprovada!",
                                medicao_id=m["id"],
                                actor=actor,
                            )
                with ac2:
                    if status_m == "APROVADA":
                        if st.button("Faturar (Gerar Receita)", key=f"f2_fat_{m['id']}", type="primary", use_container_width=True):
                            run_action(
                                comercial_service.faturar_medicao,
                                f"Medição #{m['id']} faturada e lançada no Financeiro!",
                                medicao_id=m["id"],
                                actor=actor,
                            )
                with ac3:
                    if status_m in ("RASCUNHO", "APROVADA", "FATURADA"):
                        if st.button("Cancelar", key=f"f2_can_{m['id']}", use_container_width=True):
                            _dialog_cancelar_medicao(m["id"], m["descricao"])
                with ac4:
                    try:
                        comp_txt = comercial_service.gerar_comprovante_medicao_texto(m["id"], actor=actor)
                        st.download_button(
                            "Comprovante (.txt)",
                            data=comp_txt,
                            file_name=f"comprovante_medicao_{m['id']}.txt",
                            mime="text/plain",
                            key=f"f2_dl_{m['id']}",
                            use_container_width=True,
                        )
                    except CanteraError:
                        pass
