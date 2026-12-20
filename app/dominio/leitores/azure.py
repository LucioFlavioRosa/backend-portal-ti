"""Ler as varreduras brutas da Azure: recursos, movimentos de dados, mensageria, App Insights.

Regra pura, sem banco: cada função recebe os campos de uma linha (já separados pelo `;`) e
devolve o que interessa ao inventário. Nunca se lê `tagDono`, `hostPadrao`,
`hostnamesHabilitados`, `fqdn`, `endpoint`, `nomeComputador`, IP, `owners`, e-mail, o `id` do
recurso nem a assinatura: o `alvo` dos arquivos de ligação serve só para achar o recurso no
índice da coleta e não é guardado.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from app.dominio.busca_por_palavras import sem_acento
from app.dominio.detalhes_da_varredura import (
    contagens,
    contar_recursos,
    numero,
)
from app.dominio.erros import RegraViolada
from app.dominio.importacao_da_varredura import TAMANHO_DA_EVIDENCIA, motivo_de_contato
from app.dominio.leitor_de_varredura import (
    REJEITADA,
    Achado,
    Contagem,
    Identificador,
    Ponta,
    Valor,
)
from app.dominio.leitores.campos_da_linha import contagem, texto

FONTE = "azure"

#: Os tipos do catálogo da importação bruta que este módulo lê.
ARQUIVOS_DE_RECURSO = (
    "az_recursos_todos",
    "az_web_apps",
    "az_vms",
    "az_bancos_de_dados",
    "az_aks",
    "az_storage",
)
ARQUIVOS_DE_LIGACAO = (
    "az_dados_movimentos",
    "az_logicapps_conectores",
    "az_mensageria",
    "az_appinsights_dependencias_30d",
)
#: 0: monta o índice da coleta; 1: precisa dele (os recursos casados) já lido.

_OBJETO_DO_ARQUIVO = {
    "az_web_apps": "web_app",
    "az_vms": "vm",
    "az_bancos_de_dados": "banco",
    "az_aks": "aks",
    "az_storage": "storage",
}
#: Prefixo do tipo ARM → objeto dos detalhes; o que não está aqui é `recurso`.
_OBJETO_DO_TIPO = (
    ("microsoft.web/sites", "web_app"),
    ("microsoft.compute/virtualmachines", "vm"),
    ("microsoft.containerservice/managedclusters", "aks"),
    ("microsoft.storage/storageaccounts", "storage"),
    ("microsoft.sql/", "banco"),
    ("microsoft.dbforpostgresql/", "banco"),
    ("microsoft.dbformysql/", "banco"),
    ("microsoft.dbformariadb/", "banco"),
    ("microsoft.documentdb/", "banco"),
)
#: As chaves da tag no JSON `tags` (sem acento, minúsculas), como o `tagAplicacao` da varredura.
_TAGS_DE_APLICACAO = ("aplicacao", "application", "app", "sistema", "applicationname")
_TAGS_DE_AMBIENTE = ("ambiente", "environment", "env", "amb")
_AMBIENTES = {
    "prd": "prd",
    "prod": "prd",
    "producao": "prd",
    "production": "prd",
    "qas": "qas",
    "qa": "qas",
    "hml": "qas",
    "homologacao": "qas",
    "homolog": "qas",
    "stg": "qas",
    "staging": "qas",
    "uat": "qas",
    "dev": "dev",
    "desenvolvimento": "dev",
    "development": "dev",
}
_GRUPO = re.compile(r"[-\w._()]{1,90}")
_SEPARADOR_DE_CONSUMIDORES = re.compile(r"[|,;]")
#: Leitura: o dado vem do alvo. As outras (escrita, execução, verbos HTTP de escrita) vão para ele.
_SENTIDOS_DE_LEITURA = ("leitura", "get", "recebe", "read")

Chave = tuple[str, str]
"""(tipo de identificador técnico, valor): o que se procura em `ativo_identificador`."""


def _nome_valido(nome: str | None, coluna: str) -> str:
    if not nome:
        raise RegraViolada(f"A linha veio sem `{coluna}`.")
    if len(nome) > 500:
        raise RegraViolada(f"`{coluna}` passa de 500 caracteres.")
    if motivo := motivo_de_contato(nome):
        raise RegraViolada(motivo)
    return nome


def ambiente(valor: str | None) -> str | None:
    """O ambiente da tag (produção, homologação, desenvolvimento) como `prd`, `qas` ou `dev`."""
    return _AMBIENTES.get(sem_acento(valor or "").strip())


def _tag(tags: str | None, chaves: tuple[str, ...]) -> str | None:
    """O valor de uma das `chaves` no JSON `tags`; JSON ilegível é tag ausente, não recusa."""
    try:
        dados = json.loads(tags or "{}")
    except ValueError:
        return None
    if not isinstance(dados, dict):
        return None
    por_chave = {sem_acento(str(k)).strip(): v for k, v in dados.items()}
    for c in chaves:
        if isinstance(por_chave.get(c), str) and por_chave[c].strip():
            return por_chave[c].strip()
    return None


def objeto_do_tipo(tipo_arm: str | None) -> str:
    """O objeto dos detalhes (web app, VM, banco, AKS, storage) pelo tipo ARM do recurso."""
    tipo = (tipo_arm or "").lower()
    return next((o for prefixo, o in _OBJETO_DO_TIPO if tipo.startswith(prefixo)), "recurso")


@dataclass(frozen=True)
class RecursoLido:
    """Um recurso da Azure, só com o que pode ir à ficha (nome, tipo, grupo, região, tags)."""

    objeto: str
    nome: str
    grupo: str
    regiao: str | None
    tipo_arm: str | None
    ambiente: str | None
    tag_aplicacao: str | None

    def chaves(self) -> tuple[Chave, ...]:
        """Em ordem de preferência: a tag de aplicação decide antes do grupo de recursos."""
        chaves: list[Chave] = []
        if self.tag_aplicacao and len(self.tag_aplicacao) <= 256:
            chaves.append(("azure_tag_aplicacao", self.tag_aplicacao))
        chaves.append(("azure_grupo_de_recursos", self.grupo))
        return tuple(chaves)

    def nome_de_sistema(self) -> tuple[str, Chave]:
        """O nome comparado com o dos ativos (nome parecido) e o identificador que ele sugere."""
        return self.chaves()[0][1], self.chaves()[0]

    @property
    def ligacao(self) -> str:
        """O grupo de recursos, que agrupa os recursos na janela de detalhes (3 a 200 letras)."""
        return self.grupo if len(self.grupo) >= 3 else f"grupo {self.grupo}"

    @property
    def detalhe(self) -> str | None:
        partes = [f"Região {self.regiao}" if self.regiao else None, self.tipo_arm]
        texto_ = " · ".join(p for p in partes if p)
        return texto_[:300] or None

    def campos_do_detalhe(self) -> dict[str, str | None]:
        """O que vai à linha dos detalhes da Azure (ligação, objeto, nome, ambiente, detalhe)."""
        return {
            "ligacao": self.ligacao,
            "objeto": self.objeto,
            "nome": self.nome,
            "ambiente": self.ambiente,
            "detalhe": self.detalhe,
        }

    def chave_da_area(self) -> str:
        """A chave do recurso na área do resultado (objeto, grupo, nome): o mesmo recurso em dois
        arquivos da pasta (todos os recursos e o do tipo) é um só, e os dados se completam."""
        return f"{self.objeto}|{self.grupo.lower()}|{self.nome.lower()}"


def ler_recurso(arquivo: str, campos: Mapping[str, str]) -> RecursoLido:
    """Lê uma linha de recurso (recursos todos, web apps, VMs, bancos, AKS, storage).

    Raises:
        RegraViolada: sem nome ou grupo, grupo fora do formato da Azure, ou nome com e-mail/IP.
    """
    if arquivo not in ARQUIVOS_DE_RECURSO:
        raise RegraViolada("Este arquivo não traz recursos da Azure.")
    nome = _nome_valido(texto(campos, "name"), "name")
    grupo = texto(campos, "resourceGroup")
    if not grupo or not _GRUPO.fullmatch(grupo):
        raise RegraViolada("O `resourceGroup` está vazio ou fora do formato da Azure.")
    tipo_arm = (texto(campos, "type") or "").lower() or None
    if arquivo == "az_recursos_todos":
        objeto = objeto_do_tipo(tipo_arm)
        tag = texto(campos, "tagAplicacao")
        amb = ambiente(texto(campos, "tagAmbiente"))
    else:
        objeto = _OBJETO_DO_ARQUIVO[arquivo]
        tag = _tag(texto(campos, "tags"), _TAGS_DE_APLICACAO)
        amb = ambiente(_tag(texto(campos, "tags"), _TAGS_DE_AMBIENTE))
    if tag and motivo_de_contato(tag):
        tag = None
    return RecursoLido(
        objeto=objeto,
        nome=nome,
        grupo=grupo,
        regiao=(texto(campos, "location") or "").lower()[:60] or None,
        tipo_arm=tipo_arm[:200] if tipo_arm else None,
        ambiente=amb,
        tag_aplicacao=tag,
    )


# -- ligações ----------------------------------------------------------------------------------


def nomes_do_alvo(alvo: str | None) -> tuple[str, ...]:
    """Os nomes de recurso que um alvo pode ser (host, URL, `servidor | banco`), em minúsculas.

    De `https://api-x.azurewebsites.net/v1` saem `api-x.azurewebsites.net` e `api-x`: o recurso
    da Azure costuma ter o nome do primeiro pedaço do host. Nada disso é guardado.
    """
    nomes: list[str] = []
    for pedaco in re.split(r"[\s|;,]+", (alvo or "").strip().lower()):
        host = re.sub(r"^[a-z][a-z0-9+.-]*://", "", pedaco)
        host = re.split(r"[/?#\\]", host, maxsplit=1)[0]
        host = host.rsplit("@", 1)[-1].split(":", 1)[0].strip(".")
        for nome in (host, host.split(".", 1)[0]):
            if nome and nome not in nomes:
                nomes.append(nome)
    return tuple(nomes)


@dataclass(frozen=True)
class PontaLida:
    """Uma ponta de ligação, ainda sem ativo: como achá-la.

    `recursos`: nomes a procurar no índice da coleta (recursos casados); `grupo`: o grupo de
    recursos, procurado como identificador técnico; `tags`: valores procurados como tag de
    aplicação.
    """

    recursos: tuple[str, ...] = ()
    grupo: str | None = None
    tags: tuple[str, ...] = ()

    def chaves(self) -> tuple[Chave, ...]:
        chaves: list[Chave] = [("azure_tag_aplicacao", t) for t in self.tags if len(t) <= 256]
        if self.grupo and _GRUPO.fullmatch(self.grupo):
            chaves.append(("azure_grupo_de_recursos", self.grupo))
        return tuple(chaves)

    @property
    def vazia(self) -> bool:
        return not (self.recursos or self.chaves())


@dataclass(frozen=True)
class LigacaoLida:
    """Quem envia (`origem`) e quem recebe (`destino`), com as contagens da linha."""

    arquivo: str
    origem: PontaLida
    destino: PontaLida
    chamadas: int | None = None
    falhas: int | None = None


def _recurso(nome: str | None) -> tuple[str, ...]:
    return (nome.strip().lower(),) if nome and nome.strip() else ()


def _de_leitura(sentido: str | None) -> bool:
    return sem_acento(sentido or "").strip() in _SENTIDOS_DE_LEITURA


def _orientar(arquivo: str, quem: PontaLida, alvo: PontaLida, sentido: str | None) -> LigacaoLida:
    if _de_leitura(sentido):
        return LigacaoLida(arquivo, origem=alvo, destino=quem)
    return LigacaoLida(arquivo, origem=quem, destino=alvo)


def _ler_mensageria(campos: Mapping[str, str]) -> list[LigacaoLida]:
    """O namespace envia a cada consumidor nomeado (o `$Default` não é sistema)."""
    namespace = PontaLida(
        recursos=_recurso(texto(campos, "namespace")), grupo=texto(campos, "resourceGroup")
    )
    if namespace.vazia:
        raise RegraViolada("A linha veio sem as duas pontas da ligação.")
    consumidores = {
        c.strip()
        for c in _SEPARADOR_DE_CONSUMIDORES.split(texto(campos, "consumidores") or "")
        if c.strip() and c.strip().lower() != "$default"
    }
    # Sem consumidor nomeado não há ligação, mas a linha não está errada.
    return [
        LigacaoLida("az_mensageria", namespace, PontaLida(recursos=_recurso(c), tags=(c,)))
        for c in sorted(consumidores)
    ]


def ler_ligacoes(arquivo: str, campos: Mapping[str, str]) -> list[LigacaoLida]:
    """Lê as ligações de uma linha (movimentos de dados, Logic Apps, mensageria, App Insights).

    O sentido vem da coluna `sentido` (leitura: o alvo envia; escrita ou execução: recebe) ou,
    sem ela, da ordem origem → alvo.

    Raises:
        RegraViolada: falta uma das pontas, ou a contagem não é um inteiro.
    """
    if arquivo == "az_appinsights_dependencias_30d":
        origem = PontaLida(
            recursos=_recurso(texto(campos, "origem")) + _recurso(texto(campos, "componente"))
        )
        destino = PontaLida(recursos=nomes_do_alvo(texto(campos, "alvo")))
        ligacoes = [
            LigacaoLida(
                arquivo,
                origem,
                destino,
                chamadas=contagem(campos, "chamadas") or 0,
                falhas=contagem(campos, "falhas") or 0,
            )
        ]
    elif arquivo == "az_dados_movimentos":
        fabrica = PontaLida(recursos=_recurso(texto(campos, "fabrica")))
        alvo = PontaLida(recursos=nomes_do_alvo(texto(campos, "alvo")))
        ligacoes = [_orientar(arquivo, fabrica, alvo, texto(campos, "sentido"))]
    elif arquivo == "az_logicapps_conectores":
        fluxo = PontaLida(
            recursos=_recurso(texto(campos, "fluxo")), grupo=texto(campos, "resourceGroup")
        )
        alvo = PontaLida(recursos=nomes_do_alvo(texto(campos, "alvo")))
        ligacoes = [_orientar(arquivo, fluxo, alvo, texto(campos, "sentido"))]
    elif arquivo == "az_mensageria":
        return _ler_mensageria(campos)
    else:
        raise RegraViolada("Este arquivo não traz ligações da Azure.")
    for lig in ligacoes:
        if lig.origem.vazia or lig.destino.vazia:
            raise RegraViolada("A linha veio sem as duas pontas da ligação.")
    return ligacoes


# -- o encaixe na importação bruta (contrato 1A, B1) --------------------------------------------

#: Os recursos casados: detalhes da Azure e sugestão de onde roda. Também são o índice da coleta.
GRUPO_RECURSO = "recurso_azure"
#: Envia → recebe entre dois ativos casados; a chave é sempre a mesma: uma ligação por par.
GRUPO_LIGACAO = "ligacao_azure"
CHAVE_LIGACAO = "dados"
#: As chamadas do App Insights de cada ponta: só dizem "sim" ao uso em 90 dias.
GRUPO_USO = "uso_azure"
CHAVE_USO = "azure"
#: Identificador que só existe na importação: o nome de um recurso que já casou nela.
RECURSO_DA_COLETA = "recurso_da_coleta"

_CONTAGEM_DO_ARQUIVO = {
    "az_appinsights_dependencias_30d": "appinsights",
    "az_dados_movimentos": "movimentos",
    "az_logicapps_conectores": "logicapps",
    "az_mensageria": "mensageria",
}
#: Na ordem da evidência: rótulo e unidade de cada contagem.
_EVIDENCIA = (
    ("appinsights", "App Insights", None),
    ("movimentos", "Data Factory", ("atividade", "atividades")),
    ("logicapps", "Logic Apps", ("conector", "conectores")),
    ("mensageria", "Mensageria", ("consumidor", "consumidores")),
)


def _identificadores(chaves: tuple[Chave, ...]) -> tuple[Identificador, ...]:
    return tuple(Identificador(tipo, valor) for tipo, valor in chaves)


def ponta_do_recurso(r: RecursoLido) -> Ponta:
    """A ponta do recurso: tag de aplicação, depois grupo; o primeiro é o que o nome sugere."""
    nome, _ = r.nome_de_sistema()
    return Ponta(_identificadores(r.chaves()), nome=nome)


def dados_do_recurso(r: RecursoLido) -> dict[str, Valor]:
    """O que a área guarda do recurso (nome, tipo, grupo, região, ambiente, tag), sem vazio."""
    dados = {
        "objeto": r.objeto,
        "nome": r.nome,
        "grupo": r.grupo,
        "regiao": r.regiao,
        "tipo_arm": r.tipo_arm,
        "ambiente": r.ambiente,
        "tag_aplicacao": r.tag_aplicacao,
    }
    return {k: v for k, v in dados.items() if v}


def recurso_dos_dados(dados: Mapping[str, Valor]) -> RecursoLido:
    """O recurso de volta, dos dados guardados na área (para aplicar)."""

    def _t(campo: str) -> str | None:
        valor = dados.get(campo)
        return str(valor) if valor not in (None, "") else None

    return RecursoLido(
        objeto=str(dados["objeto"]),
        nome=str(dados["nome"]),
        grupo=str(dados["grupo"]),
        regiao=_t("regiao"),
        tipo_arm=_t("tipo_arm"),
        ambiente=_t("ambiente"),
        tag_aplicacao=_t("tag_aplicacao"),
    )


def ponta_da_ligacao(p: PontaLida) -> Ponta:
    """A ponta de uma ligação: o nome do recurso na coleta, a tag e o grupo; nunca nome parecido.

    Sem `nome`: o alvo de uma chamada não é nome de sistema, e não pode virar sugestão.
    """
    return Ponta(
        tuple(Identificador(RECURSO_DA_COLETA, n) for n in p.recursos)
        + _identificadores(p.chaves())
    )


def dados_da_ligacao(lig: LigacaoLida) -> dict[str, Valor]:
    """As contagens da ligação por arquivo (linhas, chamadas, falhas): números somam."""
    dados: dict[str, Valor] = {_CONTAGEM_DO_ARQUIVO[lig.arquivo]: 1}
    if lig.arquivo == "az_appinsights_dependencias_30d":
        dados |= {"chamadas": lig.chamadas or 0, "falhas": lig.falhas or 0}
    return dados


def _inteiro(valor: Valor | None) -> int:
    return valor if isinstance(valor, int) else 0


def evidencia_da_ligacao(dados: Mapping[str, Valor]) -> str:
    """O texto curto da ligação sugerida (chamadas, falhas, atividades), sem nome nem endereço."""
    partes = []
    for chave, rotulo, unidade in _EVIDENCIA:
        n = _inteiro(dados.get(chave))
        if not n:
            continue
        if unidade is None:
            chamadas, falhas = _inteiro(dados.get("chamadas")), _inteiro(dados.get("falhas"))
            partes.append(
                f"{rotulo}: {numero(chamadas)} chamadas, {numero(falhas)} falhas em 30 dias"
            )
        else:
            partes.append(f"{rotulo}: {numero(n)} {unidade[0] if n == 1 else unidade[1]}")
    return "; ".join(partes)[:TAMANHO_DA_EVIDENCIA]


def evidencia_da_hospedagem(recursos: list[RecursoLido]) -> str:
    """"7 recursos na Azure (2 web apps, 1 banco, 4 outros recursos)": a evidência do onde roda."""
    n = len(recursos)
    resumo = contar_recursos(contagens((r.objeto for r in recursos), FONTE))
    return f"{numero(n)} recurso{'' if n == 1 else 's'} na Azure ({resumo})"[
        :TAMANHO_DA_EVIDENCIA
    ]


@dataclass(frozen=True)
class LeitorDeRecursos:
    """Lê um arquivo de recursos da Azure (todos, web apps, VMs, bancos, AKS, storage)."""

    tipo: str
    grupos: frozenset[str] = frozenset({GRUPO_RECURSO})

    def ler(self, linha: Mapping[str, str]) -> Iterable[Achado | Contagem]:
        try:
            r = ler_recurso(self.tipo, linha)
        except RegraViolada:
            return [REJEITADA]
        return [Achado(GRUPO_RECURSO, r.chave_da_area(), ponta_do_recurso(r), None,
                       dados_do_recurso(r))]


@dataclass(frozen=True)
class LeitorDeLigacoes:
    """Lê um arquivo de ligações da Azure (movimentos, Logic Apps, mensageria, App Insights)."""

    tipo: str
    grupos: frozenset[str] = frozenset({GRUPO_LIGACAO, GRUPO_USO})
    #: Lido depois dos arquivos de recurso da mesma importação (as pontas casam por eles).
    depois_de: frozenset[str] = frozenset(ARQUIVOS_DE_RECURSO)

    def ler(self, linha: Mapping[str, str]) -> Iterable[Achado | Contagem]:
        try:
            ligacoes = ler_ligacoes(self.tipo, linha)
        except RegraViolada:
            return [REJEITADA]
        achados: list[Achado | Contagem] = []
        for lig in ligacoes:
            origem, destino = ponta_da_ligacao(lig.origem), ponta_da_ligacao(lig.destino)
            achados.append(Achado(GRUPO_LIGACAO, CHAVE_LIGACAO, origem, destino,
                                  dados_da_ligacao(lig)))
            if lig.chamadas:
                # As duas pontas de uma chamada estão em uso; cada uma casa por si.
                for ponta in (origem, destino):
                    achados.append(Achado(GRUPO_USO, CHAVE_USO, ponta, None,
                                          {"chamadas": lig.chamadas}))
        return achados


#: tipo → leitor, para a lista da importação bruta (`LEITORES`).
LEITORES_DA_AZURE = {
    **{t: LeitorDeRecursos(t) for t in ARQUIVOS_DE_RECURSO},
    **{t: LeitorDeLigacoes(t) for t in ARQUIVOS_DE_LIGACAO},
}