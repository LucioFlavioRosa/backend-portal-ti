"""Casamento da linha da varredura bruta com o ativo cadastrado. Sem banco.

Identificador técnico igual casa na hora; o que aponta para mais de um ativo não casa. Sem
identificador, o nome de sistema parecido com o nome de um ativo só gera uma sugestão de
identificador no mais parecido: nenhum dado da linha entra no ativo antes de uma pessoa
confirmar. Nome de pessoa nunca entra aqui. Nenhum ativo é criado.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import date
from enum import StrEnum
from uuid import UUID

from app.dominio.erros import RegraViolada
from app.dominio.identificadores import TIPO_OUTRO, normalizar
from app.dominio.varredura import fonte_com_artigo

#: O alvo do descarte da sugestão de identificador em `sugestao_descartada`.
ALVO_IDENTIFICADOR = "identificador"
#: A plataforma de cada tipo de identificador: a que "cobre" o ativo no uso em 90 dias.
FONTE_DO_TIPO = {
    "azure_grupo_de_recursos": "azure",
    "azure_tag_aplicacao": "azure",
    "entra_app_id": "entra",
    "databricks_catalogo": "databricks",
    "databricks_schema": "databricks",
    "illumio_rotulo_app": "illumio",
}
#: O que a varredura achou, com o artigo, para a frase da sugestão.
_O_QUE_ACHOU = {
    "azure_grupo_de_recursos": "o grupo de recursos",
    "azure_tag_aplicacao": "a tag de aplicação",
    "entra_app_id": "o aplicativo",
    "databricks_catalogo": "o catálogo",
    "databricks_schema": "o schema",
    "illumio_rotulo_app": "a aplicação",
}
SO_PLATAFORMA = (
    "A sugestão por nome parecido só vale para identificador de plataforma, não para o tipo Outro."
)
SEM_NOME = "A linha precisa trazer o nome do sistema para a comparação por nome parecido."
NOME_DE_CONTA = (
    "O nome parecido compara só nome de sistema. Tire o e-mail ou a conta de pessoa da coluna "
    "do nome."
)


class ResultadoDoCasamento(StrEnum):
    """O que a linha da varredura encontrou entre os ativos cadastrados."""

    CASADA = "casada"
    COMPARTILHADO = "compartilhado"
    POR_NOME_PARECIDO = "por_nome_parecido"
    EMPATE = "empate"
    SEM_CORRESPONDENCIA = "sem_correspondencia"


@dataclass(frozen=True)
class ChaveTecnica:
    """Um identificador técnico como a varredura o traz (tipo e valor, appId, catálogo, rótulo).

    Args:
        tipo: código de `tipo_de_identificador`; guardado sem espaços nas pontas e em minúsculas.
        valor: como veio no arquivo; a comparação é pelo valor normalizado.
    """

    tipo: str
    valor: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "tipo", self.tipo.strip().lower())

    @property
    def normalizada(self) -> tuple[str, str]:
        """A chave de busca no índice: o tipo e o valor normalizado (trim, minúsculas)."""
        return (self.tipo, normalizar(self.valor))


@dataclass(frozen=True)
class NomeDeSistema:
    """O nome de sistema da linha, comparado com o nome dos ativos (nome parecido, semelhança).

    Args:
        texto: o nome que a linha traz (aplicativo, catálogo, schema, tag, aplicação). Nunca
            nome de pessoa.
        sugere: o identificador que o ativo mais parecido recebe como sugestão.
    """

    texto: str
    sugere: ChaveTecnica


@dataclass(frozen=True)
class Casamento:
    """O resultado do casamento de uma linha (ativo casado, sugestão por nome, sem par).

    Args:
        ativo_id: o ativo casado ou, no nome parecido, o que recebe só a sugestão.
        semelhanca: no nome parecido, a nota do `pg_trgm` (0 a 1).
    """

    resultado: ResultadoDoCasamento
    ativo_id: UUID | None = None
    semelhanca: float | None = None
    sugestao: ChaveTecnica | None = None
    nome_na_varredura: str | None = None

    @property
    def recebe_dados(self) -> bool:
        """Só a linha casada por identificador grava dado no ativo."""
        return self.resultado is ResultadoDoCasamento.CASADA

    @property
    def como(self) -> str:
        """O resultado com os nomes do envio em partes: empate conta como sem correspondência."""
        return _COMO[self.resultado]


_COMO = {
    ResultadoDoCasamento.CASADA: "identificador",
    ResultadoDoCasamento.POR_NOME_PARECIDO: "nome_parecido",
    ResultadoDoCasamento.COMPARTILHADO: "compartilhado",
    ResultadoDoCasamento.EMPATE: "sem_correspondencia",
    ResultadoDoCasamento.SEM_CORRESPONDENCIA: "sem_correspondencia",
}


SEM_CORRESPONDENCIA = Casamento(ResultadoDoCasamento.SEM_CORRESPONDENCIA)


def casar_por_identificador(
    indice: Mapping[tuple[str, str], frozenset[UUID]], chaves: Iterable[ChaveTecnica]
) -> Casamento | None:
    """Casa a linha pelo identificador técnico igual (tipo e valor normalizado, appId, schema).

    Todas as chaves que existem no índice contam, em qualquer ordem: só casa quando todas
    apontam para o mesmo ativo.

    Args:
        indice: (tipo, valor normalizado) → os ativos com aquele identificador.
        chaves: os identificadores da linha.
    Returns:
        Casada; compartilhado quando as chaves achadas levam a mais de um ativo (uma chave de
        vários ativos, ou chaves de ativos diferentes); None quando nenhuma chave existe.
    """
    ativos: set[UUID] = set()
    for chave in chaves:
        ativos |= indice.get(chave.normalizada, frozenset())
    if not ativos:
        return None
    if len(ativos) > 1:
        return Casamento(ResultadoDoCasamento.COMPARTILHADO)
    return Casamento(ResultadoDoCasamento.CASADA, ativo_id=next(iter(ativos)))


def conferir_nome_de_sistema(nome: NomeDeSistema) -> None:
    """Recusa o nome vazio, o com `@` (e-mail, conta) e a sugestão de tipo que não é de plataforma.

    Raises:
        RegraViolada: o leitor conta a linha como rejeitada.
    """
    if not nome.texto.strip():
        raise RegraViolada(SEM_NOME)
    if "@" in nome.texto:
        raise RegraViolada(NOME_DE_CONTA)
    if nome.sugere.tipo == TIPO_OUTRO or nome.sugere.tipo not in FONTE_DO_TIPO:
        raise RegraViolada(SO_PLATAFORMA)


def escolher_o_mais_parecido(
    candidatos: Sequence[tuple[UUID, float]], nome: NomeDeSistema
) -> Casamento:
    """Escolhe o ativo de nome mais parecido para receber a sugestão (semelhança, empate).

    Args:
        candidatos: (ativo, semelhança) dos que passaram do limiar do `pg_trgm`.
    Returns:
        Nome parecido com o mais parecido; empate no primeiro lugar; ou sem correspondência.
    """
    if not candidatos:
        return SEM_CORRESPONDENCIA
    ordenados = sorted(candidatos, key=lambda c: c[1], reverse=True)
    ativo_id, nota = ordenados[0]
    if len(ordenados) > 1 and ordenados[1][1] == nota:
        return Casamento(ResultadoDoCasamento.EMPATE)
    return Casamento(
        ResultadoDoCasamento.POR_NOME_PARECIDO,
        ativo_id=ativo_id,
        semelhanca=nota,
        sugestao=nome.sugere,
        nome_na_varredura=nome.texto.strip(),
    )


@dataclass
class ContagemDoCasamento:
    """Quantas linhas de um arquivo deram em cada resultado (relatório, só números)."""

    casadas: int = 0
    por_nome_parecido: int = 0
    compartilhadas: int = 0
    empates: int = 0
    sem_correspondencia: int = 0

    def somar(self, c: Casamento) -> None:
        """Conta a linha no resultado do casamento dela."""
        campo = {
            ResultadoDoCasamento.CASADA: "casadas",
            ResultadoDoCasamento.POR_NOME_PARECIDO: "por_nome_parecido",
            ResultadoDoCasamento.COMPARTILHADO: "compartilhadas",
            ResultadoDoCasamento.EMPATE: "empates",
            ResultadoDoCasamento.SEM_CORRESPONDENCIA: "sem_correspondencia",
        }[c.resultado]
        setattr(self, campo, getattr(self, campo) + 1)

    def como_dict(self) -> dict[str, int]:
        """As contagens com os nomes do relatório da importação."""
        return asdict(self)


def fontes_dos_tipos(tipos: Iterable[str]) -> frozenset[str]:
    """As plataformas que cobrem o ativo, pelos tipos dos identificadores (cobertura, fontes)."""
    return frozenset(FONTE_DO_TIPO[t] for t in tipos if t in FONTE_DO_TIPO)


def descarte_do_identificador(tipo: str, valor: str) -> str:
    """O valor do descarte da sugestão de identificador (recusa, `tipo:valor normalizado`)."""
    return f"{tipo}:{normalizar(valor)}"


def substitui_a_sugestao(gravada_em: date, nova_em: date) -> bool:
    """Diz se a coleta nova atualiza a sugestão gravada (mais nova vence, data da coleta)."""
    return nova_em > gravada_em


def texto_da_sugestao(tipo: str, nome_na_varredura: str, fonte: str) -> str:
    """A pergunta da ficha: "A varredura do Entra ID achou o aplicativo “X”, parecido…"."""
    achou = _O_QUE_ACHOU.get(tipo, "o sistema")
    parecido = "parecida" if achou.startswith("a ") else "parecido"
    return (
        f"A varredura {fonte_com_artigo(fonte)} achou {achou} “{nome_na_varredura}”, "
        f"{parecido} com este ativo. É ele?"
    )
