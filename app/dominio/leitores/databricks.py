"""Leitores da coleta bruta do Databricks (arquivos, linhas, achados). Regra pura, sem banco.

Cinco arquivos da mesma coleta: `dbx_tabelas`, `dbx_jobs`, `dbx_pipelines`, `dbx_uso_tabelas_90d`
e `dbx_linhagem_tabelas_90d`. Cada linha vira achados (`leitor_de_varredura`) presos a um schema
(`databricks_schema`, ou o catálogo dele) ou a um aplicativo (o GUID de `usuario`/`executaComo`,
casado pelo `entra_app_id`). A área do resultado soma os achados por ativo e chave; a montagem
(`montar_detalhes`, `montar_ligacoes`) junta a coleta inteira na aplicação, inclusive o nome do
job que só o `dbx_jobs` traz.

Os elos do grafo da coleta (`grafo_da_coleta`) ligam o aplicativo aos schemas que ele usa e
aos jobs e pipelines que executa, o pipeline aos schemas da linhagem e o job à tag de aplicação.

Dado pessoal nunca sai daqui: de `usuario` que é pessoa sai só a contagem; `ultimoUsuario` e
`executaComo` só valem quando são GUID de aplicativo (pessoa é descartada sem guardar);
`criadoPor`, `owner`, `atualizadoPor`, `storageLocation`, `comentario` e `descricao` nem são
lidos; das `tags` do job, só a tag de aplicação; de `origemCaminho` só se vê se veio, sem
guardar o caminho.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from typing import Protocol
from uuid import UUID

from app.dominio import grafo_da_coleta as grafo
from app.dominio.arquivo_bruto import DATABRICKS
from app.dominio.detalhes_da_varredura import MAIOR_INTEIRO, Sentido
from app.dominio.importacao_da_varredura import motivo_de_contato
from app.dominio.leitor_de_varredura import (
    GRUPO_DO_GRAFO,
    REJEITADA,
    Achado,
    Contagem,
    Elo,
    Identificador,
    Ponta,
    Valor,
    ignorada,
)
from app.dominio.leitores.azure import tag_de_aplicacao
from app.dominio.leitores.campos_da_linha import sem_casa_decimal_zero, texto

FONTE = DATABRICKS
#: O grupo dos objetos (detalhes) e o das ligações entre ativos (dependência `dados`).
GRUPO_DETALHES = "detalhe_databricks"
GRUPO_LIGACOES = "ligacao_databricks"
#: A tabela vista do aplicativo que a acessou (chave `tabela_do_aplicativo:<nome>`).
USO_DO_APLICATIVO = "tabela_do_aplicativo"
#: Contagens que só vão para o relatório.
PESSOA = "uso_de_pessoa"
SEM_SENTIDO = "acao_sem_sentido"
EXECUCAO_SEM_APLICATIVO = "execucao_sem_aplicativo"
#: O motivo da linhagem ignorada (frase fixa do relatório).
ARQUIVO_NO_STORAGE = "Arquivo no storage, sem tabela"

#: Ações do `dbx_uso_tabelas_90d` com sentido conhecido (lista fechada, sem caixa, A3). Outra
#: ação conta como uso sem sentido: o acesso vale para o uso, mas não diz se leu ou escreveu.
ACOES_DE_LEITURA = frozenset({"select", "read"})
ACOES_DE_ESCRITA = frozenset({"insert", "update", "merge", "delete", "write", "create"})

_NOME_NOS_DADOS = 200
_GUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
#: Letra (com acento também), algarismo, `_`, `$` ou `-`; símbolo e espaço ficam de fora.
_PARTE = r"[\w$-]+"
_TABELA = re.compile(rf"^{_PARTE}\.{_PARTE}\.{_PARTE}$")
_IDENTIFICADOR = re.compile(r"^[a-z0-9_]{1,255}$")
_DATA = re.compile(
    r"(\d{4}-\d{2}-\d{2})(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d{1,9})?)?(?:Z|[+-]\d{2}:?\d{2})?)?"
)
#: O id do job é número; o do pipeline, um GUID. Outro formato não entra (pode ser um nome).
_ID_DO_JOB = re.compile(r"^[0-9]{1,20}$")
_ID_DO_PIPELINE = _GUID
#: Os estados de fim de execução do Databricks Jobs; outro texto fica de fora.
RESULTADOS = frozenset(
    {
        "SUCCESS",
        "FAILED",
        "TIMEDOUT",
        "CANCELED",
        "CANCELLED",
        "SKIPPED",
        "INTERNAL_ERROR",
        "SUCCESS_WITH_FAILURES",
        "UPSTREAM_FAILED",
        "UPSTREAM_CANCELED",
        "EXCLUDED",
        "MAXIMUM_CONCURRENT_RUNS_REACHED",
        "DISABLED",
    }
)
#: Texto que parece caminho, endereço ou conta não vai para o nome do job ou do pipeline.
_NOME_COM_CAMINHO = re.compile(
    r"[/\\@]|://"
    r"|\b[\w-]+(?:\.[\w-]+)*:\d{1,5}\b"  # host:porta
    r"|\b[\w-]+\.[\w-]+\.[\w-]+"  # três partes com ponto (servidor.dominio.sufixo)
    r"|\.(?:local|corp|internal|intranet|lan|com|net|org|io|br|cloud)\b",  # nome de domínio
    re.IGNORECASE,
)


def sentido_da_acao(acao: str | None) -> Sentido | None:
    """Traduz a ação do uso em leitura ou escrita (ação, operação, sentido); nulo = sem sentido."""
    texto = (acao or "").strip().lower()
    if texto in ACOES_DE_LEITURA:
        return Sentido.LEITURA
    if texto in ACOES_DE_ESCRITA:
        return Sentido.ESCRITA
    return None


def sentido_das_marcas(leitura: int, escrita: int) -> Sentido | None:
    """O sentido de um objeto pelas marcas somadas (sentido, uso, combinar marcas).

    Leitura e escrita dão as duas; nenhuma marca dá nulo.
    """
    if leitura and escrita:
        return Sentido.LEITURA_E_ESCRITA
    if leitura:
        return Sentido.LEITURA
    if escrita:
        return Sentido.ESCRITA
    return None


def e_aplicativo(usuario: str | None) -> bool:
    """Diz se o `usuario`/`executaComo` é um aplicativo (appId, GUID, service principal).

    O que não é GUID é pessoa e vira só contagem.
    """
    return bool(_GUID.match((usuario or "").strip().lower()))


def _inteiro(texto: str | None, *, obrigatorio: bool = False) -> int | None:
    """Inteiro de 0 ao teto do banco; nulo (a linha é recusada) fora disso ou vazio obrigatório.

    O tamanho é conferido antes de converter: milhares de algarismos não chegam ao `int`.
    """
    texto = (texto or "").strip()
    if not texto:
        return None if obrigatorio else 0
    texto = sem_casa_decimal_zero(texto)
    if len(texto) > len(str(MAIOR_INTEIRO)) or not re.fullmatch(r"[0-9]+", texto):
        return None
    valor = int(texto)
    return valor if valor <= MAIOR_INTEIRO else None


def _data(texto: str | None) -> str | None:
    """A data ISO de um texto ISO 8601 inteiro (`AAAA-MM-DD`, com ou sem hora); senão, nulo."""
    achado = _DATA.fullmatch((texto or "").strip())
    if achado is None:
        return None
    try:
        return date.fromisoformat(achado.group(1)).isoformat()
    except ValueError:
        return None


def _tabela(texto: str | None) -> str | None:
    """`catalogo.schema.tabela` em minúsculas, sem crases; nulo quando não é nome de tabela."""
    nome = (texto or "").replace("`", "").strip().lower()
    return nome if len(nome) <= 400 and _TABELA.match(nome) else None


def _schema(tabela: str) -> str:
    return tabela.rsplit(".", 1)[0]


def ponta_do_schema(schema: str) -> Ponta:
    """A ponta de um schema (ponta, casamento, identificador do schema, catálogo).

    Casa pelo `databricks_schema` ou pelo catálogo, e sugere pelo nome.
    """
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


def elos_do_schema(tipo: str, valor: str, schema: str) -> list[Elo]:
    """O elo de uma chave da coleta com o schema (grafo, ligação entre fontes, aplicativo).

    Schema fora do formato do identificador técnico não liga nada: lista vazia.

    Args:
        tipo: o nó que liga (`entra_app_id`, `pipeline_databricks`); `valor`, o id dele.
    """
    if not ponta_do_schema(schema).identificadores:
        return []
    return [Elo(tipo, valor, grafo.SCHEMA, schema)]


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
    """Nome de job ou pipeline: espaços juntos, até 200 caracteres (nome seguro, sem contato).

    Conferido inteiro antes de cortar. Com e-mail, IP, caminho, URL ou `@`, nulo: o objeto
    aparece como "job <id>".
    """
    nome = " ".join((texto or "").split())
    if not nome or motivo_de_contato(nome) or _NOME_COM_CAMINHO.search(nome):
        return None
    return nome[:_NOME_NOS_DADOS]


def _acao(acao: str) -> str:
    """A ação como fica na chave da contagem: só as da lista fechada; o resto é `outra`."""
    return acao if acao in ACOES_DE_LEITURA | ACOES_DE_ESCRITA else "outra"


# -- os leitores (um por arquivo) -------------------------------------------------------------


class _LeitorDosDetalhes:
    """Leitor cujos achados são só objetos dos detalhes (tabela, uso, job, pipeline)."""

    grupos = frozenset({GRUPO_DETALHES})


#: Os grupos do leitor que também liga chaves no grafo da coleta (uso, execuções).
_DETALHES_E_GRAFO = frozenset({GRUPO_DETALHES, GRUPO_DO_GRAFO})


class LeitorDeTabelas(_LeitorDosDetalhes):
    """`dbx_tabelas`: cada tabela ou view no schema dela, com a data do metadado."""

    tipo = "dbx_tabelas"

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


class LeitorDeUso(_LeitorDosDetalhes):
    """`dbx_uso_tabelas_90d`: acessos por tabela, com o sentido da ação; pessoa é só número.

    As pessoas e os aplicativos distintos saem do maior número numa mesma ação
    (`pessoas_<acao>`): o arquivo tem uma linha por tabela × usuário × ação, e somar as ações
    contaria a mesma pessoa duas vezes. É um piso das pessoas distintas, sem guardar quem.
    """

    tipo = "dbx_uso_tabelas_90d"
    grupos = _DETALHES_E_GRAFO

    def ler(self, linha: Mapping[str, str]) -> list[Achado | Contagem | Elo]:
        """Uma linha de uso vira o acesso na tabela e, se o usuário é aplicativo, nele também.

        O aplicativo também liga ao schema no grafo da coleta.
        """
        nome = _tabela(linha.get("tabela"))
        acessos = _inteiro(linha.get("qtdAcessos"), obrigatorio=True)
        if nome is None or acessos is None:
            return [REJEITADA]
        acao = (linha.get("acao") or "").strip().lower()
        sentido = sentido_da_acao(acao)
        usuario = (linha.get("usuario") or "").strip().lower()
        app = usuario if e_aplicativo(usuario) else None
        marcas: dict[str, Valor | None] = {
            "acessos": acessos,
            "leitura": int(sentido is Sentido.LEITURA),
            "escrita": int(sentido is Sentido.ESCRITA),
            "ultimo_uso": _data(linha.get("ultimoAcesso")),
        }
        # Sem usuário, o acesso conta e ninguém entra nas pessoas nem nos aplicativos.
        quem = {}
        if usuario:
            quem = {f"{'servicos' if app else 'pessoas'}_{_acao(acao)}": 1}
        saida: list[Achado | Contagem | Elo] = [
            _detalhe(f"tabela:{nome}", ponta_do_schema(_schema(nome)), **marcas, **quem)
        ]
        if app:
            saida += elos_do_schema(grafo.APP, app, _schema(nome))
            # Chave própria: se o aplicativo e o schema forem do mesmo ativo, não soma duas vezes.
            # O schema é a outra ponta: a tabela só fica guardada se o schema também casou.
            saida.append(
                Achado(
                    grupo=GRUPO_DETALHES,
                    chave=f"{USO_DO_APLICATIVO}:{nome}",
                    ponta=ponta_do_aplicativo(app),
                    outra_ponta=ponta_do_schema(_schema(nome)),
                    dados={k: v for k, v in marcas.items() if v is not None},
                )
            )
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
    ident = (linha.get("entityId") or "").strip().lower()
    return f"{tipo}:{ident}" if tipo and _id_valido(tipo, ident) else None


def _id_valido(objeto: str, ident: str) -> bool:
    return bool((_ID_DO_JOB if objeto == "job" else _ID_DO_PIPELINE).match(ident))


def _so_storage(linha: Mapping[str, str]) -> bool:
    """Diz se as pontas da linhagem sem tabela são arquivo no storage (caminho, PATH, volume).

    Quem chama já viu que nenhuma ponta tem nome de tabela. Cada ponta é `PATH` ou vem vazia sem
    tipo; ao menos uma é `PATH` ou há `origemCaminho` (só a presença dele conta: não é guardado).
    """
    pontas = []
    for lado in ("origem", "destino"):
        tipo = (texto(linha, f"{lado}Tipo") or "").upper()
        if not (tipo == "PATH" or (texto(linha, lado) is None and not tipo)):
            return False
        pontas.append(tipo)
    return "PATH" in pontas or texto(linha, "origemCaminho") is not None


def _linhagem_sem_uso(linha: Mapping[str, str], eventos: int | None) -> Contagem:
    """A linhagem sem tabela ou sem eventos: ignorada se só de arquivo no storage, ou rejeitada.

    Só chega aqui sem as duas tabelas ou sem eventos; com eventos, faltam as duas tabelas.
    """
    if eventos is not None and _so_storage(linha):
        return ignorada(ARQUIVO_NO_STORAGE)
    return REJEITADA


def _elos_da_linhagem(entidade: str | None, linha: Mapping[str, str], schema: str) -> list[Elo]:
    """Os elos do schema na linhagem: o pipeline e o `ultimoUsuario` que é aplicativo (GUID).

    O `ultimoUsuario` que é pessoa é descartado aqui, sem guardar.
    """
    elos: list[Elo] = []
    if entidade and entidade.startswith("pipeline:"):
        elos += elos_do_schema(grafo.PIPELINE, entidade.split(":", 1)[1], schema)
    ator = (linha.get("ultimoUsuario") or "").strip().lower()
    if e_aplicativo(ator):
        elos += elos_do_schema(grafo.APP, ator, schema)
    return elos


class LeitorDeLinhagem:
    """`dbx_linhagem_tabelas_90d`: a origem é lida e o destino escrito pela entidade.

    O job ou pipeline do `entityId` entra no schema de cada ponta (leitura na origem, escrita no
    destino); origem e destino em schemas diferentes viram a ligação entre os dois schemas.
    No grafo da coleta, o pipeline e o `ultimoUsuario` que é aplicativo (GUID) ligam aos schemas;
    o job não, porque o `entityId` do job na linhagem não é o `jobId`. `ultimoUsuario` que é
    pessoa é descartado sem guardar; de `origemCaminho` (storage) só conta se veio, para
    ignorar a linha só de arquivo, e o caminho não é guardado.
    """

    tipo = "dbx_linhagem_tabelas_90d"
    grupos = frozenset({GRUPO_DETALHES, GRUPO_LIGACOES, GRUPO_DO_GRAFO})

    def ler(self, linha: Mapping[str, str]) -> list[Achado | Contagem | Elo]:
        """Uma linha de linhagem vira as tabelas, a entidade e, entre schemas, a ligação."""
        origem = _tabela(linha.get("origem"))
        destino = _tabela(linha.get("destino"))
        eventos = _inteiro(linha.get("qtdEventos"), obrigatorio=True)
        if (origem is None and destino is None) or eventos is None:
            return [_linhagem_sem_uso(linha, eventos)]
        ultimo = _data(linha.get("ultimoEvento"))
        entidade = _entidade(linha)
        saida: list[Achado | Contagem | Elo] = []
        for nome, marca in ((origem, "leitura"), (destino, "escrita")):
            if nome is None:
                continue
            ponta = ponta_do_schema(_schema(nome))
            dados: dict[str, Valor | None] = {marca: 1, "eventos": eventos, "ultimo_uso": ultimo}
            saida.append(_detalhe(f"tabela:{nome}", ponta, **dados))
            if entidade:
                saida.append(_detalhe(entidade, ponta, **dados))
            saida += _elos_da_linhagem(entidade, linha, _schema(nome))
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


class _LeitorDeExecucoes(_LeitorDosDetalhes):
    """Jobs e pipelines: o que o arquivo traz da execução vai ao aplicativo que executa.

    Executado por pessoa, o job não tem a quem ir por esta linha (só contagem): ele chega ao
    schema pela linhagem, e o nome vem desta linha na montagem, se algum aplicativo casou.
    No grafo da coleta, o aplicativo que executa liga ao job ou pipeline. O arquivo e as colunas
    seguem o objeto: `dbx_jobs`, `jobId`, `job`.
    """

    objeto = ""
    grupos = _DETALHES_E_GRAFO
    #: O tipo do nó do objeto no grafo da coleta.
    no_do_grafo = ""
    #: Se a tag de aplicação das `tags` liga o objeto (só a do job; nenhuma outra chave é lida).
    le_a_tag = False

    @property
    def tipo(self) -> str:
        """O tipo do arquivo, `dbx_<objeto>s`."""
        return f"dbx_{self.objeto}s"

    def _dados(self, linha: Mapping[str, str]) -> dict[str, Valor | None] | None:
        raise NotImplementedError

    def ler(self, linha: Mapping[str, str]) -> list[Achado | Contagem | Elo]:
        """Uma linha vira o job (ou pipeline) no aplicativo que o executa, e os elos dele."""
        ident = (linha.get(f"{self.objeto}Id") or "").strip().lower()
        dados = self._dados(linha)
        if not _id_valido(self.objeto, ident) or dados is None:
            return [REJEITADA]
        tag = tag_de_aplicacao(linha.get("tags")) if self.le_a_tag else None
        elos: list[Achado | Contagem | Elo] = (
            [Elo(self.no_do_grafo, ident, grafo.TAG, tag)] if tag else []
        )
        executa = (linha.get("executaComo") or "").strip().lower()
        if not e_aplicativo(executa):
            return [Contagem(EXECUCAO_SEM_APLICATIVO), *elos]
        # Nome inseguro fica de fora; a marca `listado` diz que a linha veio deste arquivo.
        nome = _nome(linha.get(self.objeto))
        return [
            _detalhe(
                f"{self.objeto}:{ident}",
                ponta_do_aplicativo(executa),
                listado=1,
                nome=nome,
                **dados,
            ),
            Elo(grafo.APP, executa, self.no_do_grafo, ident),
            *elos,
        ]


class LeitorDeJobs(_LeitorDeExecucoes):
    """`dbx_jobs`: execuções em 90 dias, a última e o resultado dela."""

    objeto = "job"
    no_do_grafo = grafo.JOB
    le_a_tag = True

    def _dados(self, linha: Mapping[str, str]) -> dict[str, Valor | None] | None:
        execucoes = _inteiro(linha.get("execucoes90d"))
        if execucoes is None:
            return None
        resultado = (linha.get("ultimoResultado") or "").strip().upper()
        return {
            "execucoes": execucoes,
            "executado_em": _data(linha.get("ultimaExecucao")),
            "resultado": resultado if resultado in RESULTADOS else None,
        }


class LeitorDePipelines(_LeitorDeExecucoes):
    """`dbx_pipelines`: o pipeline e a data da última atualização."""

    objeto = "pipeline"
    no_do_grafo = grafo.PIPELINE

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
    """O que um ativo recebe da coleta (objetos, uso em 90 dias, atividade, cobertura).

    `acessos`: acessos às tabelas e execuções dos jobs, cada um contado uma vez.
    `com_atividade`: houve acesso, execução ou evento de linhagem em 90 dias.
    `coberto`: o ativo tem schema no Databricks (casou por `databricks_*`); só o aplicativo
    que executa ou acessa não é coberto pela fonte.
    """

    ativo_id: UUID
    objetos: tuple[ObjetoDaColeta, ...]
    acessos: int
    com_atividade: bool
    coberto: bool
    coletado_em: date


def _n(c: Mapping[str, Valor], chave: str) -> int:
    valor = c.get(chave, 0)
    return min(valor, MAIOR_INTEIRO) if isinstance(valor, int) else 0


def _soma(*valores: int) -> int:
    return min(sum(valores), MAIOR_INTEIRO)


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


def _sentido(c: Mapping[str, Valor]) -> Sentido | None:
    return sentido_das_marcas(_n(c, "leitura"), _n(c, "escrita"))


def _tabela_do_resultado(nome: str, c: Mapping[str, Valor], view: bool) -> ObjetoDaColeta:
    return ObjetoDaColeta(
        objeto="view" if view else "tabela",
        nome=nome,
        schema_pai=_schema(nome),
        atualizado_ou_executado_em=_dia(c, "atualizado_em") or _dia(c, "ultimo_uso"),
        acessos_90d=_n(c, "acessos"),
        pessoas_90d=_maior_por_acao(c, "pessoas_"),
        servicos_90d=_maior_por_acao(c, "servicos_"),
        sentido=_sentido(c),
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
                acessos_90d=_soma(*(t.acessos_90d or 0 for t in ts)),
                pessoas_90d=max(t.pessoas_90d or 0 for t in ts),
                servicos_90d=max(t.servicos_90d or 0 for t in ts),
                sentido=sentido_das_marcas(int(leitura), int(escrita)),
            )
        )
    return saida


@dataclass(frozen=True)
class _DaColetaInteira:
    """O que vale para todos os ativos: views, o que o `dbx_jobs` trouxe e o sentido de cada job."""

    views: frozenset[str]
    execucoes: Mapping[str, Mapping[str, Valor]]
    sentidos: Mapping[str, tuple[int, int]]


def _da_coleta_inteira(linhas: Iterable[LinhaDoResultado]) -> _DaColetaInteira:
    """Junta, venha de qual ativo vier, o que um objeto precisa para aparecer igual em todos.

    Do mesmo job em dois ativos fica a linha de execução mais recente (pela data e, empatada,
    pelo maior número de execuções), para o resultado ser o da última execução.
    """
    views: set[str] = set()
    execucoes: dict[str, Mapping[str, Valor]] = {}
    marcas: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for x in linhas:
        objeto, nome = x.chave.split(":", 1)
        c = x.contagens
        if objeto == "tabela" and _n(c, "view"):
            views.add(nome)
        if objeto not in ("job", "pipeline"):
            continue
        marcas[x.chave][0] += _n(c, "leitura")
        marcas[x.chave][1] += _n(c, "escrita")
        if _n(c, "listado"):
            atual = execucoes.get(x.chave)
            if atual is None or _ordem_da_execucao(c) > _ordem_da_execucao(atual):
                execucoes[x.chave] = c
    return _DaColetaInteira(
        frozenset(views), execucoes, {k: (le, es) for k, (le, es) in marcas.items()}
    )


def _ordem_da_execucao(c: Mapping[str, Valor]) -> tuple[str, int]:
    return (_texto(c, "executado_em") or "", _n(c, "execucoes"))


def _execucao(chave: str, c: Mapping[str, Valor], todos: _DaColetaInteira) -> ObjetoDaColeta:
    objeto, ident = chave.split(":", 1)
    listada = todos.execucoes.get(chave, {})
    # No aplicativo que executa não há marca da linhagem: vale a do job na coleta inteira.
    sentido = _sentido(c) or sentido_das_marcas(*todos.sentidos.get(chave, (0, 0)))
    return ObjetoDaColeta(
        objeto=objeto,
        nome=_texto(listada, "nome") or f"{objeto} {ident}",
        atualizado_ou_executado_em=_dia(listada, "executado_em") or _dia(c, "ultimo_uso"),
        execucoes_90d=_n(listada, "execucoes") if "execucoes" in listada else None,
        ultimo_resultado=_texto(listada, "resultado"),
        sentido=sentido,
    )


def _nomes_unicos(objetos: list[ObjetoDaColeta], chaves: list[str]) -> list[ObjetoDaColeta]:
    """Dois objetos com o mesmo nome no ativo: o seguinte leva o id, até não repetir nenhum."""
    vistos = {(o.objeto, o.nome) for o in objetos}
    usados: set[tuple[str, str]] = set()
    saida = []
    for o, chave in zip(objetos, chaves, strict=True):
        if (o.objeto, o.nome) in usados:
            ident = chave.split(":", 1)[1]
            n = 1
            while True:
                sufixo = f" (#{ident})" if n == 1 else f" (#{ident}-{n})"
                novo = o.nome[: 500 - len(sufixo)] + sufixo
                if (o.objeto, novo) not in vistos | usados:
                    break
                n += 1
            o = replace(o, nome=novo)
        usados.add((o.objeto, o.nome))
        saida.append(o)
    return saida


def _coleta_do_ativo(
    ativo_id: UUID, linhas: Sequence[LinhaDoResultado], todos: _DaColetaInteira
) -> ColetaDoAtivo:
    do_schema: dict[str, Mapping[str, Valor]] = {}
    do_aplicativo: dict[str, Mapping[str, Valor]] = {}
    usos_por_objeto = {"tabela": do_schema, USO_DO_APLICATIVO: do_aplicativo}
    execucoes: list[tuple[str, ObjetoDaColeta]] = []
    acessos = eventos = 0
    for x in sorted(linhas, key=lambda r: r.chave):
        objeto, nome = x.chave.split(":", 1)
        c = x.contagens
        eventos = _soma(eventos, _n(c, "eventos"))
        if objeto in usos_por_objeto:
            usos_por_objeto[objeto][nome] = c
        elif objeto in ("job", "pipeline"):
            o = _execucao(x.chave, c, todos)
            execucoes.append((x.chave, o))
            acessos = _soma(acessos, o.execucoes_90d or 0)
    # A tabela que o ativo tem pelo schema já soma o acesso do aplicativo dele.
    usos = {**do_aplicativo, **do_schema}
    tabelas = [_tabela_do_resultado(n, c, n in todos.views) for n, c in sorted(usos.items())]
    acessos = _soma(acessos, *(t.acessos_90d or 0 for t in tabelas))
    objetos = [*_schemas([t for t in tabelas if t.nome in do_schema]), *tabelas]
    chaves = [f"{o.objeto}:{o.nome}" for o in objetos] + [k for k, _ in execucoes]
    objetos += [o for _, o in execucoes]
    return ColetaDoAtivo(
        ativo_id=ativo_id,
        objetos=tuple(_nomes_unicos(objetos, chaves)),
        acessos=acessos,
        com_atividade=acessos > 0 or eventos > 0,
        coberto=bool(do_schema),
        coletado_em=max(x.coletado_em for x in linhas),
    )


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
    todos = _da_coleta_inteira(linhas)
    por_ativo: dict[UUID, list[LinhaDoResultado]] = defaultdict(list)
    for x in linhas:
        por_ativo[x.ativo_id].append(x)
    return [_coleta_do_ativo(a, por_ativo[a], todos) for a in sorted(por_ativo, key=str)]


@dataclass(frozen=True)
class LigacaoEntreAtivos:
    """Linhagem entre schemas de dois ativos (ligação, fluxo de dados, dependência sugerida)."""

    origem_id: UUID
    destino_id: UUID
    tabelas: int
    eventos: int
    ultimo: date | None
    coletado_em: date

    def evidencia(self) -> str:
        """O texto curto da sugestão (evidência, motivo): "N tabelas, M eventos em 90 dias"."""
        t = "tabela" if self.tabelas == 1 else "tabelas"
        e = "evento" if self.eventos == 1 else "eventos"
        return f"{self.tabelas} {t}, {self.eventos} {e} em 90 dias"


def montar_ligacoes(linhas: Sequence[LinhaDoResultado]) -> list[LigacaoEntreAtivos]:
    """Uma ligação por par de ativos, com as tabelas distintas e os eventos somados (fluxo).

    O fluxo entre dois schemas do mesmo ativo não é ligação. "Tabelas" conta as de origem e as
    de destino do par.

    Args:
        linhas: as do grupo `ligacao_databricks` (chave `origem>destino`, as duas pontas casadas).
    Returns:
        Uma por par (origem, destino), na ordem dos ids.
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
        eventos[par] = _soma(eventos[par], _n(x.contagens, "eventos"))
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
