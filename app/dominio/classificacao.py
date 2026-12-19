"""A natureza do ativo sai das respostas do registro (§2 das regras)."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass

from app.dominio.erros import RegraViolada

#: Construído pela Aegea: equipe interna, área de negócio ou fábrica contratada.
CONSTRUIDO_PELA_AEGEA = frozenset({"ti", "area", "fabrica"})
CAMPO_DE_OPERACAO = frozenset({"sinais", "supervisorio"})
USO_DE_COMPONENTE = frozenset({"b", "c", "g"})
#: O subtipo da extensão pela resposta de quem fez a parte que roda dentro de outro sistema.
SUBTIPO_POR_QUEM_DENTRO = {"outro": "terceiro", "aegea": "aegea"}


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
#: Uma pergunta só desde o refinamento de campos (PR 4): "É gerido como produto digital?".
PERGUNTAS_DE_PRODUTO = ("produto",)
#: As três de antes. Seguem nos registros e nos pedidos gravados; as três "sim" valem "sim".
PERGUNTAS_DE_PRODUTO_ANTIGAS = ("po", "backlog", "metrica")

#: O status que o modal de registro pergunta. "A confirmar" fica fora: é falta de resposta.
SITUACOES_DO_REGISTRO = frozenset({"em-uso", "implementacao", "substituicao", "desativado"})

#: Rodam numa plataforma informada no registro: a escolha liga ao ativo dela.
NATUREZAS_COM_FERRAMENTA = frozenset({"automacao", "dados"})


def pede_ferramenta(natureza: str | None, quem: str | None) -> bool:
    """Automação, dados e o low-code (desenvolvida pela área de negócio)."""
    return natureza in NATUREZAS_COM_FERRAMENTA or (natureza == "desenvolvida" and quem == "area")


#: Ajustes pós-teste, D6: módulo, extensão e painel não são plataforma de ninguém, e o ativo
#: ainda sem natureza também não é oferecido.
NATUREZAS_QUE_NAO_SAO_PLATAFORMA = frozenset({"modulo", "extensao", "dados"})
NATUREZAS_DE_PLATAFORMA_PRIMEIRO = ("componente", "produto_mercado")


def pode_ser_plataforma(natureza: str | None) -> bool:
    return natureza is not None and natureza not in NATUREZAS_QUE_NAO_SAO_PLATAFORMA


def em_ordem_de_plataforma[T](itens: Iterable[T], natureza: Callable[[T], str | None]) -> list[T]:
    """Componentes técnicos e produtos de mercado primeiro; a ordem de dentro fica."""
    lista = list(itens)
    primeiro = [i for i in lista if natureza(i) in NATUREZAS_DE_PLATAFORMA_PRIMEIRO]
    return primeiro + [i for i in lista if natureza(i) not in NATUREZAS_DE_PLATAFORMA_PRIMEIRO]


def gestao_fixa(natureza: str | None) -> str | None:
    """O componente técnico é sempre da TI. O módulo escolhe: decisão de 17/11/2026."""
    return "ti" if natureza == "componente" else None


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
            raise RegraViolada("Responda se ele é gerido como produto digital com sim ou não.")


#: Só a desenvolvida pela Aegea é perguntada (refinamento de campos, PR 4).
NATUREZAS_DE_PRODUTO = frozenset({"desenvolvida"})


def pede_produto_digital(natureza: str | None) -> bool:
    return natureza in NATUREZAS_DE_PRODUTO


def produto_vigente(gravado: Mapping[str, str]) -> dict[str, str]:
    """A resposta de produto como vale hoje, a partir do que foi gravado em qualquer época.

    O pedido e o registro gravados antes do refinamento têm só as três antigas; depois da
    0021, o registro tem as duas formas. Quem lê do banco passa por aqui antes de reclassificar.
    """
    if gravado.get("produto") in {"sim", "nao"}:
        return {"produto": gravado["produto"]}
    antigas = [gravado.get(k) for k in PERGUNTAS_DE_PRODUTO_ANTIGAS]
    if all(v in {"sim", "nao"} for v in antigas):
        return {"produto": "sim" if all(v == "sim" for v in antigas) else "nao"}
    return {}


def e_produto_digital(natureza: str | None, produto: Mapping[str, str]) -> bool:
    """A resposta nova, ou as três antigas todas "sim" (pedido gravado antes da mudança)."""
    if not pede_produto_digital(natureza):
        return False
    if "produto" in produto:
        return produto["produto"] == "sim"
    return all(produto.get(k) == "sim" for k in PERGUNTAS_DE_PRODUTO_ANTIGAS)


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
        return Classificacao(confirmar="se conversa com equipamentos de campo")
    if r.campo in CAMPO_DE_OPERACAO:
        return Classificacao(natureza="automacao_to", porque="conexão com equipamentos de campo")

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
            natureza="componente", porque="serve a outros sistemas ou à TI"
        )
    if r.uso == "d":
        return Classificacao(
            natureza="dados",
            porque="consulta e decisão · dados de outros sistemas",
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
            porque="dentro do sistema principal · mesmo fabricante",
        )
    if r.quem_dentro == "outro":
        return Classificacao(
            natureza="extensao",
            pai=r.pai,
            subtipo=SUBTIPO_POR_QUEM_DENTRO["outro"],
            porque="dentro do sistema principal · outro fornecedor",
        )
    if pai_e_desenvolvida:
        return Classificacao(
            natureza="desenvolvida",
            parte_de=r.pai,
            porque="parte de solução da Aegea",
        )
    return Classificacao(
        natureza="extensao",
        pai=r.pai,
        subtipo=SUBTIPO_POR_QUEM_DENTRO["aegea"],
        porque="customização da Aegea · produto de mercado",
    )


def _pelo_construtor(r: RespostasDoRegistro) -> Classificacao:
    nosso = r.quem in CONSTRUIDO_PELA_AEGEA
    livre = r.quem == "livre"
    if r.uso == "a":
        if nosso:
            return Classificacao(
                natureza="automacao", porque="execução automática · construído para a Aegea"
            )
        return Classificacao(
            natureza="produto_mercado",
            porque=(
                "automação pronta · software livre"
                if livre
                else "automação pronta · comprada"
            ),
        )
    if nosso:
        return Classificacao(
            natureza="desenvolvida",
            porque="uso por pessoas · construído para a Aegea",
        )
    return Classificacao(
        natureza="produto_mercado",
        porque=(
            "uso por pessoas · software livre de terceiros"
            if livre
            else "uso por pessoas · produto de fornecedor"
        ),
    )


#: O campo da escolha entre o tipo das respostas e o informado, nas recusas e nas faltas.
CAMPO_DA_NATUREZA_QUE_VALE = "natureza_que_vale"


def classificacao_informada(natureza: str, r: RespostasDoRegistro, *, rotulo: str) -> Classificacao:
    """Monta a classificação do tipo informado, com derivados coerentes (tipo declarado, escolha).

    Módulo e extensão usam o sistema principal das respostas; a extensão tira o subtipo de quem
    fez a parte. Os outros tipos ficam sem principal. Nada é adivinhado.

    Args:
        natureza: o código do tipo informado, que vale no lugar do das respostas.
        rotulo: o nome do tipo, para a frase da recusa.
    Raises:
        RegraViolada: o tipo precisa de algo que as respostas não dão, com o campo
            `natureza_que_vale`.
    """
    if natureza not in NATUREZAS_COM_PRINCIPAL:
        return Classificacao(natureza=natureza)
    if r.dentro != "sim" or not r.pai:
        raise RegraViolada(
            f"Para valer {rotulo}, responda que ele roda dentro de outro sistema e escolha o "
            "sistema principal.",
            campo=CAMPO_DA_NATUREZA_QUE_VALE,
        )
    if natureza == "modulo":
        return Classificacao(natureza=natureza, pai=r.pai)
    subtipo = SUBTIPO_POR_QUEM_DENTRO.get(r.quem_dentro or "")
    if subtipo is None:
        raise RegraViolada(
            f"Para valer {rotulo}, diga quem fez esta parte: outro fornecedor ou a Aegea.",
            campo=CAMPO_DA_NATUREZA_QUE_VALE,
        )
    return Classificacao(natureza=natureza, pai=r.pai, subtipo=subtipo)


#: As naturezas que rodam dentro de um sistema principal e se ligam a ele.
NATUREZAS_COM_PRINCIPAL = frozenset({"modulo", "extensao"})
#: O campo do sistema principal na reclassificação só pela natureza.
CAMPO_DO_PRINCIPAL = "principal_id"


def classificacao_da_natureza(
    natureza: str, *, principal: str | None, atual: Classificacao, quem_dentro: str | None
) -> Classificacao:
    """Monta a classificação da natureza escolhida sem a régua (reclassificar, concluir, só o tipo).

    Módulo e extensão ligam ao principal. O subtipo da extensão é o que o ativo já tinha, ou o de
    quem fez a parte, como a pessoa respondeu na régua; sem nenhum dos dois, fica sem subtipo.
    O "parte de" fica só enquanto o ativo continua Solução desenvolvida. Nada é adivinhado.

    Args:
        natureza: o código da natureza escolhida, já conferido no dicionário.
        principal: o id do sistema principal (o enviado ou o que o ativo já tem); nulo sem um.
            Só módulo e extensão o usam.
        atual: a classificação que o ativo tem hoje (natureza, principal, subtipo, parte de).
        quem_dentro: a resposta gravada de quem fez a parte que roda dentro de outro sistema.
    Raises:
        RegraViolada: módulo ou extensão sem principal, com o campo `principal_id`.
    """
    if natureza not in NATUREZAS_COM_PRINCIPAL:
        parte_de = atual.parte_de if natureza == atual.natureza == "desenvolvida" else None
        return Classificacao(natureza=natureza, parte_de=parte_de)
    if not principal:
        raise RegraViolada("Escolha o sistema principal.", campo=CAMPO_DO_PRINCIPAL)
    if natureza == "modulo":
        return Classificacao(natureza=natureza, pai=principal)
    subtipo = (
        atual.subtipo
        if atual.natureza == "extensao"
        else SUBTIPO_POR_QUEM_DENTRO.get(quem_dentro or "")
    )
    return Classificacao(natureza=natureza, pai=principal, subtipo=subtipo)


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
    if c.natureza in NATUREZAS_COM_PRINCIPAL or c.parte_de:
        return camada_do_pai
    if c.natureza == "componente":
        return {"b": "integ", "g": "infra", "c": "seg"}.get(uso or "")
    return {"a": "integ", "f": "front", "e": "app"}.get(uso or "")
