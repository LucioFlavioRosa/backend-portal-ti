"""Ler as varreduras brutas da Azure: recursos, movimentos de dados, mensageria, App Insights.

Regra pura, sem banco: cada função recebe os campos de uma linha (já separados pelo `;`) e
devolve o que interessa ao inventário. Nunca se lê `tagDono`, `hostPadrao`,
`hostnamesHabilitados`, `fqdn`, `endpoint`, `nomeComputador`, IP, `owners`, e-mail, o `id` do
recurso nem a assinatura: o `alvo` dos arquivos de ligação serve só para achar o recurso no
índice da coleta e não é guardado.
"""

from __future__ import annotations

import ipaddress
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from functools import partial

from app.dominio import grafo_da_coleta as grafo
from app.dominio.busca_por_palavras import sem_acento
from app.dominio.detalhes_da_varredura import (
    contagens,
    contar_recursos,
    numero,
)
from app.dominio.erros import RegraViolada
from app.dominio.importacao_da_varredura import TAMANHO_DA_EVIDENCIA, motivo_de_contato
from app.dominio.leitor_de_varredura import (
    GRUPO_DO_GRAFO,
    Achado,
    Contagem,
    Elo,
    Identificador,
    LinhaIgnorada,
    Ponta,
    Valor,
)
from app.dominio.leitores.campos_da_linha import (
    Chave,
    contagem,
    identificadores,
    nome_comparavel,
    nome_valido,
    parece_dominio,
    texto,
)
from app.dominio.leitores.por_linha import LeitorPorLinha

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
#: O arquivo de recursos que dá os elos do grafo da coleta (todos os recursos, com a tag).
ARQUIVO_DO_GRAFO = "az_recursos_todos"
ARQUIVOS_DE_LIGACAO = (
    "az_dados_movimentos",
    "az_logicapps_conectores",
    "az_mensageria",
    "az_appinsights_dependencias_30d",
)

_OBJETO_DO_ARQUIVO = {
    "az_web_apps": "web_app",
    "az_vms": "vm",
    "az_bancos_de_dados": "banco",
    "az_aks": "aks",
    "az_storage": "storage",
}
#: Tipo ARM completo → objeto dos detalhes; o que não está aqui (extensão de VM, conjunto de
#: escala, regra de firewall, servidor lógico) é `recurso`.
_OBJETO_DO_TIPO = {
    "microsoft.web/sites": "web_app",
    "microsoft.compute/virtualmachines": "vm",
    "microsoft.containerservice/managedclusters": "aks",
    "microsoft.storage/storageaccounts": "storage",
    **dict.fromkeys(
        (
            "microsoft.sql/servers/databases",
            "microsoft.sql/managedinstances/databases",
            "microsoft.dbforpostgresql/servers",
            "microsoft.dbforpostgresql/flexibleservers",
            "microsoft.dbformysql/servers",
            "microsoft.dbformysql/flexibleservers",
            "microsoft.dbformariadb/servers",
            "microsoft.documentdb/databaseaccounts",
        ),
        "banco",
    ),
}
#: As chaves da tag no JSON `tags` (sem acento, minúsculas), como o `tagAplicacao` da varredura.
_TAGS_DE_APLICACAO = ("aplicacao", "application", "app", "sistema", "applicationname")
_TAGS_DE_AMBIENTE = ("ambiente", "environment", "env", "amb")
_AMBIENTES = {
    **dict.fromkeys(("prd", "prod", "producao", "production"), "prd"),
    **dict.fromkeys(
        ("qas", "qa", "hml", "homologacao", "homolog", "stg", "staging", "uat"), "qas"
    ),
    **dict.fromkeys(("dev", "desenvolvimento", "development"), "dev"),
}
_GRUPO = re.compile(r"[-\w._()]{1,90}")
_SEPARADOR_DE_CONSUMIDORES = re.compile(r"[|,;]")
#: Leitura: o dado vem do alvo. As outras (escrita, execução, verbos HTTP de escrita) vão para ele.
_SENTIDOS_DE_LEITURA = ("leitura", "get", "recebe", "read")
# "chama pipeline" é o sentido que a coleta dá ao `ExecutePipeline`: execução, como as outras.
_SENTIDOS_DE_ESCRITA = (
    "escrita", "post", "put", "patch", "delete", "envia", "write", "grava",
    "execucao", "executa", "execute", "run", "invoke", "chama pipeline",
)
_REGIAO = re.compile(r"[a-z0-9]{1,60}")
#: provedor.namespace/tipo[/subtipo]: começa por letra (nada de IP ou caminho).
_TIPO_ARM = re.compile(
    r"[a-z][a-z0-9]{0,49}(\.[a-z][a-z0-9]{0,49}){1,3}(/[a-z][a-z0-9-]{0,99}){1,4}"
)
#: Nomes que um alvo pode ser, no máximo; mais que isso não é um alvo, é uma lista (recusada).
_NOMES_DO_ALVO = 20
#: Consumidores nomeados de uma entidade, no máximo.
_CONSUMIDORES = 200


#: Tipos ARM que só servem a outro recurso e trazem ponto no nome (versão, FQDN, extensão).
_TIPOS_AUXILIARES = frozenset(
    {
        "microsoft.network/networkinterfaces",
        "microsoft.network/privatednszones",
        "microsoft.compute/virtualmachines/extensions",
        "microsoft.compute/snapshots",
        "microsoft.hybridcompute/machines/extensions",
        "microsoft.compute/sshpublickeys",
        "microsoft.compute/galleries/images/versions",
    }
)
#: Os motivos das linhas ignoradas (frases fixas do relatório).
RECURSO_AUXILIAR = "Recurso auxiliar da Azure"
PIPELINE_SEM_DESTINO = "Pipeline chamando pipeline, sem destino"
DESTINO_SO_IP = "Destino só com IP"

#: Objetos que juntam vários tipos ARM: o tipo entra na chave do recurso.
_VARIOS_TIPOS = frozenset({"banco", "recurso"})


def ambiente(valor: str | None) -> str | None:
    """O ambiente da tag (produção, homologação, desenvolvimento) como `prd`, `qas` ou `dev`."""
    return _AMBIENTES.get(sem_acento(valor or "").strip())


def _tags(tags: str | None) -> dict[str, str]:
    """As tags do JSON `tags` (chave sem acento → valor de texto, rótulos, etiquetas).

    JSON ilegível ou fundo demais é tag ausente, não recusa; valor com caractere de controle
    não entra.
    """
    try:
        dados = json.loads(tags or "{}")
    except (ValueError, RecursionError):
        return {}
    if not isinstance(dados, dict):
        return {}
    return {
        sem_acento(str(k)).strip(): v.strip()
        for k, v in dados.items()
        if isinstance(v, str) and v.strip() and v.isprintable()
    }


def _tag(tags: dict[str, str], chaves: tuple[str, ...]) -> str | None:
    return next((tags[c] for c in chaves if c in tags), None)


def _tag_segura(tag: str | None) -> str | None:
    """A tag de aplicação que pode ser guardada: com e-mail, IP ou controle, nula."""
    return None if tag and (motivo_de_contato(tag) or not tag.isprintable()) else tag


def tag_de_aplicacao(tags: str | None) -> str | None:
    """A tag de aplicação do JSON `tags` (aplicação, application, sistema, rótulo), sem contato.

    Vale para a Azure e para os jobs do Databricks: as mesmas chaves, sem acento nem caixa.
    """
    return _tag_segura(_tag(_tags(tags), _TAGS_DE_APLICACAO))


def objeto_do_tipo(tipo_arm: str | None) -> str:
    """O objeto dos detalhes (web app, VM, banco, AKS, storage) pelo tipo ARM completo."""
    return _OBJETO_DO_TIPO.get((tipo_arm or "").lower(), "recurso")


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
        primeira = self.chaves()[0]
        return primeira[1], primeira

    @property
    def ligacao(self) -> str:
        """O grupo de recursos, que agrupa os recursos na janela de detalhes (3 a 200 letras)."""
        return self.grupo if len(self.grupo) >= 3 else f"grupo {self.grupo}"

    @property
    def detalhe(self) -> str | None:
        """O texto do detalhe na janela (região, tipo ARM): "Região X · tipo"."""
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
        """A chave do recurso na área do resultado (objeto, grupo, nome, tipo do outro recurso).

        O mesmo recurso em dois arquivos da pasta (todos os recursos e o do tipo) é um só, e os
        dados se completam. O objeto de vários tipos ARM (banco, outro recurso) leva o tipo na
        chave: dois recursos de tipos diferentes com o mesmo nome no grupo não se fundem.
        """
        chave = f"{self.objeto}|{self.grupo.lower()}|{self.nome.lower()}"
        return f"{chave}|{self.tipo_arm or ''}" if self.objeto in _VARIOS_TIPOS else chave


def _nome_do_recurso(nome: str | None, tipo_arm: str) -> str:
    """O `name` conferido: com ponto é host (FQDN) e recusa, ou ignora, se o tipo é auxiliar."""
    if "." in (nome or "") and tipo_arm in _TIPOS_AUXILIARES:
        raise LinhaIgnorada(RECURSO_AUXILIAR)
    nome = nome_valido(nome, "name")
    if "." in nome:
        raise RegraViolada("O `name` parece um host: o recurso não é lido.")
    return nome


def _grupo_de_recursos(grupo: str | None) -> str:
    """O `resourceGroup` conferido: com ponto vale ("rg.vendas.prd"), com cara de host não."""
    if (
        not grupo
        or not _GRUPO.fullmatch(grupo)
        or parece_dominio(grupo)
        or motivo_de_contato(grupo)
    ):
        raise RegraViolada("O `resourceGroup` está vazio ou fora do formato da Azure.")
    return grupo


def ler_recurso(arquivo: str, campos: Mapping[str, str]) -> RecursoLido:
    """Lê uma linha de recurso (recursos todos, web apps, VMs, bancos, AKS, storage).

    Raises:
        LinhaIgnorada: recurso auxiliar (placa de rede, DNS privado, extensão, snapshot, chave
            SSH, versão de imagem) com ponto no nome: não é sistema.
        RegraViolada: sem nome ou grupo, grupo fora do formato da Azure, ou nome com e-mail/IP.
    """
    if arquivo not in ARQUIVOS_DE_RECURSO:
        raise RegraViolada("Este arquivo não traz recursos da Azure.")
    tipo_arm = (texto(campos, "type") or "").lower()
    # O grupo antes do nome: o recurso auxiliar só é ignorado com o resto da linha certo.
    grupo = _grupo_de_recursos(texto(campos, "resourceGroup"))
    nome = _nome_do_recurso(texto(campos, "name"), tipo_arm)
    regiao = (texto(campos, "location") or "").lower()
    if arquivo == "az_recursos_todos":
        objeto = objeto_do_tipo(tipo_arm)
        tag = texto(campos, "tagAplicacao")
        amb = ambiente(texto(campos, "tagAmbiente"))
    else:
        objeto = _OBJETO_DO_ARQUIVO[arquivo]
        tags = _tags(texto(campos, "tags"))
        tag = _tag(tags, _TAGS_DE_APLICACAO)
        amb = ambiente(_tag(tags, _TAGS_DE_AMBIENTE))
    tag = _tag_segura(tag)
    return RecursoLido(
        objeto=objeto,
        nome=nome,
        grupo=grupo,
        regiao=regiao if _REGIAO.fullmatch(regiao) else None,
        tipo_arm=tipo_arm if _TIPO_ARM.fullmatch(tipo_arm) else None,
        ambiente=amb,
        tag_aplicacao=tag,
    )


# -- ligações ----------------------------------------------------------------------------------


def nomes_do_alvo(alvo: str | None) -> tuple[str, ...]:
    """Os nomes de recurso que um alvo pode ser (host, URL, `servidor | banco`), em minúsculas.

    De `https://api-x.azurewebsites.net/v1` saem `api-x.azurewebsites.net` e `api-x`: o recurso
    da Azure costuma ter o nome do primeiro pedaço do host. Endereço IP (v4 ou v6) não é nome de
    recurso e fica de fora. Nada disso é guardado.
    """
    nomes: dict[str, None] = {}
    for bruto in _hosts(alvo):
        host = _sem_porta(bruto)
        # Entre colchetes, ou com dois-pontos depois da porta, é IPv6: nunca é nome de recurso.
        if not host or bruto.startswith("[") or ":" in host or _e_ip(host):
            continue
        primeiro = host.split(".", 1)[0]
        nomes[host] = None
        if not primeiro.isdigit():
            nomes[primeiro] = None
        if len(nomes) > _NOMES_DO_ALVO:
            # Cortar escolheria os primeiros: um ativo dos de fora ficaria sem conflito.
            raise RegraViolada(f"O `alvo` tem mais de {_NOMES_DO_ALVO} nomes.")
    return tuple(nomes)


def _hosts(alvo: str | None) -> list[str]:
    """Os hosts do alvo, ainda com a porta (sem esquema, caminho nem usuário), em minúsculas."""
    hosts = []
    for pedaco in re.split(r"[\s|;,]+", (alvo or "").strip().lower()):
        host = re.sub(r"^[a-z][a-z0-9+.-]*://", "", pedaco)
        hosts.append(re.split(r"[/?#\\]", host, maxsplit=1)[0].rsplit("@", 1)[-1])
    return [h for h in hosts if h]


def _sem_porta(host: str) -> str:
    """O host sem a porta: `[::1]:443` vira `::1`; IPv6 sem colchetes fica como está."""
    if host.startswith("["):
        return host[1:].split("]", 1)[0]
    if host.count(":") > 1:
        return host
    return host.split(":", 1)[0].strip(".")


def _so_enderecos_ip(alvo: str | None) -> bool:
    """Diz se o alvo só tem endereço IP (v4 ou v6), sem nenhum nome de host (destino, IP)."""
    hosts = [_sem_porta(h) for h in _hosts(alvo)]
    return bool(hosts) and all(_e_ip(h) for h in hosts)


def _e_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


@dataclass(frozen=True)
class PontaLida:
    """Uma ponta de ligação, ainda sem ativo: os nomes de recurso a procurar na coleta."""

    recursos: tuple[str, ...] = ()

    @property
    def vazia(self) -> bool:
        """Sem nome de recurso (sem nada para casar): a ligação não tem a ponta."""
        return not self.recursos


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


def _orientar(arquivo: str, quem: PontaLida, alvo: PontaLida, sentido: str | None) -> LigacaoLida:
    """Leitura: o alvo envia; escrita ou sem sentido: o alvo recebe. Outro valor é recusado."""
    s = sem_acento(sentido or "").strip()
    if s in _SENTIDOS_DE_LEITURA:
        return LigacaoLida(arquivo, origem=alvo, destino=quem)
    if not s or s in _SENTIDOS_DE_ESCRITA:
        return LigacaoLida(arquivo, origem=quem, destino=alvo)
    raise RegraViolada("O `sentido` não é leitura nem escrita.")


def _executa_pipeline(campos: Mapping[str, str]) -> bool:
    return (texto(campos, "tipoAtividade") or "").lower() == "executepipeline"


def _ler_mensageria(campos: Mapping[str, str]) -> list[LigacaoLida]:
    """O namespace envia a cada consumidor nomeado (o `$Default` não é sistema)."""
    namespace = PontaLida(_recurso(texto(campos, "namespace")))
    if namespace.vazia:
        raise RegraViolada("A linha veio sem as duas pontas da ligação.")
    consumidores: dict[str, str] = {}
    for c in sorted(_SEPARADOR_DE_CONSUMIDORES.split(texto(campos, "consumidores") or "")):
        c = c.strip()
        if c and c.lower() != "$default":
            # A mesma grafia em caixas diferentes é o mesmo consumidor.
            consumidores.setdefault(nome_comparavel(c), c)
    if len(consumidores) > _CONSUMIDORES:
        raise RegraViolada(f"Mais de {_CONSUMIDORES} consumidores numa entidade.")
    # Sem consumidor nomeado não há ligação, mas a linha não está errada.
    return [
        LigacaoLida("az_mensageria", namespace, PontaLida(_recurso(c)))
        for c in consumidores.values()
    ]


def ler_ligacoes(arquivo: str, campos: Mapping[str, str]) -> list[LigacaoLida]:
    """Lê as ligações de uma linha (movimentos de dados, Logic Apps, mensageria, App Insights).

    O sentido vem da coluna `sentido` (leitura: o alvo envia; escrita ou execução: recebe) ou,
    sem ela, da ordem origem → alvo.

    Raises:
        LinhaIgnorada: pipeline chamando pipeline sem alvo, ou dependência do App Insights
            cujo destino é só IP: com a origem, não há sistema do outro lado.
        RegraViolada: falta uma das pontas, ou a contagem não é um inteiro.
    """
    # A ponta que falta só torna a linha ignorada depois de o resto dela estar conferido.
    motivo_sem_ponta: str | None = None
    if arquivo == "az_appinsights_dependencias_30d":
        origem = PontaLida(
            recursos=_recurso(texto(campos, "origem")) + _recurso(texto(campos, "componente"))
        )
        destino = PontaLida(recursos=nomes_do_alvo(texto(campos, "alvo")))
        chamadas = contagem(campos, "chamadas")
        if chamadas is None:
            raise RegraViolada("A linha veio sem `chamadas`.")
        ligacoes = [
            LigacaoLida(arquivo, origem, destino, chamadas, contagem(campos, "falhas"))
        ]
        if not origem.vazia and _so_enderecos_ip(texto(campos, "alvo")):
            motivo_sem_ponta = DESTINO_SO_IP
    elif arquivo == "az_dados_movimentos":
        fabrica = PontaLida(recursos=_recurso(texto(campos, "fabrica")))
        alvo = PontaLida(recursos=nomes_do_alvo(texto(campos, "alvo")))
        ligacoes = [_orientar(arquivo, fabrica, alvo, texto(campos, "sentido"))]
        if not fabrica.vazia and texto(campos, "alvo") is None and _executa_pipeline(campos):
            motivo_sem_ponta = PIPELINE_SEM_DESTINO
    elif arquivo == "az_logicapps_conectores":
        fluxo = PontaLida(_recurso(texto(campos, "fluxo")))
        alvo = PontaLida(recursos=nomes_do_alvo(texto(campos, "alvo")))
        ligacoes = [_orientar(arquivo, fluxo, alvo, texto(campos, "sentido"))]
    elif arquivo == "az_mensageria":
        return _ler_mensageria(campos)
    else:
        raise RegraViolada("Este arquivo não traz ligações da Azure.")
    for lig in ligacoes:
        if lig.origem.vazia or lig.destino.vazia:
            if motivo_sem_ponta:
                raise LinhaIgnorada(motivo_sem_ponta)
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
#: A chamada conta uma vez em cada lado: quem chama e quem é chamado. O mesmo ativo nas
#: duas pontas não soma duas vezes (o aplicador tira a ligação dele com ele mesmo).
CHAVES_DO_USO = ("chamou", "foi_chamado")
#: Identificador que só existe na importação: o nome de um recurso que já casou nela.
RECURSO_DA_COLETA = "recurso_da_coleta"

_FALHAS_DESCONHECIDAS = "falhas_desconhecidas"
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


def ponta_do_recurso(r: RecursoLido) -> Ponta:
    """A ponta do recurso (como casar, chaves, nome de sistema): a tag decide antes do grupo."""
    nome, _ = r.nome_de_sistema()
    return Ponta(identificadores(r.chaves()), nome=nome)


def dados_do_recurso(r: RecursoLido) -> dict[str, Valor]:
    """O que a área guarda do recurso (nome, tipo, grupo, região, ambiente), sem vazio.

    A tag só serve para casar: não é guardada.
    """
    dados = {
        "objeto": r.objeto,
        "nome": r.nome,
        "grupo": r.grupo,
        "regiao": r.regiao,
        "tipo_arm": r.tipo_arm,
        "ambiente": r.ambiente,
    }
    return {k: v for k, v in dados.items() if v}


def recurso_dos_dados(dados: Mapping[str, Valor]) -> RecursoLido:
    """O recurso de volta (lido, restaurado, reconstruído) dos dados da área, para aplicar."""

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
        tag_aplicacao=None,
    )


def ponta_da_ligacao(p: PontaLida) -> Ponta:
    """A ponta da ligação (envia, recebe, extremidade): só um recurso casado na mesma coleta.

    Nem tag nem grupo de recursos casam a ponta, e nunca por nome parecido: sem o recurso no
    arquivo de recursos da importação, a ligação não tem a ponta.

    Sem `nome`: o alvo de uma chamada não é nome de sistema, e não pode virar sugestão.
    """
    return Ponta(tuple(Identificador(RECURSO_DA_COLETA, n) for n in p.recursos))


def dados_da_ligacao(lig: LigacaoLida) -> dict[str, Valor]:
    """As contagens da ligação por arquivo (linhas, chamadas, falhas): números somam."""
    dados: dict[str, Valor] = {_CONTAGEM_DO_ARQUIVO[lig.arquivo]: 1}
    if lig.arquivo == "az_appinsights_dependencias_30d":
        dados["chamadas"] = lig.chamadas or 0
        # Sem falhas numa linha, o total das outras não é o do par: a evidência não o mostra.
        if lig.falhas is None:
            dados[_FALHAS_DESCONHECIDAS] = 1
        else:
            dados["falhas"] = lig.falhas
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
            texto_ = f"{rotulo}: {numero(_inteiro(dados.get('chamadas')))} chamadas"
            if isinstance(dados.get("falhas"), int) and not dados.get(_FALHAS_DESCONHECIDAS):
                texto_ += f", {numero(_inteiro(dados.get('falhas')))} falhas"
            partes.append(f"{texto_} em 30 dias")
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


def elos_do_recurso(r: RecursoLido) -> list[Elo]:
    """Os elos do recurso no grafo da coleta (ligação entre fontes): o grupo e a tag da linha."""
    return [Elo(grafo.RECURSO, r.nome, tipo, valor) for tipo, valor in r.chaves()]


def achados_do_recurso(tipo: str, linha: Mapping[str, str]) -> list[Achado | Contagem | Elo]:
    """Os achados do recurso (resultado, recurso casado, linha lida): detalhes e onde roda.

    Do `az_recursos_todos`, também os elos do recurso com o grupo e a tag (grafo da coleta).
    """
    r = ler_recurso(tipo, linha)
    achados: list[Achado | Contagem | Elo] = [
        Achado(GRUPO_RECURSO, r.chave_da_area(), ponta_do_recurso(r), None, dados_do_recurso(r))
    ]
    if tipo == ARQUIVO_DO_GRAFO:
        achados += elos_do_recurso(r)
    return achados


def achados_das_ligacoes(tipo: str, linha: Mapping[str, str]) -> list[Achado | Contagem]:
    """Os achados da ligação (resultado, envia e recebe, linha lida) e o uso das chamadas."""
    achados: list[Achado | Contagem] = []
    for lig in ler_ligacoes(tipo, linha):
        origem, destino = ponta_da_ligacao(lig.origem), ponta_da_ligacao(lig.destino)
        achados.append(
            Achado(GRUPO_LIGACAO, CHAVE_LIGACAO, origem, destino, dados_da_ligacao(lig))
        )
        if lig.chamadas:
            # As duas pontas de uma chamada estão em uso; cada uma casa por si.
            for chave, ponta in zip(CHAVES_DO_USO, (origem, destino), strict=True):
                achados.append(
                    Achado(GRUPO_USO, chave, ponta, None, {"chamadas": lig.chamadas})
                )
    return achados


#: tipo → leitor, para a lista da importação bruta (`LEITORES`). As ligações são lidas depois
#: dos arquivos de recurso da mesma importação: as pontas casam por eles.
LEITORES_DA_AZURE = {
    **{
        t: LeitorPorLinha(
            t,
            frozenset({GRUPO_RECURSO} | ({GRUPO_DO_GRAFO} if t == ARQUIVO_DO_GRAFO else set())),
            partial(achados_do_recurso, t),
        )
        for t in ARQUIVOS_DE_RECURSO
    },
    **{
        t: LeitorPorLinha(
            t,
            frozenset({GRUPO_LIGACAO, GRUPO_USO}),
            partial(achados_das_ligacoes, t),
            depois_de=frozenset(ARQUIVOS_DE_RECURSO),
        )
        for t in ARQUIVOS_DE_LIGACAO
    },
}
