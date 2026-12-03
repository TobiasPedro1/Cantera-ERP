from decimal import Decimal

import pandas as pd
import plotly.express as px
import streamlit as st

from services import bi_service
from ui.components import empty_state, page_header, section_label


def _money(value: object) -> str:
    amount = Decimal(str(value or 0))
    text = f"{amount:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {text}"


page_header(
    "Visão geral",
    "Central de operações",
    "Acompanhe desempenho financeiro, consumo e sinais de atenção em todas as obras.",
    "Dados em tempo real",
)

try:
    with st.spinner("Carregando indicadores operacionais…"):
        summaries = bi_service.obter_resumo_financeiro_obras()
except Exception:
    st.error(
        "Não foi possível carregar os indicadores. Verifique a conexão com o banco de dados "
        "e tente novamente."
    )
    empty_state(
        "Conexão necessária",
        "Os dados operacionais estão temporariamente indisponíveis",
        "Assim que a conexão for restabelecida, os indicadores e alertas aparecerão aqui.",
    )
    st.stop()

if not summaries:
    empty_state(
        "Primeiros passos",
        "Ainda não existem obras para acompanhar",
        "Cadastre uma obra e seus lançamentos para começar a acompanhar os indicadores.",
    )
    st.stop()

options = {"Todas as obras": None}
options.update({row["obra_nome"]: row["obra_id"] for row in summaries})
filter_col, period_col, context_col = st.columns([2.2, 1.4, 2.4])
with filter_col:
    selected_name = st.selectbox("Obra", options.keys())
with period_col:
    st.selectbox("Período", ["Acumulado", "Este mês", "Este trimestre", "Este ano"])
with context_col:
    st.text_input("Buscar indicador", placeholder="Ex.: orçamento, despesas ou consumo")

selected_id = options[selected_name]
filtered = [row for row in summaries if selected_id is None or row["obra_id"] == selected_id]

budget = sum(Decimal(str(row.get("orcamento_custo_previsto") or 0)) for row in filtered)
expenses = sum(Decimal(str(row.get("despesas_externas") or 0)) for row in filtered)
revenue = sum(Decimal(str(row.get("receitas_clientes") or 0)) for row in filtered)
result = sum(Decimal(str(row.get("resultado_liquido_obra") or 0)) for row in filtered)
committed_pct = (expenses / budget * 100) if budget else Decimal("0")

section_label("Indicadores principais")
metrics = st.columns(4)
metrics[0].metric("Orçamento previsto", _money(budget), help="Custo previsto das obras selecionadas.")
metrics[1].metric(
    "Despesas externas",
    _money(expenses),
    f"{committed_pct:.1f}% do orçamento".replace(".", ","),
)
metrics[2].metric("Receitas de clientes", _money(revenue))
metrics[3].metric("Resultado líquido", _money(result))

st.write("")
chart_col, attention_col = st.columns([1.75, 1], gap="large")
with chart_col:
    section_label("Desempenho por obra")
    chart_data = pd.DataFrame(
        {
            "Obra": [row["obra_nome"] for row in filtered],
            "Orçamento": [float(row.get("orcamento_custo_previsto") or 0) for row in filtered],
            "Despesas": [float(row.get("despesas_externas") or 0) for row in filtered],
        }
    )
    chart_long = chart_data.melt("Obra", var_name="Indicador", value_name="Valor")
    figure = px.bar(
        chart_long,
        x="Obra",
        y="Valor",
        color="Indicador",
        barmode="group",
        color_discrete_map={"Orçamento": "#176B87", "Despesas": "#D97706"},
    )
    figure.update_layout(
        height=360,
        margin=dict(l=10, r=10, t=20, b=10),
        paper_bgcolor="#FFFFFF",
        plot_bgcolor="#FFFFFF",
        font=dict(family="Inter", color="#637080"),
        legend_title_text="",
        yaxis_title=None,
        xaxis_title=None,
        hovermode="x unified",
    )
    figure.update_yaxes(gridcolor="#E8EDF1", tickprefix="R$ ")
    st.plotly_chart(figure, use_container_width=True)

with attention_col:
    section_label("Pontos de atenção")
    alerts = [
        row
        for row in filtered
        if Decimal(str(row.get("despesas_externas") or 0))
        > Decimal(str(row.get("orcamento_custo_previsto") or 0))
    ]
    if alerts:
        for row in alerts:
            with st.container(border=True):
                st.markdown(f"**{row['obra_nome']}**")
                st.caption("Despesas acima do orçamento previsto")
                st.markdown(
                    f"**{_money(row.get('despesas_externas'))}** de "
                    f"{_money(row.get('orcamento_custo_previsto'))}"
                )
    else:
        empty_state(
            "Monitoramento",
            "Nenhum desvio crítico identificado",
            "As despesas das obras selecionadas estão dentro do orçamento previsto.",
        )

st.write("")
section_label("Resumo financeiro das obras")
table = pd.DataFrame(filtered).rename(
    columns={
        "obra_nome": "Obra",
        "obra_status": "Situação",
        "orcamento_custo_previsto": "Orçamento",
        "receitas_clientes": "Receitas",
        "despesas_externas": "Despesas",
        "resultado_liquido_obra": "Resultado",
    }
)
visible = [column for column in ["Obra", "Situação", "Orçamento", "Receitas", "Despesas", "Resultado"] if column in table]
st.dataframe(
    table[visible],
    use_container_width=True,
    hide_index=True,
    column_config={
        "Orçamento": st.column_config.NumberColumn(format="R$ %.2f"),
        "Receitas": st.column_config.NumberColumn(format="R$ %.2f"),
        "Despesas": st.column_config.NumberColumn(format="R$ %.2f"),
        "Resultado": st.column_config.NumberColumn(format="R$ %.2f"),
    },
)
