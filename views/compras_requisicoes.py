"""Compras, Requisições e Motor Preventivo de Desperdício."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import streamlit as st

from config.auth import require_auth
from services import cadastros_service, compras_service
from services.exceptions import CanteraError
from ui.helpers import (
    clean_msg,
    empty_state,
    fmt_brl,
    fmt_date,
    fmt_pct,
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
    section_label,
)

actor = require_auth(render_sidebar=False)
perfil = actor["perfil"]
is_admin = perfil == "ENGENHEIRO_ADMIN"
can_request = perfil in ("ENGENHEIRO_ADMIN", "ENCARREGADO")
can_receive = perfil in ("ENGENHEIRO_ADMIN", "FINANCEIRO")
active_obra_id = get_active_obra_id()

page_header(
    "Compras e requisições",
    "Acompanhe solicitações em campo com análise preventiva de desperdício (compara o pedido com o consumo acumulado, o estoque da obra e o avanço físico da etapa), realocação de sobras entre obras e pedidos de compra.",
    breadcrumb="Início / Operação / Compras",
)

tab_labels: list[str] = []
if can_request:
    tab_labels.append("Nova requisição")
if is_admin:
    tab_labels.append("Fila de aprovação")
tab_labels.append("Pedidos e recebimento")

tabs = st.tabs(tab_labels)
tab_idx = 0

try:
    obras = cadastros_service.listar_obras(actor=actor)
    insumos = cadastros_service.listar_insumos(apenas_ativos=True, actor=actor)
    fornecedores = cadastros_service.listar_fornecedores(apenas_ativos=True, actor=actor)
except CanteraError as exc:
    render_structured_error(
        what=clean_msg(exc),
        impact="Não foi possível carregar obras, insumos e fornecedores.",
        action="Verifique suas permissões ou tente recarregar a página.",
    )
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
                "Pré-requisitos ausentes para requisição",
                "Cadastre ao menos uma obra ativa/em orçamento e um insumo ativo antes de solicitar materiais.",
                eyebrow="Configuração necessária",
            )
        else:
            section_label("1. Obra, etapa e prévia preventiva")
            obra_map = {f"#{o['id']} — {o['nome']}": o for o in obras_req}
            obra_id_map = {lbl: int(o["id"]) for lbl, o in obra_map.items()}
            default_obra_idx = resolve_obra_default_index(obra_id_map, active_obra_id)

            col_s1, col_s2 = st.columns(2)
            with col_s1:
                obra_lbl = st.selectbox(
                    "Obra *",
                    options=list(obra_map.keys()),
                    index=default_obra_idx,
                    key="f3_req_obra",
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
                    "Estruture ao menos uma etapa em Cadastros e Obras antes de solicitar materiais.",
                    eyebrow="Planejamento",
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

                try:
                    diag = compras_service.analisar_requisicao(
                        obra_id=obra_sel["id"],
                        etapa_id=etapa_sel["id"],
                        insumo_id=ins_sel["id"],
                        quantidade_solicitada=Decimal(str(qtd_sol)),
                    )
                    with st.container(border=True):
                        d1, d2, d3, d4, d5 = st.columns(5)
                        d1.metric("Previsto na etapa", fmt_qty(diag.get("quantidade_prevista"), ins_sel["unidade_medida"]))
                        d2.metric("Já consumido", fmt_qty(diag.get("quantidade_consumida"), ins_sel["unidade_medida"]))
                        d3.metric("Estoque local", fmt_qty(diag.get("saldo_atual_obra"), ins_sel["unidade_medida"]))
                        d4.metric("Avanço físico", fmt_pct(diag.get("percentual_etapa")))
                        d5.metric("Total comprometido", fmt_qty(diag.get("quantidade_total_comprometida"), ins_sel["unidade_medida"]))

                        if diag.get("alerta_estouro"):
                            motivos = clean_msg(" ".join(diag.get("motivos_alerta") or []))
                            st.warning(f"Alerta preventivo: {motivos}")
                        else:
                            st.success("Dentro dos parâmetros previstos para o avanço atual da etapa.")

                        sobras_previa = diag.get("sobras_outras_obras") or []
                        if sobras_previa:
                            st.info(
                                "Sobras disponíveis em outras obras (avalie transferir em vez de comprar): "
                                + ", ".join(
                                    f"{s.get('obra_nome')} ({fmt_qty(s.get('quantidade_atual'), ins_sel['unidade_medida'])})"
                                    for s in sobras_previa
                                )
                            )
                except CanteraError as exc:
                    st.info(f"Prévia preventiva indisponível: {clean_msg(exc)}")

                st.write("")
                section_label("2. Justificativa e envio")
                with st.form("form_criar_requisicao", clear_on_submit=True):
                    justificativa_req = st.text_area(
                        "Justificativa / Observação de campo",
                        placeholder="Informe o motivo da solicitação (obrigatório quando houver alerta preventivo).",
                    )
                    if st.form_submit_button("Criar solicitação de material", type="primary"):
                        run_action(
                            compras_service.criar_requisicao,
                            "Solicitação de material criada com sucesso.",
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

        @st.dialog("Aprovar requisição para compra")
        def _dialog_aprovar_compra(req: dict) -> None:
            st.markdown(
                f"**Requisição #{req['id']}** — {req.get('obra_nome')} • {req.get('insumo_nome')}"
            )
            qtd_aprov = st.number_input(
                f"Quantidade aprovada ({req.get('unidade_medida', '')})",
                min_value=0.001,
                value=float(req["quantidade_solicitada"]),
                step=1.0,
                format="%.3f",
                key=f"dlg_qtd_{req['id']}",
            )
            just = st.text_input(
                "Justificativa da aprovação" + (" *" if req.get("alerta_estouro") else " (opcional)"),
                key=f"dlg_just_{req['id']}",
            )
            gerar_po = st.checkbox("Gerar pedido de compra imediatamente", value=bool(fornecedores), key=f"dlg_po_{req['id']}")
            forn_id = None
            preco_unit = None
            dt_ped = date.today()
            if gerar_po and fornecedores:
                forn_map = {f"{f['nome_razao_social']} (#{f['id']})": f["id"] for f in fornecedores}
                forn_lbl = st.selectbox("Fornecedor", options=list(forn_map.keys()), key=f"dlg_forn_{req['id']}")
                forn_id = forn_map[forn_lbl]
                preco_unit = st.number_input("Preço unitário (R$)", min_value=0.01, value=10.0, step=1.0, format="%.2f", key=f"dlg_prc_{req['id']}")
                dt_ped = st.date_input("Data do pedido", value=date.today(), format="DD/MM/YYYY", key=f"dlg_dt_{req['id']}")

            if st.button("Confirmar aprovação", type="primary", use_container_width=True):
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

        @st.dialog("Atender via transferência de sobra")
        def _dialog_transferir_sobra(req: dict, sobras: list[dict]) -> None:
            st.markdown(f"**Requisição #{req['id']}** — {req.get('insumo_nome')} para **{req.get('obra_nome')}**")
            st.caption(
                "O material sai do estoque da obra de origem e entra no estoque da obra de destino. "
                "A compensação financeira é interna (crédito na origem, débito no destino) e não afeta o caixa da empresa."
            )
            sobra_map = {
                f"{s.get('obra_nome')} (Saldo: {fmt_qty(s.get('saldo_disponivel'), req.get('unidade_medida', ''))})": s
                for s in sobras
            }
            orig_lbl = st.selectbox("Obra de origem (com sobra)", options=list(sobra_map.keys()), key=f"dlg_tr_orig_{req['id']}")
            orig = sobra_map[orig_lbl]
            max_qtd = min(float(req["quantidade_solicitada"]), float(orig["saldo_disponivel"]))
            qtd_tr = st.number_input(
                "Quantidade a transferir",
                min_value=0.001,
                value=max(max_qtd, 0.001),
                step=1.0,
                format="%.3f",
                key=f"dlg_tr_qtd_{req['id']}",
            )
            just_tr = st.text_input("Justificativa / Observação", value="Realocação interna de sobra", key=f"dlg_tr_just_{req['id']}")
            if st.button("Executar transferência interna", type="primary", use_container_width=True):
                run_action(
                    compras_service.atender_requisicao_transferencia,
                    f"Requisição #{req['id']} atendida via transferência interna.",
                    requisicao_id=req["id"],
                    obra_origem_id=orig["obra_id"],
                    quantidade_aprovada=Decimal(str(qtd_tr)),
                    justificativa=just_tr or None,
                    actor=actor,
                )

        @st.dialog("Rejeitar requisição")
        def _dialog_rejeitar(req: dict) -> None:
            st.warning(f"Confirma a rejeição da requisição #{req['id']} ({req.get('insumo_nome')})?")
            motivo = st.text_area("Motivo da rejeição (mín. 5 caracteres) *", key=f"dlg_rej_{req['id']}")
            if st.button("Confirmar rejeição", type="primary", use_container_width=True):
                run_action(
                    compras_service.rejeitar_requisicao,
                    f"Requisição #{req['id']} rejeitada.",
                    requisicao_id=req["id"],
                    justificativa=motivo,
                    actor=actor,
                )

        obra_fila_opts = {"Todas as obras": None} | {f"#{o['id']} — {o['nome']}": int(o["id"]) for o in obras}
        cf1, cf2, cf3, cf4 = st.columns([2, 1.5, 2, 1.35], vertical_alignment="bottom")
        with cf1:
            obra_fila_lbl = st.selectbox(
                "Obra",
                options=list(obra_fila_opts.keys()),
                index=resolve_obra_default_index(obra_fila_opts, active_obra_id),
                key="f3_fila_obra",
            )
        with cf2:
            req_status = st.selectbox(
                "Situação",
                options=["PENDENTE", "TODAS", "APROVADA", "APROVADA_PARCIAL", "ATENDIDA_TRANSFERENCIA", "REJEITADA"],
                key="f3_fila_status",
            )
        with cf3:
            busca_req = st.text_input(
                "Buscar",
                placeholder="Buscar por insumo, obra ou solicitante",
                key="f3_fila_busca",
            )
        with cf4:
            render_density_toggle("f3_fila_density")

        render_filter_chips(
            {
                "Obra": obra_fila_lbl if obra_fila_opts[obra_fila_lbl] is not None else "",
                "Situação": req_status if req_status != "PENDENTE" else "",
                "Busca": busca_req.strip(),
            },
            clear_button_key="f3_fila_clear",
            reset_keys=("f3_fila_status", "f3_fila_busca"),
        )

        try:
            reqs = compras_service.listar_requisicoes(
                obra_id=obra_fila_opts[obra_fila_lbl],
                status=None if req_status == "TODAS" else req_status,
            )
        except CanteraError as exc:
            st.error(clean_msg(exc))
            reqs = []

        if busca_req.strip():
            termo = busca_req.strip().lower()
            reqs = [
                r
                for r in reqs
                if termo in str(r.get("insumo_nome", "")).lower()
                or termo in str(r.get("obra_nome", "")).lower()
                or termo in str(r.get("solicitante_nome", "")).lower()
                or termo in str(r.get("id", ""))
            ]

        if not reqs:
            empty_state(
                "Nenhuma requisição corresponde aos filtros",
                "Ajuste a obra, a situação ou crie uma nova solicitação na aba anterior.",
                eyebrow="Fila de aprovação",
            )
        else:
            reqs_page = paginate_records(reqs, key="f3_fila_list", page_size=10)
            for r in reqs_page:
                with st.container(border=True):
                    c1, c2, c3 = st.columns([4, 2, 1.5])
                    with c1:
                        st.markdown(
                            f"**#{r['id']} • {r.get('insumo_nome', 'Insumo')}** "
                            f"({fmt_qty(r.get('quantidade_solicitada'), r.get('unidade_medida', ''))})"
                        )
                        st.caption(
                            f"Obra: {r.get('obra_nome')} • Etapa: {r.get('etapa_nome')} • Solicitante: {r.get('solicitante_nome', '—')} • {fmt_date(r.get('created_at'))}"
                        )
                    with c2:
                        if r.get("alerta_estouro"):
                            render_badge("Alerta desperdício", "danger")
                        else:
                            render_badge("Dentro do previsto", "success")
                    with c3:
                        render_badge(r["status"], map_status_variant(r["status"]))

                    if r.get("justificativa"):
                        st.caption(f"Justificativa: {r['justificativa']}")

                    if r["status"] == "PENDENTE":
                        try:
                            sobras = compras_service.sugerir_realocacao_interna(r["id"])
                        except CanteraError:
                            sobras = []

                        if sobras:
                            st.info(
                                "Sobras disponíveis em outras obras (avalie transferir em vez de comprar): "
                                + ", ".join(
                                    f"{s.get('obra_nome')} ({fmt_qty(s.get('saldo_disponivel'), r.get('unidade_medida', ''))})"
                                    for s in sobras
                                )
                            )

                        b1, b2, b3 = st.columns(3)
                        with b1:
                            if st.button("Aprovar para compra", key=f"f3_apr_{r['id']}", type="primary", use_container_width=True):
                                _dialog_aprovar_compra(r)
                        with b2:
                            if st.button(
                                "Atender com sobra",
                                help="Atende a requisição com material excedente de outra obra, sem gerar nova compra.",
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
    @st.dialog("Confirmar recebimento de pedido")
    def _dialog_receber_pedido(ped: dict) -> None:
        st.markdown(f"**Pedido #{ped['id']}** — {ped.get('obra_nome')} • {ped.get('fornecedor_nome')}")
        st.markdown(f"Valor total: **{fmt_brl(ped.get('valor_total'))}**")
        st.caption(
            "Ao confirmar, o material entra no estoque da obra (com recálculo do custo médio) "
            "e uma conta a pagar é gerada para o fornecedor."
        )
        dt_rec = st.date_input("Data de recebimento *", value=date.today(), format="DD/MM/YYYY", key=f"dlg_rec_dt_{ped['id']}")
        dt_venc = st.date_input("Vencimento da fatura (Contas a pagar) *", value=date.today(), format="DD/MM/YYYY", key=f"dlg_rec_venc_{ped['id']}")
        if st.button("Confirmar entrada no estoque e financeiro", type="primary", use_container_width=True):
            run_action(
                compras_service.receber_pedido_compra,
                f"Pedido #{ped['id']} recebido. Estoque e financeiro atualizados.",
                pedido_compra_id=ped["id"],
                data_recebimento=dt_rec,
                data_vencimento=dt_venc,
                actor=actor,
            )

    @st.dialog("Cancelar pedido de compra")
    def _dialog_cancelar_pedido(ped_id: int) -> None:
        st.warning(f"Confirma o cancelamento irreversível do pedido #{ped_id}?")
        if st.button("Confirmar cancelamento", type="primary", use_container_width=True):
            run_action(
                compras_service.cancelar_pedido_compra,
                f"Pedido #{ped_id} cancelado.",
                pedido_compra_id=ped_id,
                actor=actor,
            )

    obra_po_opts = {"Todas as obras": None} | {f"#{o['id']} — {o['nome']}": int(o["id"]) for o in obras}
    cp1, cp2, cp3 = st.columns([2, 1.5, 2])
    with cp1:
        obra_po_lbl = st.selectbox(
            "Obra",
            options=list(obra_po_opts.keys()),
            index=resolve_obra_default_index(obra_po_opts, active_obra_id),
            key="f3_po_obra",
        )
    with cp2:
        po_status_sel = st.selectbox("Situação", options=["TODOS", "ABERTO", "RECEBIDO", "CANCELADO"], key="f3_po_status")
    with cp3:
        busca_po = st.text_input("Buscar", placeholder="Buscar por fornecedor, pedido ou obra", key="f3_po_busca")

    render_filter_chips(
        {
            "Obra": obra_po_lbl if obra_po_opts[obra_po_lbl] is not None else "",
            "Situação": po_status_sel if po_status_sel != "TODOS" else "",
            "Busca": busca_po.strip(),
        },
        clear_button_key="f3_po_clear",
        reset_keys=("f3_po_status", "f3_po_busca"),
    )

    if is_admin and obras and fornecedores and insumos:
        with st.expander("Novo pedido de compra direto", expanded=False):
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
                    po_prc = st.number_input("Preço unitário (R$) *", min_value=0.01, value=10.0, step=1.0, format="%.2f")
                    po_dt = st.date_input("Data do pedido *", value=date.today(), format="DD/MM/YYYY")
                po_obs = st.text_input("Observação")
                if st.form_submit_button("Criar pedido de compra", type="primary"):
                    run_action(
                        compras_service.criar_pedido_compra,
                        "Pedido de compra criado com sucesso.",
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
        st.error(clean_msg(exc))
        pedidos = []

    if busca_po.strip():
        termo_po = busca_po.strip().lower()
        pedidos = [
            p
            for p in pedidos
            if termo_po in str(p.get("fornecedor_nome", "")).lower()
            or termo_po in str(p.get("obra_nome", "")).lower()
            or termo_po in str(p.get("id", ""))
        ]

    if not pedidos:
        empty_state(
            "Ainda não existem pedidos para os filtros selecionados",
            "Emita um pedido direto ou aprove uma solicitação na fila de aprovação.",
            eyebrow="Pedidos de compra",
        )
    else:
        pedidos_page = paginate_records(pedidos, key="f3_po_list", page_size=10)
        for p in pedidos_page:
            with st.container(border=True):
                hc1, hc2, hc3 = st.columns([4, 2, 1.5])
                with hc1:
                    st.markdown(f"**Pedido #{p['id']}** — {p.get('obra_nome')} • {p.get('fornecedor_nome')}")
                    st.caption(f"Data do pedido: {fmt_date(p.get('data_pedido'))}")
                with hc2:
                    render_html(num_html(fmt_brl(p.get("valor_total"))))
                with hc3:
                    render_badge(p["status"], map_status_variant(p["status"]))

                if p["status"] == "ABERTO":
                    ba1, ba2, _ = st.columns([1.6, 1.2, 2])
                    with ba1:
                        if can_receive and st.button(
                            "Confirmar recebimento",
                            key=f"f3_rec_{p['id']}",
                            type="primary",
                            use_container_width=True,
                        ):
                            _dialog_receber_pedido(p)
                    with ba2:
                        if is_admin and st.button(
                            "Cancelar pedido",
                            key=f"f3_can_po_{p['id']}",
                            use_container_width=True,
                        ):
                            _dialog_cancelar_pedido(p["id"])
