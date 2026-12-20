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
from collections.abc import Mapping
from dataclasses import dataclass, field, replace

from app.dominio.busca_por_palavras import sem_acento
from app.dominio.detalhes_da_varredura import (
    contagens,
    contar_recursos,
    numero,
)
from app.dominio.erros import RegraViolada
from app.dominio.importacao_da_varredura import TAMANHO_DA_EVIDENCIA, motivo_de_contato
from app.dominio.leitores.campos_da_linha import contagem, texto

FONTE = "azure"

#: Arquivo → colunas que o cabeçalho precisa ter (pode ter mais). Só as que distinguem o
#: arquivo dos outros da pasta; colunas como `hostPadrao` só reconhecem, nunca são lidas.
RECONHECE: dict[str, frozenset[str]] = {
    "az_recursos_todos": frozenset(
        {"name", "type", "location", "resourceGroup", "tagAmbiente", "tagAplicacao"}
    ),
    "az_web_apps": frozenset({"name", "location", "resourceGroup", "hostPadrao", "tags"}),
    "az_vms": frozenset({"name", "location", "resourceGroup", "nomeComputador", "tags"}),
    "az_bancos_de_dados": frozenset(
        {"name", "type", "location", "resourceGroup", "endpoint", "tags"}
    ),
    "az_aks": frozenset({"name", "location", "resourceGroup", "versaoKubernetes", "tags"}),
    "az_storage": frozenset(
        {"name", "location", "resourceGroup", "permiteAcessoPublicoBlob", "tags"}
    ),
    "az_dados_movimentos": frozenset({"fabrica", "pipeline", "tipoAtividade", "sentido", "alvo"}),
    "az_logicapps_conectores": frozenset({"fluxo", "conector", "alvo", "sentido", "resourceGroup"}),
    "az_mensageria": frozenset({"namespace", "entidade", "consumidores", "resourceGroup"}),
    "az_appinsights_dependencias_30d": frozenset(
        {"componente", "origem", "alvo", "chamadas", "falhas"}
    ),
}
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
ORDEM = {**dict.fromkeys(ARQUIVOS_DE_RECURSO, 0), **dict.fromkeys(ARQUIVOS_DE_LIGACAO, 1)}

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

    def chave_do_detalhe(self) -> tuple[str, str, str]:
        """A unicidade dos detalhes (ligação, objeto, nome): o mesmo recurso em dois arquivos
        da pasta (todos os recursos e o arquivo do tipo) conta uma vez."""
        return (self.ligacao, self.objeto, self.nome.lower())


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
        namespace = PontaLida(
            recursos=_recurso(texto(campos, "namespace")), grupo=texto(campos, "resourceGroup")
        )
        consumidores = {
            c.strip()
            for c in _SEPARADOR_DE_CONSUMIDORES.split(texto(campos, "consumidores") or "")
            if c.strip() and c.strip().lower() != "$default"
        }
        if namespace.vazia:
            raise RegraViolada("A linha veio sem as duas pontas da ligação.")
        # Sem consumidor nomeado não há ligação, mas a linha não está errada.
        return [
            LigacaoLida(arquivo, namespace, PontaLida(recursos=_recurso(c), tags=(c,)))
            for c in sorted(consumidores)
        ]
    else:
        raise RegraViolada("Este arquivo não traz ligações da Azure.")
    for lig in ligacoes:
        if lig.origem.vazia or lig.destino.vazia:
            raise RegraViolada("A linha veio sem as duas pontas da ligação.")
    return ligacoes


# -- o que a coleta junta por ativo ------------------------------------------------------------

_ROTULO_DO_ARQUIVO = {
    "az_appinsights_dependencias_30d": "App Insights",
    "az_dados_movimentos": "Data Factory",
    "az_logicapps_conectores": "Logic Apps",
    "az_mensageria": "Mensageria",
}
_UNIDADE_DO_ARQUIVO = {
    "az_dados_movimentos": ("atividade", "atividades"),
    "az_logicapps_conectores": ("conector", "conectores"),
    "az_mensageria": ("consumidor", "consumidores"),
}


@dataclass
class ContagemDaLigacao:
    """As linhas, chamadas e falhas que um arquivo viu entre duas pontas casadas."""

    linhas: int = 0
    chamadas: int = 0
    falhas: int = 0

    def somar(self, outra: ContagemDaLigacao) -> None:
        self.linhas += outra.linhas
        self.chamadas += outra.chamadas
        self.falhas += outra.falhas


@dataclass
class LigacaoDaColeta:
    """Uma ligação sugerida entre dois ativos (origem envia, destino recebe), por arquivo."""

    por_arquivo: dict[str, ContagemDaLigacao] = field(default_factory=dict)

    def somar(self, lig: LigacaoLida) -> None:
        c = self.por_arquivo.setdefault(lig.arquivo, ContagemDaLigacao())
        c.somar(ContagemDaLigacao(1, lig.chamadas or 0, lig.falhas or 0))

    def juntar(self, outra: LigacaoDaColeta) -> None:
        """Soma outra parcial da mesma ligação (outra parte do arquivo, outro arquivo)."""
        for arquivo, c in outra.por_arquivo.items():
            self.por_arquivo.setdefault(arquivo, ContagemDaLigacao()).somar(c)

    def evidencia(self) -> str:
        """O texto curto da sugestão (chamadas, falhas, atividades), sem nome nem endereço."""
        partes = []
        for arquivo in ARQUIVOS_DE_LIGACAO[::-1]:
            c = self.por_arquivo.get(arquivo)
            if c is None:
                continue
            rotulo = _ROTULO_DO_ARQUIVO[arquivo]
            if arquivo == "az_appinsights_dependencias_30d":
                partes.append(
                    f"{rotulo}: {numero(c.chamadas)} chamadas, "
                    f"{numero(c.falhas)} falhas em 30 dias"
                )
            else:
                singular, plural = _UNIDADE_DO_ARQUIVO[arquivo]
                n = numero(c.linhas)
                partes.append(f"{rotulo}: {n} {singular if c.linhas == 1 else plural}")
        return "; ".join(partes)[:TAMANHO_DA_EVIDENCIA]

    def chamadas(self) -> int:
        c = self.por_arquivo.get("az_appinsights_dependencias_30d")
        return c.chamadas if c else 0

    def como_dict(self) -> dict:
        return {a: vars(c).copy() for a, c in self.por_arquivo.items()}

    @classmethod
    def de_dict(cls, dados: Mapping[str, Mapping[str, int]]) -> LigacaoDaColeta:
        return cls({a: ContagemDaLigacao(**c) for a, c in dados.items()})


def evidencia_da_hospedagem(recursos: list[RecursoLido]) -> str:
    """"7 recursos na Azure (2 web apps, 1 banco, 4 outros recursos)": a evidência do onde roda."""
    n = len(recursos)
    resumo = contar_recursos(contagens((r.objeto for r in recursos), FONTE))
    return f"{numero(n)} recurso{'' if n == 1 else 's'} na Azure ({resumo})"[
        :TAMANHO_DA_EVIDENCIA
    ]


def completar(antes: RecursoLido, outro: RecursoLido) -> RecursoLido:
    """O mesmo recurso visto em dois arquivos: fica o primeiro, com o que faltava nele."""
    return replace(
        antes,
        regiao=antes.regiao or outro.regiao,
        tipo_arm=antes.tipo_arm or outro.tipo_arm,
        ambiente=antes.ambiente or outro.ambiente,
        tag_aplicacao=antes.tag_aplicacao or outro.tag_aplicacao,
    )