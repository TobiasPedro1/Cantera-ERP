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
from typing import Any, Mapping, Optional

from config.database import transaction
from repositories import financeiro_repo, obras_repo
from services.exceptions import ConflictError, NotFoundError, ValidationError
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
        try:
            return date.fromisoformat(val.strip())
        except ValueError as exc:
            raise ValidationError(f"{field_name} inválida: '{val}'. Use o formato YYYY-MM-DD.") from exc
    raise ValidationError(f"{field_name} com formato não suportado: {type(val).__name__}.")


_parse_date = parse_date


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
    if not usuario_id or not str(usuario_id).strip():
        raise ValidationError("Identificador do usuário (usuario_id) é obrigatório.")

    if not descricao or not str(descricao).strip():
        raise ValidationError("Descrição do lançamento financeiro é obrigatória.")

    valor_dec = to_money(valor, "Valor do lançamento")
    if valor_dec <= Decimal("0.00"):
        raise ValidationError("Valor do lançamento financeiro deve ser maior que zero.")

    tipo_norm = (tipo or "").strip().upper()
    if tipo_norm not in TIPOS_LANCAMENTO:
        raise ValidationError(f"Tipo de lançamento inválido: '{tipo}'.")

    natureza_norm = (natureza or "").strip().upper()
    if natureza_norm not in NATUREZAS_LANCAMENTO:
        raise ValidationError(f"Natureza financeira inválida: '{natureza}'.")

    categoria_norm = (categoria or "").strip().upper()
    if categoria_norm not in CATEGORIAS_LANCAMENTO:
        raise ValidationError(f"Categoria financeira inválida: '{categoria}'.")

    status_norm = (status or "").strip().upper()
    if status_norm not in ("PENDENTE", "LIQUIDADO"):
        raise ValidationError(f"Status inicial de lançamento inválido: '{status}'.")

    # Coerência contábil (espelha ck_lancamento_natureza_tipo / chk_fin_coerencia_natureza)
    if natureza_norm == "INTERNO":
        if tipo_norm not in ("TRANSFERENCIA_CREDITO", "TRANSFERENCIA_DEBITO"):
            raise ValidationError(
                f"Lançamento INTERNO exige tipo TRANSFERENCIA_CREDITO ou TRANSFERENCIA_DEBITO (recebido: '{tipo_norm}')."
            )
        if obra_id is None:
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

    origem_tab_limpa = origem_tabela.strip() if isinstance(origem_tabela, str) and origem_tabela.strip() else None
    if (origem_tab_limpa is None) != (origem_id is None):
        raise ValidationError("origem_tabela e origem_id devem ser informados em conjunto.")

    with transaction(cur) as c:
        if obra_id is not None:
            obra = obras_repo.buscar_obra_por_id(c, obra_id)
            if not obra:
                raise NotFoundError(f"Obra #{obra_id} não encontrada.")

        return financeiro_repo.inserir_lancamento(
            c,
            obra_id=obra_id,
            tipo=tipo_norm,
            natureza=natureza_norm,
            categoria=categoria_norm,
            descricao=str(descricao).strip(),
            valor=valor_dec,
            data_competencia=dt_comp.isoformat(),
            data_vencimento=dt_venc.isoformat(),
            data_pagamento=dt_pag.isoformat() if dt_pag else None,
            status=status_norm,
            origem_tabela=origem_tab_limpa,
            origem_id=origem_id,
            usuario_id=str(usuario_id).strip(),
        )


def cancelar_lancamento_por_origem_tx(cur: Any, origem_tabela: str, origem_id: int) -> int:
    """
    Cancela lançamentos financeiros PENDENTES vinculados a um registro de origem.
    Se houver lançamento já LIQUIDADO para a origem, aborta com ConflictError.
    Retorna a quantidade de lançamentos cancelados.
    """
    if not origem_tabela or not str(origem_tabela).strip():
        raise ValidationError("origem_tabela é obrigatória.")
    if origem_id is None:
        raise ValidationError("origem_id é obrigatório.")

    origem_tab = str(origem_tabela).strip()
    with transaction(cur) as c:
        vinculados = financeiro_repo.buscar_lancamentos_por_origem_com_lock(c, origem_tab, origem_id)
        for lanc in vinculados:
            if lanc["status"] == "LIQUIDADO":
                raise ConflictError(
                    f"Não é possível cancelar lançamentos já liquidados vinculados a {origem_tab} #{origem_id}."
                )
        return financeiro_repo.cancelar_lancamentos_pendentes_por_origem(c, origem_tab, origem_id)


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
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.FINANCEIRO)
    usuario_id = get_actor_id(actor)

    tipo_norm = (tipo or "").strip().upper()
    if tipo_norm not in ("RECEITA", "DESPESA"):
        raise ValidationError("Lançamento manual permite apenas os tipos 'RECEITA' ou 'DESPESA'.")

    status_inicial = "LIQUIDADO" if liquidar_agora else "PENDENTE"

    with transaction(cur) as c:
        return criar_lancamento_tx(
            c,
            obra_id=obra_id,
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
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.FINANCEIRO)
    get_actor_id(actor)
    dt_pag = _parse_date(data_pagamento, "Data de pagamento", required=True)

    with transaction(cur) as c:
        lancamento = financeiro_repo.buscar_lancamento_com_lock(c, lancamento_id)
        if not lancamento:
            raise NotFoundError(f"Lançamento financeiro #{lancamento_id} não encontrado.")

        if lancamento["status"] != "PENDENTE":
            raise ConflictError(
                f"Lançamento #{lancamento_id} não pode ser liquidado porque seu status é '{lancamento['status']}'."
            )

        return financeiro_repo.liquidar_lancamento(c, lancamento_id, dt_pag.isoformat())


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
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.FINANCEIRO)
    get_actor_id(actor)

    with transaction(cur) as c:
        lancamento = financeiro_repo.buscar_lancamento_com_lock(c, lancamento_id)
        if not lancamento:
            raise NotFoundError(f"Lançamento financeiro #{lancamento_id} não encontrado.")

        if lancamento.get("origem_tabela") is not None:
            raise ValidationError(
                f"Lançamento #{lancamento_id} possui origem automática ('{lancamento['origem_tabela']}') "
                "e só pode ser cancelado pelo serviço de origem."
            )

        if lancamento["status"] != "PENDENTE":
            raise ConflictError(
                f"Lançamento #{lancamento_id} não pode ser cancelado porque seu status é '{lancamento['status']}'."
            )

        return financeiro_repo.cancelar_lancamento(c, lancamento_id)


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
) -> list[dict[str, Any]]:
    if apenas_sem_obra and obra_id is not None:
        raise ValidationError("Filtros conflitantes: informe apenas 'obra_id' ou 'apenas_sem_obra=True'.")

    nat_norm = natureza.strip().upper() if isinstance(natureza, str) and natureza.strip() else None
    if nat_norm is not None and nat_norm not in NATUREZAS_LANCAMENTO:
        raise ValidationError(f"Natureza inválida no filtro: '{natureza}'.")

    tipo_norm = tipo.strip().upper() if isinstance(tipo, str) and tipo.strip() else None
    if tipo_norm is not None and tipo_norm not in TIPOS_LANCAMENTO:
        raise ValidationError(f"Tipo inválido no filtro: '{tipo}'.")

    status_norm = status.strip().upper() if isinstance(status, str) and status.strip() else None
    if status_norm is not None and status_norm not in STATUS_LANCAMENTO:
        raise ValidationError(f"Status inválido no filtro: '{status}'.")

    cat_norm = categoria.strip().upper() if isinstance(categoria, str) and categoria.strip() else None
    if cat_norm is not None and cat_norm not in CATEGORIAS_LANCAMENTO:
        raise ValidationError(f"Categoria inválida no filtro: '{categoria}'.")

    dt_ini = _parse_date(data_inicio, "Data inicial", required=False)
    dt_fim = _parse_date(data_fim, "Data final", required=False)
    if dt_ini and dt_fim and dt_fim < dt_ini:
        raise ValidationError("Data final não pode ser anterior à data inicial.")

    with transaction(cur) as c:
        return financeiro_repo.listar_lancamentos(
            c,
            obra_id=obra_id,
            natureza=nat_norm,
            status=status_norm,
            tipo=tipo_norm,
            categoria=cat_norm,
            data_inicio=dt_ini.isoformat() if dt_ini else None,
            data_fim=dt_fim.isoformat() if dt_fim else None,
            apenas_sem_obra=apenas_sem_obra,
        )


def obter_resultado_centro_custo_obra(obra_id: int, cur: Optional[Any] = None) -> dict[str, Any]:
    """
    RN15: Resultado de uma Obra (Centro de Custo):
    Resultado = Receitas + Transferências Crédito - Despesas - Transferências Débito
    (Considera lançamentos não cancelados da obra).
    """
    with transaction(cur) as c:
        obra = obras_repo.buscar_obra_por_id(c, obra_id)
        if not obra:
            raise NotFoundError(f"Obra #{obra_id} não encontrada.")

        resumo = financeiro_repo.calcular_resultado_obra(c, obra_id)
        resumo["obra_id"] = obra_id
        resumo["obra_nome"] = obra["nome"]
        resumo["valor_contrato"] = obra["valor_contrato"]
        resumo["orcamento_custo_previsto"] = obra["orcamento_custo_previsto"]
        return resumo


def obter_resultado_consolidado_empresa(cur: Optional[Any] = None) -> dict[str, Any]:
    """
    RN15: Resultado Consolidado da Empresa:
    Filtra sempre WHERE natureza = 'EXTERNO' AND status <> 'CANCELADO'.
    Resultado = Receitas Externas - Despesas Externas.
    Transferências internas JAMAIS entram neste cálculo.
    """
    with transaction(cur) as c:
        return financeiro_repo.calcular_resultado_consolidado_empresa(c)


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
    data_pag = data_pagamento or date.today()
    return liquidar_lancamento(lancamento_id, data_pag, actor, cur=cur)


def cancelar_titulo(
    actor: Mapping[str, Any],
    lancamento_id: int,
    cur: Optional[Any] = None,
) -> dict[str, Any]:
    """Cancela um título financeiro pendente (preserva validação legada de títulos liquidados)."""
    assert_roles(actor, PerfilUsuario.ENGENHEIRO_ADMIN, PerfilUsuario.FINANCEIRO)
    get_actor_id(actor)
    with transaction(cur) as c:
        lancamento = financeiro_repo.buscar_lancamento_com_lock(c, lancamento_id)
        if not lancamento:
            raise NotFoundError(f"Lançamento financeiro #{lancamento_id} não encontrado.")

        if lancamento["status"] == "LIQUIDADO":
            raise ValidationError(
                f"Não é permitido cancelar o lançamento #{lancamento_id} já liquidado. Realize estorno por ajuste."
            )

        if lancamento["status"] == "CANCELADO":
            raise ConflictError(f"Lançamento #{lancamento_id} já está cancelado.")

        if lancamento.get("origem_tabela") is not None:
            raise ValidationError(
                f"Lançamento #{lancamento_id} possui origem automática ('{lancamento['origem_tabela']}') "
                "e não pode ser cancelado manualmente."
            )

        return financeiro_repo.cancelar_lancamento(c, lancamento_id)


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
