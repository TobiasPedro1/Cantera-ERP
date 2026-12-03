"""F3 — Compras, Requisições e Motor Preventivo de Desperdício."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pandas as pd
import streamlit as st

from config.auth import require_auth
from services import cadastros_service, compras_service
from services.exceptions import CanteraError
from ui.helpers import (
    empty_state,
    fmt_brl,
    fmt_date,
    fmt_pct,
    fmt_qty,
    map_status_variant,
    page_header,
    render_badge,
    run_action,
)

actor = require_auth(render_sidebar=False)
perfil = actor["perfil"]
is_admin = perfil == "ENGENHEIRO_ADMIN"
can_request = perfil in ("ENGENHEIRO_ADMIN", "ENCARREGADO")
can_receive = perfil in ("ENGENHEIRO_ADMIN", "FINANCEIRO")

page_header(
    "Compras & Requisições",
    "Solicitações em campo com análise preventiva de desperdício (RN04/RN05), realocação entre obras (RN07) e pedidos de compra.",
)

# Monta abas dinamicamente por perfil
tab_labels: list[str] = []
if can_request:
    tab_labels.append("📝 Nova Requisição")
if is_admin:
    tab_labels.append("⚖️ Fila de Aprovação")
tab_labels.append("🛍️ Pedidos & Recebimento")

tabs = st.tabs(tab_labels)
tab_idx = 0

try:
    obras = cadastros_service.listar_obras(actor=actor)
    insumos = cadastros_service.listar_insumos(apenas_ativos=True, actor=actor)
    fornecedores = cadastros_service.listar_fornecedores(apenas_ativos=True, actor=actor)
except CanteraError as exc:
    st.error(str(exc))
    st.stop()

# ==============================================================================
# ABA: NOVA REQUISIÇÃO (ENGENHEIRO_ADMIN e ENCARREGADO)
# ==============================================================================
if can_request:
    with tabs[tab_idx]:
        tab_idx += 1
        obras_req = [o for o in obras if o.get("status") in ("ATIVA", "EM_ANDAMENTO", "ORCAMENTO")]
        if not obras_req or not insumos:
            empty_state(
                "Pré-requisitos ausentes",
                "É necessário ter ao menos uma obra e um insumo ativo cadastrados para criar requisições.",
                icon="📝",
            )
        else:
            st.subheader("1. Selecione o Item e Confira a Prévia Preventiva")
            obra_map = {f"#{o['id']} — {o['nome']}": o for o in obras_req}
            col_s1, col_s2 = st.columns(2)
            with col_s1:
                obra_lbl = st.selectbox("Obra *", options=list(obra_map.keys()), key="f3_req_obra")
            obra_sel = obra_map[obra_lbl]

            try:
                etapas = cadastros_service.listar_etapas_obra(obra_sel["id"], actor=actor)
            except CanteraError as exc:
                st.error(str(exc))
                etapas = []

            if not etapas:
                empty_state(
                    "Obra sem etapas cadastradas",
                    "Cadastre ao menos uma etapa nesta obra antes de solicitar materiais.",
                    icon="🧱",
                )
            else:
                etapa_map = {f"{e['ordem']}. {e['nome']} (#{e['id']})": e for e in etapas}
                ins_map = {f"{i['codigo_sku']} — {i['nome']} ({i['unidade_medida']})": i for i in insumos}
                with col_s2:
                    etapa_lbl = st.selectbox("Etapa *", options=list(etapa_map.keys()), key="f3_req_etapa")
                etapa_sel = etapa_map[etapa_lbl]

                col_s3, col_s4 = st.columns([2, 1])
                with col_s3:
                    ins_lbl = st.selectbox("Insumo *", options=list(ins_map.keys()), key="f3_req_insumo")
                ins_sel = ins_map[ins_lbl]
                with col_s4:
                    qtd_sol = st.number_input(
                        f"Quantidade ({ins_sel['unidade_medida']}) *",
                        min_value=0.001,
                        value=1.0,
                        step=1.0,
                        format="%.3f",
                        key="f3_req_qtd",
                    )

                # Prévia ao vivo do motor de desperdício (RN04/RN05)
                try:
                    diag = compras_service.analisar_requisicao(
                        obra_id=obra_sel["id"],
                        etapa_id=etapa_sel["id"],
                        insumo_id=ins_sel["id"],
                        quantidade_solicitada=Decimal(str(qtd_sol)),
                    )
                    with st.container(border=True):
                        d1, d2, d3, d4, d5 = st.columns(5)
                        d1.metric("Previsto na Etapa", fmt_qty(diag.get("quantidade_prevista"), ins_sel["unidade_medida"]))
                        d2.metric("Já Consumido", fmt_qty(diag.get("quantidade_consumida"), ins_sel["unidade_medida"]))
                        d3.metric("Estoque Local", fmt_qty(diag.get("estoque_local"), ins_sel["unidade_medida"]))
                        d4.metric("Avanço Físico", fmt_pct(diag.get("percentual_concluido")))
                        d5.metric("Total Projetado", fmt_qty(diag.get("total_projetado"), ins_sel["unidade_medida"]))

                        if diag.get("alerta_desperdicio"):
                            st.warning(f"⚠️ **Alerta Preventivo (RN04/RN05):** {diag.get('motivo_alerta')}")
                        else:
                            st.success("Dentro dos parâmetros previstos para o avanço atual da etapa.")
                except CanteraError as exc:
                    st.info(f"Prévia indisponível: {exc}")

                st.subheader("2. Enviar Requisição")
                with st.form("form_criar_requisicao", clear_on_submit=True):
                    justificativa_req = st.text_area(
                        "Justificativa / Observação de Campo",
                        placeholder="Informe o motivo da solicitação (obrigatório se houver alerta de desperdício).",
                    )
                    if st.form_submit_button("Enviar Requisição para Aprovação", type="primary"):
                        run_action(
                            compras_service.criar_requisicao,
                            "Requisição enviada com sucesso!",
                            obra_id=obra_sel["id"],
                            etapa_id=etapa_sel["id"],
                            insumo_id=ins_sel["id"],
                            quantidade_solicitada=Decimal(str(qtd_sol)),
                            justificativa=justificativa_req or None,
                            actor=actor,
                        )

# ==============================================================================
# ABA: FILA DE APROVAÇÃO (EXCLUSIVO ENGENHEIRO_ADMIN)
# ==============================================================================
if is_admin:
    with tabs[tab_idx]:
        tab_idx += 1

        @st.dialog("Aprovar Requisição para Compra")
        def _dialog_aprovar_compra(req: dict) -> None:
            st.markdown(
                f"**Requisição #{req['id']}** — {req.get('obra_nome')} • {req.get('insumo_nome')}"
            )
            qtd_aprov = st.number_input(
                f"Quantidade Aprovada ({req.get('unidade_medida', '')})",
                min_value=0.001,
                value=float(req["quantidade_solicitada"]),
                step=1.0,
                format="%.3f",
                key=f"dlg_qtd_{req['id']}",
            )
            just = st.text_input(
                "Justificativa da Aprovação" + (" *" if req.get("alerta_desperdicio") else " (opcional)"),
                key=f"dlg_just_{req['id']}",
            )
            gerar_po = st.checkbox("Gerar Pedido de Compra imediatamente", value=bool(fornecedores), key=f"dlg_po_{req['id']}")
            forn_id = None
            preco_unit = None
            dt_ped = date.today()
            if gerar_po and fornecedores:
                forn_map = {f"{f['nome_razao_social']} (#{f['id']})": f["id"] for f in fornecedores}
                forn_lbl = st.selectbox("Fornecedor", options=list(forn_map.keys()), key=f"dlg_forn_{req['id']}")
                forn_id = forn_map[forn_lbl]
                preco_unit = st.number_input("Preço Unitário (R$)", min_value=0.01, value=10.0, step=1.0, format="%.2f", key=f"dlg_prc_{req['id']}")
                dt_ped = st.date_input("Data do Pedido", value=date.today(), key=f"dlg_dt_{req['id']}")

            if st.button("Confirmar Aprovação", type="primary", use_container_width=True):
                run_action(
                    compras_service.aprovar_requisicao_compra,
                    f"Requisição #{req['id']} aprovada!",
                    requisicao_id=req["id"],
                    quantidade_aprovada=Decimal(str(qtd_aprov)),
                    justificativa=just or None,
                    actor=actor,
                    fornecedor_id=forn_id,
                    preco_unitario=Decimal(str(preco_unit)) if preco_unit is not None else None,
                    data_pedido=dt_ped if gerar_po else None,
                )

        @st.dialog("Atender via Transferência de Sobra (RN07)")
        def _dialog_transferir_sobra(req: dict, sobras: list[dict]) -> None:
            st.markdown(f"**Requisição #{req['id']}** — {req.get('insumo_nome')} para **{req.get('obra_nome')}**")
            sobra_map = {
                f"{s.get('obra_nome')} (Saldo: {fmt_qty(s.get('saldo_disponivel'), req.get('unidade_medida', ''))})": s
                for s in sobras
            }
            orig_lbl = st.selectbox("Obra de Origem (com sobra)", options=list(sobra_map.keys()), key=f"dlg_tr_orig_{req['id']}")
            orig = sobra_map[orig_lbl]
            max_qtd = min(float(req["quantidade_solicitada"]), float(orig["saldo_disponivel"]))
            qtd_tr = st.number_input(
                "Quantidade a Transferir",
                min_value=0.001,
                value=max(max_qtd, 0.001),
                step=1.0,
                format="%.3f",
                key=f"dlg_tr_qtd_{req['id']}",
            )
            just_tr = st.text_input("Justificativa / Observação", value="Realocação interna de sobra (RN07)", key=f"dlg_tr_just_{req['id']}")
            if st.button("Executar Transferência Interna", type="primary", use_container_width=True):
                run_action(
                    compras_service.atender_requisicao_transferencia,
                    f"Requisição #{req['id']} atendida via transferência interna!",
                    requisicao_id=req["id"],
                    obra_origem_id=orig["obra_id"],
                    quantidade_aprovada=Decimal(str(qtd_tr)),
                    justificativa=just_tr or None,
                    actor=actor,
                )

        @st.dialog("Rejeitar Requisição")
        def _dialog_rejeitar(req: dict) -> None:
            st.warning(f"Rejeitar **Requisição #{req['id']}** ({req.get('insumo_nome')})?")
            motivo = st.text_area("Motivo da Rejeição (mín. 5 caracteres) *", key=f"dlg_rej_{req['id']}")
            if st.button("Confirmar Rejeição", type="primary", use_container_width=True):
                run_action(
                    compras_service.rejeitar_requisicao,
                    f"Requisição #{req['id']} rejeitada.",
                    requisicao_id=req["id"],
                    justificativa=motivo,
                    actor=actor,
                )

        cf1, cf2 = st.columns([2, 3])
        with cf1:
            req_status = st.selectbox(
                "Filtrar requisições",
                options=["PENDENTE", "TODAS", "APROVADA", "APROVADA_PARCIAL", "ATENDIDA_TRANSFERENCIA", "REJEITADA"],
                key="f3_fila_status",
            )

        try:
            reqs = compras_service.listar_requisicoes(
                status=None if req_status == "TODAS" else req_status
            )
        except CanteraError as exc:
            st.error(str(exc))
            reqs = []

        if not reqs:
            empty_state(
                "Nenhuma requisição encontrada",
                "Não há requisições com o filtro selecionado no momento.",
                icon="⚖️",
            )
        else:
            for r in reqs:
                with st.container(border=True):
                    c1, c2, c3 = st.columns([4, 2, 1.5])
                    with c1:
                        st.markdown(
                            f"**#{r['id']} • {r.get('insumo_nome', 'Insumo')}** "
                            f"({fmt_qty(r.get('quantidade_solicitada'), r.get('unidade_medida', ''))})"
                        )
                        st.caption(
                            f"Obra: {r.get('obra_nome')} • Etapa: {r.get('etapa_nome')} • Solicitante: {r.get('solicitante_nome', '—')}"
                        )
                    with c2:
                        if r.get("alerta_desperdicio"):
                            render_badge("ALERTA DESPERDÍCIO", "danger")
                        else:
                            render_badge("Dentro do Previsto", "success")
                    with c3:
                        render_badge(r["status"], map_status_variant(r["status"]))

                    if r.get("alerta_desperdicio") and r.get("motivo_alerta"):
                        st.warning(r["motivo_alerta"])
                    if r.get("justificativa"):
                        st.caption(f"Justificativa: {r['justificativa']}")

                    if r["status"] == "PENDENTE":
                        try:
                            sobras = compras_service.sugerir_realocacao_interna(r["id"])
                        except CanteraError:
                            sobras = []

                        if sobras:
                            st.info(
                                "💡 **Sobras disponíveis em outras obras (RN07):** "
                                + ", ".join(
                                    f"{s.get('obra_nome')} ({fmt_qty(s.get('saldo_disponivel'), r.get('unidade_medida', ''))})"
                                    for s in sobras
                                )
                            )

                        b1, b2, b3 = st.columns(3)
                        with b1:
                            if st.button("Aprovar / Comprar", key=f"f3_apr_{r['id']}", type="primary", use_container_width=True):
                                _dialog_aprovar_compra(r)
                        with b2:
                            if st.button(
                                "Atender c/ Sobra (RN07)",
                                key=f"f3_tr_{r['id']}",
                                disabled=not bool(sobras),
                                use_container_width=True,
                            ):
                                _dialog_transferir_sobra(r, sobras)
                        with b3:
                            if st.button("Rejeitar", key=f"f3_rej_{r['id']}", use_container_width=True):
                                _dialog_rejeitar(r)

# ==============================================================================
# ABA: PEDIDOS DE COMPRA & RECEBIMENTO
# ==============================================================================
with tabs[tab_idx]:
    @st.dialog("Confirmar Recebimento de Pedido (RN10)")
    def _dialog_receber_pedido(ped: dict) -> None:
        st.markdown(f"**Pedido #{ped['id']}** — {ped.get('obra_nome')} • {ped.get('fornecedor_nome')}")
        st.markdown(f"Valor Total: **{fmt_brl(ped.get('valor_total'))}**")
        dt_rec = st.date_input("Data de Recebimento *", value=date.today(), key=f"dlg_rec_dt_{ped['id']}")
        dt_venc = st.date_input("Vencimento da Fatura (Contas a Pagar) *", value=date.today(), key=f"dlg_rec_venc_{ped['id']}")
        if st.button("Confirmar Entrada no Estoque e Lançar Financeiro", type="primary", use_container_width=True):
            run_action(
                compras_service.receber_pedido_compra,
                f"Pedido #{ped['id']} recebido! Estoque e Financeiro atualizados.",
                pedido_compra_id=ped["id"],
                data_recebimento=dt_rec,
                data_vencimento=dt_venc,
                actor=actor,
            )

    @st.dialog("Cancelar Pedido de Compra")
    def _dialog_cancelar_pedido(ped_id: int) -> None:
        st.warning(f"Confirma o cancelamento do Pedido **#{ped_id}**?")
        if st.button("Confirmar Cancelamento", type="primary", use_container_width=True):
            run_action(
                compras_service.cancelar_pedido_compra,
                f"Pedido #{ped_id} cancelado.",
                pedido_compra_id=ped_id,
                actor=actor,
            )

    cp1, cp2 = st.columns(2)
    with cp1:
        obra_po_opts = {"TODAS": None} | {f"#{o['id']} — {o['nome']}": o["id"] for o in obras}
        obra_po_lbl = st.selectbox("Filtrar por Obra", options=list(obra_po_opts.keys()), key="f3_po_obra")
    with cp2:
        po_status_sel = st.selectbox("Status do Pedido", options=["TODOS", "ABERTO", "RECEBIDO", "CANCELADO"], key="f3_po_status")

    if is_admin and obras and fornecedores and insumos:
        with st.expander("➕ Novo Pedido de Compra Direto", expanded=False):
            with st.form("form_novo_pedido", clear_on_submit=True):
                pc1, pc2, pc3 = st.columns(3)
                o_map = {f"#{o['id']} — {o['nome']}": o["id"] for o in obras}
                f_map = {f"{f['nome_razao_social']} (#{f['id']})": f["id"] for f in fornecedores}
                i_map = {f"{i['codigo_sku']} — {i['nome']} ({i['unidade_medida']})": i["id"] for i in insumos}
                with pc1:
                    po_obra = st.selectbox("Obra *", options=list(o_map.keys()))
                    po_forn = st.selectbox("Fornecedor *", options=list(f_map.keys()))
                with pc2:
                    po_ins = st.selectbox("Insumo *", options=list(i_map.keys()))
                    po_qtd = st.number_input("Quantidade *", min_value=0.001, value=1.0, step=1.0, format="%.3f")
                with pc3:
                    po_prc = st.number_input("Preço Unitário (R$) *", min_value=0.01, value=10.0, step=1.0, format="%.2f")
                    po_dt = st.date_input("Data do Pedido *", value=date.today())
                po_obs = st.text_input("Observação")
                if st.form_submit_button("Emitir Pedido de Compra", type="primary"):
                    run_action(
                        compras_service.criar_pedido_compra,
                        "Pedido de compra emitido!",
                        obra_id=o_map[po_obra],
                        fornecedor_id=f_map[po_forn],
                        itens=[
                            {
                                "insumo_id": i_map[po_ins],
                                "quantidade": Decimal(str(po_qtd)),
                                "preco_unitario": Decimal(str(po_prc)),
                            }
                        ],
                        data_pedido=po_dt,
                        observacao=po_obs or None,
                        actor=actor,
                    )

    try:
        pedidos = compras_service.listar_pedidos_compra(
            obra_id=obra_po_opts[obra_po_lbl],
            status=None if po_status_sel == "TODOS" else po_status_sel,
        )
    except CanteraError as exc:
        st.error(str(exc))
        pedidos = []

    if not pedidos:
        empty_state(
            "Nenhum pedido de compra encontrado",
            "Emita um pedido direto ou aprove uma requisição na fila de aprovação.",
            icon="🛍️",
        )
    else:
        for p in pedidos:
            with st.container(border=True):
                hc1, hc2, hc3 = st.columns([4, 2, 1.5])
                with hc1:
                    st.markdown(f"**Pedido #{p['id']}** — {p.get('obra_nome')} • {p.get('fornecedor_nome')}")
                    st.caption(f"Data do Pedido: {fmt_date(p.get('data_pedido'))}")
                with hc2:
                    st.markdown(f"**{fmt_brl(p.get('valor_total'))}**")
                with hc3:
                    render_badge(p["status"], map_status_variant(p["status"]))

                if p["status"] == "ABERTO":
                    ba1, ba2, _ = st.columns([1.5, 1.2, 2])
                    with ba1:
                        if can_receive and st.button(
                            "Confirmar Recebimento",
                            key=f"f3_rec_{p['id']}",
                            type="primary",
                            use_container_width=True,
                        ):
                            _dialog_receber_pedido(p)
                    with ba2:
                        if is_admin and st.button(
                            "Cancelar Pedido",
                            key=f"f3_can_po_{p['id']}",
                            use_container_width=True,
                        ):
                            _dialog_cancelar_pedido(p["id"])
