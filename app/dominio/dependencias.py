"""As respostas d1 a d4 saem das ligações: editar uma ponta atualiza a outra (`rebuildDeps`)."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from app.dominio.erros import RegraViolada


def codigo_compacto(codigo: str) -> str:
    """O código do provedor sem hífen nem pontuação: `microsoft-entra-id` = `microsoft-entraid`.

    O código do ativo sai do nome, e o mapa de provedores por resposta foi escrito à mão:
    sem isto, "Microsoft Entra ID" nunca casava com `microsoft-entraid`, e a ligação não
    nascia, sem aviso (P16).
    """
    return re.sub(r"[^a-z0-9]", "", codigo.lower())


SEM_DADOS = "Não troca dados com outros sistemas"
SEM_INFRA = "Não depende de serviços de infraestrutura da Aegea"
SEM_IMPACTO = "Nada para junto"
SEM_INTEGRACOES = "Sem integrações"
SEM_DADOS_COM_INTEGRACAO = "Marque que não troca dados só quando não houver integração."

TIPOS = frozenset({"dados", "infra", "para"})
#: O que cada valor de `substituir` troca: `tudo`, as ligações dos três tipos (com as funções e as
#: três marcas); `dados`, só as ligações de dados e a marca sem_dados.
TIPOS_SUBSTITUIDOS = {"tudo": TIPOS, "dados": frozenset({"dados"})}
#: Campos que `substituir` = `dados` não aceita: são do que a ficha não pergunta mais (P89).
CAMPOS_FORA_DOS_DADOS = frozenset({"funcoes_afetadas", "sem_infra", "sem_impacto"})
SO_DADOS = (
    "Com substituir dados, mande só as ligações de dados e a marca sem_dados; para mudar "
    "infraestrutura, o que para junto ou funções, use substituir tudo."
)
GRAUS = frozenset({"para", "degrada"})
FLUXOS = frozenset({"negocio", "identidade", "logs", "arquivos"})
SITUACOES = frozenset({"ativa", "planejada"})
SENTIDOS = frozenset({"recebe", "envia"})
#: Como a ligação de dados integra, na ordem do modal de registro (protótipo HTML).
MEIOS = (
    "API / webservice",
    "Arquivo automático (SFTP, pasta, CSV)",
    "Banco a banco (PROC, DB link, JDBC, view)",
    "Middleware ou barramento (CPI, PI, APIM, ESB)",
    "Conector nativo do produto",
    "Agente instalado",
    "Manual",
)
#: Com que frequência os dados passam, na ordem do modal de registro (protótipo HTML).
FREQUENCIAS = ("Tempo real", "A cada hora", "Diário", "Semanal", "Mensal", "Sob demanda")
MEIO_FORA_DA_LISTA = "Escolha como ele integra entre as opções da lista."
FREQUENCIA_FORA_DA_LISTA = "Escolha a frequência entre as opções da lista."


@dataclass(frozen=True)
class Ligacao:
    tipo: str
    #: Nome de quem está do outro lado.
    outro: str
    #: `recebe` ou `envia` nos dados; `depende` ou `derruba` nas outras.
    lado: str
    grau: str | None = None
    detalhada: bool = False


@dataclass(frozen=True)
class Marcas:
    sem_dados: bool = False
    sem_infra: bool = False
    sem_impacto: bool = False


def resumos(
    ligacoes: Sequence[Ligacao], funcoes: Sequence[tuple[str, str]], marcas: Marcas
) -> Mapping[str, str]:
    """O texto de cada pergunta; vazio é sem resposta. `funcoes` é (nome, grau)."""
    dados = [x for x in ligacoes if x.tipo == "dados"]
    return {
        "d1": _resumo_de_dados(dados, marcas),
        "d2": _resumo_de_infra(ligacoes, marcas),
        "d3": _resumo_de_impacto(ligacoes, funcoes, marcas),
        "d4": _resumo_de_fluxos(dados, marcas),
    }


def _nomes(lista: Sequence[Ligacao]) -> str:
    return ", ".join(x.outro for x in lista)


def _resumo_de_dados(dados: Sequence[Ligacao], marcas: Marcas) -> str:
    recebe = [x for x in dados if x.lado == "recebe"]
    envia = [x for x in dados if x.lado == "envia"]
    if not recebe and not envia:
        return SEM_DADOS if marcas.sem_dados else ""
    partes = [
        f"Recebe de: {_nomes(recebe)}" if recebe else "",
        f"Envia para: {_nomes(envia)}" if envia else "",
    ]
    return " · ".join(p for p in partes if p)


def _resumo_de_infra(ligacoes: Sequence[Ligacao], marcas: Marcas) -> str:
    provedores = [x for x in ligacoes if x.tipo == "infra" and x.lado == "depende"]
    if provedores:
        return _nomes(provedores)
    return SEM_INFRA if marcas.sem_infra else ""


def _com_grau(nome: str, grau: str | None) -> str:
    return f"{nome} (degrada)" if grau == "degrada" else nome


def _resumo_de_impacto(
    ligacoes: Sequence[Ligacao], funcoes: Sequence[tuple[str, str]], marcas: Marcas
) -> str:
    sistemas = [
        _com_grau(x.outro, x.grau) for x in ligacoes if x.tipo == "para" and x.lado == "derruba"
    ]
    nomes = [_com_grau(nome, grau) for nome, grau in funcoes]
    if not sistemas and not nomes:
        return SEM_IMPACTO if marcas.sem_impacto else ""
    partes = [
        f"Sistemas: {', '.join(sistemas)}" if sistemas else "",
        f"Funções de negócio: {', '.join(nomes)}" if nomes else "",
    ]
    return " · ".join(p for p in partes if p)


def _resumo_de_fluxos(dados: Sequence[Ligacao], marcas: Marcas) -> str:
    if not dados:
        return SEM_INTEGRACOES if marcas.sem_dados else ""
    prontas = sum(1 for x in dados if x.detalhada)
    if prontas != len(dados):
        return ""
    return f"{prontas} de {len(dados)} " + (
        "integrações detalhadas" if len(dados) > 1 else "integração detalhada"
    )


def tipos_substituidos(
    substituir: str, campos: Iterable[str], tipos: Iterable[str]
) -> frozenset[str]:
    """Confere o que o PUT das dependências troca e devolve os tipos (parcial, só dados, gravar).

    Args:
        substituir: `tudo` ou `dados`.
        campos: os campos presentes no corpo, mesmo vazios ou falsos.
        tipos: o tipo de cada ligação do corpo.
    Returns:
        Os tipos de ligação declarados na ficha que o corpo substitui; com `tudo`, as funções
        afetadas e as três marcas também.
    Raises:
        RegraViolada: valor desconhecido, ou `dados` com ligação que não é de dados ou com campo
            de infraestrutura, de impacto ou de funções.
    """
    if substituir not in TIPOS_SUBSTITUIDOS:
        raise RegraViolada("Mande substituir tudo ou dados.")
    trocados = TIPOS_SUBSTITUIDOS[substituir]
    if substituir != "tudo" and (
        CAMPOS_FORA_DOS_DADOS & set(campos) or any(t not in trocados for t in tipos)
    ):
        raise RegraViolada(SO_DADOS)
    return trocados


def conferir_meio_e_frequencia(meio: str | None, frequencia: str | None) -> None:
    """Confere o detalhe da ligação de dados contra as listas (como integra, meio, frequência).

    Args:
        meio: nulo é "não informado".
        frequencia: nulo é "não informada".
    Raises:
        RegraViolada: valor fora de `MEIOS` ou de `FREQUENCIAS`.
    """
    if meio is not None and meio not in MEIOS:
        raise RegraViolada(MEIO_FORA_DA_LISTA)
    if frequencia is not None and frequencia not in FREQUENCIAS:
        raise RegraViolada(FREQUENCIA_FORA_DA_LISTA)


def conferir_ligacao(  # noqa: PLR0913
    ativo: str,
    *,
    tipo: str,
    origem: str,
    destino: str | None,
    destino_externo: str | None,
    grau: str | None,
    fluxo: str | None,
    situacao: str,
    sentido_externo: str | None,
    meio: str | None = None,
    frequencia: str | None = None,
) -> None:
    """Confere uma ligação antes de gravar (tipo, pontas, sentido, meio, frequência).

    Args:
        ativo: o id do ativo da ficha; a ligação precisa envolvê-lo.
        meio: como integra; nulo é "não informado", e fora de `MEIOS` é recusado.
        frequencia: nulo é "não informada", e fora de `FREQUENCIAS` é recusada.
    Raises:
        RegraViolada: qualquer valor fora da lista ou pontas que não fecham.
    """
    if tipo not in TIPOS:
        raise RegraViolada("Escolha um tipo de dependência da lista.")
    if situacao not in SITUACOES:
        raise RegraViolada("A situação da dependência é ativa ou planejada.")
    if fluxo is not None and fluxo not in FLUXOS:
        raise RegraViolada("Escolha um tipo de fluxo da lista.")
    conferir_meio_e_frequencia(meio, frequencia)
    if grau is not None and (tipo != "para" or grau not in GRAUS):
        raise RegraViolada("O grau é para ou degrada, e só vale para o que para junto.")
    if bool(destino) == bool((destino_externo or "").strip()):
        raise RegraViolada("Informe um ativo do inventário ou o nome de um sistema externo.")
    if destino_externo:
        if origem != ativo:
            raise RegraViolada("Sistema externo só se liga ao próprio ativo da ficha.")
        if tipo == "para":
            raise RegraViolada("O que para junto precisa estar no inventário.")
        if tipo == "dados" and sentido_externo not in SENTIDOS:
            raise RegraViolada("Diga se ele recebe do sistema externo ou envia para ele.")
    elif sentido_externo is not None:
        raise RegraViolada("O sentido só vale para sistema externo.")
    elif origem == destino:
        raise RegraViolada("Um ativo não depende de si mesmo.")
    elif ativo not in (origem, destino):
        raise RegraViolada("A ligação precisa envolver o ativo desta ficha.")
