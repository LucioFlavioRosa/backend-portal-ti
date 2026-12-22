"""O encaixe dos leitores de plataforma na importação bruta (leitor, achado, casador).

Regra pura. Um leitor transforma uma linha do arquivo em achados (o que um ativo recebe) e
contagens (o que só vira número no relatório). O fluxo das partes casa cada ponta com um ativo
pelo `Casador` e guarda só o que casou. Um tipo de arquivo novo entra com o seu leitor em
`LEITORES`, sem mexer no fluxo.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Literal, NamedTuple, Protocol
from uuid import UUID

from app.dominio.importacao_da_varredura import motivo_de_contato

#: Texto mais longo que isso não é contagem nem marca: o achado é descartado.
TEXTO_MAXIMO = 200
#: Os tamanhos que a área do resultado aceita (0061).
GRUPO_MAXIMO, CHAVE_MAXIMA = 60, 500

#: As contagens que todo arquivo tem no relatório.
CASADAS = "casadas"
POR_NOME_PARECIDO = "por_nome_parecido"
COMPARTILHADAS = "compartilhadas"
SEM_CORRESPONDENCIA = "sem_correspondencia"
REJEITADAS = "rejeitadas"
CONTAGENS = (CASADAS, POR_NOME_PARECIDO, COMPARTILHADAS, SEM_CORRESPONDENCIA, REJEITADAS)

#: Um valor de `dados`: número soma; texto fica o maior (data ISO = a mais nova).
Valor = int | str


@dataclass(frozen=True)
class Identificador:
    """Um identificador técnico do ativo (nome técnico, chave, código na plataforma).

    O tipo é o da tabela 0030; o valor, como veio no arquivo.
    """

    tipo: str
    valor: str


@dataclass(frozen=True)
class Ponta:
    """Como achar o ativo de uma ponta do achado (identificadores, nome de sistema).

    Args:
        identificadores: qualquer um deles igual a um identificador cadastrado casa.
        nome: nome de sistema para o nome parecido; nunca nome de pessoa.
    """

    identificadores: tuple[Identificador, ...]
    nome: str | None = None


@dataclass(frozen=True)
class Achado:
    """O que uma linha diz sobre um ativo ou um par de ativos (resultado, evidência, ligação).

    Args:
        grupo: quem aplica: a chave do aplicador do caso de uso (ex. `detalhe_databricks`).
        chave: o que o ativo recebe dentro do grupo (ex. `tabela:cat.sch.t:leitura`).
        ponta: o ativo que recebe.
        outra_ponta: a outra ponta de uma ligação; as duas precisam casar.
        dados: contagens e marcas sem dado pessoal; número soma, texto fica o maior.
    """

    grupo: str
    chave: str
    ponta: Ponta
    outra_ponta: Ponta | None = None
    dados: Mapping[str, Valor] = field(default_factory=dict)


#: O grupo da área do resultado que guarda os elos da coleta, sem ativo, até aplicar.
GRUPO_DO_GRAFO = "grafo_da_coleta"


@dataclass(frozen=True)
class Elo:
    """Uma ligação entre duas chaves da coleta, sem ativo (aresta do grafo, ligação entre fontes).

    Ex.: o recurso da Azure e o seu grupo de recursos; o aplicativo do Entra ID e o schema do
    Databricks que ele usa. Só nomes de sistema e GUIDs de aplicativo, nunca pessoa. Guardado na
    área do resultado sem ativo (`GRUPO_DO_GRAFO`) e lido na aplicação, que propaga os
    identificadores confirmados (`grafo_da_coleta`).

    Args:
        tipo_de: o tipo de uma ponta (tipo de identificador técnico ou nó da coleta, como
            `recurso_azure`); `valor_de`, como veio no arquivo. O mesmo para `para`.
        nome_do_para: o nome de sistema da ponta `para` quando o valor é opaco (o nome do
            aplicativo para o `appId`). O elo de uma ponta a ela mesma só dá esse nome.
    """

    tipo_de: str
    valor_de: str
    tipo_para: str
    valor_para: str
    nome_do_para: str | None = None

    @classmethod
    def do_nome(cls, tipo: str, valor: str, nome: str) -> Elo:
        """Dá o nome de sistema de uma chave opaca, sem ligar a outra (rótulo, nomear, apelido)."""
        return cls(tipo, valor, tipo, valor, nome)

    def chave(self) -> str:
        """A chave do elo na área do resultado (JSON das pontas, guardar, serializar)."""
        return json.dumps(
            [self.tipo_de, self.valor_de, self.tipo_para, self.valor_para, self.nome_do_para],
            ensure_ascii=False,
        )

    @classmethod
    def da_chave(cls, chave: str) -> Elo | None:
        """O elo de volta da chave guardada (ler, restaurar); chave fora do formato dá nulo."""
        try:
            partes = json.loads(chave)
        except ValueError:
            return None
        if (
            not isinstance(partes, list)
            or len(partes) != 5
            or not all(isinstance(p, str) for p in partes[:4])
            or not isinstance(partes[4], str | None)
        ):
            return None
        return cls(*partes)


@dataclass(frozen=True)
class Contagem:
    """O que só vira número no relatório (contador, total, quantidade sem valor guardado).

    Ex.: pessoa, ponta sem ativo, ação desconhecida.
    """

    nome: str
    quantas: int = 1


#: A linha não serve: conta em "rejeitadas".
REJEITADA = Contagem(REJEITADAS)

#: O começo do nome da contagem de uma linha ignorada; o resto é o motivo.
_IGNORADA = "ignorada:"


def ignorada(motivo: str) -> Contagem:
    """Marca a linha que o portal ignora de propósito (contagem, motivo, fora do inventário).

    Não soma em "rejeitadas": a linha está certa, só não diz nada sobre um ativo.

    Args:
        motivo: frase fixa do código, sem valor da linha; vira a chave no relatório.
    """
    return Contagem(f"{_IGNORADA}{motivo}")


class LinhaIgnorada(Exception):  # noqa: N818 (é um desfecho da leitura, não um erro)
    """Avisa que a linha é ignorada de propósito (sinal, motivo, linha fora do inventário).

    Quem lê por função (`LeitorPorLinha`) a levanta do fundo da leitura e a troca por
    `ignorada(motivo)`; o leitor que monta a saída ele mesmo devolve `ignorada` direto.
    """

    def __init__(self, motivo: str) -> None:
        super().__init__(motivo)
        self.motivo = motivo


def separar_ignoradas(contagens: Mapping[str, int]) -> tuple[dict[str, int], dict[str, int]]:
    """Separa as linhas ignoradas das outras contagens (motivo, relatório, resumo, totais).

    Returns:
        (as outras contagens, quantas linhas ignoradas por motivo).
    """
    outras: dict[str, int] = {}
    por_motivo: dict[str, int] = {}
    for nome, n in contagens.items():
        if nome.startswith(_IGNORADA):
            por_motivo[nome.removeprefix(_IGNORADA)] = int(n)
        else:
            outras[nome] = int(n)
    return outras, por_motivo


class Leitor(Protocol):
    """Lê as linhas de um tipo de arquivo (leitor, interpretar, extrair achados).

    Atributos: `tipo` (o do catálogo de `arquivo_bruto`) e `grupos` (os grupos dos achados que
    ele produz; cada um precisa de aplicador).
    """

    tipo: str
    grupos: frozenset[str]

    def ler(self, linha: Mapping[str, str]) -> Iterable[Achado | Contagem | Elo]:
        """Transforma uma linha (coluna → valor) em achados, contagens e elos da coleta."""
        ...


#: tipo do arquivo → leitor. O tipo sem leitor só tem as linhas contadas.
LEITORES: dict[str, Leitor] = {}

Como = Literal["identificador", "nome_parecido", "compartilhado", "sem_correspondencia"]


class Casamento(NamedTuple):
    """A que ativo uma ponta casou, e como (identificador, nome parecido, nenhum).

    Args:
        pendente: na ponta que só casa se uma sugestão for confirmada, os identificadores dela
            (`tipo:valor normalizado`); vazio nas outras.
    """

    ativo_id: UUID | None
    como: Como
    pendente: tuple[str, ...] = ()


class Casador(Protocol):
    """Casa uma ponta com um ativo cadastrado (casamento, correspondência, achar o ativo)."""

    def casar(self, ponta: Ponta) -> Casamento:
        """Diz o ativo da ponta e como casou."""
        ...


#: Do pior para o melhor: a contagem do achado é a da sua pior ponta.
_ORDEM: tuple[Como, ...] = ("sem_correspondencia", "compartilhado", "nome_parecido",
                            "identificador")
_CONTAGEM_DO_CASAMENTO = {
    "identificador": CASADAS,
    "nome_parecido": POR_NOME_PARECIDO,
    "compartilhado": COMPARTILHADAS,
    "sem_correspondencia": SEM_CORRESPONDENCIA,
}


def contagem_do_achado(casamentos: Iterable[Casamento]) -> str:
    """Diz em que contagem o achado entra pelos casamentos das pontas (casadas, sem par).

    Só `casadas` (todas as pontas por identificador) guarda resultado: por nome parecido os
    dados não entram antes de alguém confirmar o identificador.
    """
    pior = min((c.como for c in casamentos), key=_ORDEM.index)
    return _CONTAGEM_DO_CASAMENTO[pior]


def espera_sugestao(casamentos: Iterable[Casamento]) -> bool:
    """Diz se o achado fica guardado até a sugestão ser decidida (envio único, ponta pendente).

    Cada ponta casou por identificador ou está pendente, e ao menos uma está pendente. A
    compartilhada e a sem nenhum identificador que possa virar sugestão continuam descartadas.
    """
    casamentos = list(casamentos)
    return any(c.pendente for c in casamentos) and all(
        c.pendente or c.como == "identificador" for c in casamentos
    )


def dados_aceitos(dados: Mapping[str, Valor]) -> bool:
    """Diz se os dados do achado podem ir para a área do resultado (pessoal, e-mail, IP).

    Texto com e-mail ou IP, ou mais longo que 200 caracteres, descarta o achado inteiro.
    """
    for chave, valor in dados.items():
        textos = (chave, valor) if isinstance(valor, str) else (chave,)
        for texto in textos:
            if len(texto) > TEXTO_MAXIMO or motivo_de_contato(texto):
                return False
    return True


def achado_aceito(achado: Achado) -> bool:
    """Diz se o achado pode ir para a área do resultado (tamanho, e-mail, IP, dado pessoal).

    Confere o grupo, a chave e os dados: texto com e-mail ou IP, ou longo demais, descarta.
    """
    if not 1 <= len(achado.grupo) <= GRUPO_MAXIMO or not chave_aceita(achado.chave):
        return False
    return dados_aceitos(achado.dados)


def chave_aceita(chave: str) -> bool:
    """Diz se a chave cabe na área do resultado (tamanho, e-mail, IP): o achado e o elo usam."""
    return 1 <= len(chave) <= CHAVE_MAXIMA and not motivo_de_contato(chave)


def somar_dados(atual: Mapping[str, Valor], novo: Mapping[str, Valor]) -> dict[str, Valor]:
    """Junta os dados de dois achados da mesma chave (somar contagens, data mais nova).

    Número soma; texto fica o maior (numa data ISO, a mais nova).
    """
    junto: dict[str, Valor] = dict(atual)
    for chave, valor in novo.items():
        antes = junto.get(chave)
        if antes is None:
            junto[chave] = valor
        elif isinstance(antes, int) and isinstance(valor, int):
            junto[chave] = antes + valor
        else:
            junto[chave] = max(str(antes), str(valor))
    return junto


def contagens_vazias() -> Counter[str]:
    """Dá as contagens de um arquivo zeradas, com as cinco de sempre (casadas…rejeitadas)."""
    return Counter(dict.fromkeys(CONTAGENS, 0))
