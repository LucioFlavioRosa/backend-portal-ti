"""Leitores das varreduras brutas do Databricks (etapa 2). Regra pura, sem banco.

Cinco arquivos da mesma coleta, cada um reconhecido pelo cabeçalho: `dbx_tabelas`, `dbx_jobs`,
`dbx_pipelines`, `dbx_uso_tabelas_90d` e `dbx_linhagem_tabelas_90d`. A coleta é lida linha a linha
(a linhagem tem milhões de linhas) e acumulada por schema (`catalogo.schema`) e por aplicativo
(o GUID de `usuario`/`executaComo`), as duas chaves que casam com os identificadores técnicos.

Dado pessoal nunca é guardado: de `usuario` que é pessoa sai só a contagem de pessoas distintas
(por um resumo do nome que vive só na memória da leitura); `ultimoUsuario`, `origemCaminho`,
`criadoPor`, `owner`, `atualizadoPor`, `storageLocation`, `comentario`, `descricao` e `tags` não
são nem lidos. O GUID é o appId de um aplicativo, não de uma pessoa.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from enum import StrEnum
from uuid import UUID

from app.dominio.erros import RegraViolada
from app.dominio.importacao_da_varredura import motivo_de_contato

FONTE = "databricks"
#: O rótulo da outra ponta nos detalhes e no texto da ligação.
PLATAFORMA = "Databricks"
_MAIOR_INTEIRO = 2_147_483_647
_TAMANHO_DO_NOME = 500


class Arquivo(StrEnum):
    """Os arquivos da coleta que o portal lê; o valor é o nome do arquivo sem `.csv`."""

    TABELAS = "dbx_tabelas"
    JOBS = "dbx_jobs"
    PIPELINES = "dbx_pipelines"
    USO = "dbx_uso_tabelas_90d"
    LINHAGEM = "dbx_linhagem_tabelas_90d"


#: O cabeçalho exato de cada arquivo (o conjunto de colunas; a ordem não importa).
COLUNAS: dict[Arquivo, tuple[str, ...]] = {
    Arquivo.TABELAS: (
        "catalogo", "schema", "tabela", "nomeCompleto", "tipo", "formato", "owner", "comentario",
        "storageLocation", "criadoEm", "criadoPor", "atualizadoEm", "atualizadoPor",
    ),
    Arquivo.JOBS: (
        "jobId", "job", "descricao", "executaComo", "tags", "execucoes90d", "ultimaExecucao",
        "ultimoResultado",
    ),
    Arquivo.PIPELINES: (
        "pipelineId", "pipeline", "tipo", "criadoPor", "executaComo", "tags", "atualizadoEm",
    ),
    Arquivo.USO: (
        "tabela", "catalogo", "schema", "usuario", "acao", "qtdAcessos", "diasComAcesso",
        "primeiroAcesso", "ultimoAcesso",
    ),
    Arquivo.LINHAGEM: (
        "origem", "origemCatalogo", "origemTipo", "origemCaminho", "destino", "destinoCatalogo",
        "destinoTipo", "tipoEntidade", "entityId", "qtdEventos", "qtdUsuarios", "ultimoUsuario",
        "ultimoEvento",
    ),
}  # fmt: skip

#: Ações do `dbx_uso_tabelas_90d` com sentido conhecido (lista fechada, sem caixa). Outra ação
#: conta como uso sem sentido: o acesso vale para o uso, mas não diz se leu ou escreveu.
ACOES_DE_LEITURA = frozenset({"select", "read"})
ACOES_DE_ESCRITA = frozenset({"insert", "update", "merge", "delete", "write", "create"})

_LEITURA = 1
_ESCRITA = 2
_GUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_PARTE = r"[^.\s;`'\"]+"
_TABELA = re.compile(rf"^{_PARTE}\.{_PARTE}\.{_PARTE}$")
_IDENTIFICADOR = re.compile(r"^[a-z0-9_]{1,255}$")
_RESULTADO = re.compile(r"^[A-Za-z_]{1,40}$")
_PASTA = re.compile(r"(?<!\d)(\d{4})(\d{2})(\d{2})-\d{4}(?!\d)")


class Sentido(StrEnum):
    """Como o objeto foi usado na coleta: lido, escrito ou os dois."""

    LEITURA = "leitura"
    ESCRITA = "escrita"
    LEITURA_E_ESCRITA = "leitura_e_escrita"


SENTIDOS = tuple(s.value for s in Sentido)


def reconhecer(cabecalho: Sequence[str]) -> Arquivo | None:
    """Diz qual arquivo do Databricks é, pelo cabeçalho (reconhecer, identificar, tipo de arquivo).

    Args:
        cabecalho: os nomes das colunas da primeira linha, já separados; o BOM e os espaços nas
            pontas são ignorados.
    Returns:
        O arquivo, ou nulo quando o cabeçalho não é de nenhum dos cinco.
    """
    nomes = [c.strip().lstrip("﻿").strip() for c in cabecalho]
    if len(set(nomes)) != len(nomes):
        return None
    return next((a for a, colunas in COLUNAS.items() if set(colunas) == set(nomes)), None)


def coletado_em_da_pasta(caminho: str) -> date | None:
    """Data da coleta pelo nome da pasta `AAAAMMDD-HHMM` (data da varredura, quando foi coletada).

    O `_manifest.jsonl` do Databricks não traz data: ela vem do nome que o script dá à pasta
    (`varredura_databricks_20261104-1701`).

    Args:
        caminho: o caminho relativo do arquivo ou o nome da pasta; vale o último `AAAAMMDD-HHMM`.
    Returns:
        A data, ou nulo quando o nome não traz uma data válida (a tela pergunta).
    """
    achados = _PASTA.findall(caminho or "")
    if not achados:
        return None
    ano, mes, dia = achados[-1]
    try:
        return date(int(ano), int(mes), int(dia))
    except ValueError:
        return None


def bits_da_acao(acao: str | None) -> int:
    """Traduz a ação do uso em leitura ou escrita (ação, operação, sentido); 0 = sem sentido."""
    texto = (acao or "").strip().lower()
    if texto in ACOES_DE_LEITURA:
        return _LEITURA
    if texto in ACOES_DE_ESCRITA:
        return _ESCRITA
    return 0


def sentido_dos_bits(bits: int) -> Sentido | None:
    """O sentido de um objeto pelos usos somados (leitura, escrita, os dois ou nenhum)."""
    if bits & _LEITURA and bits & _ESCRITA:
        return Sentido.LEITURA_E_ESCRITA
    if bits & _LEITURA:
        return Sentido.LEITURA
    if bits & _ESCRITA:
        return Sentido.ESCRITA
    return None


def e_aplicativo(usuario: str | None) -> bool:
    """O `usuario`/`executaComo` é o appId (GUID) de um aplicativo, e não uma pessoa (A4)."""
    return bool(_GUID.match((usuario or "").strip().lower()))


def _inteiro(texto: str | None, campo: str) -> int:
    texto = (texto or "").strip()
    if not texto:
        return 0
    if not re.fullmatch(r"[0-9]+", texto):
        raise RegraViolada(f"`{campo}` não é um inteiro maior ou igual a zero.")
    return min(int(texto), _MAIOR_INTEIRO)


def _data(texto: str | None) -> date | None:
    """ISO 8601 (o script grava assim); o que não for data fica sem data, sem recusar a linha."""
    try:
        return date.fromisoformat((texto or "").strip()[:10])
    except ValueError:
        return None


def _mais_nova(a: date | None, b: date | None) -> date | None:
    return max((x for x in (a, b) if x is not None), default=None)


def _nome_de_tabela(texto: str | None) -> str | None:
    """`catalogo.schema.tabela` em minúsculas, sem crases; nulo quando não é um nome de tabela."""
    nome = (texto or "").replace("`", "").strip().lower()
    if not nome or len(nome) > _TAMANHO_DO_NOME:
        return None
    if motivo := motivo_de_contato(nome):
        raise RegraViolada(motivo)
    return nome if _TABELA.match(nome) else None


def _schema_da_tabela(tabela: str) -> str:
    return tabela.rsplit(".", 1)[0]


def _nome_de_execucao(texto: str | None, campo: str) -> str:
    nome = " ".join((texto or "").split())
    if not nome:
        raise RegraViolada(f"Informe o `{campo}`.")
    if motivo := motivo_de_contato(nome):
        raise RegraViolada(motivo)
    return nome[:_TAMANHO_DO_NOME]


def _resumo_da_pessoa(usuario: str) -> bytes:
    # Só para contar pessoas distintas: vive na memória da leitura e nunca é gravado.
    return hashlib.blake2b(usuario.strip().lower().encode(), digest_size=8).digest()


def chave_do_schema(schema: str) -> str:
    """O id do grupo de um schema (`schema:catalogo.schema`)."""
    return f"schema:{schema}"


def chave_do_aplicativo(app_id: str) -> str:
    """O id do grupo de um aplicativo (`aplicativo:<appId>`)."""
    return f"aplicativo:{app_id}"


# -- acumulação ---------------------------------------------------------------------------------


@dataclass
class _Tabela:
    tipo: str = "tabela"
    atualizado_em: date | None = None
    acessos: int = 0
    eventos: int = 0
    ultimo_uso: date | None = None
    pessoas: set[bytes] = field(default_factory=set)
    servicos: set[str] = field(default_factory=set)
    bits: int = 0


@dataclass
class _Execucao:
    objeto: str  # job | pipeline
    nome: str
    execucoes: int | None
    ultima: date | None
    resultado: str | None
    app_id: str | None


@dataclass
class _UsoDoAplicativo:
    acessos: int = 0
    bits: int = 0
    ultimo_uso: date | None = None


@dataclass
class _Fluxo:
    tabelas: set[str] = field(default_factory=set)
    eventos: int = 0
    ultimo: date | None = None


@dataclass(frozen=True)
class ObjetoDaColeta:
    """Um objeto do Databricks como entra nos detalhes do ativo (tabela, view, schema, job…).

    `ident` é a identidade do objeto na coleta (o nome completo da tabela, o id do job): é por
    ela que dois grupos do mesmo ativo juntam o mesmo objeto.
    """

    objeto: str
    ident: str
    nome: str
    schema_pai: str | None = None
    atualizado_ou_executado_em: date | None = None
    execucoes_90d: int | None = None
    ultimo_resultado: str | None = None
    acessos_90d: int | None = None
    pessoas_90d: int | None = None
    servicos_90d: int | None = None
    sentido: str | None = None


@dataclass(frozen=True)
class Grupo:
    """O que um schema ou um aplicativo traz da coleta, antes de casar com um ativo.

    `chaves`: os identificadores técnicos que casam, em ordem de preferência (tipo, valor).
    `nome`: o nome de sistema para a sugestão por nome parecido (só do schema; nulo no aplicativo).
    `atividade`: acessos, eventos de linhagem e execuções em 90 dias; maior que zero = em uso.
    """

    id: str
    chaves: tuple[tuple[str, str], ...]
    nome: str | None
    objetos: tuple[ObjetoDaColeta, ...]
    atividade: int


@dataclass(frozen=True)
class FluxoEntreSchemas:
    """Linhagem de um schema para outro: tabelas envolvidas, eventos e o último evento."""

    origem: str
    destino: str
    tabelas: frozenset[str]
    eventos: int
    ultimo: date | None


@dataclass
class ContagemDoArquivo:
    """Linhas lidas de um arquivo, as recusadas e, no uso, as de ação sem sentido conhecido.

    `grupos_por_linha` conta as linhas pelos grupos que cada uma toca: é com ele que o relatório
    diz quantas linhas casaram depois de casar os grupos, sem guardar linha nenhuma.
    """

    linhas: int = 0
    rejeitadas: int = 0
    sem_sentido: int = 0
    ignoradas: int = 0
    grupos_por_linha: Counter[tuple[str, ...]] = field(default_factory=Counter)


@dataclass(frozen=True)
class LeituraDatabricks:
    """A coleta lida: os grupos, os fluxos entre schemas e as contagens por arquivo."""

    grupos: tuple[Grupo, ...]
    fluxos: tuple[FluxoEntreSchemas, ...]
    por_arquivo: Mapping[Arquivo, ContagemDoArquivo]
    #: Catálogos que o `dbx_tabelas` varreu: só neles a ausência de uso prova "sem uso".
    catalogos_varridos: frozenset[str]


class ColetaDatabricks:
    """Acumula as linhas dos cinco arquivos de uma coleta, em qualquer ordem (leitor, parser).

    Uso: `ler(arquivo, campos)` para cada linha; no fim, `fechar()`. A memória cresce com o número
    de tabelas, jobs e pares de schemas, não com o número de linhas.
    """

    def __init__(self) -> None:
        self._tabelas: dict[str, _Tabela] = defaultdict(_Tabela)
        self._execucoes: dict[tuple[str, str], _Execucao] = {}
        #: (job|pipeline, id) -> schema -> bits, pela linhagem.
        self._entidades: dict[tuple[str, str], dict[str, int]] = defaultdict(
            lambda: defaultdict(int)
        )
        self._eventos_da_entidade: Counter[tuple[str, str]] = Counter()
        self._aplicativos: dict[str, dict[str, _UsoDoAplicativo]] = defaultdict(
            lambda: defaultdict(_UsoDoAplicativo)
        )
        self._fluxos: dict[tuple[str, str], _Fluxo] = defaultdict(_Fluxo)
        self._catalogos: set[str] = set()
        self._contagens: dict[Arquivo, ContagemDoArquivo] = {
            a: ContagemDoArquivo() for a in Arquivo
        }

    def ler(self, arquivo: Arquivo, campos: Mapping[str, str]) -> None:
        """Lê uma linha de um dos arquivos (ler linha, acumular, processar).

        Raises:
            RegraViolada: a linha é recusada (número inválido, e-mail ou IP num nome que seria
                gravado); a contagem de recusadas já foi somada e a leitura segue.
        """
        contagem = self._contagens[arquivo]
        contagem.linhas += 1
        try:
            grupos = {
                Arquivo.TABELAS: self._ler_tabela,
                Arquivo.JOBS: self._ler_job,
                Arquivo.PIPELINES: self._ler_pipeline,
                Arquivo.USO: self._ler_uso,
                Arquivo.LINHAGEM: self._ler_linhagem,
            }[arquivo](campos)
        except RegraViolada:
            contagem.rejeitadas += 1
            raise
        if grupos is None:
            contagem.ignoradas += 1
        else:
            contagem.grupos_por_linha[grupos] += 1

    # -- um leitor por arquivo -------------------------------------------------------------

    def _ler_tabela(self, c: Mapping[str, str]) -> tuple[str, ...] | None:
        nome = _nome_de_tabela(c.get("nomeCompleto")) or _nome_de_tabela(
            ".".join((c.get("catalogo") or "", c.get("schema") or "", c.get("tabela") or ""))
        )
        if nome is None:
            return None
        t = self._tabelas[nome]
        tipo = (c.get("tipo") or "").strip().upper()
        t.tipo = "view" if tipo in ("VIEW", "MATERIALIZED_VIEW") else "tabela"
        t.atualizado_em = _mais_nova(t.atualizado_em, _data(c.get("atualizadoEm")))
        self._catalogos.add(nome.split(".", 1)[0])
        return (chave_do_schema(_schema_da_tabela(nome)),)

    def _ler_execucao(
        self, objeto: str, ident: str, nome: str, c: Mapping[str, str], **dados: object
    ) -> tuple[str, ...]:
        executa = (c.get("executaComo") or "").strip().lower()
        app = executa if e_aplicativo(executa) else None
        self._execucoes[(objeto, ident)] = _Execucao(
            objeto=objeto,
            nome=nome,
            app_id=app,
            execucoes=dados.get("execucoes"),  # type: ignore[arg-type]
            ultima=dados.get("ultima"),  # type: ignore[arg-type]
            resultado=dados.get("resultado"),  # type: ignore[arg-type]
        )
        return (chave_do_aplicativo(app),) if app else ()

    def _ler_job(self, c: Mapping[str, str]) -> tuple[str, ...] | None:
        ident = (c.get("jobId") or "").strip()
        if not ident:
            return None
        resultado = (c.get("ultimoResultado") or "").strip()
        return self._ler_execucao(
            "job",
            ident,
            _nome_de_execucao(c.get("job"), "job"),
            c,
            execucoes=_inteiro(c.get("execucoes90d"), "execucoes90d"),
            ultima=_data(c.get("ultimaExecucao")),
            resultado=resultado.upper() if _RESULTADO.match(resultado) else None,
        )

    def _ler_pipeline(self, c: Mapping[str, str]) -> tuple[str, ...] | None:
        ident = (c.get("pipelineId") or "").strip()
        if not ident:
            return None
        return self._ler_execucao(
            "pipeline",
            ident,
            _nome_de_execucao(c.get("pipeline"), "pipeline"),
            c,
            ultima=_data(c.get("atualizadoEm")),
        )

    def _ler_uso(self, c: Mapping[str, str]) -> tuple[str, ...] | None:
        nome = _nome_de_tabela(c.get("tabela"))
        if nome is None:
            return None
        acessos = _inteiro(c.get("qtdAcessos"), "qtdAcessos")
        bits = bits_da_acao(c.get("acao"))
        if not bits:
            self._contagens[Arquivo.USO].sem_sentido += 1
        ultimo = _data(c.get("ultimoAcesso"))
        t = self._tabelas[nome]
        t.acessos = min(t.acessos + acessos, _MAIOR_INTEIRO)
        t.bits |= bits
        t.ultimo_uso = _mais_nova(t.ultimo_uso, ultimo)
        usuario = (c.get("usuario") or "").strip().lower()
        grupos = [chave_do_schema(_schema_da_tabela(nome))]
        if e_aplicativo(usuario):
            t.servicos.add(usuario)
            uso = self._aplicativos[usuario][nome]
            uso.acessos = min(uso.acessos + acessos, _MAIOR_INTEIRO)
            uso.bits |= bits
            uso.ultimo_uso = _mais_nova(uso.ultimo_uso, ultimo)
            grupos.append(chave_do_aplicativo(usuario))
        elif usuario:
            t.pessoas.add(_resumo_da_pessoa(usuario))
        return tuple(grupos)

    def _ler_linhagem(self, c: Mapping[str, str]) -> tuple[str, ...] | None:
        # `ultimoUsuario` e `origemCaminho` não são lidos: pessoa e caminho de storage.
        origem = _nome_de_tabela(c.get("origem"))
        destino = _nome_de_tabela(c.get("destino"))
        if origem is None and destino is None:
            return None
        eventos = _inteiro(c.get("qtdEventos"), "qtdEventos")
        ultimo = _data(c.get("ultimoEvento"))
        tipo = (c.get("tipoEntidade") or "").strip().upper()
        ident = (c.get("entityId") or "").strip()
        entidade = (
            ({"JOB": "job", "PIPELINE": "pipeline"}.get(tipo, ""), ident)
            if tipo in ("JOB", "PIPELINE") and ident
            else None
        )
        grupos: list[str] = []
        for nome, bit in ((origem, _LEITURA), (destino, _ESCRITA)):
            if nome is None:
                continue
            t = self._tabelas[nome]
            t.bits |= bit
            t.eventos = min(t.eventos + eventos, _MAIOR_INTEIRO)
            t.ultimo_uso = _mais_nova(t.ultimo_uso, ultimo)
            schema = _schema_da_tabela(nome)
            grupos.append(chave_do_schema(schema))
            if entidade:
                self._entidades[entidade][schema] |= bit
        if entidade:
            self._eventos_da_entidade[entidade] += eventos
        if origem and destino:
            de, para = _schema_da_tabela(origem), _schema_da_tabela(destino)
            if de != para:
                f = self._fluxos[(de, para)]
                f.tabelas.update((origem, destino))
                f.eventos = min(f.eventos + eventos, _MAIOR_INTEIRO)
                f.ultimo = _mais_nova(f.ultimo, ultimo)
        return tuple(dict.fromkeys(grupos))

    # -- fechamento ------------------------------------------------------------------------

    def _objeto_da_execucao(
        self, chave: tuple[str, str], e: _Execucao, bits: int
    ) -> ObjetoDaColeta:
        return ObjetoDaColeta(
            objeto=e.objeto,
            ident=f"{e.objeto}:{chave[1]}",
            nome=e.nome,
            atualizado_ou_executado_em=e.ultima,
            execucoes_90d=e.execucoes,
            ultimo_resultado=e.resultado,
            sentido=sentido_dos_bits(bits),
        )

    def _grupos_dos_schemas(self) -> list[Grupo]:
        por_schema: dict[str, list[tuple[str, _Tabela]]] = defaultdict(list)
        for nome, t in self._tabelas.items():
            por_schema[_schema_da_tabela(nome)].append((nome, t))
        execucoes_por_schema: dict[str, list[ObjetoDaColeta]] = defaultdict(list)
        atividade_das_execucoes: Counter[str] = Counter()
        for chave, schemas in self._entidades.items():
            e = self._execucoes.get(chave)
            if e is None:
                continue
            for schema, bits in schemas.items():
                execucoes_por_schema[schema].append(self._objeto_da_execucao(chave, e, bits))
                atividade_das_execucoes[schema] += e.execucoes or 0
        grupos = []
        for schema in sorted(por_schema):
            tabelas = sorted(por_schema[schema])
            bits = 0
            pessoas: set[bytes] = set()
            servicos: set[str] = set()
            objetos = []
            for nome, t in tabelas:
                bits |= t.bits
                pessoas |= t.pessoas
                servicos |= t.servicos
                objetos.append(
                    ObjetoDaColeta(
                        objeto=t.tipo,
                        ident=nome,
                        nome=nome,
                        schema_pai=schema,
                        atualizado_ou_executado_em=t.atualizado_em or t.ultimo_uso,
                        acessos_90d=t.acessos,
                        pessoas_90d=len(t.pessoas),
                        servicos_90d=len(t.servicos),
                        sentido=sentido_dos_bits(t.bits),
                    )
                )
            atividade = sum(t.acessos + t.eventos for _, t in tabelas)
            atividade += atividade_das_execucoes[schema]
            objetos.insert(
                0,
                ObjetoDaColeta(
                    objeto="schema",
                    ident=schema,
                    nome=schema,
                    schema_pai=schema,
                    atualizado_ou_executado_em=_ultima_data(
                        t.atualizado_em or t.ultimo_uso for _, t in tabelas
                    ),
                    acessos_90d=min(sum(t.acessos for _, t in tabelas), _MAIOR_INTEIRO),
                    pessoas_90d=len(pessoas),
                    servicos_90d=len(servicos),
                    sentido=sentido_dos_bits(bits),
                ),
            )
            objetos.extend(sorted(execucoes_por_schema[schema], key=lambda o: o.ident))
            catalogo, nome_do_schema = schema.split(".", 1)
            chaves = []
            if _IDENTIFICADOR.match(catalogo) and _IDENTIFICADOR.match(nome_do_schema):
                chaves = [("databricks_schema", schema), ("databricks_catalogo", catalogo)]
            grupos.append(
                Grupo(
                    id=chave_do_schema(schema),
                    chaves=tuple(chaves),
                    nome=nome_do_schema if chaves else None,
                    objetos=tuple(objetos),
                    atividade=min(atividade, _MAIOR_INTEIRO),
                )
            )
        return grupos

    def _grupos_dos_aplicativos(self) -> list[Grupo]:
        execucoes_por_app: dict[str, list[tuple[tuple[str, str], _Execucao]]] = defaultdict(list)
        for chave, e in self._execucoes.items():
            if e.app_id:
                execucoes_por_app[e.app_id].append((chave, e))
        grupos = []
        for app in sorted(set(self._aplicativos) | set(execucoes_por_app)):
            objetos = [
                ObjetoDaColeta(
                    objeto=self._tabelas[nome].tipo,
                    ident=nome,
                    nome=nome,
                    schema_pai=_schema_da_tabela(nome),
                    atualizado_ou_executado_em=uso.ultimo_uso,
                    acessos_90d=uso.acessos,
                    sentido=sentido_dos_bits(uso.bits),
                )
                for nome, uso in sorted(self._aplicativos.get(app, {}).items())
            ]
            atividade = sum(u.acessos for u in self._aplicativos.get(app, {}).values())
            for chave, e in sorted(execucoes_por_app.get(app, []), key=lambda x: x[0]):
                bits = 0
                for b in self._entidades.get(chave, {}).values():
                    bits |= b
                objetos.append(self._objeto_da_execucao(chave, e, bits))
                atividade += (e.execucoes or 0) + self._eventos_da_entidade[chave]
            grupos.append(
                Grupo(
                    id=chave_do_aplicativo(app),
                    chaves=(("entra_app_id", app),),
                    nome=None,
                    objetos=tuple(objetos),
                    atividade=min(atividade, _MAIOR_INTEIRO),
                )
            )
        return grupos

    def fechar(self) -> LeituraDatabricks:
        """Monta os grupos e os fluxos da coleta inteira (fechar, concluir, resultado).

        Jobs e pipelines entram no grupo de cada schema que a linhagem deles lê ou escreve
        (cruzando `entityId` com `jobId`/`pipelineId`) e no do aplicativo que os executa.
        """
        # As linhas dos jobs contam também pelos schemas que a linhagem deles toca.
        for arquivo, objeto in ((Arquivo.JOBS, "job"), (Arquivo.PIPELINES, "pipeline")):
            contagem = self._contagens[arquivo]
            refeita: Counter[tuple[str, ...]] = Counter()
            for (tipo, ident), e in self._execucoes.items():
                if tipo != objeto:
                    continue
                schemas = sorted(self._entidades.get((tipo, ident), {}))
                grupos = tuple(chave_do_schema(s) for s in schemas)
                if e.app_id:
                    grupos += (chave_do_aplicativo(e.app_id),)
                refeita[grupos] += 1
            # Linhas repetidas do mesmo job contam uma vez só pelo job, as outras ficam como vieram.
            repetidas = (
                contagem.linhas - contagem.rejeitadas - contagem.ignoradas - sum(refeita.values())
            )
            if repetidas > 0:
                refeita[()] += repetidas
            contagem.grupos_por_linha = refeita
        return LeituraDatabricks(
            grupos=tuple(self._grupos_dos_schemas() + self._grupos_dos_aplicativos()),
            fluxos=tuple(
                FluxoEntreSchemas(de, para, frozenset(f.tabelas), f.eventos, f.ultimo)
                for (de, para), f in sorted(self._fluxos.items())
            ),
            por_arquivo=dict(self._contagens),
            catalogos_varridos=frozenset(self._catalogos),
        )


def _ultima_data(datas: Iterable[date | None]) -> date | None:
    return max((d for d in datas if d is not None), default=None)


# -- por ativo ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class DadosDoAtivo:
    """O que um ativo casado recebe da coleta: os objetos, a atividade e os grupos que casaram."""

    ativo_id: UUID
    objetos: tuple[ObjetoDaColeta, ...]
    atividade: int
    grupos: tuple[str, ...]


@dataclass(frozen=True)
class LigacaoEntreAtivos:
    """Linhagem entre schemas de dois ativos: vira dependência `dados` origem → destino."""

    origem_id: UUID
    destino_id: UUID
    tabelas: int
    eventos: int
    ultimo: date | None

    def evidencia(self) -> str:
        """O texto curto da sugestão: "N tabelas, M eventos em 90 dias"."""
        t = "tabela" if self.tabelas == 1 else "tabelas"
        e = "evento" if self.eventos == 1 else "eventos"
        return f"{self.tabelas} {t}, {self.eventos} {e} em 90 dias (linhagem do Databricks)"


def _juntar(a: ObjetoDaColeta, b: ObjetoDaColeta) -> ObjetoDaColeta:
    """O mesmo objeto visto por dois grupos do ativo: soma os sentidos, fica o maior número."""
    bits = 0
    for s in (a.sentido, b.sentido):
        if s in (Sentido.LEITURA, Sentido.LEITURA_E_ESCRITA):
            bits |= _LEITURA
        if s in (Sentido.ESCRITA, Sentido.LEITURA_E_ESCRITA):
            bits |= _ESCRITA

    def maior(x: int | None, y: int | None) -> int | None:
        return max((v for v in (x, y) if v is not None), default=None)

    return ObjetoDaColeta(
        objeto=a.objeto,
        ident=a.ident,
        nome=a.nome,
        schema_pai=a.schema_pai or b.schema_pai,
        atualizado_ou_executado_em=_mais_nova(
            a.atualizado_ou_executado_em, b.atualizado_ou_executado_em
        ),
        execucoes_90d=maior(a.execucoes_90d, b.execucoes_90d),
        ultimo_resultado=a.ultimo_resultado or b.ultimo_resultado,
        acessos_90d=maior(a.acessos_90d, b.acessos_90d),
        pessoas_90d=maior(a.pessoas_90d, b.pessoas_90d),
        servicos_90d=maior(a.servicos_90d, b.servicos_90d),
        sentido=sentido_dos_bits(bits),
    )


def _nomes_unicos(objetos: list[ObjetoDaColeta]) -> list[ObjetoDaColeta]:
    """Dois jobs com o mesmo nome no ativo: o segundo leva o id, para caber na chave do banco."""
    vistos: set[tuple[str, str]] = set()
    saida = []
    for o in objetos:
        if (o.objeto, o.nome) in vistos:
            sufixo = f" (#{o.ident.split(':', 1)[-1]})"
            o = replace(o, nome=o.nome[: _TAMANHO_DO_NOME - len(sufixo)] + sufixo)
        vistos.add((o.objeto, o.nome))
        saida.append(o)
    return saida


def por_ativo(leitura: LeituraDatabricks, casados: Mapping[str, UUID]) -> list[DadosDoAtivo]:
    """Junta os grupos casados por ativo (agrupar, consolidar, por ativo).

    Args:
        leitura: a coleta fechada.
        casados: id do grupo -> ativo, só dos grupos que casaram (identificador igual). Grupo
            por nome parecido, compartilhado ou sem correspondência não entra: não recebe dado.
    Returns:
        Um item por ativo, com os objetos sem repetição e a atividade somada.
    """
    objetos: dict[UUID, dict[tuple[str, str], ObjetoDaColeta]] = defaultdict(dict)
    atividade: Counter[UUID] = Counter()
    grupos: dict[UUID, list[str]] = defaultdict(list)
    for g in leitura.grupos:
        ativo = casados.get(g.id)
        if ativo is None:
            continue
        grupos[ativo].append(g.id)
        atividade[ativo] += g.atividade
        for o in g.objetos:
            chave = (o.objeto, o.ident)
            atual = objetos[ativo].get(chave)
            objetos[ativo][chave] = o if atual is None else _juntar(atual, o)
    return [
        DadosDoAtivo(
            ativo_id=ativo,
            objetos=tuple(_nomes_unicos(list(objetos[ativo].values()))),
            atividade=min(atividade[ativo], _MAIOR_INTEIRO),
            grupos=tuple(grupos[ativo]),
        )
        for ativo in sorted(objetos, key=str)
    ]


@dataclass(frozen=True)
class LigacoesDaColeta:
    """As ligações entre ativos e as que ficaram só na contagem (uma ponta sem ativo)."""

    ligacoes: tuple[LigacaoEntreAtivos, ...]
    com_ponta_sem_ativo: int


def ligacoes_entre_ativos(
    leitura: LeituraDatabricks, casados: Mapping[str, UUID]
) -> LigacoesDaColeta:
    """Linhagem entre schemas de ativos diferentes vira uma ligação por par (fluxo de dados).

    Fluxo dentro do mesmo ativo não é ligação; com uma ponta sem ativo, só conta (A1).
    """
    pares: dict[tuple[UUID, UUID], _Fluxo] = defaultdict(_Fluxo)
    sem_ativo = 0
    for f in leitura.fluxos:
        de = casados.get(chave_do_schema(f.origem))
        para = casados.get(chave_do_schema(f.destino))
        if de is None or para is None:
            sem_ativo += 1
            continue
        if de == para:
            continue
        p = pares[(de, para)]
        p.tabelas |= f.tabelas
        p.eventos = min(p.eventos + f.eventos, _MAIOR_INTEIRO)
        p.ultimo = _mais_nova(p.ultimo, f.ultimo)
    return LigacoesDaColeta(
        ligacoes=tuple(
            LigacaoEntreAtivos(de, para, len(p.tabelas), p.eventos, p.ultimo)
            for (de, para), p in sorted(pares.items(), key=lambda x: (str(x[0][0]), str(x[0][1])))
        ),
        com_ponta_sem_ativo=sem_ativo,
    )


def contar_linhas_casadas(
    contagem: ContagemDoArquivo, resultado_do_grupo: Mapping[str, str]
) -> dict[str, int]:
    """Quantas linhas do arquivo casaram, por nome parecido ou sem correspondência (relatório).

    Uma linha casa se qualquer grupo que ela toca casou; senão vale o melhor dos outros
    resultados (`por_nome_parecido` antes de `sem_correspondencia`).

    Args:
        contagem: a do arquivo, depois de `fechar`.
        resultado_do_grupo: id do grupo -> `casada`, `por_nome_parecido` ou outro resultado.
    """
    total = Counter({"casadas": 0, "por_nome_parecido": 0, "sem_correspondencia": 0})
    for grupos, n in contagem.grupos_por_linha.items():
        resultados = {resultado_do_grupo.get(g, "sem_correspondencia") for g in grupos}
        if "casada" in resultados:
            total["casadas"] += n
        elif "por_nome_parecido" in resultados:
            total["por_nome_parecido"] += n
        else:
            total["sem_correspondencia"] += n
    total["sem_correspondencia"] += contagem.ignoradas
    return {
        "linhas": contagem.linhas,
        **total,
        "rejeitadas": contagem.rejeitadas,
        "sem_sentido": contagem.sem_sentido,
    }
