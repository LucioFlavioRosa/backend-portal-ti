"""Aplicar a coleta bruta do Databricks nas fichas (aplicador, gravar detalhes, uso, ligações).

Os aplicadores da importação bruta recebem o resultado já casado da coleta inteira: os detalhes
do Databricks de cada ativo são trocados pela coleta nova (`gravar_coleta`), o uso em 90 dias da
fonte `databricks` é gravado por ativo coberto, a linhagem entre schemas de dois ativos vira
dependência `dados` a confirmar, e cada ativo com detalhes ganha a ligação `dados` a confirmar
com a plataforma da varredura (o ativo marcado como Databricks). Cada ativo num savepoint: o
erro de um não leva os outros. Nada é gravado como `declarada`.
"""

from __future__ import annotations

import logging
from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import asdict
from datetime import date
from uuid import UUID

from sqlalchemy import Select, and_, exists, func, or_, select, update
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.orm import Session, aliased

from app.banco.tabelas_ativos import Ativo, AtivoIdentificador, DetalheDaVarredura
from app.casos_de_uso.fila_da_plataforma import TIPO_DA_PLATAFORMA, travar_a_plataforma
from app.casos_de_uso.importar_detalhes_da_varredura import gravar_coleta
from app.casos_de_uso.ligacoes_da_coleta import LigacaoDaColeta, sugerir_ligacoes_da_coleta
from app.casos_de_uso.medir_uso import registrar_uso_da_fonte
from app.dominio.detalhes_da_varredura import Resultado as ResultadoDoDetalhe
from app.dominio.detalhes_da_varredura import ligacoes_com_a_plataforma
from app.dominio.erros import RegraViolada
from app.dominio.identidade import UsuarioAtual
from app.dominio.leitores.databricks import (
    FONTE,
    ColetaDoAtivo,
    LinhaDoResultado,
    montar_detalhes,
    montar_ligacoes,
)
from app.dominio.nome_do_ativo import nome_normalizado
from app.dominio.uso import UsoDaFonte

_log = logging.getLogger(__name__)
#: O valor da marca na ficha que diz qual ativo é a plataforma da varredura.
VALOR_DA_PLATAFORMA = "databricks"
ROTULO_DA_PLATAFORMA = "Databricks"
_SETA = " → "
#: O texto da ligação nos detalhes tem até 200 letras (como a coluna aceita no conciliador).
_TAMANHO_DA_LIGACAO = 200
#: Falhas de um ativo só (dado que o banco recusa, regra do domínio); as outras sobem.
_FALHAS_DE_UM_ATIVO = (IntegrityError, DataError, RegraViolada)


def ativo_da_plataforma(sessao: Session) -> Ativo | None:
    """Acha a plataforma da varredura pela marca na ficha (outra ponta, marca, ativo Databricks).

    É o único ativo não desativado com o identificador `plataforma_da_varredura` = databricks;
    nenhum ou mais de um, os detalhes ficam sem a outra ponta, nada é sugerido e o resumo conta.
    """
    achados = sessao.scalars(
        select(Ativo)
        .join(AtivoIdentificador, AtivoIdentificador.ativo_id == Ativo.id)
        .where(
            AtivoIdentificador.tipo == TIPO_DA_PLATAFORMA,
            AtivoIdentificador.valor_normalizado == VALOR_DA_PLATAFORMA,
            Ativo.situacao != "desativado",
        )
    ).all()
    return achados[0] if len(achados) == 1 else None


def _sugerir_com_a_plataforma(
    sessao: Session, plataforma: Ativo, ativos: Collection[UUID] | None = None
) -> Counter[str]:
    """Sugere a ligação `dados` de cada ativo com a plataforma pelos detalhes já gravados.

    Lê os detalhes do Databricks que apontam para a plataforma; o sentido vem deles
    (`ligacoes_com_a_plataforma`). A descartada não volta e a já declarada fica `igual`.

    Args:
        ativos: só estes ativos; nulo, todos os que têm detalhe apontando para a plataforma.
    Returns:
        `ligacoes_<resultado>` por ligação e `ligacoes_com_erro`.
    """
    # Somados no banco por (ativo, objeto, sentido): milhares de detalhes viram poucas linhas.
    consulta = (
        select(
            DetalheDaVarredura.ativo_id,
            DetalheDaVarredura.objeto,
            DetalheDaVarredura.sentido,
            func.count(),
            func.max(DetalheDaVarredura.coletado_em),
        )
        .join(Ativo, Ativo.id == DetalheDaVarredura.ativo_id)
        .where(
            DetalheDaVarredura.fonte == FONTE,
            DetalheDaVarredura.outro_id == plataforma.id,
            DetalheDaVarredura.ativo_id != plataforma.id,
            Ativo.situacao != "desativado",
        )
        .group_by(
            DetalheDaVarredura.ativo_id, DetalheDaVarredura.objeto, DetalheDaVarredura.sentido
        )
    )
    if ativos is not None:
        consulta = consulta.where(DetalheDaVarredura.ativo_id.in_(ativos))
    por_ativo: dict[UUID, dict[tuple[str, str | None], int]] = defaultdict(dict)
    coleta: dict[UUID, date] = {}
    for ativo_id, objeto, sentido, quantos, coletado_em in sessao.execute(consulta):
        por_ativo[ativo_id][(objeto, sentido)] = quantos
        coleta[ativo_id] = max(coleta.get(ativo_id, coletado_em), coletado_em)
    ligacoes = [
        LigacaoDaColeta(
            plataforma.id if lig.da_plataforma else ativo_id,
            ativo_id if lig.da_plataforma else plataforma.id,
            coleta[ativo_id],
            lig.evidencia,
        )
        for ativo_id, objetos in por_ativo.items()
        for lig in ligacoes_com_a_plataforma(objetos, coleta[ativo_id])
    ]
    return sugerir_ligacoes_da_coleta(sessao, ligacoes, fonte=FONTE, rotulo=ROTULO_DA_PLATAFORMA)


def ligar_a_plataforma(sessao: Session) -> None:
    """Liga os detalhes gravados à plataforma marcada e sugere (marcar, outra ponta, religar).

    Para a plataforma marcada depois da importação: passam a apontar para ela os detalhes da
    importação, os gravados sem a outra ponta ("<ativo> → Databricks") e os que a regra antiga
    ligou ao ativo de nome Databricks ("<ativo> → <nome dele>"); o texto vira "<ativo> →
    <plataforma>". O texto de ligação próprio do conciliador fica como veio. Os detalhes da
    própria plataforma deixam de apontar para ela. Sem plataforma (nenhuma marca ou duas), nada
    muda. Quem chama já tomou `travar_a_plataforma(para_marcar=True)`.

    Raises:
        RegraViolada: uma sugestão não pôde ser gravada; a marca não entra (tudo ou nada).
    """
    plataforma = ativo_da_plataforma(sessao)
    if plataforma is None:
        return
    outro = aliased(Ativo)
    sufixo = _SETA + func.coalesce(outro.nome, ROTULO_DA_PLATAFORMA)
    a_religar = (
        select(DetalheDaVarredura.id)
        .join(Ativo, Ativo.id == DetalheDaVarredura.ativo_id)
        .outerjoin(outro, outro.id == DetalheDaVarredura.outro_id)
        .where(
            DetalheDaVarredura.fonte == FONTE,
            DetalheDaVarredura.ativo_id != plataforma.id,
            Ativo.situacao != "desativado",
            or_(
                DetalheDaVarredura.outro_id.is_(None),
                and_(
                    outro.id != plataforma.id,
                    outro.nome_normalizado == nome_normalizado(ROTULO_DA_PLATAFORMA),
                ),
            ),
            # O texto que a importação grava: o nome do ativo de então e o da outra ponta.
            func.right(DetalheDaVarredura.ligacao, func.char_length(sufixo)) == sufixo,
        )
    )
    _religar(sessao, a_religar, plataforma.id, plataforma.nome)
    da_propria = (
        select(DetalheDaVarredura.id)
        .join(Ativo, Ativo.id == DetalheDaVarredura.ativo_id)
        .where(
            DetalheDaVarredura.fonte == FONTE,
            DetalheDaVarredura.ativo_id == plataforma.id,
            DetalheDaVarredura.outro_id == plataforma.id,
        )
    )
    _religar(sessao, da_propria, None, ROTULO_DA_PLATAFORMA)
    if _sugerir_com_a_plataforma(sessao, plataforma)["ligacoes_com_erro"]:
        raise RegraViolada(
            "Não deu para sugerir as ligações com a plataforma da varredura. Marque de novo em "
            "instantes."
        )


def _religar(sessao: Session, achados: Select, outro_id: UUID | None, outra_ponta: str) -> None:
    """Troca a outra ponta e o texto da ligação dos detalhes achados (religar, apontar, trocar).

    O detalhe que ficaria igual a outro já gravado (mesmo ativo, objeto, nome e o texto novo)
    fica como veio; de dois achados iguais com textos diferentes, só o primeiro muda.

    Args:
        achados: o id dos detalhes, já com o ativo de cada um (`Ativo`) na consulta.
        outra_ponta: o nome que vai no texto "<ativo> → <outra ponta>".
    """
    novo = _ligacao_em_sql(outra_ponta)
    igual = aliased(DetalheDaVarredura)
    um_por_objeto = (
        achados.add_columns(
            func.row_number()
            .over(
                partition_by=(
                    DetalheDaVarredura.ativo_id,
                    DetalheDaVarredura.objeto,
                    DetalheDaVarredura.nome,
                ),
                order_by=DetalheDaVarredura.id,
            )
            .label("ordem")
        )
        .where(
            ~exists().where(
                igual.ativo_id == DetalheDaVarredura.ativo_id,
                igual.fonte == DetalheDaVarredura.fonte,
                igual.objeto == DetalheDaVarredura.objeto,
                igual.nome == DetalheDaVarredura.nome,
                igual.ligacao == novo,
                igual.id != DetalheDaVarredura.id,
            )
        )
        .subquery()
    )
    sessao.execute(
        update(DetalheDaVarredura)
        .where(
            DetalheDaVarredura.id.in_(select(um_por_objeto.c.id).where(um_por_objeto.c.ordem == 1)),
            Ativo.id == DetalheDaVarredura.ativo_id,
        )
        .values(outro_id=outro_id, ligacao=novo)
        .execution_options(synchronize_session=False)
    )


def _ligacao_em_sql(outro: str):  # noqa: ANN202
    """O texto da ligação "<ativo> → <outro>" calculado no banco, igual ao de `_ligacao`."""
    return func.left(Ativo.nome + _SETA + outro, _TAMANHO_DA_LIGACAO)


def _isolado[**P, T](
    sessao: Session, o_que: str, faz: Callable[P, T], *args: P.args, **kwargs: P.kwargs
) -> tuple[bool, T | None]:
    """Roda `faz` num savepoint; a falha de um ativo volta só o que ele fez e é contada.

    O log leva só o tipo do erro: a mensagem do banco pode trazer valores da coleta.
    """
    try:
        with sessao.begin_nested():
            return True, faz(*args, **kwargs)
    except _FALHAS_DE_UM_ATIVO as erro:
        _log.error("Falha ao %s da coleta do Databricks (%s)", o_que, type(erro).__name__)
        return False, None


def _ligacao(ativo: Ativo, plataforma: Ativo | None) -> str:
    outro = plataforma.nome if plataforma else ROTULO_DA_PLATAFORMA
    return f"{ativo.nome}{_SETA}{outro}"[:_TAMANHO_DA_LIGACAO]


def _detalhes(c: ColetaDoAtivo, ativo: Ativo, plataforma: Ativo | None) -> list[DetalheDaVarredura]:
    # Os campos do objeto têm o nome das colunas; o sentido vai como texto.
    if plataforma is not None and plataforma.id == ativo.id:
        # Os detalhes da própria plataforma não apontam para ela mesma.
        plataforma = None
    comuns = {
        "ativo_id": ativo.id,
        "outro_id": plataforma.id if plataforma else None,
        "fonte": FONTE,
        "coletado_em": c.coletado_em,
        "ligacao": _ligacao(ativo, plataforma),
    }
    return [
        DetalheDaVarredura(
            **comuns, **asdict(o) | {"sentido": o.sentido.value if o.sentido else None}
        )
        for o in c.objetos
    ]


def _gravar_ativo(
    sessao: Session, c: ColetaDoAtivo, ativo: Ativo, plataforma: Ativo | None
) -> tuple[ResultadoDoDetalhe, int]:
    novos = _detalhes(c, ativo, plataforma)
    resultado, _ = gravar_coleta(sessao, ativo.id, FONTE, c.coletado_em, novos, gravar=True)
    # A coleta mais velha não muda nada; o aplicativo sem schema só ganha o "sim".
    if resultado is not ResultadoDoDetalhe.IGNORADO and (c.coberto or c.com_atividade):
        registrar_uso_da_fonte(
            sessao,
            ativo.id,
            UsoDaFonte(
                fonte=FONTE,
                com_atividade_90d=c.com_atividade,
                acessos=c.acessos,
                coletado_em=c.coletado_em,
            ),
        )
    return resultado, len(novos)


def aplicar_detalhes(
    sessao: Session,
    resultados: Iterable[LinhaDoResultado],
    _usuario: UsuarioAtual,
    *,
    falharam: set[UUID] | None = None,
) -> Mapping[str, int]:
    """Grava os detalhes e o uso em 90 dias de cada ativo casado (aplicar, gravar, Databricks).

    A coleta nova substitui a anterior inteira de (ativo, databricks); a mais velha é ignorada
    e não mexe no uso. O uso da fonte `databricks` vai para o ativo coberto (com schema): com
    acesso, execução ou evento é "sim"; sem nenhum, "não". O ativo só de aplicativo ganha o uso
    só quando há atividade. Com a plataforma marcada, cada ativo gravado ganha a ligação de dados
    com ela, a confirmar, no sentido dos detalhes.

    Args:
        falharam: se dado, recebe o id de cada ativo que deu erro ao gravar (nada dele entrou).
    Returns:
        Contagens para o resumo: ativos por resultado (`detalhes_<resultado>`), `objetos`
        gravados, `ativos_com_erro`, `ativos_que_sumiram`, as ligações com a plataforma
        (`ligacoes_<resultado>`) e, sem a plataforma marcada (nenhuma ou duas),
        `ligacoes_sem_o_ativo_databricks` (uma por ativo).
    """
    travar_a_plataforma(sessao, para_marcar=False)
    plataforma = ativo_da_plataforma(sessao)
    total: Counter[str] = Counter()
    gravados: list[UUID] = []
    # A montagem passa duas vezes (o que vale para todos, e cada ativo): a área vem em lotes,
    # então fica na memória uma vez — já agregada por ativo e objeto, só com o que casou.
    for c in montar_detalhes(list(resultados)):
        ativo = sessao.get(Ativo, c.ativo_id)
        if ativo is None:
            total["ativos_que_sumiram"] += 1
            continue
        ok, feito = _isolado(
            sessao, "gravar os detalhes", _gravar_ativo, sessao, c, ativo, plataforma
        )
        if not ok or feito is None:
            total["ativos_com_erro"] += 1
            if falharam is not None:
                falharam.add(c.ativo_id)
            continue
        resultado, objetos = feito
        total[f"detalhes_{resultado.value}"] += 1
        if resultado is ResultadoDoDetalhe.GRAVADO:
            total["objetos"] += objetos
        if resultado is ResultadoDoDetalhe.IGNORADO:
            continue
        gravados.append(c.ativo_id)
        if plataforma is None:
            total["ligacoes_sem_o_ativo_databricks"] += 1
    if plataforma is not None and gravados:
        # Todas juntas: a plataforma é a origem das de leitura e ganha um evento só.
        total.update(_sugerir_com_a_plataforma(sessao, plataforma, gravados))
    return dict(total)


def _coleta_vigente(sessao: Session, ativo_id: UUID) -> date | None:
    return sessao.scalar(
        select(func.max(DetalheDaVarredura.coletado_em)).where(
            DetalheDaVarredura.ativo_id == ativo_id, DetalheDaVarredura.fonte == FONTE
        )
    )


def aplicar_ligacoes(
    sessao: Session, resultados: Iterable[LinhaDoResultado], _usuario: UsuarioAtual
) -> Mapping[str, int]:
    """Sugere uma dependência `dados` a confirmar por par de ativos (ligação, fluxo, linhagem).

    Fonte `varredura:databricks`, com a data da coleta e a evidência "N tabelas, M eventos em
    90 dias". A descartada não volta; a já declarada fica `igual`. Coleta mais velha que a dos
    detalhes já gravados da origem não sugere nada.

    Returns:
        Contagens para o resumo: `ligacoes_<resultado>` por par, `ligacoes_coleta_mais_antiga`,
        `ligacoes_com_erro` (pares da origem que falhou) e `ligacoes_sem_ativo`.
    """
    total: Counter[str] = Counter()
    validas: list[LigacaoDaColeta] = []
    for lig in montar_ligacoes(list(resultados)):
        if sessao.get(Ativo, lig.origem_id) is None or sessao.get(Ativo, lig.destino_id) is None:
            total["ligacoes_sem_ativo"] += 1
            continue
        vigente = _coleta_vigente(sessao, lig.origem_id)
        if vigente is not None and vigente > lig.coletado_em:
            total["ligacoes_coleta_mais_antiga"] += 1
            continue
        validas.append(
            LigacaoDaColeta(lig.origem_id, lig.destino_id, lig.coletado_em, lig.evidencia())
        )
    total.update(
        sugerir_ligacoes_da_coleta(sessao, validas, fonte=FONTE, rotulo=ROTULO_DA_PLATAFORMA)
    )
    return dict(total)
