"""Estoque Multi-Obra, Transferências (RN11) e Extrato Imutável."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pandas as pd
import streamlit as st

from config.auth import require_auth
from services import cadastros_service, estoque_service
from services.exceptions import CanteraError
from ui.helpers import (
    clean_msg,
    empty_state,
    fmt_brl,
    fmt_date,
    fmt_qty,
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
)

actor = require_auth(render_sidebar=False)
perfil = actor["perfil"]
is_admin = perfil == "ENGENHEIRO_ADMIN"
can_request_transfer = perfil in ("ENGENHEIRO_ADMIN", "ENCARREGADO")
active_obra_id = get_active_obra_id()

page_header(
    "Estoque e transferências",
    "Monitore posição de almoxarifado por centro de custo, realocação entre obras e extrato imutável.",
    breadcrumb="Início / Operação / Estoque",
)

try:
    obras = cadastros_service.listar_obras(actor=actor)
    insumos = cadastros_service.listar_insumos(apenas_ativos=True, actor=actor)
except CanteraError as exc:
    render_structured_error(
        what=clean_msg(exc),
        impact="Não foi possível carregar obras e insumos do almoxarifado.",
        action="Verifique suas permissões ou tente recarregar a página.",
    )
    st.stop()

tab_names = ["Posição de estoque", "Transferências entre obras", "Extrato imutável"]
if is_admin:
    tab_names.append("Ajuste de inventário")

tabs = st.tabs(tab_names)
obra_opts = {"Todas as obras": None} | {f"#{o['id']} — {o['nome']}": int(o["id"]) for o in obras}

# ==============================================================================
# ABA 1: POSIÇÃO DE ESTOQUE POR OBRA
# ==============================================================================
with tabs[0]:
    ce1, ce2, ce3 = st.columns([2.2, 2, 1.3], vertical_alignment="bottom")
    with ce1:
        obra_est_lbl = st.selectbox(
            "Obra",
            options=list(obra_opts.keys()),
            index=resolve_obra_default_index(obra_opts, active_obra_id),
            key="f4_est_obra",
        )
    with ce2:
        busca_est = st.text_input("Buscar insumo", placeholder="Buscar por código SKU, insumo ou obra", key="f4_est_busca")
    with ce3:
        apenas_saldo = st.checkbox("Apenas saldo > 0", value=True, key="f4_est_saldo")

    render_filter_chips(
        {
            "Obra": obra_est_lbl if obra_opts[obra_est_lbl] is not None else "",
            "Busca": busca_est.strip(),
            "Saldo": "Incluir zerados" if not apenas_saldo else "",
        },
        clear_button_key="f4_est_clear",
        reset_keys=("f4_est_busca", "f4_est_saldo"),
    )

    try:
        estoque_rows = estoque_service.listar_estoque_por_obra(
            obra_id=obra_opts[obra_est_lbl],
            apenas_com_saldo=apenas_saldo,
        )
    except CanteraError as exc:
        st.error(clean_msg(exc))
        estoque_rows = []

    if busca_est.strip():
        termo = busca_est.strip().lower()
        estoque_rows = [
            r
            for r in estoque_rows
            if termo in str(r.get("codigo_sku", "")).lower()
            or termo in str(r.get("insumo_nome", "")).lower()
            or termo in str(r.get("obra_nome", "")).lower()
        ]

    if not estoque_rows:
        empty_state(
            "Nenhum saldo em estoque encontrado",
            "Receba pedidos de compra ou execute uma transferência para compor o almoxarifado desta obra.",
            eyebrow="Almoxarifado",
        )
    else:
        valor_total_est = sum(
            Decimal(str(r.get("quantidade_atual") or 0)) * Decimal(str(r.get("custo_medio_unitario") or 0))
            for r in estoque_rows
        )
        k1, k2 = st.columns(2)
        with k1:
            with st.container(border=True):
                st.metric("Itens em estoque", len(estoque_rows))
        with k2:
            with st.container(border=True):
                st.metric("Valor imobilizado em estoque", fmt_brl(valor_total_est))

        df_est = pd.DataFrame(
            [
                {
                    "SKU": r.get("codigo_sku") or "—",
                    "Obra": r.get("obra_nome") or f"Obra #{r['obra_id']}",
                    "Insumo": r.get("insumo_nome") or f"Insumo #{r['insumo_id']}",
                    "Saldo atual": fmt_qty(r.get("quantidade_atual"), r.get("unidade_medida", "")),
                    "Custo médio": float(r.get("custo_medio_unitario") or 0),
                    "Valor total": float(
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
                "Custo médio": st.column_config.NumberColumn("Custo médio", format="R$ %.2f"),
                "Valor total": st.column_config.NumberColumn("Valor total", format="R$ %.2f"),
            },
        )
        st.caption(f"Exibindo {len(estoque_rows)} item(ns) de estoque.")

# ==============================================================================
# ABA 2: TRANSFERÊNCIAS ENTRE OBRAS (RN11)
# ==============================================================================
with tabs[1]:
    st.caption(
        "Uma obra \"compra\" a outra: o estoque é movimentado nas duas obras e a compensação financeira "
        "fica apenas entre os centros de custo, sem entrar no faturamento nem no caixa consolidado da empresa."
    )
    if can_request_transfer and len(obras) >= 2 and insumos:
        with st.expander(
            "Nova transferência direta" if is_admin else "Solicitar transferência de material",
            expanded=False,
        ):
            with st.form("form_transferencia", clear_on_submit=True):
                o_map = {f"#{o['id']} — {o['nome']}": o["id"] for o in obras}
                i_map = {f"{i['codigo_sku']} — {i['nome']} ({i['unidade_medida']})": i["id"] for i in insumos}
                tc1, tc2 = st.columns(2)
                with tc1:
                    orig_lbl = st.selectbox("Obra de origem *", options=list(o_map.keys()), key="f4_tr_orig")
                    dest_lbl = st.selectbox("Obra de destino *", options=list(o_map.keys()), key="f4_tr_dest")
                with tc2:
                    ins_tr_lbl = st.selectbox("Insumo *", options=list(i_map.keys()), key="f4_tr_ins")
                    qtd_tr = st.number_input("Quantidade *", min_value=0.001, value=1.0, step=1.0, format="%.3f")
                obs_tr = st.text_input("Observação / Motivo")
                btn_lbl = "Executar transferência imediata" if is_admin else "Enviar solicitação de transferência"
                if st.form_submit_button(btn_lbl, type="primary"):
                    fn_tr = (
                        estoque_service.executar_transferencia_direta
                        if is_admin
                        else estoque_service.solicitar_transferencia
                    )
                    msg_tr = (
                        "Transferência executada com compensação financeira interna."
                        if is_admin
                        else "Solicitação de transferência enviada para aprovação."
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

    ct1, ct2, ct3 = st.columns([2, 1.5, 1.35], vertical_alignment="bottom")
    with ct1:
        obra_tr_lbl = st.selectbox(
            "Obra",
            options=list(obra_opts.keys()),
            index=resolve_obra_default_index(obra_opts, active_obra_id),
            key="f4_tr_filtro_obra",
        )
    with ct2:
        tr_status_sel = st.selectbox("Situação", options=["TODOS", "PENDENTE", "CONCLUIDA", "CANCELADA"], key="f4_tr_status")
    with ct3:
        render_density_toggle("f4_tr_density")

    try:
        transferencias = estoque_service.listar_transferencias(
            obra_id=obra_opts[obra_tr_lbl],
            status=None if tr_status_sel == "TODOS" else tr_status_sel,
        )
    except CanteraError as exc:
        st.error(clean_msg(exc))
        transferencias = []

    if not transferencias:
        empty_state(
            "Nenhuma transferência registrada",
            "Execute uma transferência direta ou solicite realocação de sobra entre obras.",
            eyebrow="Realocação interna",
        )
    else:
        tr_page = paginate_records(transferencias, key="f4_tr_list", page_size=10)
        for tr in tr_page:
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
                        render_html(num_html(fmt_brl(tr.get("valor_total")), prefix="Compensação interna: "))
                with hc3:
                    render_badge(tr["status"], map_status_variant(tr["status"]))

                if is_admin and tr["status"] == "PENDENTE":
                    b1, b2, _ = st.columns([1.5, 1.5, 2])
                    with b1:
                        if st.button("Aprovar e executar", key=f"f4_apr_{tr['id']}", type="primary", use_container_width=True):
                            run_action(
                                estoque_service.aprovar_transferencia_pendente,
                                f"Transferência #{tr['id']} executada.",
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
        obra_mov_lbl = st.selectbox(
            "Obra",
            options=list(obra_opts.keys()),
            index=resolve_obra_default_index(obra_opts, active_obra_id),
            key="f4_mov_obra",
        )
    with cm2:
        tipo_mov = st.selectbox(
            "Tipo de movimentação",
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
        dt_mov_ini = st.date_input("De", value=date.today() - timedelta(days=30), format="DD/MM/YYYY", key="f4_mov_ini")
    with cm4:
        dt_mov_fim = st.date_input("Até", value=date.today(), format="DD/MM/YYYY", key="f4_mov_fim")

    try:
        movs = estoque_service.listar_movimentacoes(
            obra_id=obra_opts[obra_mov_lbl],
            tipo=None if tipo_mov == "TODOS" else tipo_mov,
            data_inicio=dt_mov_ini,
            data_fim=dt_mov_fim,
        )
    except CanteraError as exc:
        st.error(clean_msg(exc))
        movs = []

    if not movs:
        empty_state(
            "Nenhuma movimentação no período",
            "Amplie o intervalo de datas ou ajuste os filtros de obra e tipo.",
            eyebrow="Extrato de movimentações",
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
                    "Custo unitário": float(m.get("custo_unitario") or 0),
                    "Observação": m.get("observacao") or "—",
                }
                for m in movs
            ]
        )
        st.dataframe(
            df_mov,
            use_container_width=True,
            hide_index=True,
            column_config={"Custo unitário": st.column_config.NumberColumn("Custo unitário", format="R$ %.2f")},
        )
        st.caption(f"Exibindo {len(movs)} movimentação(ões) imutável(is).")

# ==============================================================================
# ABA 4: AJUSTE DE INVENTÁRIO (EXCLUSIVO ENGENHEIRO_ADMIN)
# ==============================================================================
if is_admin:
    with tabs[3]:
        if not obras or not insumos:
            empty_state(
                "Cadastros insuficientes",
                "Cadastre obras e insumos antes de ajustar inventário.",
                eyebrow="Inventário",
            )
        else:
            st.info("Ajustes de inventário geram registros imutáveis no extrato (AJUSTE_ENTRADA / AJUSTE_SAIDA).")
            with st.form("form_ajuste_inventario", clear_on_submit=True):
                o_aj_map = {f"#{o['id']} — {o['nome']}": int(o["id"]) for o in obras}
                i_aj_map = {f"{i['codigo_sku']} — {i['nome']} ({i['unidade_medida']})": i["id"] for i in insumos}
                ac1, ac2, ac3 = st.columns(3)
                with ac1:
                    aj_obra = st.selectbox(
                        "Obra *",
                        options=list(o_aj_map.keys()),
                        index=resolve_obra_default_index(o_aj_map, active_obra_id),
                    )
                    aj_ins = st.selectbox("Insumo *", options=list(i_aj_map.keys()))
                with ac2:
                    aj_dir = st.selectbox("Direção *", options=["ENTRADA", "SAIDA"])
                    aj_qtd = st.number_input("Quantidade *", min_value=0.001, value=1.0, step=1.0, format="%.3f")
                with ac3:
                    aj_custo = st.number_input("Custo unitário override (opcional, R$)", min_value=0.0, value=0.0, step=1.0, format="%.2f")
                aj_obs = st.text_input("Justificativa / Motivo do ajuste *")
                if st.form_submit_button("Registrar ajuste de inventário", type="primary"):
                    run_action(
                        estoque_service.realizar_ajuste_inventario,
                        "Ajuste de inventário registrado.",
                        obra_id=o_aj_map[aj_obra],
                        insumo_id=i_aj_map[aj_ins],
                        direcao=aj_dir,
                        quantidade=Decimal(str(aj_qtd)),
                        observacao=aj_obs,
                        actor=actor,
                        custo_unitario_override=Decimal(str(aj_custo)) if aj_custo > 0 else None,
                    )
