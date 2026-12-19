"""A edição do registro de um ativo que já existe: o modal em modo edição, numa transação só."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import partial
from typing import Literal
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.banco.autoria import marcar_autor_na_sessao
from app.banco.tabelas_ativos import Ativo, AtivoFuncao, Resposta
from app.banco.tabelas_organizacao import N2, LiderDaTorre
from app.casos_de_uso import ligacoes_por_resposta
from app.casos_de_uso.classificar_ativo import (
    aplicar_a_classificacao,
    classificacao_da_ficha,
    id_ou_nulo,
    natureza_em_uso,
    natureza_no_ativo,
    principal_atual,
    principal_da_regua,
    principal_respondido,
)
from app.casos_de_uso.conferir_faltas_do_registro import avisos_do_owner, conferir_blocos_da_ficha
from app.casos_de_uso.edicao_de_ativo import conferir_versao, quebrar_selo
from app.casos_de_uso.editar_paisagem import (
    ATIVO_DESCONTINUADO_NAO_VOLTA,
    CAMPOS_DE_CLASSIFICACAO,
    editar_paisagem,
    exigir_quem_edita_a_paisagem,
    reaplicar_e_montar,
    trocar_funcoes,
    trocar_hospedagem,
)
from app.casos_de_uso.ler_ficha import buscar_ativo, de_quem_herda, triagem_vigente
from app.casos_de_uso.manter_dependencias import gravar_dependencias
from app.casos_de_uso.natureza_que_vale import (
    SEM_ESCOLHA,
    EscolhaDaNatureza,
    anotar_a_escolha,
    escolha_da_natureza,
)
from app.casos_de_uso.registrar_ativo import (
    CAMPO_DA_REGUA,
    ClassificacaoCalculada,
    calcular_classificacao,
    classificacao_prevista,
    exigir_principal_em_uso,
    faltas_da_classificacao,
    gestao_escolhida,
    marcas_do_corpo,
)
from app.casos_de_uso.registrar_ativo_completo import ligacao_de_dados
from app.casos_de_uso.responder_ficha import gravar_resposta
from app.casos_de_uso.torre_dos_bps import ler_torre_dos_bps
from app.dominio.classificacao import (
    VALORES_DAS_RESPOSTAS,
    Classificacao,
    RespostasDoRegistro,
    conferir_produto,
    conferir_respostas,
    gestao_fixa,
    produto_vigente,
)
from app.dominio.dados_do_registro import (
    RegistroParaConferir,
    faltas_da_identificacao,
    faltas_do_registro,
    na_ordem_do_modal,
)
from app.dominio.erros import Falta, RegraViolada
from app.dominio.identidade import UsuarioAtual
from app.dominio.nao_sei import (
    GESTAO_NAO_SEI,
    codigo_do_campo,
    na_ordem_da_lista,
    sem_as_respondidas,
)
from app.dominio.profundidade import profundidade_da_triagem
from app.dominio.registro_completo import Pontas, conferir_opcao_do_registro
from app.dominio.varredura import ORIGEM as ORIGEM_DA_VARREDURA
from app.esquemas.ativos import (
    DependenciasEdicao,
    FaltaSaida,
    FaltasDoRegistro,
    Ficha,
    FuncoesEdicao,
    HospedagemEdicao,
    PaisagemEdicao,
    RegistroDeAtivo,
    RegistroEdicao,
    RespostaDoRegistro,
    RespostaEdicao,
)

NOME_SO_PARA_LEITURA = "O nome não muda por aqui: ele identifica o ativo e fica só para leitura."
DERIVADOS_SAEM_DAS_RESPOSTAS = (
    "O tipo, o sistema principal, a profundidade e a camada saem das respostas: mande a régua, "
    "a gestão e a triagem."
)
FORNECEDOR_FORA_DA_REGUA = "O fornecedor vai no campo fornecedor, fora da régua."
SEM_TRIAGEM = "Este ativo não tem triagem: responda as quatro perguntas."
#: O que o pedido manda para recalcular a classificação (régua, gestão, produto, triagem).
CAMPOS_DA_CLASSIFICACAO_NA_EDICAO = frozenset(
    {"respostas_do_registro", "produto", "modelo_gestao", "triagem"}
)
#: As chaves da régua gravada que voltam ao cálculo; produto e fornecedor ficam de fora.
CHAVES_DA_REGUA = frozenset(VALORES_DAS_RESPOSTAS) | {"pai"}
#: O que a marca "Não sei" esvazia no ativo (Q3: o "Não sei" substitui o valor). Fornecedor,
#: funções, empresa terceira e onde roda esvaziam em outro lugar.
LIMPA_NA_MARCA: dict[str, dict] = {
    "familia": {"familia": None},
    "natureza_declarada": {"natureza_declarada": None},
    "torre": {"torre_id": None, "lider_da_torre_id": None, "n2_id": None},
    "lider_da_torre": {"lider_da_torre_id": None},
    "n2": {"n2_id": None},
    "responsavel_tecnico": {"responsavel_tecnico_id": None},
    "bp": {"bp_n2_id": None, "bp_nao_se_aplica": False},
    "responsavel_negocio": {
        "responsavel_negocio_id": None,
        "responsavel_negocio_nao_se_aplica": False,
    },
    "criticidade": {"criticidade": None},
    "tolerancia": {"tolerancia": None},
    "acesso_canal": {"acesso_canal": None, "acesso_outro_canal": None},
}
PERGUNTA_DO_SUPORTE = "o2"


@dataclass(frozen=True)
class ClassificacaoDaEdicao:
    """A classificação que a edição recalcula (régua, gestão, produto, triagem, natureza).

    Args:
        depois: a natureza, o principal e o `quem` da régua depois da edição, mesmo quando
            outra falta impede gravar (as funções e a herança de onde roda seguem eles).
        calc: a classificação a gravar; nula quando há faltas.
        triagem: as quatro respostas da triagem que passam a valer; nula sem triagem.
        escolha: as duas naturezas, quando diferem, e a escolha.
        faltas: o que falta para recalcular, cada uma com o campo.
        se_valer_o_campo: o que falta se a pessoa escolher a natureza do campo, ainda sem
            escolha; só a pré-checagem mostra.
        pergunta_antes: a natureza do campo abriu a pergunta e ela segue sem resposta: as
            faltas dependem da escolha, então o envio pergunta antes de recusar qualquer uma.
    """

    depois: tuple[str | None, UUID | None, str | None]
    calc: ClassificacaoCalculada | None
    triagem: list[str] | None
    escolha: EscolhaDaNatureza
    faltas: list[Falta]
    se_valer_o_campo: list[Falta] = field(default_factory=list)
    pergunta_antes: bool = False

    @property
    def natureza(self) -> str | None:
        """Dá a natureza depois da edição (recalculada, escolhida, mantida)."""
        return self.depois[0]

    def exigir(self) -> None:
        """Recusa o envio que não pode gravar (faltas, pergunta, escolha, recusar).

        A divergência de tipo sem resposta recusa depois das faltas, como na etapa 2.

        Raises:
            RegraViolada: faltas, ou divergência sem `natureza_que_vale`.
        """
        if self.calc is None:
            raise RegraViolada.das_faltas(self.faltas)
        self.escolha.exigir()


@dataclass(frozen=True)
class PlanoDaEdicao:
    """O que a edição vai gravar, já conferido: os campos, as marcas e as faltas que sobram."""

    paisagem: dict
    marcas: frozenset[str]
    respostas: list[RespostaDoRegistro]
    faltas: list[Falta]
    #: Nula quando o pedido não manda régua, gestão, produto nem triagem.
    classificacao: ClassificacaoDaEdicao | None = None


def _recusar_o_que_a_edicao_nao_aceita(dados: RegistroEdicao) -> None:
    """Recusa o nome, os derivados da classificação e o status "desativado" (só leitura, D11).

    Raises:
        RegraViolada: campo que a edição não grava, com o campo e a frase que diz o caminho.
    """
    extras = set(dados.model_extra or ())
    if "nome" in extras:
        raise RegraViolada(NOME_SO_PARA_LEITURA, campo="nome")
    derivados = extras & CAMPOS_DE_CLASSIFICACAO
    if derivados:
        raise RegraViolada(DERIVADOS_SAEM_DAS_RESPOSTAS, campo=sorted(derivados)[0])
    if "fornecedor" in (dados.respostas_do_registro or {}):
        raise RegraViolada(FORNECEDOR_FORA_DA_REGUA, campo="fornecedor")
    if extras:
        raise RegraViolada(f"Campo desconhecido: {sorted(extras)[0]}.")
    if dados.situacao == "desativado":
        raise RegraViolada("Use a desativação para descontinuar um ativo.", campo="situacao")


def _campos_da_paisagem(dados: RegistroEdicao) -> dict:
    """Os campos enviados que a paisagem grava, como `PATCH /paisagem` os recebe."""
    enviados = dados.model_fields_set & set(PaisagemEdicao.model_fields) - {"versao"}
    return {c: getattr(dados, c) for c in enviados}


def _o2_do_pedido(dados: RegistroEdicao) -> RespostaDoRegistro | None:
    return next((r for r in dados.respostas_da_ficha if r.pergunta_id == PERGUNTA_DO_SUPORTE), None)


def _regua_depois(a: Ativo, dados: RegistroEdicao) -> dict:
    """A régua depois da edição: a enviada, inteira, ou a gravada sem produto e fornecedor."""
    if "respostas_do_registro" in dados.model_fields_set:
        return dict(dados.respostas_do_registro or {})
    return {k: v for k, v in (a.respostas_do_registro or {}).items() if k in CHAVES_DA_REGUA}


def _respostas_dadas(respostas: dict) -> dict:
    """Separa as respostas dadas da régua, para comparar (a em branco conta como não dada)."""
    return {k: v for k, v in respostas.items() if k in CHAVES_DA_REGUA and v}


def _principal_em_vigor(a: Ativo) -> str | None:
    """O principal que vale hoje: o ligado; o das respostas só no ativo ainda sem natureza."""
    if a.natureza is None:
        return principal_atual(a)
    ligado = a.pai_id or a.parte_de_id
    return str(ligado) if ligado else None


@dataclass(frozen=True)
class _PedidoDaClassificacao:
    """A régua, o produto, a gestão e a triagem que valem depois da edição (enviado ou gravado).

    Args:
        enviados: os campos da classificação que o pedido manda.
        triagem: nula sem triagem enviada nem gravada.
        declarada: a natureza do campo que muda a do ativo (`_declarada_em_jogo`).
    """

    enviados: frozenset[str]
    regua: dict
    produto: dict
    gestao: str | None
    triagem: list[str] | None
    declarada: str | None

    @property
    def com_regua(self) -> bool:
        """Diz se o pedido manda a régua (enviada, régua, respostas do registro)."""
        return "respostas_do_registro" in self.enviados


def _pedido_com_o_gravado(
    sessao: Session,
    a: Ativo,
    dados: RegistroEdicao,
    enviados: frozenset[str],
    declarada: str | None,
) -> _PedidoDaClassificacao:
    """Completa o que o pedido não manda com o gravado (régua, produto, gestão, triagem).

    Com a natureza do campo em jogo, a triagem nula é a que já vale: ela não é exigida (CA-447).
    """
    gravado = produto_vigente((a.respostas_do_registro or {}).get("produto") or {})
    triagem = dados.triagem if "triagem" in enviados else None
    if triagem is None and ("triagem" not in enviados or declarada is not None):
        triagem = _triagem_gravada(sessao, a)
    return _PedidoDaClassificacao(
        enviados=enviados,
        regua=_regua_depois(a, dados),
        produto=(dados.produto or {}) if "produto" in enviados else gravado,
        # Sem gestão gravada (ativo na fila), o pedido que não a muda a deixa em "Não sei".
        gestao=dados.modelo_gestao
        if "modelo_gestao" in enviados
        else a.modelo_gestao or GESTAO_NAO_SEI,
        triagem=triagem,
        declarada=declarada,
    )


def _triagem_gravada(sessao: Session, a: Ativo) -> list[str] | None:
    """Lê as respostas da triagem vigente (gravada, atual, triagem), ou nula sem ela."""
    vigente = triagem_vigente(sessao, a)
    return list(vigente.respostas) if vigente else None


def _declarada_em_jogo(sessao: Session, a: Ativo, dados: RegistroEdicao) -> str | None:
    """Acha a natureza do campo que muda a do ativo (declarada, tipo, campo vale).

    Returns:
        O código enviado em `natureza_declarada`, do dicionário e diferente da natureza atual;
        nulo quando o campo não muda a classificação.
    """
    if "natureza_declarada" not in dados.model_fields_set:
        return None
    codigo = natureza_em_uso(sessao, dados.natureza_declarada)
    return codigo if codigo != a.natureza else None


#: Qual natureza fica no lugar da das respostas: a do campo, a da ficha, ou nenhuma.
QualFica = Literal["campo", "ficha", "respostas"]


def _classificacao_da_declarada(
    a: Ativo, pedido: _PedidoDaClassificacao, r: RespostasDoRegistro
) -> Classificacao:
    """Monta a classificação da natureza do campo (principal, subtipo, parte de, declarada).

    O principal é o `pai` da régua enviada que diz que ele roda dentro de outro. Sem régua
    enviada, ou com ela dizendo que não roda dentro de outro, é o que o ativo já tem.

    Args:
        r: a régua que vale, já lida.
    Raises:
        RegraViolada: módulo ou extensão sem principal.
    """
    disse_dentro = pedido.com_regua and r.dentro == "sim"
    da_regua = principal_respondido(r) if disse_dentro else None
    return natureza_no_ativo(
        a,
        pedido.declarada,
        respostas=r,
        principal=str(da_regua) if da_regua else None,
        herda_o_principal=not disse_dentro,
    )


def _escolha_na_edicao(
    sessao: Session,
    a: Ativo,
    dados: RegistroEdicao,
    c: Classificacao,
    pedido: _PedidoDaClassificacao,
) -> tuple[EscolhaDaNatureza, QualFica]:
    """Diz se a natureza está em jogo e qual fica (escolha, informada, mantida).

    A régua enviada, ou a natureza do campo diferente da atual, põem a natureza em jogo. A
    informada é a do campo, quando ela está em jogo, ou a da ficha. Sem régua que dê uma
    natureza, vale a do campo, direto. Sem nada em jogo, fica a da ficha com o principal dela.
    """
    declarada = pedido.declarada
    if declarada is not None and c.natureza is None:
        return SEM_ESCOLHA, "campo"
    if declarada is None and not pedido.com_regua:
        return SEM_ESCOLHA, "ficha" if a.natureza is not None else "respostas"
    informada = declarada or a.natureza
    escolha = escolha_da_natureza(sessao, c.natureza, informada, dados.natureza_que_vale)
    if not escolha.vale_o_informado:
        # Vale a das respostas; sem régua enviada e com a mesma natureza, fica a da ficha.
        mesma = not pedido.com_regua and c.natureza == a.natureza
        return escolha, "ficha" if mesma else "respostas"
    return escolha, "ficha" if declarada is None else "campo"


def _natureza_do_campo(
    a: Ativo, pedido: _PedidoDaClassificacao, r: RespostasDoRegistro
) -> tuple[Classificacao, list[Falta]]:
    """Monta a natureza do campo e o que falta nela (principal, módulo, extensão, falta).

    Returns:
        A classificação do campo e nenhuma falta; sem o principal, só a natureza (que ainda
        decide a gestão e o produto que faltam) e a falta no campo da régua, onde ele é
        respondido.
    """
    try:
        return _classificacao_da_declarada(a, pedido, r), []
    except RegraViolada as erro:
        return Classificacao(natureza=pedido.declarada), [Falta(CAMPO_DA_REGUA, str(erro))]


@dataclass(frozen=True)
class _NaturezaQueFica:
    """A natureza que fica no lugar da das respostas e o que falta nela (campo, ficha, escolha).

    Args:
        escolhida: a classificação do campo ou da ficha; nula quando valem as respostas.
        faltas: o que falta na natureza do campo, quando é ela que fica.
        se_valer_o_campo: o que falta na natureza do campo, enquanto a pessoa não escolheu.
        pergunta_antes: o campo abriu a pergunta e ela segue sem resposta.
    """

    escolha: EscolhaDaNatureza
    qual: QualFica
    escolhida: Classificacao | None
    faltas: list[Falta]
    se_valer_o_campo: list[Falta]
    pergunta_antes: bool


def _natureza_que_fica(
    sessao: Session,
    a: Ativo,
    dados: RegistroEdicao,
    c: Classificacao,
    r: RespostasDoRegistro,
    pedido: _PedidoDaClassificacao,
) -> _NaturezaQueFica:
    """Decide a natureza que fica e monta a dela (campo, ficha, respostas, escolhida)."""
    escolha, qual = _escolha_na_edicao(sessao, a, dados, c, pedido)
    do_campo, falta = _natureza_do_campo(a, pedido, r) if pedido.declarada else (None, [])
    sem_resposta = escolha.a_escolher is not None and escolha.escolha is None
    escolhida = {"campo": lambda: do_campo, "ficha": lambda: classificacao_da_ficha(a)}.get(
        qual, lambda: None
    )()
    return _NaturezaQueFica(
        escolha,
        qual,
        escolhida,
        faltas=list(falta) if qual == "campo" else [],
        se_valer_o_campo=falta if sem_resposta else [],
        pergunta_antes=sem_resposta and pedido.declarada is not None,
    )


def _campos_que_mudam(sessao: Session, a: Ativo, dados: RegistroEdicao) -> frozenset[str]:
    """Separa os campos da classificação enviados com valor diferente do gravado (muda, reenvio).

    O enviado igual ao gravado conta como não enviado: reabrir o modal e salvar não recalcula
    nada. A régua e o produto são conferidos antes, para a chave ou o valor fora da lista não
    passarem por iguais. A régua compara só as respostas dadas; o produto, na forma de hoje; a
    gestão sem resposta gravada conta como "Não sei".

    Raises:
        RegraViolada: resposta da régua ou do produto fora da lista.
    """
    enviados = dados.model_fields_set & CAMPOS_DA_CLASSIFICACAO_NA_EDICAO
    if "respostas_do_registro" in enviados:
        conferir_respostas(dados.respostas_do_registro or {})
    if "produto" in enviados:
        conferir_produto(dados.produto or {})
    gravado = a.respostas_do_registro or {}
    iguais = {
        "respostas_do_registro": lambda: (
            _respostas_dadas(dados.respostas_do_registro or {}) == _respostas_dadas(gravado)
        ),
        "modelo_gestao": lambda: dados.modelo_gestao
        in {a.modelo_gestao, a.modelo_gestao or GESTAO_NAO_SEI},
        "produto": lambda: (
            produto_vigente(dados.produto or {}) == produto_vigente(gravado.get("produto") or {})
        ),
        "triagem": lambda: _triagem_gravada(sessao, a) == dados.triagem,
    }
    return frozenset(campo for campo in enviados if not iguais[campo]())


def _faltas_do_pedido(
    sessao: Session,
    pedido: _PedidoDaClassificacao,
    escolhida: Classificacao | None,
    natureza: str | None,
    sem_produto: bool,
) -> list[Falta]:
    """Lista o que falta para recalcular (régua, gestão, produto digital, triagem)."""
    faltas = faltas_da_classificacao(
        sessao,
        pedido.regua,
        pedido.produto,
        pedido.gestao,
        aceita_gestao_nao_sei=True,
        escolhida=escolhida,
        aceita_sem_produto=sem_produto,
    )
    if "modelo_gestao" in pedido.enviados and gestao_fixa(natureza):
        # A gestão fixa do componente não vale para o código enviado: fora da lista é falta.
        try:
            gestao_escolhida(sessao, pedido.gestao, aceita_nao_sei=True)
        except RegraViolada as erro:
            faltas.append(Falta("modelo_gestao", str(erro)))
    if pedido.triagem is None and pedido.declarada is not None:
        # CA-447: a natureza do campo não pede a triagem; sem ela, a profundidade fica.
        return faltas
    try:
        profundidade_da_triagem(pedido.triagem or [])
    except RegraViolada as erro:
        faltas.append(Falta("triagem", str(erro) if pedido.triagem else SEM_TRIAGEM))
    return faltas


def _classificacao_da_edicao(
    sessao: Session, a: Ativo, dados: RegistroEdicao, *, campo_vale: bool = True
) -> ClassificacaoDaEdicao | None:
    """Recalcula a classificação com a régua, a gestão, o produto, a triagem e o tipo do pedido.

    O que o pedido não manda vem do gravado. Com a natureza mantida (`_escolha_na_edicao`), o
    ativo fica com natureza, principal, subtipo, "parte de" e camada. Com a natureza do campo
    em jogo, a triagem não é exigida: sem ela, a profundidade fica.

    Args:
        campo_vale: a natureza do campo diferente da atual muda a classificação; falso, ela só
            é gravada no campo (a planilha, que não pergunta).
    Returns:
        Nula quando o pedido não manda nada da classificação.
    Raises:
        RegraViolada: resposta fora da lista, ou sistema principal escolhido desativado.
    """
    declarada = _declarada_em_jogo(sessao, a, dados) if campo_vale else None
    enviados = _campos_que_mudam(sessao, a, dados)
    if declarada is None and not enviados:
        return None
    pedido = _pedido_com_o_gravado(sessao, a, dados, enviados, declarada)
    c, r, pai_da_regua = classificacao_prevista(sessao, pedido.regua)
    fica = _natureza_que_fica(sessao, a, dados, c, r, pedido)
    escolhida = fica.escolhida
    vale = escolhida or c
    principal = id_ou_nulo(vale.pai or vale.parte_de) if vale.natureza else None
    depois = (vale.natureza, principal, pedido.regua.get("quem"))
    # O produto que já faltava não recusa: é pendência antiga, se a natureza não muda (CA-439).
    sem_produto = "produto" not in enviados and vale.natureza == a.natureza
    faltas = fica.faltas + _faltas_do_pedido(sessao, pedido, escolhida, vale.natureza, sem_produto)
    parcial = partial(
        ClassificacaoDaEdicao,
        depois,
        triagem=pedido.triagem,
        escolha=fica.escolha,
        se_valer_o_campo=fica.se_valer_o_campo,
        pergunta_antes=fica.pergunta_antes,
    )
    if faltas or fica.pergunta_antes:
        # A pergunta do campo sem resposta: o principal e o resto dependem da escolha.
        return parcial(calc=None, faltas=faltas)
    calc = calcular_classificacao(
        sessao,
        pedido.regua,
        pedido.produto,
        pedido.gestao,
        pedido.triagem,
        aceita_gestao_nao_sei=True,
        escolhida=escolhida,
        camada=a.camada_arquitetura if fica.qual == "ficha" else None,
        aceita_sem_produto=sem_produto,
    )
    exigir_principal_em_uso(calc.pai, _principal_em_vigor(a))
    if pedido.com_regua:
        # A régua fica como veio, mesmo valendo a natureza informada: o principal escolhido
        # agora nela também precisa estar em uso (o já respondido antes passa).
        respondido = principal_da_regua(a)
        exigir_principal_em_uso(pai_da_regua, str(respondido) if respondido else None)
    return parcial(calc=calc, faltas=[])


def _de_quem_herda_depois(
    sessao: Session, a: Ativo, classificacao: ClassificacaoDaEdicao | None
) -> Ativo | None:
    """Acha de quem o ativo herda onde roda depois da edição (principal, plataforma, herança).

    Com a classificação recalculada, a regra de `de_quem_herda` vale para a de depois, mesmo
    com faltas; sem ela, para a gravada.
    """
    return de_quem_herda(sessao, a, classificacao.depois if classificacao else None)


def _corpo_do_pedido(
    sessao: Session, a: Ativo, dados: RegistroEdicao, herda_de: Ativo | None
) -> RegistroDeAtivo:
    """O pedido na forma do registro novo, para conferir as marcas pela mesma função.

    Só o que o pedido traz conta como valor (exclusividade valor e marca). A herança de onde
    roda é a de depois da edição (`herda_de`).
    """
    enviados = dados.model_fields_set & set(RegistroDeAtivo.model_fields)
    campos = {c: getattr(dados, c) for c in enviados - {"respostas_do_registro"}}
    if _o2_do_pedido(dados) is None:
        # O suporte gravado vale para saber se a empresa terceira se aplica; sem complemento,
        # ele não conta como valor da empresa.
        gravada = sessao.get(Resposta, (a.id, PERGUNTA_DO_SUPORTE))
        if gravada is not None and gravada.valor and not gravada.nao_sei:
            campos["respostas_da_ficha"] = [
                RespostaDoRegistro(pergunta_id=PERGUNTA_DO_SUPORTE, valor=gravada.valor)
            ]
    return RegistroDeAtivo.model_construct(
        **campos,
        respostas_do_registro={"fornecedor": dados.fornecedor},
        ferramenta_id=herda_de.id if herda_de else None,
    )


def _respondidos_pelo_pedido(dados: RegistroEdicao, paisagem: dict) -> set[str]:
    """Os códigos do "Não sei" que o pedido responde com valor (a marca antiga sai)."""
    codigos = {codigo_do_campo(c) for c, v in paisagem.items() if v}
    o2 = _o2_do_pedido(dados)
    if dados.fornecedor and dados.fornecedor.strip():
        codigos.add("fornecedor")
    if dados.funcoes:
        codigos.add("funcoes")
    if set(dados.hospedagens) - {"confirmar"}:
        codigos.add("onde_roda")
    if o2 and (o2.complemento or "").strip():
        codigos.add("empresa_terceira")
    return {c for c in codigos if c}


def _natureza_depois(a: Ativo, classificacao: ClassificacaoDaEdicao | None) -> str | None:
    """A natureza do ativo depois da edição: a recalculada, ou a gravada."""
    return classificacao.natureza if classificacao else a.natureza


def _marcas_do_pedido(
    sessao: Session,
    a: Ativo,
    dados: RegistroEdicao,
    paisagem: dict,
    classificacao: ClassificacaoDaEdicao | None = None,
) -> frozenset[str]:
    """Confere e devolve as marcas que ficam gravadas depois da edição.

    O pedido que traz `campos_nao_sei` diz a lista inteira; sem ela, ficam as gravadas que o
    pedido não respondeu. A conferência é a do registro novo: `marcas_do_corpo`.

    Args:
        classificacao: a classificação recalculada pelo pedido; nula, vale a gravada.
    """
    if "campos_nao_sei" in dados.model_fields_set:
        pedidas = list(dados.campos_nao_sei)
    else:
        pedidas = sem_as_respondidas(
            a.campos_nao_sei or (), _respondidos_pelo_pedido(dados, paisagem)
        )
    herda_de = _de_quem_herda_depois(sessao, a, classificacao)
    corpo = _corpo_do_pedido(sessao, a, dados, herda_de).model_copy(
        update={"campos_nao_sei": pedidas}
    )
    return marcas_do_corpo(corpo, natureza=_natureza_depois(a, classificacao))


def _escolha_ou_nao_se_aplica(a: Ativo, p: dict, escolha: str, marca: str) -> tuple[object, bool]:
    """Dá a escolha e o "não se aplica" que valem depois da edição (um limpa o outro)."""
    valor = p[escolha] if escolha in p else getattr(a, escolha)
    nao_se_aplica = p[marca] if marca in p else getattr(a, marca)
    if p.get(escolha):
        nao_se_aplica = False
    if p.get(marca):
        valor = None
    return valor, bool(nao_se_aplica)


def _pessoa_tem(a: Ativo, p: dict, campo: str) -> bool:
    """Diz se o campo de pessoa fica com alguém, pelo id ou pelo nome informado."""
    escolhida, informado = f"{campo}_id", f"{campo}_informado"
    # O nome informado nulo não troca ninguém (como em `editar_paisagem`): só o id enviado troca.
    if p.get(informado):
        return True
    return bool(p[escolhida] if escolhida in p else getattr(a, escolhida))


def _suporte_depois(
    sessao: Session, a: Ativo, dados: RegistroEdicao, marcas: frozenset[str]
) -> tuple[str | None, str | None]:
    """A o2 e a empresa terceira como ficam depois da edição (suporte, complemento)."""
    pedida = _o2_do_pedido(dados)
    if pedida is not None:
        valor, complemento = (None if pedida.nao_sei else pedida.valor), pedida.complemento
    else:
        gravada = sessao.get(Resposta, (a.id, PERGUNTA_DO_SUPORTE))
        confirmada = (
            gravada is not None and not gravada.nao_sei and gravada.origem != ORIGEM_DA_VARREDURA
        )
        valor = gravada.valor if confirmada else None
        complemento = gravada.complemento if confirmada else None
    return valor or None, None if "empresa_terceira" in marcas else complemento


def _tem_funcoes(sessao: Session, a: Ativo, dados: RegistroEdicao, marcas: frozenset[str]) -> bool:
    if "funcoes" in marcas:
        return False
    if "funcoes" in dados.model_fields_set:
        return bool(dados.funcoes)
    return bool(sessao.scalar(select(exists().where(AtivoFuncao.ativo_id == a.id))))


def _onde_roda_depois(
    a: Ativo, dados: RegistroEdicao, marcas: frozenset[str], herda_de: Ativo | None
) -> bool:
    if "hospedagens" in dados.model_fields_set and "onde_roda" not in marcas:
        resposta = bool(set(dados.hospedagens) - {"confirmar"})
    else:
        resposta = a.hospedagem_confirmada and "onde_roda" not in marcas
    return resposta or herda_de is not None


def _faltas_da_edicao(  # noqa: PLR0913
    sessao: Session,
    a: Ativo,
    dados: RegistroEdicao,
    p: dict,
    marcas: frozenset[str],
    classificacao: ClassificacaoDaEdicao | None = None,
) -> list[Falta]:
    """Lista o que falta no registro do ativo depois da edição, pela regra do registro novo.

    Monta o `RegistroParaConferir` do ativo gravado com o pedido por cima e chama
    `faltas_do_registro`, a mesma regra do envio. As faltas da régua e da gestão enviadas são
    de `_classificacao_da_edicao`; aqui a gestão em "Não sei" (ativo na fila) não é falta.

    Args:
        classificacao: a classificação recalculada pelo pedido; nula, vale a gravada.
    """
    calc = classificacao.calc if classificacao else None

    def depois(campo: str) -> object:
        return p[campo] if campo in p else getattr(a, campo)

    torre = depois("torre_id")
    torre_dos_bps = ler_torre_dos_bps(sessao)
    bp, bp_nao_se_aplica = _escolha_ou_nao_se_aplica(a, p, "bp_n2_id", "bp_nao_se_aplica")
    # O BP de negócio gravado que não vale mais (torre que perdeu a marca) conta como sem resposta.
    bp = torre_dos_bps.bp_que_vale(bp)
    _, negocio_nao_se_aplica = _escolha_ou_nao_se_aplica(
        a, p, "responsavel_negocio_id", "responsavel_negocio_nao_se_aplica"
    )
    suporte, empresa = _suporte_depois(sessao, a, dados, marcas)
    fornecedor = (
        None
        if "fornecedor" in marcas
        else dados.fornecedor
        if "fornecedor" in dados.model_fields_set
        else (a.respostas_do_registro or {}).get("fornecedor")
    )
    descricao = str(depois("descricao") or "").strip()
    identificacao = faltas_da_identificacao(descricao, depois("situacao"))
    return identificacao + faltas_do_registro(
        RegistroParaConferir(
            familia=depois("familia"),
            natureza_declarada=depois("natureza_declarada"),
            fornecedor=fornecedor,
            torre_id=torre,
            lider_da_torre_id=depois("lider_da_torre_id"),
            torre_tem_lider=bool(torre)
            and bool(
                sessao.scalar(
                    select(exists().where(LiderDaTorre.torre_id == torre, LiderDaTorre.ativo))
                )
            ),
            n2_id=depois("n2_id"),
            torre_tem_n2=bool(torre)
            and bool(sessao.scalar(select(exists().where(N2.torre_id == torre)))),
            owner=_pessoa_tem(a, p, "owner"),
            tecnico=_pessoa_tem(a, p, "responsavel_tecnico"),
            bp_n2_id=bp,
            bp_nao_se_aplica=bp_nao_se_aplica,
            negocio=_pessoa_tem(a, p, "responsavel_negocio") and not negocio_nao_se_aplica,
            negocio_nao_se_aplica=negocio_nao_se_aplica,
            criticidade=depois("criticidade"),
            tolerancia=depois("tolerancia"),
            funcoes=_tem_funcoes(sessao, a, dados, marcas),
            pede_funcoes=_natureza_depois(a, classificacao) != "componente",
            # O ativo na fila já aparece como a classificar: a gestão dele não é falta aqui.
            gestao=(calc.gestao if calc else a.modelo_gestao) or GESTAO_NAO_SEI,
            acesso_canal=depois("acesso_canal"),
            onde_roda=_onde_roda_depois(
                a, dados, marcas, _de_quem_herda_depois(sessao, a, classificacao)
            ),
            suporte=suporte,
            empresa_terceira=empresa,
            nao_sei=marcas,
            torre_dos_bps=torre_dos_bps.e_a_torre(torre),
        )
    )


def planejar_a_edicao(
    sessao: Session,
    a: Ativo,
    dados: RegistroEdicao,
    autor: UsuarioAtual,
    *,
    campo_vale: bool = True,
) -> PlanoDaEdicao:
    """Confere o pedido de edição do registro sem gravar (marcas, faltas, permissão do Owner).

    O envio e a pré-checagem chamam esta função: as duas calculam as mesmas faltas, e o envio só
    recusa as que a edição cria (`_faltas_que_a_edicao_cria`).

    Args:
        a: o ativo, com a linha travada quando quem chama vai gravar.
        campo_vale: ver `_classificacao_da_edicao`.
    Returns:
        O plano: os campos da paisagem já com o que a marca "Não sei" esvazia, as marcas que
        ficam, as respostas do pedido, as faltas do registro depois da edição (com as da
        classificação enviada) e a classificação recalculada.
    Raises:
        NaoAutorizado: a pessoa não edita este ativo, ou troca o Owner sem ser superusuário.
        Conflito: versão desatualizada.
        RegraViolada: campo que a edição não grava, marca recusada, valor fora da lista.
    """
    paisagem = _campos_da_paisagem(dados)
    exigir_quem_edita_a_paisagem(sessao, a, PaisagemEdicao(versao=dados.versao, **paisagem), autor)
    _recusar_o_que_a_edicao_nao_aceita(dados)
    conferir_versao(a, dados.versao)
    if a.situacao == "desativado" and paisagem.get("situacao", a.situacao) != a.situacao:
        raise RegraViolada(ATIVO_DESCONTINUADO_NAO_VOLTA, campo="situacao")
    classificacao = _classificacao_da_edicao(sessao, a, dados, campo_vale=campo_vale)
    marcas = _marcas_do_pedido(sessao, a, dados, paisagem, classificacao)
    for codigo in marcas:
        paisagem |= LIMPA_NA_MARCA.get(codigo, {})
    faltas = _faltas_da_edicao(sessao, a, dados, paisagem, marcas, classificacao)
    if classificacao:
        faltas = na_ordem_do_modal([*classificacao.faltas, *faltas])
    return PlanoDaEdicao(
        paisagem=paisagem,
        marcas=marcas,
        respostas=list(dados.respostas_da_ficha),
        faltas=faltas,
        classificacao=classificacao,
    )


def _faltas_que_a_edicao_cria(sessao: Session, a: Ativo, faltas: list[Falta]) -> list[Falta]:
    """Separa as faltas que o pedido cria (esvaziar, apagar, tirar a resposta de um obrigatório).

    A falta que o ativo já tinha antes do pedido fica como pendência da ficha. É criada a do
    campo que estava respondido e o pedido deixa sem resposta, e a do obrigatório que passa a se
    aplicar pelo que o pedido muda (a empresa terceira do suporte terceirizado). A conta é por
    campo da API.

    Args:
        faltas: as faltas do registro depois da edição (`PlanoDaEdicao.faltas`).
    Returns:
        As faltas cujo campo não faltava antes do pedido, na ordem recebida.
    """
    if not faltas:
        return []
    sem_pedido = RegistroEdicao(versao=a.versao)
    marcas = _marcas_do_pedido(sessao, a, sem_pedido, {})
    antes = {f.campo for f in _faltas_da_edicao(sessao, a, sem_pedido, {}, marcas)}
    return [f for f in faltas if f.campo not in antes]


def conferir_faltas_da_edicao(
    sessao: Session, id: UUID, dados: RegistroEdicao, autor: UsuarioAtual
) -> FaltasDoRegistro:
    """Diz o que falta no registro do ativo depois da edição, sem gravar (pré-checagem, Revisão).

    Raises:
        NaoAutorizado: a pessoa não edita este ativo.
        NaoEncontrado: o ativo não existe.
        RegraViolada: marca recusada, ou campo que a edição não grava.
    """
    a = buscar_ativo(sessao, id)
    plano = planejar_a_edicao(sessao, a, dados, autor)
    owner_id = plano.paisagem["owner_id"] if "owner_id" in plano.paisagem else a.owner_id
    # Antes da escolha, a pré-checagem já diz o que a natureza do campo vai pedir.
    se_valer = plano.classificacao.se_valer_o_campo if plano.classificacao else []
    faltas = na_ordem_do_modal([*plano.faltas, *se_valer])
    return FaltasDoRegistro(
        faltas=[FaltaSaida(campo=f.campo, detalhe=f.detalhe) for f in faltas],
        avisos=avisos_do_owner(sessao, owner_id, dados.owner_informado),
        natureza_a_escolher=(
            plano.classificacao.escolha.a_escolher if plano.classificacao else None
        ),
    )


def _o_ativo(_sessao: Session, a: Ativo, _autor: UsuarioAtual) -> Ativo:
    """O passo final que só devolve o ativo: os derivados e a ficha ficam para o fim."""
    return a


def _gravar_fornecedor(
    sessao: Session, a: Ativo, dados: RegistroEdicao, marcas: frozenset[str], autor: UsuarioAtual
) -> None:
    """Troca o fornecedor das respostas do registro; a marca "Não sei" o tira."""
    if "fornecedor" not in dados.model_fields_set and "fornecedor" not in marcas:
        return
    novo = None if "fornecedor" in marcas else (dados.fornecedor or "").strip() or None
    antes = dict(a.respostas_do_registro or {})
    depois = {k: v for k, v in antes.items() if k != "fornecedor"}
    if novo:
        depois["fornecedor"] = novo
    if depois == antes:
        return
    a.respostas_do_registro = depois
    if antes.get("fornecedor"):
        quebrar_selo(sessao, a.id, ["Fornecedor alterado"], autor.id)
    sessao.flush()


def _respostas_a_gravar(
    sessao: Session, a: Ativo, plano: PlanoDaEdicao
) -> list[tuple[str, RespostaEdicao]]:
    """As respostas do pedido com a versão de cada uma; a empresa em "Não sei" sai da o2."""
    pedidas = {r.pergunta_id: r for r in plano.respostas}
    if "empresa_terceira" in plano.marcas and PERGUNTA_DO_SUPORTE not in pedidas:
        gravada = sessao.get(Resposta, (a.id, PERGUNTA_DO_SUPORTE))
        if gravada is not None and gravada.valor:
            pedidas[PERGUNTA_DO_SUPORTE] = RespostaDoRegistro(
                pergunta_id=PERGUNTA_DO_SUPORTE, valor=gravada.valor
            )
    saida = []
    for pergunta_id, r in sorted(pedidas.items()):
        gravada = sessao.get(Resposta, (a.id, pergunta_id))
        complemento = (
            None
            if (pergunta_id == PERGUNTA_DO_SUPORTE and "empresa_terceira" in plano.marcas)
            else r.complemento
        )
        saida.append(
            (
                pergunta_id,
                RespostaEdicao(
                    valor=r.valor,
                    nao_sei=r.nao_sei,
                    complemento=complemento,
                    versao=gravada.versao if gravada else 0,
                ),
            )
        )
    return saida


def _gravar_blocos(
    sessao: Session,
    a: Ativo,
    dados: RegistroEdicao,
    plano: PlanoDaEdicao,
    pontas: list[Pontas],
    autor: UsuarioAtual,
) -> None:
    """Grava cada bloco do registro pelo miolo da sua rota individual, dentro do savepoint."""
    if plano.paisagem:
        editar_paisagem(
            sessao,
            a.id,
            PaisagemEdicao(versao=a.versao, **plano.paisagem),
            autor,
            depois=_o_ativo,
        )
    _gravar_fornecedor(sessao, a, dados, plano.marcas, autor)
    # As marcas entram depois dos valores esvaziados: o banco recusa valor e marca juntos
    # nas colunas do ativo (0053). As funções e onde roda já contam com elas.
    a.campos_nao_sei = na_ordem_da_lista(plano.marcas)
    sessao.flush()
    if "funcoes" in dados.model_fields_set or "funcoes" in plano.marcas:
        funcoes = [] if "funcoes" in plano.marcas else list(dados.funcoes)
        trocar_funcoes(
            sessao,
            a,
            FuncoesEdicao(versao=a.versao, funcoes=funcoes, funcoes_confirmadas=True),
            autor,
            natureza=plano.classificacao.natureza if plano.classificacao else a.natureza,
        )
        a.funcoes_confirmadas = bool(funcoes)
    if "onde_roda" in plano.marcas or "hospedagens" in dados.model_fields_set:
        hospedagens = ["confirmar"] if "onde_roda" in plano.marcas else list(dados.hospedagens)
        if hospedagens:
            trocar_hospedagem(
                sessao,
                a,
                HospedagemEdicao(
                    versao=a.versao, hospedagens=hospedagens, hospedagem_confirmada=True
                ),
                autor,
            )
    for pergunta_id, resposta in _respostas_a_gravar(sessao, a, plano):
        valor = None if resposta.nao_sei else resposta.valor
        ligacoes_por_resposta.travar_antes_de_responder(sessao, pergunta_id, valor)
        gravar_resposta(sessao, a, pergunta_id, resposta, autor)
        conferir_opcao_do_registro(pergunta_id, valor)
    # Sem `ligacoes` no pedido, as ligações de dados ficam; só `sem_dados: true` as esvazia.
    if "ligacoes" in dados.model_fields_set or dados.sem_dados:
        ligacoes = [ligacao_de_dados(p, x) for p, x in zip(pontas, dados.ligacoes, strict=True)]
        # Só as integrações de dados: a infraestrutura e o que para junto ficam como estão.
        gravar_dependencias(
            sessao,
            a,
            DependenciasEdicao(
                versao=a.versao, substituir="dados", ligacoes=ligacoes, sem_dados=dados.sem_dados
            ),
            autor,
        )
    if plano.classificacao is not None:
        _gravar_a_classificacao(sessao, a, plano.classificacao, autor)


def _muda_a_classificacao(sessao: Session, a: Ativo, c: ClassificacaoDaEdicao) -> bool:
    """Diz se a classificação recalculada difere da gravada (tipo, gestão, respostas, triagem)."""
    calc = c.calc
    gravado = a.respostas_do_registro or {}
    return (
        (a.natureza, a.pai_id, a.subtipo_extensao, a.parte_de_id, a.produto_digital)
        != (calc.natureza, calc.pai_id, calc.subtipo, calc.parte_de_id, calc.produto_digital)
        or (a.modelo_gestao, a.camada_arquitetura) != (calc.gestao, calc.camada)
        or _respostas_dadas(gravado) != _respostas_dadas(calc.respostas)
        or produto_vigente(gravado.get("produto") or {}) != calc.respostas["produto"]
        or _triagem_gravada(sessao, a) != c.triagem
    )


def _gravar_a_classificacao(
    sessao: Session, a: Ativo, c: ClassificacaoDaEdicao, autor: UsuarioAtual
) -> None:
    """Grava a classificação recalculada, quando muda, e a escolha do tipo no histórico.

    Ativo na fila conclui a classificação; fora dela, é uma reclassificação, com o selo
    quebrado (`aplicar_a_classificacao`).
    """
    # A pergunta respondida vai ao histórico mesmo quando valem as respostas de antes: cada
    # envio aceito é uma escolha nova, porque o reenvio com a versão antiga é recusado.
    if _muda_a_classificacao(sessao, a, c):
        # A triagem que não muda fica a gravada, com quem a respondeu.
        nova = None if c.triagem == _triagem_gravada(sessao, a) else c.triagem
        aplicar_a_classificacao(sessao, a, c.calc, nova, autor)
    anotar_a_escolha(sessao, a, autor, c.escolha)


def editar_registro(
    sessao: Session,
    id: UUID,
    dados: RegistroEdicao,
    autor: UsuarioAtual,
    *,
    como_pendencia: bool = False,
) -> Ficha:
    """Grava a edição do registro do ativo numa transação e numa versão (modal, ficha, editar).

    Cada bloco grava pelo miolo da sua rota individual, e qualquer recusa desfaz tudo. O que já
    faltava no registro não recusa o pedido: segue como pendência da ficha. A falta que a edição
    cria recusa: o obrigatório respondido que fica sem resposta, ou o que passa a se aplicar
    pelo que o pedido muda (`_faltas_que_a_edicao_cria`). O "Não sei" substitui o valor: o
    antigo fica na trilha. A régua, a gestão, o produto e a triagem enviados recalculam a
    classificação. A natureza do campo (`natureza_declarada`) diferente da atual também: sem
    régua que dê uma natureza, ela vale direto; com o tipo das respostas diferente do
    informado (o do campo, ou o da ficha), vale o `natureza_que_vale`.

    Args:
        dados: só os campos enviados contam; `versao` é a do ativo e vale uma vez.
        como_pendencia: nem a falta que a edição cria recusa o pedido: fica como pendência da
            ficha (planilha de ativos, em que a célula esvaziada apaga o valor).
    Returns:
        A ficha, com a versão seguinte à que a pessoa viu.
    Raises:
        NaoAutorizado: a pessoa não edita este ativo, ou troca o Owner sem ser superusuário.
        Conflito: versão desatualizada.
        RegraViolada: campo que a edição não grava, marca recusada, valor fora da lista,
            falta que a edição cria (sem `como_pendencia`), falta da classificação enviada, ou
            divergência de tipo sem `natureza_que_vale` (com `natureza_a_escolher`).
    """
    a = buscar_ativo(sessao, id, trava=True)
    # A planilha não pergunta: a natureza do campo só é gravada no campo.
    plano = planejar_a_edicao(sessao, a, dados, autor, campo_vale=not como_pendencia)
    c = plano.classificacao
    if c is not None and c.pergunta_antes:
        c.escolha.exigir()
    if not como_pendencia:
        criadas = _faltas_que_a_edicao_cria(sessao, a, plano.faltas)
        if criadas:
            raise RegraViolada.das_faltas(criadas)
    if c is not None:
        c.exigir()
    pontas = conferir_blocos_da_ficha(a.id, dados)
    marcar_autor_na_sessao(sessao, autor.id)
    inicial = a.versao
    # O savepoint desfaz o que os blocos já gravaram quando um deles recusa.
    with sessao.begin_nested():
        _gravar_blocos(sessao, a, dados, plano, pontas, autor)
        a.versao = inicial + 1
        sessao.flush()
        return reaplicar_e_montar(sessao, a, autor)
