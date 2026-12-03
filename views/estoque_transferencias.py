"""F4 — Estoque Multi-Obra, Transferências (RN11) e Extrato Imutável."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pandas as pd
import streamlit as st

from config.auth import require_auth
from services import cadastros_service, estoque_service
from services.exceptions import CanteraError
from ui.helpers import (
    empty_state,
    fmt_brl,
    fmt_date,
    fmt_qty,
    map_status_variant,
    page_header,
    render_badge,
    run_action,
)

actor = require_auth(render_sidebar=False)
perfil = actor["perfil"]
is_admin = perfil == "ENGENHEIRO_ADMIN"
can_request_transfer = perfil in ("ENGENHEIRO_ADMIN", "ENCARREGADO")

page_header(
    "Estoque & Transferências",
    "Posição de almoxarifado por centro de custo, realocação entre obras (RN11) e extrato imutável de movimentações.",
)

try:
    obras = cadastros_service.listar_obras(actor=actor)
    insumos = cadastros_service.listar_insumos(apenas_ativos=True, actor=actor)
except CanteraError as exc:
    st.error(str(exc))
    st.stop()

tab_names = ["📦 Posição de Estoque", "🔄 Transferências entre Obras", "📜 Extrato Imutável"]
if is_admin:
    tab_names.append("⚖️ Ajuste de Inventário")

tabs = st.tabs(tab_names)

# ==============================================================================
# ABA 1: POSIÇÃO DE ESTOQUE POR OBRA
# ==============================================================================
with tabs[0]:
    ce1, ce2 = st.columns([3, 1.5])
    obra_opts = {"TODAS AS OBRAS": None} | {f"#{o['id']} — {o['nome']}": o["id"] for o in obras}
    with ce1:
        obra_est_lbl = st.selectbox("Filtrar por Obra", options=list(obra_opts.keys()), key="f4_est_obra")
    with ce2:
        st.write("")
        apenas_saldo = st.checkbox("Apenas com saldo > 0", value=True, key="f4_est_saldo")

    try:
        estoque_rows = estoque_service.listar_estoque_por_obra(
            obra_id=obra_opts[obra_est_lbl],
            apenas_com_saldo=apenas_saldo,
        )
    except CanteraError as exc:
        st.error(str(exc))
        estoque_rows = []

    if not estoque_rows:
        empty_state(
            "Nenhum saldo em estoque encontrado",
            "Receba pedidos de compra ou execute uma transferência para compor o estoque desta obra.",
            icon="📦",
        )
    else:
        valor_total_est = sum(
            Decimal(str(r.get("quantidade_atual") or 0)) * Decimal(str(r.get("custo_medio_unitario") or 0))
            for r in estoque_rows
        )
        k1, k2 = st.columns(2)
        with k1:
            with st.container(border=True):
                st.metric("Itens em Estoque", len(estoque_rows))
        with k2:
            with st.container(border=True):
                st.metric("Valor Imobilizado em Estoque", fmt_brl(valor_total_est))

        df_est = pd.DataFrame(
            [
                {
                    "Obra": r.get("obra_nome") or f"Obra #{r['obra_id']}",
                    "SKU": r.get("codigo_sku") or "—",
                    "Insumo": r.get("insumo_nome") or f"Insumo #{r['insumo_id']}",
                    "Saldo Atual": fmt_qty(r.get("quantidade_atual"), r.get("unidade_medida", "")),
                    "Custo Médio": float(r.get("custo_medio_unitario") or 0),
                    "Valor Total": float(
                        Decimal(str(r.get("quantidade_atual") or 0))
                        * Decimal(str(r.get("custo_medio_unitario") or 0))
                    ),
                }
                for r in estoque_rows
            ]
        )
        st.dataframe(
            df_est,
            use_container_width=True,
            hide_index=True,
            column_config={
                "Custo Médio": st.column_config.NumberColumn("Custo Médio", format="R$ %.2f"),
                "Valor Total": st.column_config.NumberColumn("Valor Total", format="R$ %.2f"),
            },
        )

# ==============================================================================
# ABA 2: TRANSFERÊNCIAS ENTRE OBRAS (RN11)
# ==============================================================================
with tabs[1]:
    if can_request_transfer and len(obras) >= 2 and insumos:
        with st.expander(
            "➕ Nova Transferência Direta" if is_admin else "➕ Solicitar Transferência de Material",
            expanded=False,
        ):
            with st.form("form_transferencia", clear_on_submit=True):
                o_map = {f"#{o['id']} — {o['nome']}": o["id"] for o in obras}
                i_map = {f"{i['codigo_sku']} — {i['nome']} ({i['unidade_medida']})": i["id"] for i in insumos}
                tc1, tc2 = st.columns(2)
                with tc1:
                    orig_lbl = st.selectbox("Obra de Origem *", options=list(o_map.keys()), key="f4_tr_orig")
                    dest_lbl = st.selectbox("Obra de Destino *", options=list(o_map.keys()), key="f4_tr_dest")
                with tc2:
                    ins_tr_lbl = st.selectbox("Insumo *", options=list(i_map.keys()), key="f4_tr_ins")
                    qtd_tr = st.number_input("Quantidade *", min_value=0.001, value=1.0, step=1.0, format="%.3f")
                obs_tr = st.text_input("Observação / Motivo")
                btn_lbl = "Executar Transferência Imediata" if is_admin else "Enviar Solicitação de Transferência"
                if st.form_submit_button(btn_lbl, type="primary"):
                    fn_tr = (
                        estoque_service.executar_transferencia_direta
                        if is_admin
                        else estoque_service.solicitar_transferencia
                    )
                    msg_tr = (
                        "Transferência executada com compensação financeira interna!"
                        if is_admin
                        else "Solicitação de transferência enviada para aprovação!"
                    )
                    run_action(
                        fn_tr,
                        msg_tr,
                        obra_origem_id=o_map[orig_lbl],
                        obra_destino_id=o_map[dest_lbl],
                        insumo_id=i_map[ins_tr_lbl],
                        quantidade=Decimal(str(qtd_tr)),
                        observacao=obs_tr or None,
                        actor=actor,
                    )

    ct1, ct2 = st.columns(2)
    with ct1:
        obra_tr_lbl = st.selectbox("Filtrar por Obra", options=list(obra_opts.keys()), key="f4_tr_filtro_obra")
    with ct2:
        tr_status_sel = st.selectbox("Status", options=["TODOS", "PENDENTE", "CONCLUIDA", "CANCELADA"], key="f4_tr_status")

    try:
        transferencias = estoque_service.listar_transferencias(
            obra_id=obra_opts[obra_tr_lbl],
            status=None if tr_status_sel == "TODOS" else tr_status_sel,
        )
    except CanteraError as exc:
        st.error(str(exc))
        transferencias = []

    if not transferencias:
        empty_state(
            "Nenhuma transferência registrada",
            "Realize uma transferência direta ou solicite realocação entre obras.",
            icon="🔄",
        )
    else:
        for tr in transferencias:
            with st.container(border=True):
                hc1, hc2, hc3 = st.columns([4, 2, 1.5])
                with hc1:
                    st.markdown(
                        f"**Transferência #{tr['id']}** • {tr.get('insumo_nome')} "
                        f"({fmt_qty(tr.get('quantidade'), tr.get('unidade_medida', ''))})"
                    )
                    st.caption(
                        f"De: {tr.get('obra_origem_nome')} → Para: {tr.get('obra_destino_nome')} • {fmt_date(tr.get('created_at'))}"
                    )
                with hc2:
                    if tr.get("valor_total") is not None:
                        st.markdown(f"Compensação Interna: **{fmt_brl(tr.get('valor_total'))}**")
                with hc3:
                    render_badge(tr["status"], map_status_variant(tr["status"]))

                if is_admin and tr["status"] == "PENDENTE":
                    b1, b2, _ = st.columns([1.5, 1.5, 2])
                    with b1:
                        if st.button("Aprovar e Executar", key=f"f4_apr_{tr['id']}", type="primary", use_container_width=True):
                            run_action(
                                estoque_service.aprovar_transferencia_pendente,
                                f"Transferência #{tr['id']} executada!",
                                transferencia_id=tr["id"],
                                actor=actor,
                            )
                    with b2:
                        if st.button("Cancelar", key=f"f4_can_{tr['id']}", use_container_width=True):
                            run_action(
                                estoque_service.cancelar_transferencia,
                                f"Transferência #{tr['id']} cancelada.",
                                transferencia_id=tr["id"],
                                actor=actor,
                            )

# ==============================================================================
# ABA 3: EXTRATO IMUTÁVEL DE MOVIMENTAÇÕES
# ==============================================================================
with tabs[2]:
    cm1, cm2, cm3, cm4 = st.columns(4)
    with cm1:
        obra_mov_lbl = st.selectbox("Obra", options=list(obra_opts.keys()), key="f4_mov_obra")
    with cm2:
        tipo_mov = st.selectbox(
            "Tipo de Movimentação",
            options=[
                "TODOS",
                "ENTRADA_COMPRA",
                "SAIDA_CONSUMO",
                "TRANSFERENCIA_ENTRADA",
                "TRANSFERENCIA_SAIDA",
                "AJUSTE_ENTRADA",
                "AJUSTE_SAIDA",
            ],
            key="f4_mov_tipo",
        )
    with cm3:
        dt_mov_ini = st.date_input("De", value=date.today() - timedelta(days=30), key="f4_mov_ini")
    with cm4:
        dt_mov_fim = st.date_input("Até", value=date.today(), key="f4_mov_fim")

    try:
        movs = estoque_service.listar_movimentacoes(
            obra_id=obra_opts[obra_mov_lbl],
            tipo=None if tipo_mov == "TODOS" else tipo_mov,
            data_inicio=dt_mov_ini,
            data_fim=dt_mov_fim,
        )
    except CanteraError as exc:
        st.error(str(exc))
        movs = []

    if not movs:
        empty_state(
            "Nenhuma movimentação no período",
            "Amplie o intervalo de datas ou ajuste os filtros de obra e tipo.",
            icon="📜",
        )
    else:
        df_mov = pd.DataFrame(
            [
                {
                    "Data": fmt_date(m.get("created_at")),
                    "Obra": m.get("obra_nome") or f"#{m.get('obra_id')}",
                    "Insumo": m.get("insumo_nome") or f"#{m.get('insumo_id')}",
                    "Tipo": m.get("tipo"),
                    "Quantidade": fmt_qty(m.get("quantidade"), m.get("unidade_medida", "")),
                    "Custo Unit.": float(m.get("custo_unitario") or 0),
                    "Observação": m.get("observacao") or "—",
                }
                for m in movs
            ]
        )
        st.dataframe(
            df_mov,
            use_container_width=True,
            hide_index=True,
            column_config={"Custo Unit.": st.column_config.NumberColumn("Custo Unit.", format="R$ %.2f")},
        )

# ==============================================================================
# ABA 4: AJUSTE DE INVENTÁRIO (EXCLUSIVO ENGENHEIRO_ADMIN)
# ==============================================================================
if is_admin:
    with tabs[3]:
        if not obras or not insumos:
            empty_state("Cadastros insuficientes", "Cadastre obras e insumos antes de ajustar inventário.", icon="⚖️")
        else:
            st.info("Ajustes de inventário geram registros imutáveis no extrato (`AJUSTE_ENTRADA` / `AJUSTE_SAIDA`).")
            with st.form("form_ajuste_inventario", clear_on_submit=True):
                o_aj_map = {f"#{o['id']} — {o['nome']}": o["id"] for o in obras}
                i_aj_map = {f"{i['codigo_sku']} — {i['nome']} ({i['unidade_medida']})": i["id"] for i in insumos}
                ac1, ac2, ac3 = st.columns(3)
                with ac1:
                    aj_obra = st.selectbox("Obra *", options=list(o_aj_map.keys()))
                    aj_ins = st.selectbox("Insumo *", options=list(i_aj_map.keys()))
                with ac2:
                    aj_dir = st.selectbox("Direção *", options=["ENTRADA", "SAIDA"])
                    aj_qtd = st.number_input("Quantidade *", min_value=0.001, value=1.0, step=1.0, format="%.3f")
                with ac3:
                    aj_custo = st.number_input("Custo Unitário Override (opcional, R$)", min_value=0.0, value=0.0, step=1.0, format="%.2f")
                aj_obs = st.text_input("Justificativa / Motivo do Ajuste *")
                if st.form_submit_button("Registrar Ajuste de Inventário", type="primary"):
                    run_action(
                        estoque_service.realizar_ajuste_inventario,
                        "Ajuste de inventário registrado!",
                        obra_id=o_aj_map[aj_obra],
                        insumo_id=i_aj_map[aj_ins],
                        direcao=aj_dir,
                        quantidade=Decimal(str(aj_qtd)),
                        observacao=aj_obs,
                        actor=actor,
                        custo_unitario_override=Decimal(str(aj_custo)) if aj_custo > 0 else None,
                    )
