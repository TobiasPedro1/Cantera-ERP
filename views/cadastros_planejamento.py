"""Cadastros Base e Planejamento de Obras."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pandas as pd
import streamlit as st

from config.auth import require_auth
from services import cadastros_service
from services.exceptions import CanteraError
from ui.helpers import (
    clean_msg,
    empty_state,
    fmt_brl,
    fmt_date,
    fmt_qty,
    get_active_obra_id,
    page_header,
    render_filter_chips,
    render_structured_error,
    resolve_obra_default_index,
    run_action,
    section_label,
)

actor = require_auth(render_sidebar=False)
is_admin = actor["perfil"] == "ENGENHEIRO_ADMIN"
active_obra_id = get_active_obra_id()

page_header(
    "Cadastros e obras",
    "Gerencie obras, etapas, previsão de insumos, catálogo de materiais, clientes, fornecedores e equipe.",
    breadcrumb="Início / Cadastros",
)

if not is_admin:
    st.info("Modo consulta: apenas o perfil Engenheiro Admin pode criar ou alterar cadastros base.")

tab_obras, tab_insumos, tab_clientes, tab_fornecedores, tab_funcionarios = st.tabs(
    [
        "Obras e etapas",
        "Insumos",
        "Clientes",
        "Fornecedores",
        "Funcionários",
    ]
)

# ==============================================================================
# ABA 1: OBRAS & ETAPAS / PREVISÃO DE INSUMOS
# ==============================================================================
with tab_obras:
    col_f1, col_f2 = st.columns([1.8, 2.5])
    with col_f1:
        status_opts = ["TODAS", "ORCAMENTO", "ATIVA", "EM_ANDAMENTO", "PAUSADA", "CONCLUIDA", "CANCELADA"]
        status_sel = st.selectbox("Situação da obra", options=status_opts, key="f1_obra_status")
    with col_f2:
        busca_obra = st.text_input("Buscar obra", placeholder="Buscar por nome da obra ou cliente", key="f1_obra_busca")

    render_filter_chips(
        {
            "Situação": status_sel if status_sel != "TODAS" else "",
            "Busca": busca_obra.strip(),
        },
        clear_button_key="f1_obra_clear",
        reset_keys=("f1_obra_status", "f1_obra_busca"),
    )

    try:
        obras = cadastros_service.listar_obras(
            status_filtro=None if status_sel == "TODAS" else status_sel,
            actor=actor,
        )
        clientes_ativos = cadastros_service.listar_clientes(apenas_ativos=True, actor=actor)
        usuarios_ativos = cadastros_service.listar_usuarios_ativos(actor=actor)
        insumos_ativos = cadastros_service.listar_insumos(apenas_ativos=True, actor=actor)
    except CanteraError as exc:
        render_structured_error(
            what=clean_msg(exc),
            impact="Não foi possível carregar as informações de cadastros.",
            action="Verifique suas permissões ou tente recarregar a página.",
        )
        st.stop()

    if busca_obra.strip():
        termo_o = busca_obra.strip().lower()
        obras = [
            o
            for o in obras
            if termo_o in str(o.get("nome", "")).lower()
            or termo_o in str(o.get("cliente_nome", "")).lower()
            or termo_o in str(o.get("id", ""))
        ]

    if is_admin:
        with st.expander("Cadastrar nova obra", expanded=False):
            if not clientes_ativos:
                st.warning("Cadastre ao menos um cliente ativo na aba Clientes antes de criar uma obra.")
            else:
                with st.form("form_nova_obra", clear_on_submit=True):
                    c1, c2 = st.columns(2)
                    cliente_map = {f"{c['nome_razao_social']} (#{c['id']})": c["id"] for c in clientes_ativos}
                    resp_map = {f"{u['nome']} ({u['perfil']})": u["id"] for u in usuarios_ativos}

                    with c1:
                        nome_obra = st.text_input("Nome da obra *")
                        cliente_label = st.selectbox("Cliente *", options=list(cliente_map.keys()))
                        endereco_obra = st.text_input("Endereço / Localização")
                        resp_label = st.selectbox("Responsável técnico", options=list(resp_map.keys()))
                    with c2:
                        valor_contrato = st.number_input("Valor do contrato (R$)", min_value=0.0, step=1000.0, format="%.2f")
                        orcamento_prev = st.number_input("Orçamento de custo previsto (R$)", min_value=0.0, step=1000.0, format="%.2f")
                        dt_ini = st.date_input("Data de início", value=date.today())
                        dt_fim = st.date_input("Previsão de término", value=date.today())

                    if st.form_submit_button("Criar obra", type="primary"):
                        run_action(
                            cadastros_service.criar_obra,
                            "Obra cadastrada com sucesso.",
                            actor=actor,
                            cliente_id=cliente_map[cliente_label],
                            nome=nome_obra,
                            endereco=endereco_obra or None,
                            valor_contrato=Decimal(str(valor_contrato)),
                            orcamento_custo_previsto=Decimal(str(orcamento_prev)),
                            data_inicio=dt_ini,
                            data_previsao_fim=dt_fim,
                            responsavel_id=resp_map[resp_label],
                        )

    if not obras:
        empty_state(
            "Nenhuma obra encontrada",
            "Ajuste o filtro acima ou cadastre uma nova obra para iniciar o planejamento.",
            eyebrow="Obras",
        )
    else:
        df_obras = pd.DataFrame(
            [
                {
                    "ID": o["id"],
                    "Obra": o["nome"],
                    "Cliente": o.get("cliente_nome") or f"#{o['cliente_id']}",
                    "Situação": o["status"],
                    "Contrato": float(o.get("valor_contrato") or 0),
                    "Orçamento previsto": float(o.get("orcamento_custo_previsto") or 0),
                    "Início": fmt_date(o.get("data_inicio")),
                    "Prev. término": fmt_date(o.get("data_previsao_fim")),
                }
                for o in obras
            ]
        )
        st.dataframe(
            df_obras,
            use_container_width=True,
            hide_index=True,
            column_config={
                "ID": st.column_config.NumberColumn("ID", width="small"),
                "Contrato": st.column_config.NumberColumn("Contrato", format="R$ %.2f"),
                "Orçamento previsto": st.column_config.NumberColumn("Orçamento previsto", format="R$ %.2f"),
            },
        )

        st.divider()
        section_label("Planejamento de etapas e previsão de insumos")
        obra_sel_map = {f"#{o['id']} — {o['nome']} ({o['status']})": o for o in obras}
        obra_sel_id_map = {lbl: int(o["id"]) for lbl, o in obra_sel_map.items()}
        obra_sel_label = st.selectbox(
            "Selecione a obra para planejar",
            options=list(obra_sel_map.keys()),
            index=resolve_obra_default_index(obra_sel_id_map, active_obra_id),
            key="f1_plan_obra",
        )
        obra_sel = obra_sel_map[obra_sel_label]

        try:
            etapas = cadastros_service.listar_etapas_obra(obra_sel["id"], actor=actor)
            resumo_orc = cadastros_service.calcular_resumo_orcamento_obra(obra_sel["id"], actor=actor)
        except CanteraError as exc:
            st.error(clean_msg(exc))
            st.stop()

        k1, k2, k3, k4 = st.columns(4)
        with k1:
            with st.container(border=True):
                st.metric("Orçamento da obra", fmt_brl(resumo_orc.get("orcamento_obra")))
        with k2:
            with st.container(border=True):
                st.metric("Materiais previstos", fmt_brl(resumo_orc.get("total_materiais_previstos")))
        with k3:
            with st.container(border=True):
                st.metric("Mão de obra prevista", fmt_brl(resumo_orc.get("total_mao_obra_prevista")))
        with k4:
            with st.container(border=True):
                st.metric("Total planejado (Etapas)", fmt_brl(resumo_orc.get("total_previsto_etapas")))

        if is_admin:
            with st.expander("Adicionar etapa à obra", expanded=False):
                with st.form("form_nova_etapa", clear_on_submit=True):
                    ec1, ec2, ec3 = st.columns([3, 1, 2])
                    with ec1:
                        nome_etapa = st.text_input("Nome da etapa *", placeholder="Ex.: Fundação, Alvenaria, Cobertura")
                    with ec2:
                        ordem_etapa = st.number_input("Ordem", min_value=1, value=len(etapas) + 1, step=1)
                    with ec3:
                        custo_mo_prev = st.number_input("Custo mão de obra previsto (R$)", min_value=0.0, step=500.0, format="%.2f")
                    if st.form_submit_button("Criar etapa", type="primary"):
                        run_action(
                            cadastros_service.criar_etapa_obra,
                            "Etapa adicionada com sucesso.",
                            actor=actor,
                            obra_id=obra_sel["id"],
                            nome=nome_etapa,
                            ordem=int(ordem_etapa),
                            custo_mao_obra_previsto=Decimal(str(custo_mo_prev)),
                        )

        if not etapas:
            empty_state(
                "Esta obra ainda não possui etapas",
                "Adicione a primeira etapa acima para estruturar o cronograma físico e a previsão de insumos.",
                eyebrow="Etapas",
            )
        else:
            df_etapas = pd.DataFrame(
                [
                    {
                        "Ordem": e["ordem"],
                        "Etapa": e["nome"],
                        "Avanço físico": float(e.get("percentual_concluido") or 0),
                        "Mão de obra prevista": float(e.get("custo_mao_obra_previsto") or 0),
                    }
                    for e in etapas
                ]
            )
            st.dataframe(
                df_etapas,
                use_container_width=True,
                hide_index=True,
                column_config={
                    "Avanço físico": st.column_config.ProgressColumn(
                        "Avanço físico", min_value=0, max_value=100, format="%.1f%%"
                    ),
                    "Mão de obra prevista": st.column_config.NumberColumn(
                        "Mão de obra prevista", format="R$ %.2f"
                    ),
                },
            )

            etapa_map = {f"{e['ordem']}. {e['nome']} (#{e['id']})": e for e in etapas}
            etapa_label = st.selectbox("Selecione a etapa para gerenciar insumos previstos", options=list(etapa_map.keys()))
            etapa_sel = etapa_map[etapa_label]

            try:
                previstos = cadastros_service.listar_insumos_previstos_etapa(etapa_sel["id"], actor=actor)
            except CanteraError as exc:
                st.error(clean_msg(exc))
                previstos = []

            if is_admin and insumos_ativos:
                with st.form("form_prev_insumo", clear_on_submit=True):
                    pc1, pc2, pc3 = st.columns([3, 2, 1])
                    ins_map = {
                        f"{i['codigo_sku']} — {i['nome']} ({i['unidade_medida']})": i["id"]
                        for i in insumos_ativos
                    }
                    with pc1:
                        ins_label = st.selectbox("Insumo *", options=list(ins_map.keys()))
                    with pc2:
                        qtd_prev = st.number_input("Quantidade prevista *", min_value=0.001, step=1.0, format="%.3f")
                    with pc3:
                        st.write("")
                        st.write("")
                        submit_prev = st.form_submit_button("Salvar previsão", type="primary", use_container_width=True)
                    if submit_prev:
                        run_action(
                            cadastros_service.salvar_insumo_previsto,
                            "Previsão de insumo salva.",
                            actor=actor,
                            etapa_id=etapa_sel["id"],
                            insumo_id=ins_map[ins_label],
                            quantidade_prevista=Decimal(str(qtd_prev)),
                        )

            if not previstos:
                empty_state(
                    "Nenhum insumo previsto nesta etapa",
                    "Associe os materiais previstos para habilitar o controle preventivo de desperdício.",
                    eyebrow="Previsão de insumos",
                )
            else:
                df_prev = pd.DataFrame(
                    [
                        {
                            "SKU": p.get("codigo_sku"),
                            "Insumo": p.get("insumo_nome"),
                            "Unidade": p.get("unidade_medida"),
                            "Qtd. prevista": fmt_qty(p.get("quantidade_prevista")),
                            "Custo ref.": float(p.get("custo_referencia") or 0),
                        }
                        for p in previstos
                    ]
                )
                st.dataframe(
                    df_prev,
                    use_container_width=True,
                    hide_index=True,
                    column_config={"Custo ref.": st.column_config.NumberColumn("Custo ref.", format="R$ %.2f")},
                )

                if is_admin:
                    col_rem1, col_rem2 = st.columns([3, 1])
                    rem_map = {f"{p.get('codigo_sku')} — {p.get('insumo_nome')}": p["insumo_id"] for p in previstos}
                    with col_rem1:
                        rem_label = st.selectbox("Remover previsão de insumo", options=list(rem_map.keys()), key="f1_rem_prev")
                    with col_rem2:
                        st.write("")
                        st.write("")
                        if st.button("Remover previsão", use_container_width=True):
                            run_action(
                                cadastros_service.remover_previsao_insumo,
                                "Previsão removida.",
                                actor=actor,
                                etapa_id=etapa_sel["id"],
                                insumo_id=rem_map[rem_label],
                            )


# ==============================================================================
# ABA 2: INSUMOS
# ==============================================================================
with tab_insumos:
    ci1, ci2, ci3 = st.columns([1.8, 2.2, 1.2])
    with ci1:
        cat_opts = ["TODAS", "MATERIAL", "FERRAMENTA", "EQUIPAMENTO", "EPI"]
        cat_sel = st.selectbox("Categoria", options=cat_opts, key="f1_ins_cat")
    with ci2:
        busca_ins = st.text_input("Buscar insumo", placeholder="Buscar por código SKU ou nome", key="f1_ins_busca")
    with ci3:
        st.write("")
        apenas_ativos_ins = st.checkbox("Apenas ativos", value=True, key="f1_ins_ativos")

    try:
        insumos = cadastros_service.listar_insumos(
            apenas_ativos=apenas_ativos_ins,
            categoria=None if cat_sel == "TODAS" else cat_sel,
            actor=actor,
        )
    except CanteraError as exc:
        st.error(clean_msg(exc))
        insumos = []

    if busca_ins.strip():
        termo_i = busca_ins.strip().lower()
        insumos = [
            i
            for i in insumos
            if termo_i in str(i.get("codigo_sku", "")).lower()
            or termo_i in str(i.get("nome", "")).lower()
        ]

    if is_admin:
        with st.expander("Novo insumo", expanded=False):
            with st.form("form_novo_insumo", clear_on_submit=True):
                ic1, ic2, ic3 = st.columns(3)
                with ic1:
                    sku = st.text_input("Código SKU *", placeholder="Ex.: CIM-CP2-50")
                    nome_ins = st.text_input("Nome do insumo *", placeholder="Ex.: Cimento CP-II 50kg")
                with ic2:
                    cat_ins = st.selectbox("Categoria *", options=["MATERIAL", "FERRAMENTA", "EQUIPAMENTO", "EPI"])
                    unid_ins = st.text_input("Unidade de medida *", placeholder="Ex.: saco, m3, kg, un")
                with ic3:
                    custo_ref = st.number_input("Custo referência (R$)", min_value=0.0, step=1.0, format="%.2f")
                if st.form_submit_button("Cadastrar insumo", type="primary"):
                    run_action(
                        cadastros_service.criar_insumo,
                        "Insumo cadastrado com sucesso.",
                        actor=actor,
                        codigo_sku=sku,
                        nome=nome_ins,
                        categoria=cat_ins,
                        unidade_medida=unid_ins,
                        custo_referencia=Decimal(str(custo_ref)),
                    )

    if not insumos:
        empty_state("Nenhum insumo encontrado", "Cadastre novos insumos ou altere os filtros.", eyebrow="Insumos")
    else:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "ID": i["id"],
                        "SKU": i["codigo_sku"],
                        "Nome": i["nome"],
                        "Categoria": i["categoria"],
                        "Unidade": i["unidade_medida"],
                        "Custo ref.": float(i.get("custo_referencia") or 0),
                        "Ativo": bool(i.get("ativo")),
                    }
                    for i in insumos
                ]
            ),
            use_container_width=True,
            hide_index=True,
            column_config={"Custo ref.": st.column_config.NumberColumn("Custo ref.", format="R$ %.2f")},
        )


# ==============================================================================
# ABA 3: CLIENTES
# ==============================================================================
with tab_clientes:
    cc_f1, cc_f2 = st.columns([3, 1.2])
    with cc_f1:
        busca_cli = st.text_input("Buscar cliente", placeholder="Buscar por razão social ou CPF/CNPJ", key="f1_cli_busca")
    with cc_f2:
        st.write("")
        apenas_ativos_cli = st.checkbox("Apenas ativos", value=True, key="f1_cli_ativos")
    try:
        clientes = cadastros_service.listar_clientes(apenas_ativos=apenas_ativos_cli, actor=actor)
    except CanteraError as exc:
        st.error(clean_msg(exc))
        clientes = []

    if busca_cli.strip():
        termo_c = busca_cli.strip().lower()
        clientes = [
            c
            for c in clientes
            if termo_c in str(c.get("nome_razao_social", "")).lower()
            or termo_c in str(c.get("cpf_cnpj", "")).lower()
        ]

    if is_admin:
        with st.expander("Novo cliente", expanded=False):
            with st.form("form_novo_cliente", clear_on_submit=True):
                cc1, cc2 = st.columns(2)
                with cc1:
                    nome_cli = st.text_input("Nome / Razão social *")
                    doc_cli = st.text_input("CPF / CNPJ *")
                with cc2:
                    tel_cli = st.text_input("Telefone")
                    email_cli = st.text_input("E-mail")
                if st.form_submit_button("Cadastrar cliente", type="primary"):
                    run_action(
                        cadastros_service.criar_cliente,
                        "Cliente cadastrado com sucesso.",
                        actor=actor,
                        nome_razao_social=nome_cli,
                        cpf_cnpj=doc_cli,
                        telefone=tel_cli or None,
                        email=email_cli or None,
                    )

    if not clientes:
        empty_state("Nenhum cliente cadastrado", "Adicione um cliente para vincular novas obras.", eyebrow="Clientes")
    else:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "ID": c["id"],
                        "Nome / Razão social": c["nome_razao_social"],
                        "CPF/CNPJ": c["cpf_cnpj"],
                        "Telefone": c.get("telefone") or "—",
                        "E-mail": c.get("email") or "—",
                        "Ativo": bool(c.get("ativo")),
                    }
                    for c in clientes
                ]
            ),
            use_container_width=True,
            hide_index=True,
        )


# ==============================================================================
# ABA 4: FORNECEDORES
# ==============================================================================
with tab_fornecedores:
    cf_1, cf_2 = st.columns([3, 1.2])
    with cf_1:
        busca_forn = st.text_input("Buscar fornecedor", placeholder="Buscar por razão social, CNPJ ou categoria", key="f1_forn_busca")
    with cf_2:
        st.write("")
        apenas_ativos_forn = st.checkbox("Apenas ativos", value=True, key="f1_forn_ativos")
    try:
        fornecedores = cadastros_service.listar_fornecedores(apenas_ativos=apenas_ativos_forn, actor=actor)
    except CanteraError as exc:
        st.error(clean_msg(exc))
        fornecedores = []

    if busca_forn.strip():
        termo_f = busca_forn.strip().lower()
        fornecedores = [
            f
            for f in fornecedores
            if termo_f in str(f.get("nome_razao_social", "")).lower()
            or termo_f in str(f.get("cnpj", "")).lower()
            or termo_f in str(f.get("categoria", "")).lower()
        ]

    if is_admin:
        with st.expander("Novo fornecedor", expanded=False):
            with st.form("form_novo_fornecedor", clear_on_submit=True):
                fc1, fc2 = st.columns(2)
                with fc1:
                    nome_forn = st.text_input("Razão social *")
                    cnpj_forn = st.text_input("CNPJ *")
                    cat_forn = st.text_input("Categoria / Especialidade", placeholder="Ex.: Materiais básicos")
                with fc2:
                    tel_forn = st.text_input("Telefone")
                    email_forn = st.text_input("E-mail")
                if st.form_submit_button("Cadastrar fornecedor", type="primary"):
                    run_action(
                        cadastros_service.criar_fornecedor,
                        "Fornecedor cadastrado com sucesso.",
                        actor=actor,
                        nome_razao_social=nome_forn,
                        cnpj=cnpj_forn,
                        categoria=cat_forn or None,
                        telefone=tel_forn or None,
                        email=email_forn or None,
                    )

    if not fornecedores:
        empty_state("Nenhum fornecedor cadastrado", "Cadastre fornecedores para emitir pedidos de compra.", eyebrow="Fornecedores")
    else:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "ID": f["id"],
                        "Razão social": f["nome_razao_social"],
                        "CNPJ": f["cnpj"],
                        "Categoria": f.get("categoria") or "—",
                        "Telefone": f.get("telefone") or "—",
                        "E-mail": f.get("email") or "—",
                        "Ativo": bool(f.get("ativo")),
                    }
                    for f in fornecedores
                ]
            ),
            use_container_width=True,
            hide_index=True,
        )


# ==============================================================================
# ABA 5: FUNCIONÁRIOS
# ==============================================================================
with tab_funcionarios:
    cfn_1, cfn_2 = st.columns([3, 1.2])
    with cfn_1:
        busca_func = st.text_input("Buscar funcionário", placeholder="Buscar por nome ou função", key="f1_func_busca")
    with cfn_2:
        st.write("")
        apenas_ativos_func = st.checkbox("Apenas ativos", value=True, key="f1_func_ativos")
    try:
        funcionarios = cadastros_service.listar_funcionarios(apenas_ativos=apenas_ativos_func, actor=actor)
    except CanteraError as exc:
        st.error(clean_msg(exc))
        funcionarios = []

    if busca_func.strip():
        termo_fn = busca_func.strip().lower()
        funcionarios = [
            fn
            for fn in funcionarios
            if termo_fn in str(fn.get("nome", "")).lower()
            or termo_fn in str(fn.get("funcao", "")).lower()
        ]

    if is_admin:
        with st.expander("Novo funcionário", expanded=False):
            with st.form("form_novo_funcionario", clear_on_submit=True):
                fnc1, fnc2, fnc3 = st.columns(3)
                with fnc1:
                    nome_func = st.text_input("Nome completo *")
                with fnc2:
                    funcao_func = st.text_input("Função *", placeholder="Ex.: Pedreiro, Servente, Eletricista")
                with fnc3:
                    diaria_func = st.number_input("Valor diária atual (R$) *", min_value=0.01, step=10.0, format="%.2f")
                if st.form_submit_button("Cadastrar funcionário", type="primary"):
                    run_action(
                        cadastros_service.criar_funcionario,
                        "Funcionário cadastrado com sucesso.",
                        actor=actor,
                        nome=nome_func,
                        funcao=funcao_func,
                        valor_diaria_atual=Decimal(str(diaria_func)),
                    )

    if not funcionarios:
        empty_state("Nenhum funcionário cadastrado", "Cadastre colaboradores para registrar apontamentos de diária.", eyebrow="Equipe")
    else:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "ID": fn["id"],
                        "Nome": fn["nome"],
                        "Função": fn["funcao"],
                        "Diária atual": float(fn.get("valor_diaria_atual") or 0),
                        "Ativo": bool(fn.get("ativo")),
                    }
                    for fn in funcionarios
                ]
            ),
            use_container_width=True,
            hide_index=True,
            column_config={"Diária atual": st.column_config.NumberColumn("Diária atual", format="R$ %.2f")},
        )
