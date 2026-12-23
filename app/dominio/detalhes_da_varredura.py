"""Detalhes da varredura (D1): a fotografia dos objetos de cada ligação. Sem banco.

Só leitura na tela, com a data da coleta; a fonte da verdade continua sendo a ferramenta. Não
entra em completude, pendência, divergência, selo nem Avaliação.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from app.dominio.erros import RegraViolada
from app.dominio.importacao_da_varredura import motivo_de_contato

#: As fontes do CSV do conciliador; a Azure entra só pela varredura bruta.
FONTES = ("databricks",)
#: Na ordem das contagens e das seções do modal.
OBJETOS = ("catalogo", "schema", "tabela", "view", "job", "pipeline", "conexao", "volume")
#: Recursos da Azure; o grupo de recursos faz o papel da ligação.
OBJETOS_DA_AZURE = ("web_app", "vm", "banco", "aks", "storage", "recurso")
OBJETOS_POR_FONTE = {"databricks": OBJETOS, "azure": OBJETOS_DA_AZURE}
AMBIENTES = ("prd", "qas", "dev")
MAX_LINHAS = 50_000
MAIOR_INTEIRO = 2_147_483_647
_ROTULO_DA_FONTE = {"databricks": "do Databricks", "azure": "da Azure"}
#: O objeto, o singular e o plural como a tela escreve, separados por `|`.
_NOMES_DOS_OBJETOS = """
catalogo | catálogo | catálogos
schema | schema | schemas
tabela | tabela | tabelas
view | view | views
job | job | jobs
pipeline | pipeline | pipelines
conexao | conexão | conexões
volume | volume | volumes
web_app | web app | web apps
vm | VM | VMs
banco | banco | bancos
aks | cluster AKS | clusters AKS
storage | conta de armazenamento | contas de armazenamento
recurso | outro recurso | outros recursos
"""
_PLURAL = {
    objeto: (singular, plural)
    for objeto, singular, plural in (
        (parte.strip() for parte in linha.split("|"))
        for linha in _NOMES_DOS_OBJETOS.strip().splitlines()
    )
}


def _quantos(n: int, objeto: str, escrito: str) -> str:
    """"1 tabela", "3 tabelas": o número já escrito e o nome do objeto no singular ou plural."""
    singular, plural = _PLURAL[objeto]
    return f"{escrito} {singular if n == 1 else plural}"


class Sentido(StrEnum):
    """Como o objeto foi usado na coleta (leitura, escrita, uso, direção do acesso).

    Nulo quando não se sabe: o CSV do conciliador não traz.
    """

    LEITURA = "leitura"
    ESCRITA = "escrita"
    LEITURA_E_ESCRITA = "leitura_e_escrita"


SENTIDOS = tuple(s.value for s in Sentido)
_STORAGE = re.compile(r"storage\s+(\S+)")


def numero(n: int) -> str:
    """O número com ponto de milhar (formatado, milhar, legível), como a tela: 1.234."""
    return f"{n:,}".replace(",", ".")


def _contar_na_ordem(c: Mapping[str, int], ordem: Iterable[str]) -> list[str]:
    """"2 tabelas", "1 view": cada objeto da ordem que há, com o número escrito."""
    return [_quantos(c[o], o, numero(c[o])) for o in ordem if c.get(o, 0)]


def contar_recursos(c: Mapping[str, int]) -> str:
    """"2 web apps, 1 banco": os recursos da Azure por tipo, na ordem da janela, só os que há."""
    return ", ".join(_contar_na_ordem(c, OBJETOS_DA_AZURE))


#: Os objetos contados na evidência da ligação com a plataforma; o schema só soma as tabelas.
_CONTADOS_NA_LIGACAO = ("job", "pipeline", "tabela", "view", "conexao", "volume")
_LEEM = frozenset({Sentido.LEITURA, Sentido.LEITURA_E_ESCRITA})
_ESCREVEM = frozenset({Sentido.ESCRITA, Sentido.LEITURA_E_ESCRITA})


@dataclass(frozen=True)
class LigacaoComAPlataforma:
    """Liga o ativo à plataforma da varredura num sentido (ligação de dados, fluxo, evidência).

    Attributes:
        da_plataforma: True, a plataforma envia ao ativo (leitura); False, o ativo envia a ela.
        evidencia: só contagens e a data da coleta, nunca o nome de um objeto.
    """

    da_plataforma: bool
    evidencia: str


def _contados(c: Mapping[str, int]) -> str:
    # Só schema ou catálogo: são eles que dizem quanto a coleta viu.
    partes = _contar_na_ordem(c, _CONTADOS_NA_LIGACAO)
    partes = partes or _contar_na_ordem(c, ("schema", "catalogo"))
    return ", ".join(partes)


def ligacoes_com_a_plataforma(
    objetos: Mapping[tuple[str, str | None], int], coletado_em: date
) -> list[LigacaoComAPlataforma]:
    """Decide o sentido da ligação do ativo com a plataforma (leitura, escrita, direção, fluxo).

    Leitura vira plataforma → ativo; escrita, ativo → plataforma; os dois, duas ligações. O
    objeto sem sentido não decide; sem nenhum com sentido, vale plataforma → ativo.

    Args:
        objetos: (objeto, sentido) → quantos detalhes do Databricks do ativo há assim.
        coletado_em: a data da coleta dos detalhes, que vai na evidência.
    Returns:
        Nenhuma, uma ou duas ligações; nenhuma quando o ativo não tem detalhe.
    """
    todos: Counter[str] = Counter()
    leem: Counter[str] = Counter()
    escrevem: Counter[str] = Counter()
    for (objeto, sentido), n in objetos.items():
        todos[objeto] += n
        if sentido in _LEEM:
            leem[objeto] += n
        if sentido in _ESCREVEM:
            escrevem[objeto] += n
    if not todos:
        return []
    quando = f"na coleta de {coletado_em:%d/%m/%Y}"
    if not leem and not escrevem:
        return [LigacaoComAPlataforma(True, f"{_contados(todos)} {quando}")]
    saida = []
    if leem:
        saida.append(LigacaoComAPlataforma(True, f"{_contados(leem)} de leitura {quando}"))
    if escrevem:
        saida.append(LigacaoComAPlataforma(False, f"{_contados(escrevem)} de escrita {quando}"))
    return saida


class Resultado(StrEnum):
    GRAVADO = "gravado"
    IGUAL = "igual"
    IGNORADO = "ignorado_mais_antigo"
    REJEITADO = "rejeitado"


@dataclass(frozen=True)
class ObjetoLido:
    """Uma linha do CSV, conferida. `ativo` e `outro` ainda são códigos."""

    ativo: str
    outro: str | None
    ligacao: str
    objeto: str
    schema_pai: str | None
    nome: str
    ambiente: str | None
    atualizado_ou_executado_em: date | None
    execucoes_90d: int | None
    ultimo_resultado: str | None
    acessos_90d: int | None
    pessoas_90d: int | None
    servicos_90d: int | None
    detalhe: str | None
    fonte: str
    coletado_em: date

    def chave(self) -> tuple[str, str, str]:
        """A unicidade do banco dentro de (ativo, fonte)."""
        return (self.ligacao, self.objeto, self.nome)


def _data(texto: str, campo: str, obrigatoria: bool) -> date | None:
    texto = (texto or "").strip()
    if not texto:
        if obrigatoria:
            raise RegraViolada(f"Informe `{campo}` no formato AAAA-MM-DD.")
        return None
    try:
        return date.fromisoformat(texto)
    except ValueError:
        raise RegraViolada(f"Informe `{campo}` no formato AAAA-MM-DD.") from None


def _inteiro(texto: str, campo: str) -> int | None:
    texto = (texto or "").strip()
    if not texto:
        return None
    # `isdigit` aceita `²`, que o `int` recusa: só algarismos ASCII.
    if not re.fullmatch(r"[0-9]+", texto) or int(texto) > MAIOR_INTEIRO:
        raise RegraViolada(f"`{campo}` é um inteiro de 0 a {MAIOR_INTEIRO}.")
    return int(texto)


def _texto(campos: Mapping[str, str], campo: str) -> str | None:
    return (campos.get(campo) or "").strip() or None


def ler_linha(campos: Mapping[str, str]) -> ObjetoLido:
    ativo = _texto(campos, "ativo")
    if not ativo:
        raise RegraViolada("Informe o `ativo`: o código do ativo.")
    fonte = _texto(campos, "fonte")
    if fonte not in FONTES:
        raise RegraViolada("A `fonte` aceita é databricks.")
    objeto = _texto(campos, "objeto")
    if objeto not in OBJETOS:
        raise RegraViolada(f"O `objeto` é um destes: {', '.join(OBJETOS)}.")
    ambiente = _texto(campos, "ambiente")
    if ambiente is not None and ambiente not in AMBIENTES:
        raise RegraViolada("O `ambiente` é prd, qas ou dev.")
    ligacao = _texto(campos, "ligacao") or ""
    if not 3 <= len(ligacao) <= 200:
        raise RegraViolada("A ligação tem de 3 a 200 caracteres.")
    nome = _texto(campos, "nome") or ""
    if not 1 <= len(nome) <= 500:
        raise RegraViolada("Informe o `nome`, com até 500 caracteres.")
    detalhe = _texto(campos, "detalhe")
    if detalhe is not None and len(detalhe) > 300:
        raise RegraViolada("O `detalhe` tem até 300 caracteres.")
    for texto in (nome, detalhe):
        if motivo := motivo_de_contato(texto):
            raise RegraViolada(motivo)
    return ObjetoLido(
        ativo=ativo,
        outro=_texto(campos, "outro"),
        ligacao=ligacao,
        objeto=objeto,
        schema_pai=_texto(campos, "schema"),
        nome=nome,
        ambiente=ambiente,
        atualizado_ou_executado_em=_data(
            campos.get("atualizado_ou_executado_em", ""), "atualizado_ou_executado_em", False
        ),
        execucoes_90d=_inteiro(campos.get("execucoes_90d", ""), "execucoes_90d"),
        ultimo_resultado=_texto(campos, "ultimo_resultado"),
        acessos_90d=_inteiro(campos.get("acessos_90d", ""), "acessos_90d"),
        pessoas_90d=_inteiro(campos.get("pessoas_90d", ""), "pessoas_90d"),
        servicos_90d=_inteiro(campos.get("servicos_90d", ""), "servicos_90d"),
        detalhe=detalhe,
        fonte=fonte,
        coletado_em=_data(campos.get("coletado_em", ""), "coletado_em", True),
    )


def decidir(gravada_em: date | None, nova_em: date, *, igual: bool) -> Resultado:
    """A coleta mais nova substitui a anterior inteira; a mais antiga é ignorada."""
    if gravada_em is not None and nova_em < gravada_em:
        return Resultado.IGNORADO
    if gravada_em == nova_em and igual:
        return Resultado.IGUAL
    # Mesma data com outro conteúdo: a coleta foi gerada de novo e substitui (P69).
    return Resultado.GRAVADO


def contagens(objetos: Iterable[str], fonte: str = "databricks") -> dict[str, int]:
    """Quantos objetos de cada tipo da fonte (tabelas, jobs, web apps, VMs), com zero nos outros."""
    total = dict.fromkeys(OBJETOS_POR_FONTE[fonte], 0)
    for o in objetos:
        total[o] += 1
    return total


def texto_do_evento(coletado_em: date, c: Mapping[str, int], fonte: str = "databricks") -> str:
    """Schemas e tabelas sempre; o resto, quando houver. Catálogo fica fora, como no exemplo.

    Na Azure, só os tipos de recurso que vieram ("3 web apps, 1 banco").
    """
    rotulo = _ROTULO_DA_FONTE.get(fonte, fonte)
    quando = f"{coletado_em:%d/%m/%Y}"
    if fonte == "azure":
        return f"Detalhes {rotulo} atualizados (coleta de {quando}: {contar_recursos(c)})"
    ordem = ("schema", "tabela", *(o for o in OBJETOS if o not in ("schema", "tabela", "catalogo")))
    partes = []
    for objeto in ordem:
        n = c.get(objeto, 0)
        if n or objeto in ("schema", "tabela"):
            partes.append(_quantos(n, objeto, str(n)))
    return f"Detalhes {rotulo} atualizados (coleta de {quando}: {', '.join(partes)})"


def dado_pessoal(detalhe: str | None) -> bool:
    """O conciliador marca a tabela com tag de dado pessoal no `detalhe`."""
    return "dado pessoal" in (detalhe or "").lower()


def storage(detalhe: str | None) -> str | None:
    m = _STORAGE.search(detalhe or "")
    return m.group(1) if m else None
