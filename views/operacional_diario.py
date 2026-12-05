"""Diário Operacional de Obra — Consumo, Avanço Físico e Mão de Obra."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pandas as pd
import streamlit as st

from config.auth import require_roles
from services import cadastros_service, operacional_service
from services.exceptions import CanteraError
from ui.helpers import (
    clean_msg,
    empty_state,
    fmt_brl,
    fmt_date,
    fmt_pct,
    fmt_qty,
    get_active_obra_id,
    page_header,
    render_structured_error,
    resolve_obra_default_index,
    run_action,
    section_label,
)

actor = require_roles("ENGENHEIRO_ADMIN", "ENCARREGADO", render_sidebar=False)
active_obra_id = get_active_obra_id()

page_header(
    "Diário operacional",
    "Registre consumo de materiais em campo, avanço físico por etapa e apontamento de diárias.",
    breadcrumb="Início / Operação / Diário operacional",
)

try:
    obras = cadastros_service.listar_obras(actor=actor)
    insumos = cadastros_service.listar_insumos(apenas_ativos=True, actor=actor)
    funcionarios = cadastros_service.listar_funcionarios(apenas_ativos=True, actor=actor)
except CanteraError as exc:
    render_structured_error(
        what=clean_msg(exc),
        impact="Não foi possível carregar os dados operacionais.",
        action="Verifique suas permissões ou tente novamente.",
    )
    st.stop()

obras_op = [o for o in obras if o.get("status") in ("ATIVA", "EM_ANDAMENTO", "ORCAMENTO")]
if not obras_op:
    empty_state(
        "Nenhuma obra ativa disponível",
        "Cadastre ou ative uma obra em Cadastros e Obras para iniciar os apontamentos diários.",
        eyebrow="Operação de campo",
    )
    st.stop()

obra_map = {f"#{o['id']} — {o['nome']} ({o['status']})": o for o in obras_op}
obra_id_map = {lbl: int(o["id"]) for lbl, o in obra_map.items()}
obra_lbl = st.selectbox(
    "Obra ativa para apontamento",
    options=list(obra_map.keys()),
    index=resolve_obra_default_index(obra_id_map, active_obra_id),
    key="f5_obra_ativa",
)
obra_sel = obra_map[obra_lbl]

try:
    etapas = cadastros_service.listar_etapas_obra(obra_sel["id"], actor=actor)
except CanteraError as exc:
    st.error(clean_msg(exc))
    etapas = []

if not etapas:
    empty_state(
        "Obra sem etapas cadastradas",
        "Adicione etapas à obra em Cadastros e Obras antes de registrar operações de campo.",
        eyebrow="Planejamento necessário",
    )
    st.stop()

etapa_map = {f"{e['ordem']}. {e['nome']} (#{e['id']})": e for e in etapas}

tab_consumo, tab_avanco, tab_mo = st.tabs(
    ["Consumo de materiais", "Avanço físico", "Mão de obra e diárias"]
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
        st.error(clean_msg(exc))
        comp, consumos = [], []

    if insumos:
        with st.expander("Registrar consumo de material (baixa de estoque)", expanded=True):
            with st.form("form_consumo_material", clear_on_submit=True):
                ins_map = {f"{i['codigo_sku']} — {i['nome']} ({i['unidade_medida']})": i["id"] for i in insumos}
                cc1, cc2 = st.columns([2, 1])
                with cc1:
                    ins_lbl = st.selectbox("Insumo *", options=list(ins_map.keys()))
                with cc2:
                    qtd_cons = st.number_input("Quantidade consumida *", min_value=0.001, value=1.0, step=1.0, format="%.3f")
                obs_cons = st.text_input("Observação de campo")
                if st.form_submit_button("Registrar consumo", type="primary"):
                    run_action(
                        operacional_service.registrar_consumo_material,
                        "Consumo registrado e estoque atualizado.",
                        obra_id=obra_sel["id"],
                        etapa_id=etapa_cons["id"],
                        insumo_id=ins_map[ins_lbl],
                        quantidade=Decimal(str(qtd_cons)),
                        observacao=obs_cons or None,
                        actor=actor,
                    )

    section_label("Comparativo previsto vs. consumido")
    if not comp:
        empty_state(
            "Sem previsão ou consumo nesta etapa",
            "Associe insumos previstos à etapa em Cadastros ou registre o primeiro consumo acima.",
            eyebrow="Consumo da etapa",
        )
    else:
        df_comp = pd.DataFrame(
            [
                {
                    "Insumo": c.get("insumo_nome") or f"#{c.get('insumo_id')}",
                    "Unidade": c.get("unidade_medida") or "",
                    "Previsto": float(c.get("quantidade_prevista") or 0),
                    "Consumido": float(c.get("quantidade_consumida") or 0),
                    "Saldo restante": float(c.get("saldo_restante") or 0),
                }
                for c in comp
            ]
        )
        st.dataframe(
            df_comp,
            use_container_width=True,
            hide_index=True,
            column_config={
                "Previsto": st.column_config.NumberColumn("Previsto", format="%.3f"),
                "Consumido": st.column_config.NumberColumn("Consumido", format="%.3f"),
                "Saldo restante": st.column_config.NumberColumn("Saldo restante", format="%.3f"),
            },
        )

    if consumos:
        st.write("")
        section_label("Histórico de consumos da etapa")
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
    section_label("Progresso atual das etapas")
    for e in etapas:
        pct = float(e.get("percentual_concluido") or 0)
        with st.container(border=True):
            pc1, pc2 = st.columns([3, 1])
            with pc1:
                st.markdown(f"**{e['ordem']}. {e['nome']}**")
                st.progress(min(max(pct / 100.0, 0.0), 1.0))
            with pc2:
                st.metric("Avanço", fmt_pct(pct))

    st.write("")
    section_label("Atualizar avanço físico")
    st.caption(
        "Cada atualização fica registrada no histórico e não pode ser alterada. "
        "O novo percentual deve ser diferente do atual; se for menor (regressão), informe a justificativa."
    )
    with st.form("form_avanco_etapa"):
        av_etapa_lbl = st.selectbox("Etapa *", options=list(etapa_map.keys()), key="f5_av_etapa")
        av_etapa = etapa_map[av_etapa_lbl]
        ac1, ac2 = st.columns([1, 2])
        with ac1:
            novo_pct = st.number_input(
                "Novo percentual (%) *",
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
        if st.form_submit_button("Salvar avanço físico", type="primary"):
            run_action(
                operacional_service.atualizar_avanco_etapa,
                "Avanço físico atualizado.",
                etapa_id=av_etapa["id"],
                percentual_novo=Decimal(str(novo_pct)),
                observacao=obs_av or None,
                actor=actor,
            )

    try:
        hist_av = operacional_service.listar_historico_avanco(obra_id=obra_sel["id"])
    except CanteraError as exc:
        st.error(clean_msg(exc))
        hist_av = []

    if hist_av:
        st.write("")
        section_label("Histórico imutável de avanço")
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
    st.caption(
        "Cada funcionário pode ter no máximo 2 diárias por dia. "
        "O apontamento gera automaticamente uma despesa a pagar com o valor da diária vigente."
    )
    try:
        resumo_mo = operacional_service.obter_resumo_mao_obra_obra(obra_sel["id"])
    except CanteraError as exc:
        st.error(clean_msg(exc))
        resumo_mo = {}

    k1, k2 = st.columns(2)
    with k1:
        with st.container(border=True):
            st.metric("Total de diárias apontadas", fmt_qty(resumo_mo.get("total_diarias"), "diárias"))
    with k2:
        with st.container(border=True):
            st.metric("Custo acumulado de mão de obra", fmt_brl(resumo_mo.get("custo_total_mao_obra")))

    if not funcionarios:
        empty_state(
            "Nenhum funcionário ativo cadastrado",
            "Cadastre colaboradores em Cadastros e Obras para registrar apontamentos de diária.",
            eyebrow="Equipe",
        )
    else:
        with st.expander("Apontar diária de mão de obra", expanded=True):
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
                    mo_dt = st.date_input("Data do trabalho *", value=date.today(), format="DD/MM/YYYY")
                    mo_qtd = st.number_input("Qtd. diárias *", min_value=0.25, max_value=2.0, value=1.0, step=0.5, format="%.2f")
                with mc3:
                    mo_venc = st.date_input("Vencimento (Contas a pagar)", value=date.today(), format="DD/MM/YYYY")
                    mo_obs = st.text_input("Observação")
                if st.form_submit_button("Registrar apontamento", type="primary"):
                    run_action(
                        operacional_service.registrar_apontamento_mao_obra,
                        "Apontamento registrado e conta a pagar gerada.",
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
        st.error(clean_msg(exc))
        apontamentos = []

    if not apontamentos:
        empty_state(
            "Nenhum apontamento nos últimos 30 dias",
            "Registre a primeira diária de mão de obra no formulário acima.",
            eyebrow="Diárias",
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
                        "Valor diária": float(a.get("valor_diaria_snapshot") or 0),
                        "Valor total": float(a.get("valor_total") or 0),
                    }
                    for a in apontamentos
                ]
            ),
            use_container_width=True,
            hide_index=True,
            column_config={
                "Valor diária": st.column_config.NumberColumn("Valor diária", format="R$ %.2f"),
                "Valor total": st.column_config.NumberColumn("Valor total", format="R$ %.2f"),
            },
        )
