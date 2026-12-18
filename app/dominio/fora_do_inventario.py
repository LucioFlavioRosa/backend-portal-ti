"""Os sistemas fora do inventário citados nas ligações declaradas, agrupados por nome."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from uuid import UUID

from app.dominio.erros import Conflito, RegraViolada
from app.dominio.nome_do_ativo import nome_normalizado

#: O tamanho do nome normalizado que a tabela `mesmo_sistema` aceita (0059).
NOME_MAXIMO_DA_JUNCAO = 1000
JA_EM_GRUPO ="Este nome já está num grupo. Separe antes de juntar de novo."


@dataclass(frozen=True)
class Citacao:
    """Uma ligação declarada com sistema fora do inventário (menção, externo, digitado)."""

    ativo_id: UUID
    nome: str
    #: `recebe` ou `envia`, do ponto de vista do ativo; nulo nas ligações antigas.
    sentido: str | None


@dataclass(frozen=True)
class SistemaCitado:
    """Um sistema fora do inventário e os ativos que o citam (não registrado, externo, citado).

    Attributes:
        chave: o nome normalizado, a mesma regra do nome duplicado do registro.
        nome: a grafia citada por mais ativos; no empate, a primeira em ordem alfabética.
        sentidos_por_ativo: cada ativo que cita e os sentidos distintos, em ordem alfabética.
        juntados: os nomes juntados a este pelo superusuário, da chave para a grafia exibida.
    """

    chave: str
    nome: str
    sentidos_por_ativo: dict[UUID, tuple[str, ...]]
    juntados: dict[str, str] = field(default_factory=dict)

    @property
    def n_ativos(self) -> int:
        """Conta os ativos distintos que citam o sistema (quantos, total, citações, contagem)."""
        return len(self.sentidos_por_ativo)


def agrupar_citacoes(
    citacoes: Iterable[Citacao],
    *,
    registrados: set[str],
    principal_de: Mapping[str, str] | None = None,
) -> list[SistemaCitado]:
    """Agrupa as citações por nome normalizado (sistema não registrado, ligação externa, citado).

    O mesmo ativo citando o mesmo sistema várias vezes conta uma vez. O nome juntado entra na
    linha do principal; se o principal bate com um ativo, o grupo todo sai. O nome juntado que
    bate sozinho, ou que nenhuma ligação cita mais, deixa de contar, mas segue em `juntados`
    para a junção poder ser desfeita.

    Args:
        citacoes: as ligações declaradas por pessoas; as sugestões da varredura já ficaram fora.
        registrados: os nomes normalizados dos ativos do inventário; quem bate sai da lista.
        principal_de: as junções vigentes, do nome juntado para o principal (normalizados).
    Returns:
        Os sistemas, mais citados primeiro e, no empate, pelo nome.
    """
    principal_de = principal_de or {}
    sentidos, grafias = _contar_por_grupo(citacoes, registrados, principal_de)
    juntados_a: dict[str, list[str]] = defaultdict(list)
    for nome, principal in sorted(principal_de.items()):
        juntados_a[principal].append(nome)

    sistemas = []
    for grupo, por_ativo in sentidos.items():
        juntados = juntados_a.get(grupo, [])
        # Sem citação do principal, o nome exibido vem de quem foi juntado a ele e conta.
        contam = (c for c in juntados if c in grafias and c not in registrados)
        do_grupo = grafias.get(grupo) or set().union(*(grafias[c] for c in contam))
        sistemas.append(
            SistemaCitado(
                chave=grupo,
                nome=_grafia_mais_citada(do_grupo),
                sentidos_por_ativo={a: tuple(sorted(s)) for a, s in por_ativo.items()},
                juntados={c: _grafia_do_juntado(c, grafias) for c in juntados},
            )
        )
    return sorted(sistemas, key=lambda s: (-s.n_ativos, *ordem_do_nome(s.nome)))


def o_igual_primeiro(sistemas: list[SistemaCitado], chave: str | None) -> list[SistemaCitado]:
    """Põe na frente o sistema do nome igual ao digitado (aviso, teto, prioridade, homônimo).

    O resto segue na ordem em que veio; assim o teto do aviso nunca deixa o igual de fora.

    Args:
        chave: o principal do grupo do nome igual, ou None se nenhum o cita.
    """
    return sorted(sistemas, key=lambda s: s.chave != chave)


def conferir_juncao(
    nome: str, principal: str, principal_de: Mapping[str, str], *, citados: set[str]
) -> None:
    """Confere se o nome pode ser juntado ao principal (juntar, mesmo sistema, agrupar, unir).

    Cada nome fica em no máximo um grupo, e o grupo não faz cadeia: junta-se ao principal.

    Args:
        nome: o nome a juntar, já normalizado.
        principal: o nome principal do grupo, já normalizado.
        principal_de: as junções vigentes, do nome juntado para o principal.
        citados: os nomes normalizados que as ligações declaradas citam hoje.
    Raises:
        RegraViolada: nome vazio, igual ao principal ou que nenhuma ligação cita.
        Conflito: o nome já está num grupo, ou o principal já foi juntado a outro.
    """
    if not nome or not principal:
        raise RegraViolada("Diga o nome e o nome principal.")
    if max(len(nome), len(principal)) > NOME_MAXIMO_DA_JUNCAO:
        raise RegraViolada(f"Use nomes com até {NOME_MAXIMO_DA_JUNCAO} caracteres.")
    if nome == principal:
        raise RegraViolada("Escolha um nome principal diferente do nome a juntar.")
    if not {nome, principal} <= citados:
        raise RegraViolada("Escolha nomes que aparecem na lista das ligações sem cadastro.")
    if nome in principal_de or nome in principal_de.values():
        raise Conflito(JA_EM_GRUPO)
    if principal in principal_de:
        raise Conflito(
            "O nome principal já está junto de outro. Junte ao principal do grupo dele, "
            "ou separe essa junção antes de formar outro grupo."
        )


def ordem_do_nome(nome: str) -> tuple[str, str]:
    """Diz a chave da ordem alfabética do nome (ordenar, sem caixa, desempate pela grafia)."""
    return nome.casefold(), nome


def _contar_por_grupo(
    citacoes: Iterable[Citacao], registrados: set[str], principal_de: Mapping[str, str]
) -> tuple[dict[str, dict[UUID, set[str]]], dict[str, set[tuple[str, UUID]]]]:
    """Conta, por grupo, os ativos e seus sentidos; e, por nome, as grafias citadas.

    O grupo cujo principal bate com um ativo some inteiro. O nome que bate sozinho guarda as
    grafias, para aparecer entre os juntados, mas não conta ativos.
    """
    sentidos: dict[str, dict[UUID, set[str]]] = defaultdict(lambda: defaultdict(set))
    grafias: dict[str, set[tuple[str, UUID]]] = defaultdict(set)
    for c in citacoes:
        chave = nome_normalizado(c.nome)
        grupo = principal_de.get(chave, chave)
        if not chave or grupo in registrados:
            continue
        grafias[chave].add((c.nome, c.ativo_id))
        if chave not in registrados:
            sentidos[grupo][c.ativo_id].update([c.sentido] if c.sentido else [])
    return sentidos, grafias


def _grafia_do_juntado(chave: str, grafias: Mapping[str, set[tuple[str, UUID]]]) -> str:
    """A grafia mais citada do nome juntado; a chave, quando nenhuma ligação o cita mais.

    Toda junção vigente aparece, para poder ser separada.
    """
    return _grafia_mais_citada(grafias[chave]) if chave in grafias else chave


def _grafia_mais_citada(citadas: set[tuple[str, UUID]]) -> str:
    vezes = Counter(nome for nome, _ in citadas)
    return min(vezes, key=lambda nome: (-vezes[nome], *ordem_do_nome(nome)))
