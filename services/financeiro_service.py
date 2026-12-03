"""
Serviço Financeiro: Escrita Transacional, Liquidação, Cancelamento e Segregação Contábil (RN15/RN16).
Implementa:
- RFC-02 Seção 3.6 & 4: Motor financeiro transacional (criar_lancamento_tx, cancelar_lancamento_por_origem_tx,
  criar_lancamento_manual, liquidar_lancamento, cancelar_lancamento_manual, listar_lancamentos)
- RN15: Segregação contábil estrita (Centro de custo da Obra vs Fluxo consolidado da Empresa)
- RN16: Ciclo de vida financeiro e liquidação de títulos
"""
from datetime import date, datetime
from decimal import Decimal
import re
from typing import Any, Mapping, Optional

from config.database import transaction
from repositories import financeiro_repo, obras_repo
from services.exceptions import AuthorizationError, ConflictError, NotFoundError, ValidationError
from services.money import to_money
from services.rbac import PerfilUsuario, assert_roles, get_actor_id


TIPOS_LANCAMENTO = frozenset({"RECEITA", "DESPESA", "TRANSFERENCIA_CREDITO", "TRANSFERENCIA_DEBITO"})
NATUREZAS_LANCAMENTO = frozenset({"EXTERNO", "INTERNO"})
CATEGORIAS_LANCAMENTO = frozenset({
    "MEDICAO_CLIENTE",
    "COMPRA_MATERIAL",
    "MAO_DE_OBRA",
    "TRANSFERENCIA_OBRA",
    "DESPESA_ADMIN",
    "OUTROS",
})
STATUS_LANCAMENTO = frozenset({"PENDENTE", "LIQUIDADO", "CANCELADO"})


def parse_date(val: Any, field_name: str, *, required: bool = True) -> Optional[date]:
    """Converte `date`, `datetime` ou ISO string (`YYYY-MM-DD`) em `date`."""
    if val is None or (isinstance(val, str) and not val.strip()):
        if required:
            raise ValidationError(f"{field_name} é obrigatória.")
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    if isinstance(val, str):
        texto = val.strip()
        try:
            return date.fromisoformat(texto)
        except ValueError:
            if re.match(r"^\d{4}-\d{2}-\d{2}[T ]", texto):
                try:
                    return datetime.fromisoformat(texto).date()
                except ValueError:
                    pass
            raise ValidationError(f"{field_name} inválida: '{val}'. Use o formato YYYY-MM-DD.")
    raise ValidationError(f"{field_name} com formato não suportado: {type(val).__name__}.")


_parse_date = parse_date


def _parse_positive_int(valor: Any, nome_campo: str) -> int:
    if valor is None or isinstance(valor, (bool, float)):
        raise ValidationError(f"{nome_campo} inválido: '{valor}'.")
    if isinstance(valor, int):
        parsed = valor
    elif isinstance(valor, str):
        texto = valor.strip()
        if not re.fullmatch(r"[+-]?[0-9]+", texto):
            raise ValidationError(f"{nome_campo} inválido: '{valor}'.")
        parsed = int(texto)
    else:
        raise ValidationError(f"{nome_campo} inválido: '{valor}'.")
    if parsed <= 0:
        raise ValidationError(f"{nome_campo} deve ser um inteiro positivo.")
    return parsed


def _exigir_perfis(actor: Any, *allowed_roles: str) -> str:
    if actor is not None and not isinstance(actor, Mapping):
        raise AuthorizationError("Usuário não identificado para a operação.")
    assert_roles(actor, *allowed_roles)
    usuario_id = get_actor_id(actor).strip()
    if not usuario_id:
        raise ValidationError("Identificador do usuário (actor.id) é obrigatório para auditoria.")
    return usuario_id


def _money_or_zero(valor: Any, nome_campo: str) -> Decimal:
    return to_money(valor if valor is not None else 0, nome_campo)


def _normalizar_lancamento(row: Mapping[str, Any]) -> dict[str, Any]:
    out = dict(row)
    if out.get("valor") is not None:
        out["valor"] = to_money(out["valor"], "Valor do lançamento")
    return out


def _normalizar_enum_opcional(
    valor: Any,
    validos: frozenset[str],
    nome_campo: str,
) -> Optional[str]:
    if valor is None:
        return None
    if not isinstance(valor, str):
        raise ValidationError(f"{nome_campo} inválido no filtro: '{valor}'.")
    norm = valor.strip().upper()
    if not norm:
        return None
    if norm not in validos:
        raise ValidationError(f"{nome_campo} inválido no filtro: '{valor}'.")
    return norm


# ==============================================================================
# NÚCLEO TRANSACIONAL COMPOSABLE (*_tx)
# ==============================================================================

def criar_lancamento_tx(
    cur: Any,
    *,
    obra_id: Optional[int],
    tipo: str,
    natureza: str,
    categoria: str,
    descricao: str,
    valor: Any,
    data_competencia: date | str,
    data_vencimento: date | str,
    usuario_id: str,
    status: str = "PENDENTE",
    data_pagamento: Optional[date | str] = None,
    origem_tabela: Optional[str] = None,
    origem_id: Optional[int] = None,
) -> dict[str, Any]:
    """
    Cria um lançamento financeiro dentro da transação/cursor informado (`cur`).
    Valida precisão Decimal (G1), valor > 0, coerência (natureza, tipo, obra_id)
    espelhando ck_lancamento_natureza_tipo, e exigência de data_pagamento quando LIQUIDADO.
    """
    if not isinstance(usuario_id, str) or not usuario_id.strip():
        raise ValidationError("Identificador do usuário (usuario_id) é obrigatório.")
    usuario_id_limpo = usuario_id.strip()

    if not isinstance(descricao, str) or not descricao.strip():
        raise ValidationError("Descrição do lançamento financeiro é obrigatória.")
    desc_limpa = descricao.strip()
    if len(desc_limpa) > 255:
        raise ValidationError("Descrição do lançamento financeiro deve ter no máximo 255 caracteres.")

    obra_id_norm = _parse_positive_int(obra_id, "obra_id") if obra_id is not None else None

    valor_dec = to_money(valor, "Valor do lançamento")
    if valor_dec <= Decimal("0.00"):
        raise ValidationError("Valor do lançamento financeiro deve ser maior que zero.")

    tipo_norm = (tipo if isinstance(tipo, str) else "").strip().upper()
    if tipo_norm not in TIPOS_LANCAMENTO:
        raise ValidationError(f"Tipo de lançamento inválido: '{tipo}'.")

    natureza_norm = (natureza if isinstance(natureza, str) else "").strip().upper()
    if natureza_norm not in NATUREZAS_LANCAMENTO:
        raise ValidationError(f"Natureza financeira inválida: '{natureza}'.")

    categoria_norm = (categoria if isinstance(categoria, str) else "").strip().upper()
    if categoria_norm not in CATEGORIAS_LANCAMENTO:
        raise ValidationError(f"Categoria financeira inválida: '{categoria}'.")

    status_norm = (status if isinstance(status, str) else "").strip().upper()
    if status_norm not in ("PENDENTE", "LIQUIDADO"):
        raise ValidationError(f"Status inicial de lançamento inválido: '{status}'.")

    # Coerência contábil (espelha ck_lancamento_natureza_tipo / chk_fin_coerencia_natureza)
    if natureza_norm == "INTERNO":
        if tipo_norm not in ("TRANSFERENCIA_CREDITO", "TRANSFERENCIA_DEBITO"):
            raise ValidationError(
                f"Lançamento INTERNO exige tipo TRANSFERENCIA_CREDITO ou TRANSFERENCIA_DEBITO (recebido: '{tipo_norm}')."
            )
        if obra_id_norm is None:
            raise ValidationError("Lançamento INTERNO exige obra_id vinculada.")
    else:
        if tipo_norm not in ("RECEITA", "DESPESA"):
            raise ValidationError(
                f"Lançamento EXTERNO exige tipo RECEITA ou DESPESA (recebido: '{tipo_norm}')."
            )

    dt_comp = _parse_date(data_competencia, "Data de competência", required=True)
    dt_venc = _parse_date(data_vencimento, "Data de vencimento", required=True)
    dt_pag = _parse_date(data_pagamento, "Data de pagamento", required=False)

    if status_norm == "LIQUIDADO" and dt_pag is None:
        raise ValidationError("Lançamento com status 'LIQUIDADO' exige data_pagamento.")
    if status_norm == "PENDENTE" and dt_pag is not None:
        raise ValidationError("Lançamento com status 'PENDENTE' não pode possuir data_pagamento.")

    if origem_tabela is not None and not isinstance(origem_tabela, str):
        raise ValidationError("origem_tabela inválida.")
    origem_tab_limpa = (
        origem_tabela.strip()
        if isinstance(origem_tabela, str) and origem_tabela.strip()
        else None
    )
    if origem_tab_limpa is not None and len(origem_tab_limpa) > 50:
        raise ValidationError("origem_tabela deve ter no máximo 50 caracteres.")
    origem_id_norm = _parse_positive_int(origem_id, "origem_id") if origem_id is not None else None
    if (origem_tab_limpa is None) != (origem_id_norm is None):
        raise ValidationError("origem_tabela e origem_id devem ser informados em conjunto.")

    with transaction(cur) as c:
        if obra_id_norm is not None:
            obra = obras_repo.buscar_obra_por_id(c, obra_id_norm)
            if not obra:
                raise NotFoundError(f"Obra #{obra_id_norm} não encontrada.")

        inserido = financeiro_repo.inserir_lancamento(
            c,
            obra_id=obra_id_norm,
            tipo=tipo_norm,
            natureza=natureza_norm,
            categoria=categoria_norm,
            descricao=desc_limpa,
            valor=valor_dec,
            data_competencia=dt_comp.isoformat(),
            data_vencimento=dt_venc.isoformat(),
            data_pagamento=dt_pag.isoformat() if dt_pag else None,
            status=status_norm,
            origem_tabela=origem_tab_limpa,
            origem_id=origem_id_norm,
            usuario_id=usuario_id_limpo,
        )
        return _normalizar_lancamento(inserido)


def cancelar_lancamento_por_origem_tx(cur: Any, origem_tabela: str, origem_id: int) -> int:
    """
    Cancela lançamentos financeiros PENDENTES vinculados a um registro de origem.
    Se houver lançamento já LIQUIDADO para a origem, aborta com ConflictError.
    Retorna a quantidade de lançamentos cancelados.
    """
    if not isinstance(origem_tabela, str) or not origem_tabela.strip():
        raise ValidationError("origem_tabela é obrigatória.")
    origem_tab = origem_tabela.strip()
    origem_id_norm = _parse_positive_int(origem_id, "origem_id")

    with transaction(cur) as c:
        vinculados = financeiro_repo.buscar_lancamentos_por_origem_com_lock(c, origem_tab, origem_id_norm)
        for lanc in vinculados:
            if lanc["status"] == "LIQUIDADO":
                raise ConflictError(
                    f"Não é possível cancelar lançamentos já liquidados vinculados a {origem_tab} #{origem_id_norm}."
                )
        return financeiro_repo.cancelar_lancamentos_pendentes_por_origem(c, origem_tab, origem_id_norm)


# ==============================================================================
# OPERAÇÕES PÚBLICAS DE ESCRITA E CICLO DE VIDA (RN16)
# ==============================================================================

def criar_lancamento_manual(
    obra_id: Optional[int],
    tipo: str,
    categoria: str,
    descricao: str,
    valor: Decimal | str | int,
    data_competencia: date | str,
    data_vencimento: date | str,
    actor: Mapping[str, Any],
    liquidar_agora: bool = False,
    data_pagamento: Optional[date | str] = None,
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    """
    Cria lançamento financeiro manual (natureza='EXTERNO', tipo IN ('RECEITA', 'DESPESA'),
    sem vínculo de origem). Permite obra_id=None para lançamentos da sede.
    """
    usuario_id = _exigir_perfis(actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.FINANCEIRO)
    obra_id_norm = _parse_positive_int(obra_id, "obra_id") if obra_id is not None else None

    tipo_norm = (tipo if isinstance(tipo, str) else "").strip().upper()
    if tipo_norm not in ("RECEITA", "DESPESA"):
        raise ValidationError("Lançamento manual permite apenas os tipos 'RECEITA' ou 'DESPESA'.")

    status_inicial = "LIQUIDADO" if liquidar_agora else "PENDENTE"

    with transaction(cur) as c:
        return criar_lancamento_tx(
            c,
            obra_id=obra_id_norm,
            tipo=tipo_norm,
            natureza="EXTERNO",
            categoria=categoria,
            descricao=descricao,
            valor=valor,
            data_competencia=data_competencia,
            data_vencimento=data_vencimento,
            usuario_id=usuario_id,
            status=status_inicial,
            data_pagamento=data_pagamento,
            origem_tabela=None,
            origem_id=None,
        )


def liquidar_lancamento(
    lancamento_id: int,
    data_pagamento: date | str,
    actor: Mapping[str, Any],
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    """
    RN16: Liquidação (baixa) de lançamento financeiro:
    - Exige perfil ENGENHEIRO_ADMIN ou FINANCEIRO.
    - Bloqueia registro com FOR UPDATE e exige status == 'PENDENTE'.
    """
    _exigir_perfis(actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.FINANCEIRO)
    lancamento_id_norm = _parse_positive_int(lancamento_id, "lancamento_id")
    dt_pag = _parse_date(data_pagamento, "Data de pagamento", required=True)

    with transaction(cur) as c:
        lancamento = financeiro_repo.buscar_lancamento_com_lock(c, lancamento_id_norm)
        if not lancamento:
            raise NotFoundError(f"Lançamento financeiro #{lancamento_id_norm} não encontrado.")

        if lancamento["status"] != "PENDENTE":
            raise ConflictError(
                f"Lançamento #{lancamento_id_norm} não pode ser liquidado porque seu status é '{lancamento['status']}'."
            )

        atualizado = financeiro_repo.liquidar_lancamento(c, lancamento_id_norm, dt_pag.isoformat())
        if not atualizado:
            raise NotFoundError(f"Lançamento financeiro #{lancamento_id_norm} não encontrado.")
        return _normalizar_lancamento(atualizado)


def cancelar_lancamento_manual(
    lancamento_id: int,
    actor: Mapping[str, Any],
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    """
    Cancela um lançamento manual pendente:
    - Exige perfil ENGENHEIRO_ADMIN ou FINANCEIRO.
    - Exige origem_tabela IS NULL (lançamentos automáticos devem ser cancelados pelo módulo de origem).
    - Exige status == 'PENDENTE'.
    """
    _exigir_perfis(actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.FINANCEIRO)
    lancamento_id_norm = _parse_positive_int(lancamento_id, "lancamento_id")

    with transaction(cur) as c:
        lancamento = financeiro_repo.buscar_lancamento_com_lock(c, lancamento_id_norm)
        if not lancamento:
            raise NotFoundError(f"Lançamento financeiro #{lancamento_id_norm} não encontrado.")

        if lancamento.get("origem_tabela") is not None:
            raise ValidationError(
                f"Lançamento #{lancamento_id_norm} possui origem automática ('{lancamento['origem_tabela']}') "
                "e só pode ser cancelado pelo serviço de origem."
            )

        if lancamento["status"] != "PENDENTE":
            raise ConflictError(
                f"Lançamento #{lancamento_id_norm} não pode ser cancelado porque seu status é '{lancamento['status']}'."
            )

        cancelado = financeiro_repo.cancelar_lancamento(c, lancamento_id_norm)
        if not cancelado:
            raise NotFoundError(f"Lançamento financeiro #{lancamento_id_norm} não encontrado.")
        return _normalizar_lancamento(cancelado)


# ==============================================================================
# CONSULTAS E SEGREGAÇÃO CONTÁBIL (RN15)
# ==============================================================================

def listar_lancamentos(
    obra_id: Optional[int] = None,
    natureza: Optional[str] = None,
    tipo: Optional[str] = None,
    status: Optional[str] = None,
    data_inicio: Optional[date | str] = None,
    data_fim: Optional[date | str] = None,
    apenas_sem_obra: bool = False,
    categoria: Optional[str] = None,
    cur: Optional[Any] = None,
    actor: Optional[Mapping[str, Any]] = None,
) -> list[dict[str, Any]]:
    _validar_ator_leitura_financeiro(actor)
    obra_id_norm = _parse_positive_int(obra_id, "obra_id") if obra_id is not None else None
    if apenas_sem_obra and obra_id_norm is not None:
        raise ValidationError("Filtros conflitantes: informe apenas 'obra_id' ou 'apenas_sem_obra=True'.")

    nat_norm = _normalizar_enum_opcional(natureza, NATUREZAS_LANCAMENTO, "Natureza")
    tipo_norm = _normalizar_enum_opcional(tipo, TIPOS_LANCAMENTO, "Tipo")
    status_norm = _normalizar_enum_opcional(status, STATUS_LANCAMENTO, "Status")
    cat_norm = _normalizar_enum_opcional(categoria, CATEGORIAS_LANCAMENTO, "Categoria")

    dt_ini = _parse_date(data_inicio, "Data inicial", required=False)
    dt_fim = _parse_date(data_fim, "Data final", required=False)
    if dt_ini and dt_fim and dt_fim < dt_ini:
        raise ValidationError("Data final não pode ser anterior à data inicial.")

    with transaction(cur) as c:
        rows = financeiro_repo.listar_lancamentos(
            c,
            obra_id=obra_id_norm,
            natureza=nat_norm,
            status=status_norm,
            tipo=tipo_norm,
            categoria=cat_norm,
            data_inicio=dt_ini.isoformat() if dt_ini else None,
            data_fim=dt_fim.isoformat() if dt_fim else None,
            apenas_sem_obra=apenas_sem_obra,
        )
        return [_normalizar_lancamento(r) for r in rows]


def obter_resultado_centro_custo_obra(
    obra_id: int,
    cur: Optional[Any] = None,
    actor: Optional[Mapping[str, Any]] = None,
) -> dict[str, Any]:
    """
    RN15: Resultado de uma Obra (Centro de Custo):
    Resultado = Receitas + Transferências Crédito - Despesas - Transferências Débito
    (Considera lançamentos não cancelados da obra).
    """
    _validar_ator_leitura_financeiro(actor)
    obra_id_norm = _parse_positive_int(obra_id, "obra_id")
    with transaction(cur) as c:
        obra = obras_repo.buscar_obra_por_id(c, obra_id_norm)
        if not obra:
            raise NotFoundError(f"Obra #{obra_id_norm} não encontrada.")

        raw = financeiro_repo.calcular_resultado_obra(c, obra_id_norm)
        total_receitas = _money_or_zero(raw.get("total_receitas"), "Total de receitas")
        total_despesas = _money_or_zero(raw.get("total_despesas"), "Total de despesas")
        creditos_transf = _money_or_zero(
            raw.get("creditos_transferencia"), "Créditos de transferência"
        )
        debitos_transf = _money_or_zero(
            raw.get("debitos_transferencia"), "Débitos de transferência"
        )
        resultado_liquido = to_money(
            total_receitas + creditos_transf - total_despesas - debitos_transf,
            "Resultado líquido da obra",
        )
        return {
            "obra_id": obra_id_norm,
            "obra_nome": obra["nome"],
            "valor_contrato": _money_or_zero(obra.get("valor_contrato"), "Valor do contrato"),
            "orcamento_custo_previsto": _money_or_zero(
                obra.get("orcamento_custo_previsto"), "Orçamento de custo previsto"
            ),
            "total_receitas": total_receitas,
            "total_despesas": total_despesas,
            "creditos_transferencia": creditos_transf,
            "debitos_transferencia": debitos_transf,
            "resultado_liquido": resultado_liquido,
        }


def obter_resultado_consolidado_empresa(
    cur: Optional[Any] = None,
    actor: Optional[Mapping[str, Any]] = None,
) -> dict[str, Any]:
    """
    RN15: Resultado Consolidado da Empresa:
    Filtra sempre WHERE natureza = 'EXTERNO' AND status <> 'CANCELADO'.
    Resultado = Receitas Externas - Despesas Externas.
    Transferências internas JAMAIS entram neste cálculo.
    """
    _validar_ator_leitura_financeiro(actor)
    with transaction(cur) as c:
        raw = financeiro_repo.calcular_resultado_consolidado_empresa(c)
    receitas = _money_or_zero(
        raw.get("total_receitas_externas"), "Total de receitas externas"
    )
    despesas = _money_or_zero(
        raw.get("total_despesas_externas"), "Total de despesas externas"
    )
    return {
        "total_receitas_externas": receitas,
        "total_despesas_externas": despesas,
        "resultado_consolidado": to_money(receitas - despesas, "Resultado consolidado"),
    }


# ==============================================================================
# CONSOLIDAÇÃO FINANCEIRA (RFC-05 PARTE 2 — RN15)
# ==============================================================================

REGIMES_FLUXO_MENSAL = frozenset({"COMPETENCIA", "CAIXA"})


def _validar_ator_leitura_financeiro(actor: Optional[Mapping[str, Any]]) -> None:
    if actor is not None:
        if not isinstance(actor, Mapping):
            raise AuthorizationError("Usuário não identificado para a operação.")
        assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.FINANCEIRO)


def _calcular_resumo_centro_custo_decimal(row: Mapping[str, Any]) -> dict[str, Decimal]:
    receitas_externas = _money_or_zero(row.get("receitas_externas"), "Receitas externas")
    despesas_materiais = _money_or_zero(row.get("despesas_materiais"), "Despesas com materiais")
    despesas_mao_obra = _money_or_zero(row.get("despesas_mao_obra"), "Despesas com mão de obra")
    outras_despesas = _money_or_zero(row.get("outras_despesas"), "Outras despesas")
    despesas_externas_total = to_money(
        despesas_materiais + despesas_mao_obra + outras_despesas,
        "Total de despesas externas",
    )

    creditos_internos = _money_or_zero(row.get("creditos_internos"), "Créditos internos")
    debitos_internos = _money_or_zero(row.get("debitos_internos"), "Débitos internos")
    saldo_transferencias_internas = to_money(
        creditos_internos - debitos_internos,
        "Saldo de transferências internas",
    )

    custo_liquido_obra = to_money(
        despesas_externas_total + debitos_internos - creditos_internos,
        "Custo líquido da obra",
    )
    resultado_obra = to_money(receitas_externas - custo_liquido_obra, "Resultado da obra")
    orcamento_custo_previsto = _money_or_zero(
        row.get("orcamento_custo_previsto"),
        "Orçamento de custo previsto",
    )
    desvio_orcamento = to_money(
        custo_liquido_obra - orcamento_custo_previsto,
        "Desvio de orçamento",
    )

    return {
        "receitas_externas": receitas_externas,
        "despesas_materiais": despesas_materiais,
        "despesas_mao_obra": despesas_mao_obra,
        "outras_despesas": outras_despesas,
        "despesas_externas_total": despesas_externas_total,
        "creditos_internos": creditos_internos,
        "debitos_internos": debitos_internos,
        "saldo_transferencias_internas": saldo_transferencias_internas,
        "custo_liquido_obra": custo_liquido_obra,
        "resultado_obra": resultado_obra,
        "orcamento_custo_previsto": orcamento_custo_previsto,
        "desvio_orcamento": desvio_orcamento,
    }


def obter_resumo_centro_custo(
    obra_id: int,
    *,
    actor: Optional[Mapping[str, Any]] = None,
    cur: Optional[Any] = None,
) -> dict[str, Decimal]:
    """
    RN15 (RFC-05 Seção 4.1): Resumo financeiro completo de um Centro de Custo (Obra),
    considerando lançamentos EXTERNOS e INTERNOS com status <> 'CANCELADO'.
    """
    _validar_ator_leitura_financeiro(actor)
    obra_id_norm = _parse_positive_int(obra_id, "obra_id")

    with transaction(cur) as c:
        row = financeiro_repo.obter_resumo_centro_custo(c, obra_id_norm)
        if not row:
            raise NotFoundError(f"Obra #{obra_id_norm} não encontrada.")
        return _calcular_resumo_centro_custo_decimal(row)


def listar_resumo_todas_obras(
    *,
    actor: Optional[Mapping[str, Any]] = None,
    cur: Optional[Any] = None,
) -> list[dict[str, Any]]:
    """Lista resumo financeiro (EXTERNO + INTERNO) de todas as obras cadastradas."""
    _validar_ator_leitura_financeiro(actor)
    with transaction(cur) as c:
        rows = financeiro_repo.listar_resumo_todas_obras(c)

    resultado: list[dict[str, Any]] = []
    for row in rows:
        item: dict[str, Any] = {
            "obra_id": int(row["obra_id"]),
            "obra_nome": row["obra_nome"],
            "obra_status": row["obra_status"],
            "cliente_nome": row["cliente_nome"],
            "valor_contrato": _money_or_zero(row.get("valor_contrato"), "Valor do contrato"),
        }
        item.update(_calcular_resumo_centro_custo_decimal(row))
        resultado.append(item)
    return resultado


def obter_fluxo_caixa_consolidado(
    data_inicio: Optional[date | str] = None,
    data_fim: Optional[date | str] = None,
    *,
    actor: Optional[Mapping[str, Any]] = None,
    data_referencia: Optional[date | str] = None,
    cur: Optional[Any] = None,
) -> dict[str, Decimal]:
    """
    RN15 (RFC-05 Seção 4.2): Fluxo de Caixa Consolidado da Empresa.
    Filtra incondicionalmente WHERE natureza = 'EXTERNO' AND status <> 'CANCELADO'.
    Transferências internas entre obras têm efeito rigorosamente zero.
    """
    _validar_ator_leitura_financeiro(actor)
    dt_ini = _parse_date(data_inicio, "Data inicial", required=False)
    dt_fim = _parse_date(data_fim, "Data final", required=False)
    if dt_ini and dt_fim and dt_fim < dt_ini:
        raise ValidationError("Data final não pode ser anterior à data inicial.")

    dt_ref = _parse_date(data_referencia, "Data de referência", required=False) or date.today()

    with transaction(cur) as c:
        raw = financeiro_repo.obter_fluxo_caixa_consolidado(
            c,
            data_inicio=dt_ini.isoformat() if dt_ini else None,
            data_fim=dt_fim.isoformat() if dt_fim else None,
            data_referencia=dt_ref.isoformat(),
        )

    receitas_liquidadas = _money_or_zero(raw.get("receitas_liquidadas"), "Receitas liquidadas")
    despesas_liquidadas = _money_or_zero(raw.get("despesas_liquidadas"), "Despesas liquidadas")
    saldo_realizado = to_money(receitas_liquidadas - despesas_liquidadas, "Saldo realizado")

    contas_a_receber_aberto = _money_or_zero(
        raw.get("contas_a_receber_aberto"), "Contas a receber em aberto"
    )
    contas_a_pagar_aberto = _money_or_zero(
        raw.get("contas_a_pagar_aberto"), "Contas a pagar em aberto"
    )
    contas_vencidas_pagar = _money_or_zero(
        raw.get("contas_vencidas_pagar"), "Contas vencidas a pagar"
    )
    contas_vencidas_receber = _money_or_zero(
        raw.get("contas_vencidas_receber"), "Contas vencidas a receber"
    )
    saldo_projetado = to_money(
        saldo_realizado + contas_a_receber_aberto - contas_a_pagar_aberto,
        "Saldo projetado",
    )
    despesas_administrativas_sede = _money_or_zero(
        raw.get("despesas_administrativas_sede"),
        "Despesas administrativas da sede",
    )

    return {
        "receitas_liquidadas": receitas_liquidadas,
        "despesas_liquidadas": despesas_liquidadas,
        "saldo_realizado": saldo_realizado,
        "contas_a_receber_aberto": contas_a_receber_aberto,
        "contas_a_pagar_aberto": contas_a_pagar_aberto,
        "contas_vencidas_pagar": contas_vencidas_pagar,
        "contas_vencidas_receber": contas_vencidas_receber,
        "saldo_projetado": saldo_projetado,
        "despesas_administrativas_sede": despesas_administrativas_sede,
    }


def listar_fluxo_mensal_consolidado(
    regime: str = "COMPETENCIA",
    data_inicio: Optional[date | str] = None,
    data_fim: Optional[date | str] = None,
    *,
    actor: Optional[Mapping[str, Any]] = None,
    cur: Optional[Any] = None,
) -> list[dict[str, Any]]:
    """
    RN15 (RFC-05 Seção 4.3): Série mensal consolidada da empresa (natureza = 'EXTERNO').
    Suporta regime 'COMPETENCIA' (por data_competencia) e 'CAIXA' (apenas LIQUIDADO por data_pagamento).
    """
    _validar_ator_leitura_financeiro(actor)
    regime_norm = regime.strip().upper() if isinstance(regime, str) else ""
    if regime_norm not in REGIMES_FLUXO_MENSAL:
        raise ValidationError(
            f"Regime contábil inválido: '{regime}'. Opções válidas: COMPETENCIA, CAIXA."
        )

    dt_ini = _parse_date(data_inicio, "Data inicial", required=False)
    dt_fim = _parse_date(data_fim, "Data final", required=False)
    if dt_ini and dt_fim and dt_fim < dt_ini:
        raise ValidationError("Data final não pode ser anterior à data inicial.")

    with transaction(cur) as c:
        rows = financeiro_repo.listar_fluxo_mensal_consolidado(
            c,
            regime=regime_norm,
            data_inicio=dt_ini.isoformat() if dt_ini else None,
            data_fim=dt_fim.isoformat() if dt_fim else None,
        )

    serie: list[dict[str, Any]] = []
    for row in rows:
        receitas = _money_or_zero(row.get("receitas"), "Receitas do mês")
        despesas = _money_or_zero(row.get("despesas"), "Despesas do mês")
        saldo_mes = to_money(receitas - despesas, "Saldo do mês")
        serie.append({
            "mes": _parse_date(row["mes"], "Mês de referência", required=True),
            "receitas": receitas,
            "despesas": despesas,
            "saldo_mes": saldo_mes,
        })
    return serie


# ==============================================================================
# ALIASES E INTERFACES LEGADAS (Retrocompatibilidade com Rodada 0/Tests)
# ==============================================================================

def liquidar_titulo(
    actor: Mapping[str, Any],
    lancamento_id: int,
    data_pagamento: Optional[date | str] = None,
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    """Alias retrocompatível para `liquidar_lancamento`."""
    data_pag = date.today() if data_pagamento is None else data_pagamento
    return liquidar_lancamento(lancamento_id, data_pag, actor, cur=cur)


def cancelar_titulo(
    actor: Mapping[str, Any],
    lancamento_id: int,
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    """Cancela um título financeiro pendente (preserva validação legada de títulos liquidados)."""
    _exigir_perfis(actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.FINANCEIRO)
    lancamento_id_norm = _parse_positive_int(lancamento_id, "lancamento_id")
    with transaction(cur) as c:
        lancamento = financeiro_repo.buscar_lancamento_com_lock(c, lancamento_id_norm)
        if not lancamento:
            raise NotFoundError(f"Lançamento financeiro #{lancamento_id_norm} não encontrado.")

        if lancamento["status"] == "LIQUIDADO":
            raise ValidationError(
                f"Não é permitido cancelar o lançamento #{lancamento_id_norm} já liquidado. Realize estorno por ajuste."
            )

        if lancamento["status"] == "CANCELADO":
            raise ConflictError(f"Lançamento #{lancamento_id_norm} já está cancelado.")

        if lancamento.get("origem_tabela") is not None:
            raise ValidationError(
                f"Lançamento #{lancamento_id_norm} possui origem automática ('{lancamento['origem_tabela']}') "
                "e não pode ser cancelado manualmente."
            )

        cancelado = financeiro_repo.cancelar_lancamento(c, lancamento_id_norm)
        if not cancelado:
            raise NotFoundError(f"Lançamento financeiro #{lancamento_id_norm} não encontrado.")
        return _normalizar_lancamento(cancelado)


def criar_despesa_avulsa(
    actor: Mapping[str, Any],
    descricao: str,
    valor: Any,
    data_competencia: date | str,
    data_vencimento: date | str,
    obra_id: Optional[int] = None,
    categoria: str = "DESPESA_ADMIN",
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    """Alias retrocompatível que delega para `criar_lancamento_manual`."""
    return criar_lancamento_manual(
        obra_id=obra_id,
        tipo="DESPESA",
        categoria=categoria,
        descricao=descricao,
        valor=valor,
        data_competencia=data_competencia,
        data_vencimento=data_vencimento,
        actor=actor,
        liquidar_agora=False,
        data_pagamento=None,
        cur=cur,
    )
