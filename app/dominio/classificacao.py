"""A natureza do ativo sai das respostas do registro (§2 das regras)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from app.dominio.erros import RegraViolada

#: Construído pela Aegea: equipe interna, área de negócio ou fábrica contratada.
CONSTRUIDO_PELA_AEGEA = frozenset({"ti", "area", "fabrica"})
CAMPO_DE_OPERACAO = frozenset({"sinais", "supervisorio"})
USO_DE_COMPONENTE = frozenset({"b", "c", "g"})


@dataclass(frozen=True)
class RespostasDoRegistro:
    campo: str | None = None
    dentro: str | None = None
    pai: str | None = None
    quem_dentro: str | None = None
    uso: str | None = None
    quem: str | None = None


def respostas_do_json(dados: Mapping[str, object]) -> RespostasDoRegistro:
    """A forma gravada em `ativo.respostas_do_registro`, com as chaves que o front usa."""

    def texto(chave: str) -> str | None:
        valor = dados.get(chave)
        return str(valor) if valor else None

    return RespostasDoRegistro(
        campo=texto("campo"),
        dentro=texto("dentro"),
        pai=texto("pai"),
        quem_dentro=texto("quemDentro"),
        uso=texto("uso"),
        quem=texto("quem"),
    )


@dataclass(frozen=True)
class Classificacao:
    natureza: str | None = None
    pai: str | None = None
    subtipo: str | None = None
    parte_de: str | None = None
    porque: str | None = None
    #: A pergunta que falta: o passo não avança.
    falta: str | None = None
    #: O que alguém respondeu "não sei": o registro conclui e o ativo vai para a fila.
    confirmar: str | None = None

    @property
    def vai_para_a_fila(self) -> bool:
        return self.confirmar is not None


#: §2.1. Valor vazio é pergunta ainda sem resposta. `pai` e `fornecedor` não têm lista.
VALORES_DAS_RESPOSTAS = {
    "campo": frozenset({"nao", "usa", "sinais", "supervisorio", "ns"}),
    "dentro": frozenset({"nao", "sim", "ns"}),
    "quemDentro": frozenset({"mesmo", "outro", "aegea", "ns"}),
    "uso": frozenset({"e", "f", "d", "a", "b", "g", "c", "ns"}),
    "quem": frozenset({"fornecedor", "ti", "fabrica", "area", "livre", "ns"}),
}
RESPOSTAS_SEM_LISTA = frozenset({"pai", "fornecedor"})
PERGUNTAS_DE_PRODUTO = ("po", "backlog", "metrica")


def conferir_respostas(dados: Mapping[str, object]) -> None:
    """Sem isto, um valor desconhecido cai no último caso da regra e vira uma natureza."""
    for chave, valor in dados.items():
        if chave in RESPOSTAS_SEM_LISTA:
            continue
        if chave not in VALORES_DAS_RESPOSTAS:
            raise RegraViolada(f"Resposta desconhecida: {chave}.")
        if valor and valor not in VALORES_DAS_RESPOSTAS[chave]:
            raise RegraViolada(f"Resposta fora da lista em {chave}.")


def conferir_produto(produto: Mapping[str, str]) -> None:
    for chave, valor in produto.items():
        if chave not in PERGUNTAS_DE_PRODUTO or valor not in {"sim", "nao"}:
            raise RegraViolada("Responda as perguntas de produto digital com sim ou não.")


#: Pedem as três perguntas de produto digital, e também quem ainda não tem natureza (§3).
NATUREZAS_DE_PRODUTO = frozenset({"desenvolvida", "produto_mercado", "dados", "extensao"})


def pede_produto_digital(natureza: str | None) -> bool:
    return not natureza or natureza in NATUREZAS_DE_PRODUTO


def respostas_desconhecidas(r: RespostasDoRegistro) -> tuple[str, ...]:
    """Todas as respostas "não sei", na ordem da tela, só das perguntas que a tela mostra.

    `classificar` para na primeira, pela ordem da regra; o aviso precisa de todas
    (README de refinamento de campos, B4).
    """
    operacao = r.campo in CAMPO_DE_OPERACAO
    perguntas = (
        ("quem construiu", r.quem),
        ("se roda dentro de outro sistema", r.dentro),
        # A tela pergunta sempre que roda dentro de outro sistema, mesmo com equipamento de campo.
        ("quem fez esta parte", r.quem_dentro if r.dentro == "sim" else None),
        ("se conversa com equipamentos de campo", r.campo),
        ("o uso principal", None if r.dentro == "sim" or operacao else r.uso),
    )
    return tuple(rotulo for rotulo, valor in perguntas if valor == "ns")


def falta_saber(r: RespostasDoRegistro) -> str | None:
    desconhecidas = respostas_desconhecidas(r)
    return f"Falta saber: {', '.join(desconhecidas)}." if desconhecidas else None


def classificar(r: RespostasDoRegistro, *, pai_e_desenvolvida: bool = False) -> Classificacao:
    """§2.2, na ordem de prioridade da regra, que não é a ordem da tela."""
    if not r.campo:
        return Classificacao(falta="Responda se ele conversa com equipamentos de campo.")
    if r.campo == "ns":
        return Classificacao(confirmar="conexão com campo a confirmar")
    if r.campo in CAMPO_DE_OPERACAO:
        return Classificacao(natureza="automacao_to", porque="conversa com equipamentos de campo")

    if not r.dentro:
        return Classificacao(falta="Responda se ele funciona dentro de outro sistema.")
    if r.dentro == "ns":
        return Classificacao(confirmar="se roda dentro de outro sistema")
    if r.dentro == "sim":
        return _dentro_de_outro(r, pai_e_desenvolvida)

    if not r.uso:
        return Classificacao(falta="Escolha o uso principal.")
    if r.uso == "ns":
        return Classificacao(confirmar="uso principal")
    if r.uso in USO_DE_COMPONENTE:
        return Classificacao(
            natureza="componente", porque="serve a outros sistemas ou à própria TI"
        )
    if r.uso == "d":
        return Classificacao(
            natureza="dados",
            porque="é consultado para acompanhar ou decidir, com dados de outros sistemas",
        )

    if not r.quem:
        return Classificacao(falta="Diga quem construiu o item.")
    if r.quem == "ns":
        return Classificacao(confirmar="fabricante")
    return _pelo_construtor(r)


def _dentro_de_outro(r: RespostasDoRegistro, pai_e_desenvolvida: bool) -> Classificacao:
    if not r.pai:
        return Classificacao(falta="Escolha o sistema principal.")
    if not r.quem_dentro:
        return Classificacao(falta="Diga quem fez esta parte.")
    if r.quem_dentro == "ns":
        return Classificacao(confirmar="quem fabricou esta parte", pai=r.pai)
    if r.quem_dentro == "mesmo":
        return Classificacao(
            natureza="modulo",
            pai=r.pai,
            porque="roda dentro do sistema principal e é do mesmo fabricante",
        )
    if r.quem_dentro == "outro":
        return Classificacao(
            natureza="extensao",
            pai=r.pai,
            subtipo="terceiro",
            porque="roda dentro do sistema principal e é de outro fornecedor",
        )
    if pai_e_desenvolvida:
        return Classificacao(
            natureza="desenvolvida",
            parte_de=r.pai,
            porque="é parte de uma solução da própria Aegea",
        )
    return Classificacao(
        natureza="extensao",
        pai=r.pai,
        subtipo="aegea",
        porque="é uma customização da Aegea dentro de um produto de mercado",
    )


def _pelo_construtor(r: RespostasDoRegistro) -> Classificacao:
    nosso = r.quem in CONSTRUIDO_PELA_AEGEA
    livre = r.quem == "livre"
    if r.uso == "a":
        if nosso:
            return Classificacao(
                natureza="automacao", porque="roda sozinho e foi construído para a Aegea"
            )
        return Classificacao(
            natureza="produto_mercado",
            porque=(
                "é uma automação pronta de software livre"
                if livre
                else "é um serviço de automação comprado pronto"
            ),
        )
    if nosso:
        return Classificacao(
            natureza="desenvolvida",
            porque="pessoas trabalham nele e ele foi construído para a Aegea",
        )
    return Classificacao(
        natureza="produto_mercado",
        porque=(
            "pessoas trabalham nele e ele é software livre de terceiros"
            if livre
            else "pessoas trabalham nele e ele é comprado de um fornecedor"
        ),
    )


def camada_de(
    c: Classificacao, uso: str | None, *, camada_do_pai: str | None = None
) -> str | None:
    """§2.4. O que roda dentro de outro sistema fica na camada dele."""
    if not c.natureza:
        return None
    if c.natureza == "automacao_to":
        return "to"
    if c.natureza == "dados":
        return "dados"
    if c.natureza == "automacao":
        return "integ"
    if c.natureza in {"modulo", "extensao"} or c.parte_de:
        return camada_do_pai
    if c.natureza == "componente":
        return {"b": "integ", "g": "infra", "c": "seg"}.get(uso or "")
    return {"a": "integ", "f": "front", "e": "app"}.get(uso or "")
