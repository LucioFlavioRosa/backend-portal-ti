"""Leitores das varreduras brutas do Databricks (etapa 2). Regra pura, sem banco.

Cinco arquivos da mesma coleta: `dbx_tabelas`, `dbx_jobs`, `dbx_pipelines`, `dbx_uso_tabelas_90d`
e `dbx_linhagem_tabelas_90d`. Cada linha vira achados (`leitor_de_varredura`) presos a um schema
(`databricks_schema`, ou o catálogo dele) ou a um aplicativo (o GUID de `usuario`/`executaComo`,
casado pelo `entra_app_id`). A área do resultado soma os achados por ativo e chave; a montagem
(`montar_detalhes`, `montar_ligacoes`) junta a coleta inteira na aplicação, inclusive o nome do
job que só o `dbx_jobs` traz.

Dado pessoal nunca sai daqui: de `usuario` que é pessoa sai só a contagem; `ultimoUsuario`,
`origemCaminho`, `criadoPor`, `owner`, `atualizadoPor`, `storageLocation`, `comentario`,
`descricao`, `tags` e `executaComo` de pessoa nem são lidos.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from enum import StrEnum
from typing import Protocol
from uuid import UUID

from app.dominio.importacao_da_varredura import motivo_de_contato
from app.dominio.leitor_de_varredura import (
    REJEITADA,
    Achado,
    Contagem,
    Identificador,
    Ponta,
    Valor,
)

FONTE = "databricks"
#: O grupo dos objetos (detalhes) e o das ligações entre ativos (dependência `dados`).
GRUPO_DETALHES = "detalhe_databricks"
GRUPO_LIGACOES = "ligacao_databricks"
#: Contagens que só vão para o relatório.
PESSOA = "uso_de_pessoa"
SEM_SENTIDO = "acao_sem_sentido"
EXECUCAO_SEM_APLICATIVO = "execucao_sem_aplicativo"

#: Ações do `dbx_uso_tabelas_90d` com sentido conhecido (lista fechada, sem caixa, A3). Outra
#: ação conta como uso sem sentido: o acesso vale para o uso, mas não diz se leu ou escreveu.
ACOES_DE_LEITURA = frozenset({"select", "read"})
ACOES_DE_ESCRITA = frozenset({"insert", "update", "merge", "delete", "write", "create"})

_MAIOR_INTEIRO = 2_147_483_647
_NOME_NOS_DADOS = 200
_GUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_PARTE = r"[a-z0-9_$-]+"
_TABELA = re.compile(rf"^{_PARTE}\.{_PARTE}\.{_PARTE}$")
_IDENTIFICADOR = re.compile(r"^[a-z0-9_]{1,255}$")
_ROTULO = re.compile(r"^[A-Za-z_]{1,40}$")
_ACAO = re.compile(r"[^a-z0-9]+")
_ID_DE_EXECUCAO = re.compile(r"^[A-Za-z0-9_-]{1,100}$")


class Sentido(StrEnum):
    """Como o objeto foi usado na coleta: lido, escrito ou os dois."""

    LEITURA = "leitura"
    ESCRITA = "escrita"
    LEITURA_E_ESCRITA = "leitura_e_escrita"


def sentido_da_acao(acao: str | None) -> Sentido | None:
    """Traduz a ação do uso em leitura ou escrita (ação, operação, sentido); nulo = sem sentido."""
    texto = (acao or "").strip().lower()
    if texto in ACOES_DE_LEITURA:
        return Sentido.LEITURA
    if texto in ACOES_DE_ESCRITA:
        return Sentido.ESCRITA
    return None


def sentido_das_marcas(leitura: int, escrita: int) -> Sentido | None:
    """O sentido de um objeto pelas marcas somadas (leitura, escrita, as duas ou nenhuma)."""
    if leitura and escrita:
        return Sentido.LEITURA_E_ESCRITA
    if leitura:
        return Sentido.LEITURA
    if escrita:
        return Sentido.ESCRITA
    return None


def e_aplicativo(usuario: str | None) -> bool:
    """O `usuario`/`executaComo` é o appId (GUID) de um aplicativo, e não uma pessoa (A4)."""
    return bool(_GUID.match((usuario or "").strip().lower()))


def _inteiro(texto: str | None) -> int | None:
    """Inteiro ≥ 0 (vazio = 0); nulo quando não é número: a linha é recusada."""
    texto = (texto or "").strip()
    if not texto:
        return 0
    if not re.fullmatch(r"[0-9]+", texto):
        return None
    return min(int(texto), _MAIOR_INTEIRO)


def _data(texto: str | None) -> str | None:
    """A data ISO (AAAA-MM-DD) do começo do texto (o script grava ISO 8601); senão, nulo."""
    texto = (texto or "").strip()[:10]
    try:
        return date.fromisoformat(texto).isoformat()
    except ValueError:
        return None


def _tabela(texto: str | None) -> str | None:
    """`catalogo.schema.tabela` em minúsculas, sem crases; nulo quando não é nome de tabela."""
    nome = (texto or "").replace("`", "").strip().lower()
    return nome if len(nome) <= 400 and _TABELA.match(nome) else None


def _schema(tabela: str) -> str:
    return tabela.rsplit(".", 1)[0]


def ponta_do_schema(schema: str) -> Ponta:
    """A ponta de um schema: casa pelo `databricks_schema` ou pelo catálogo, e sugere pelo nome."""
    catalogo, nome = schema.split(".", 1)
    if not (_IDENTIFICADOR.match(catalogo) and _IDENTIFICADOR.match(nome)):
        # Fora do formato do identificador técnico, nada pode casar nem ser sugerido.
        return Ponta(identificadores=())
    return Ponta(
        identificadores=(
            Identificador("databricks_schema", schema),
            Identificador("databricks_catalogo", catalogo),
        ),
        nome=nome,
    )


def ponta_do_aplicativo(app_id: str) -> Ponta:
    """A ponta de um aplicativo: casa pelo `entra_app_id`; sem nome (o arquivo não traz)."""
    return Ponta(identificadores=(Identificador("entra_app_id", app_id),))


def _detalhe(chave: str, ponta: Ponta, **dados: Valor | None) -> Achado:
    return Achado(
        grupo=GRUPO_DETALHES,
        chave=chave,
        ponta=ponta,
        dados={k: v for k, v in dados.items() if v is not None},
    )


def _nome(texto: str | None) -> str | None:
    """Nome de job ou pipeline: espaços juntos, até 200 caracteres, sem e-mail nem IP."""
    nome = " ".join((texto or "").split())[:_NOME_NOS_DADOS]
    if not nome or motivo_de_contato(nome):
        return None
    return nome


# -- os leitores (um por arquivo) -------------------------------------------------------------


class LeitorDeTabelas:
    """`dbx_tabelas`: cada tabela ou view no schema dela, com a data do metadado."""

    tipo = "dbx_tabelas"
    grupos = frozenset({GRUPO_DETALHES})

    def ler(self, linha: Mapping[str, str]) -> list[Achado | Contagem]:
        """Uma tabela vira um achado no schema; nome inválido é recusado."""
        nome = _tabela(linha.get("nomeCompleto")) or _tabela(
            ".".join(linha.get(c) or "" for c in ("catalogo", "schema", "tabela"))
        )
        if nome is None:
            return [REJEITADA]
        tipo = (linha.get("tipo") or "").strip().upper()
        return [
            _detalhe(
                f"tabela:{nome}",
                ponta_do_schema(_schema(nome)),
                listada=1,
                view=int(tipo in ("VIEW", "MATERIALIZED_VIEW")),
                atualizado_em=_data(linha.get("atualizadoEm")),
            )
        ]


class LeitorDeUso:
    """`dbx_uso_tabelas_90d`: acessos por tabela, com o sentido da ação; pessoa é só número.

    As pessoas e os aplicativos distintos saem do maior número numa mesma ação
    (`pessoas_<acao>`): o arquivo tem uma linha por tabela × usuário × ação, e somar as ações
    contaria a mesma pessoa duas vezes. É um piso das pessoas distintas, sem guardar quem.
    """

    tipo = "dbx_uso_tabelas_90d"
    grupos = frozenset({GRUPO_DETALHES})

    def ler(self, linha: Mapping[str, str]) -> list[Achado | Contagem]:
        """Uma linha de uso vira o acesso na tabela e, se o usuário é aplicativo, nele também."""
        nome = _tabela(linha.get("tabela"))
        acessos = _inteiro(linha.get("qtdAcessos"))
        if nome is None or acessos is None:
            return [REJEITADA]
        acao_bruta = (linha.get("acao") or "").strip().lower()
        sentido = sentido_da_acao(acao_bruta)
        acao = _ACAO.sub("_", acao_bruta).strip("_")[:40] or "sem_acao"
        usuario = (linha.get("usuario") or "").strip().lower()
        app = usuario if e_aplicativo(usuario) else None
        marcas: dict[str, Valor | None] = {
            "acessos": acessos,
            "leitura": int(sentido is Sentido.LEITURA),
            "escrita": int(sentido is Sentido.ESCRITA),
            "ultimo_uso": _data(linha.get("ultimoAcesso")),
        }
        quem = f"servicos_{acao}" if app else f"pessoas_{acao}"
        saida: list[Achado | Contagem] = [
            _detalhe(f"tabela:{nome}", ponta_do_schema(_schema(nome)), **marcas, **{quem: 1})
        ]
        if app:
            saida.append(_detalhe(f"tabela:{nome}", ponta_do_aplicativo(app), **marcas))
        elif usuario:
            saida.append(Contagem(PESSOA))
        if sentido is None:
            saida.append(Contagem(SEM_SENTIDO))
        return saida


def _entidade(linha: Mapping[str, str]) -> str | None:
    """A chave do job ou pipeline da linhagem (`job:<id>`); notebook e outros não entram."""
    tipo = {"JOB": "job", "PIPELINE": "pipeline"}.get(
        (linha.get("tipoEntidade") or "").strip().upper()
    )
    ident = (linha.get("entityId") or "").strip()
    return f"{tipo}:{ident}" if tipo and _ID_DE_EXECUCAO.match(ident) else None


class LeitorDeLinhagem:
    """`dbx_linhagem_tabelas_90d`: a origem é lida e o destino escrito pela entidade.

    O job ou pipeline do `entityId` entra no schema de cada ponta (leitura na origem, escrita no
    destino); origem e destino em schemas diferentes viram a ligação entre os dois schemas.
    `ultimoUsuario` (pessoa) e `origemCaminho` (storage) não são lidos.
    """

    tipo = "dbx_linhagem_tabelas_90d"
    grupos = frozenset({GRUPO_DETALHES, GRUPO_LIGACOES})

    def ler(self, linha: Mapping[str, str]) -> list[Achado | Contagem]:
        """Uma linha de linhagem vira as tabelas, a entidade e, entre schemas, a ligação."""
        origem = _tabela(linha.get("origem"))
        destino = _tabela(linha.get("destino"))
        eventos = _inteiro(linha.get("qtdEventos"))
        if (origem is None and destino is None) or eventos is None:
            return [REJEITADA]
        ultimo = _data(linha.get("ultimoEvento"))
        entidade = _entidade(linha)
        saida: list[Achado | Contagem] = []
        for nome, marca in ((origem, "leitura"), (destino, "escrita")):
            if nome is None:
                continue
            ponta = ponta_do_schema(_schema(nome))
            dados: dict[str, Valor | None] = {marca: 1, "eventos": eventos, "ultimo_uso": ultimo}
            saida.append(_detalhe(f"tabela:{nome}", ponta, **dados))
            if entidade:
                saida.append(_detalhe(entidade, ponta, **dados))
        if origem and destino and _schema(origem) != _schema(destino):
            saida.append(
                Achado(
                    grupo=GRUPO_LIGACOES,
                    chave=f"{origem}>{destino}",
                    ponta=ponta_do_schema(_schema(origem)),
                    outra_ponta=ponta_do_schema(_schema(destino)),
                    dados={k: v for k, v in {"eventos": eventos, "ultimo": ultimo}.items() if v},
                )
            )
        return saida


class _LeitorDeExecucoes:
    """Jobs e pipelines: o que o arquivo traz da execução vai ao aplicativo que executa.

    Executado por pessoa, o job não tem a quem ir por esta linha (só contagem): ele chega ao
    schema pela linhagem, e o nome vem desta linha na montagem, se algum aplicativo casou.
    """

    objeto = ""
    coluna_do_id = ""
    coluna_do_nome = ""

    def _dados(self, linha: Mapping[str, str]) -> dict[str, Valor | None] | None:
        raise NotImplementedError

    def ler(self, linha: Mapping[str, str]) -> list[Achado | Contagem]:
        """Uma linha vira o job (ou pipeline) no aplicativo que o executa."""
        ident = (linha.get(self.coluna_do_id) or "").strip()
        nome = _nome(linha.get(self.coluna_do_nome))
        dados = self._dados(linha)
        if not _ID_DE_EXECUCAO.match(ident) or nome is None or dados is None:
            return [REJEITADA]
        executa = (linha.get("executaComo") or "").strip().lower()
        if not e_aplicativo(executa):
            return [Contagem(EXECUCAO_SEM_APLICATIVO)]
        return [
            _detalhe(f"{self.objeto}:{ident}", ponta_do_aplicativo(executa), nome=nome, **dados)
        ]


class LeitorDeJobs(_LeitorDeExecucoes):
    """`dbx_jobs`: execuções em 90 dias, a última e o resultado dela."""

    tipo = "dbx_jobs"
    grupos = frozenset({GRUPO_DETALHES})
    objeto, coluna_do_id, coluna_do_nome = "job", "jobId", "job"

    def _dados(self, linha: Mapping[str, str]) -> dict[str, Valor | None] | None:
        execucoes = _inteiro(linha.get("execucoes90d"))
        if execucoes is None:
            return None
        resultado = (linha.get("ultimoResultado") or "").strip()
        return {
            "execucoes": execucoes,
            "executado_em": _data(linha.get("ultimaExecucao")),
            "resultado": resultado.upper() if _ROTULO.match(resultado) else None,
        }


class LeitorDePipelines(_LeitorDeExecucoes):
    """`dbx_pipelines`: o pipeline e a data da última atualização."""

    tipo = "dbx_pipelines"
    grupos = frozenset({GRUPO_DETALHES})
    objeto, coluna_do_id, coluna_do_nome = "pipeline", "pipelineId", "pipeline"

    def _dados(self, linha: Mapping[str, str]) -> dict[str, Valor | None] | None:
        return {"executado_em": _data(linha.get("atualizadoEm"))}


LEITORES_DO_DATABRICKS = (
    LeitorDeTabelas(),
    LeitorDeUso(),
    LeitorDeLinhagem(),
    LeitorDeJobs(),
    LeitorDePipelines(),
)


# -- a montagem, na aplicação -------------------------------------------------------------------


class LinhaDoResultado(Protocol):
    """Uma linha da área do resultado (o `Resultado` da importação bruta)."""

    ativo_id: UUID
    chave: str
    outro_ativo_id: UUID | None
    coletado_em: date
    contagens: Mapping[str, Valor]


@dataclass(frozen=True)
class ObjetoDaColeta:
    """Um objeto do Databricks como entra nos detalhes do ativo (tabela, view, schema, job…)."""

    objeto: str
    nome: str
    schema_pai: str | None = None
    atualizado_ou_executado_em: date | None = None
    execucoes_90d: int | None = None
    ultimo_resultado: str | None = None
    acessos_90d: int | None = None
    pessoas_90d: int | None = None
    servicos_90d: int | None = None
    sentido: Sentido | None = None


@dataclass(frozen=True)
class ColetaDoAtivo:
    """O que um ativo recebe da coleta: os objetos e a atividade em 90 dias.

    `atividade`: acessos, eventos de linhagem e execuções somados; maior que zero = em uso.
    """

    ativo_id: UUID
    objetos: tuple[ObjetoDaColeta, ...]
    atividade: int
    coletado_em: date


def _n(c: Mapping[str, Valor], chave: str) -> int:
    valor = c.get(chave, 0)
    return min(valor, _MAIOR_INTEIRO) if isinstance(valor, int) else 0


def _dia(c: Mapping[str, Valor], chave: str) -> date | None:
    valor = c.get(chave)
    try:
        return date.fromisoformat(valor) if isinstance(valor, str) else None
    except ValueError:
        return None


def _maior_por_acao(c: Mapping[str, Valor], prefixo: str) -> int:
    return max((_n(c, k) for k in c if k.startswith(prefixo)), default=0)


def _texto(c: Mapping[str, Valor], chave: str) -> str | None:
    valor = c.get(chave)
    return valor if isinstance(valor, str) and valor else None


def _ultima(*datas: date | None) -> date | None:
    return max((d for d in datas if d is not None), default=None)


def _tabela_do_resultado(nome: str, c: Mapping[str, Valor]) -> ObjetoDaColeta:
    return ObjetoDaColeta(
        objeto="view" if _n(c, "view") else "tabela",
        nome=nome,
        schema_pai=_schema(nome),
        atualizado_ou_executado_em=_dia(c, "atualizado_em") or _dia(c, "ultimo_uso"),
        acessos_90d=_n(c, "acessos"),
        pessoas_90d=_maior_por_acao(c, "pessoas_"),
        servicos_90d=_maior_por_acao(c, "servicos_"),
        sentido=sentido_das_marcas(_n(c, "leitura"), _n(c, "escrita")),
    )


def _schemas(tabelas: Sequence[ObjetoDaColeta]) -> list[ObjetoDaColeta]:
    """Um objeto por schema das tabelas do ativo, com os números somados das tabelas."""
    por_schema: dict[str, list[ObjetoDaColeta]] = defaultdict(list)
    for t in tabelas:
        por_schema[t.schema_pai or ""].append(t)
    saida = []
    for schema, ts in sorted(por_schema.items()):
        sentidos = {t.sentido for t in ts}
        leitura = bool(sentidos & {Sentido.LEITURA, Sentido.LEITURA_E_ESCRITA})
        escrita = bool(sentidos & {Sentido.ESCRITA, Sentido.LEITURA_E_ESCRITA})
        saida.append(
            ObjetoDaColeta(
                objeto="schema",
                nome=schema,
                schema_pai=schema,
                atualizado_ou_executado_em=_ultima(*(t.atualizado_ou_executado_em for t in ts)),
                acessos_90d=min(sum(t.acessos_90d or 0 for t in ts), _MAIOR_INTEIRO),
                pessoas_90d=max(t.pessoas_90d or 0 for t in ts),
                servicos_90d=max(t.servicos_90d or 0 for t in ts),
                sentido=sentido_das_marcas(int(leitura), int(escrita)),
            )
        )
    return saida


def _execucoes_conhecidas(linhas: Iterable[LinhaDoResultado]) -> dict[str, Mapping[str, Valor]]:
    """O que o `dbx_jobs`/`dbx_pipelines` trouxe de cada execução, venha de qual ativo vier."""
    return {
        x.chave: x.contagens
        for x in linhas
        if x.chave.startswith(("job:", "pipeline:")) and "nome" in x.contagens
    }


def _execucao(chave: str, c: Mapping[str, Valor], conhecida: Mapping[str, Valor]) -> ObjetoDaColeta:
    objeto, ident = chave.split(":", 1)
    info = {**conhecida, **c}
    execucoes = info.get("execucoes")
    return ObjetoDaColeta(
        objeto=objeto,
        nome=_texto(info, "nome") or f"{objeto} {ident}",
        atualizado_ou_executado_em=_dia(info, "executado_em") or _dia(info, "ultimo_uso"),
        execucoes_90d=execucoes if isinstance(execucoes, int) else None,
        ultimo_resultado=_texto(info, "resultado"),
        sentido=sentido_das_marcas(_n(c, "leitura"), _n(c, "escrita")),
    )


def _nomes_unicos(objetos: list[ObjetoDaColeta], chaves: list[str]) -> list[ObjetoDaColeta]:
    """Dois jobs com o mesmo nome no ativo: o segundo leva o id, para caber na chave do banco."""
    vistos: set[tuple[str, str]] = set()
    saida = []
    for o, chave in zip(objetos, chaves, strict=True):
        if (o.objeto, o.nome) in vistos:
            sufixo = f" (#{chave.split(':', 1)[1]})"
            o = replace(o, nome=o.nome[: 500 - len(sufixo)] + sufixo)
        vistos.add((o.objeto, o.nome))
        saida.append(o)
    return saida


def montar_detalhes(linhas: Sequence[LinhaDoResultado]) -> list[ColetaDoAtivo]:
    """Junta a coleta inteira por ativo: tabelas, schemas, jobs e pipelines (montar, consolidar).

    O job que chegou ao schema só pela linhagem leva o nome e as execuções que o `dbx_jobs`
    trouxe para o aplicativo que o executa, se esse aplicativo casou com algum ativo; senão,
    fica "job <id>", com o sentido e a data da linhagem.

    Args:
        linhas: as linhas do grupo `detalhe_databricks` da área do resultado (todas do envio).
    Returns:
        Um item por ativo, na ordem do id.
    """
    conhecidas = _execucoes_conhecidas(linhas)
    por_ativo: dict[UUID, list[LinhaDoResultado]] = defaultdict(list)
    for x in linhas:
        por_ativo[x.ativo_id].append(x)
    saida = []
    for ativo_id in sorted(por_ativo, key=str):
        tabelas: list[ObjetoDaColeta] = []
        execucoes: list[tuple[str, ObjetoDaColeta]] = []
        atividade = 0
        for x in sorted(por_ativo[ativo_id], key=lambda r: r.chave):
            objeto, nome = x.chave.split(":", 1)
            c = x.contagens
            atividade += _n(c, "acessos") + _n(c, "eventos") + _n(c, "execucoes")
            if objeto == "tabela":
                tabelas.append(_tabela_do_resultado(nome, c))
            elif objeto in ("job", "pipeline"):
                execucoes.append((x.chave, _execucao(x.chave, c, conhecidas.get(x.chave, {}))))
        objetos = [*_schemas(tabelas), *tabelas]
        chaves = [f"{o.objeto}:{o.nome}" for o in objetos] + [k for k, _ in execucoes]
        objetos += [o for _, o in execucoes]
        saida.append(
            ColetaDoAtivo(
                ativo_id=ativo_id,
                objetos=tuple(_nomes_unicos(objetos, chaves)),
                atividade=min(atividade, _MAIOR_INTEIRO),
                coletado_em=max(x.coletado_em for x in por_ativo[ativo_id]),
            )
        )
    return saida


@dataclass(frozen=True)
class LigacaoEntreAtivos:
    """Linhagem entre schemas de dois ativos: vira dependência `dados` origem → destino."""

    origem_id: UUID
    destino_id: UUID
    tabelas: int
    eventos: int
    ultimo: date | None
    coletado_em: date

    def evidencia(self) -> str:
        """O texto curto da sugestão: "N tabelas, M eventos em 90 dias"."""
        t = "tabela" if self.tabelas == 1 else "tabelas"
        e = "evento" if self.eventos == 1 else "eventos"
        return f"{self.tabelas} {t}, {self.eventos} {e} em 90 dias (linhagem do Databricks)"


def montar_ligacoes(linhas: Sequence[LinhaDoResultado]) -> list[LigacaoEntreAtivos]:
    """Uma ligação por par de ativos, com as tabelas distintas e os eventos somados (fluxo).

    O fluxo entre dois schemas do mesmo ativo não é ligação.

    Args:
        linhas: as do grupo `ligacao_databricks` (chave `origem>destino`, as duas pontas casadas).
    """
    tabelas: dict[tuple[UUID, UUID], set[str]] = defaultdict(set)
    eventos: dict[tuple[UUID, UUID], int] = defaultdict(int)
    ultimo: dict[tuple[UUID, UUID], date | None] = {}
    coleta: dict[tuple[UUID, UUID], date] = {}
    for x in linhas:
        if x.outro_ativo_id is None or x.outro_ativo_id == x.ativo_id:
            continue
        par = (x.ativo_id, x.outro_ativo_id)
        tabelas[par].update(x.chave.split(">", 1))
        eventos[par] = min(eventos[par] + _n(x.contagens, "eventos"), _MAIOR_INTEIRO)
        ultimo[par] = _ultima(ultimo.get(par), _dia(x.contagens, "ultimo"))
        coleta[par] = max(coleta.get(par, x.coletado_em), x.coletado_em)
    return [
        LigacaoEntreAtivos(
            origem_id=de,
            destino_id=para,
            tabelas=len(tabelas[(de, para)]),
            eventos=eventos[(de, para)],
            ultimo=ultimo[(de, para)],
            coletado_em=coleta[(de, para)],
        )
        for de, para in sorted(tabelas, key=lambda p: (str(p[0]), str(p[1])))
    ]
