"""A edição do registro de um ativo que já existe: o modal em modo edição, numa transação só."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.banco.autoria import marcar_autor_na_sessao
from app.banco.tabelas_ativos import Ativo, AtivoFuncao, Resposta
from app.banco.tabelas_organizacao import N2, LiderDaTorre
from app.casos_de_uso import ligacoes_por_resposta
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
from app.casos_de_uso.ler_ficha import buscar_ativo, de_quem_herda
from app.casos_de_uso.manter_dependencias import gravar_dependencias
from app.casos_de_uso.registrar_ativo import marcas_do_corpo
from app.casos_de_uso.registrar_ativo_completo import ligacao_de_dados
from app.casos_de_uso.responder_ficha import gravar_resposta
from app.casos_de_uso.torre_dos_bps import ler_torre_dos_bps
from app.dominio.dados_do_registro import (
    RegistroParaConferir,
    faltas_da_identificacao,
    faltas_do_registro,
)
from app.dominio.erros import Falta, RegraViolada
from app.dominio.identidade import UsuarioAtual
from app.dominio.nao_sei import (
    GESTAO_NAO_SEI,
    codigo_do_campo,
    na_ordem_da_lista,
    sem_as_respondidas,
)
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
CLASSIFICACAO_SO_PELA_RECLASSIFICACAO = "A classificação muda pela reclassificação."
#: Os campos da régua e da gestão que o corpo do registro novo tem e a edição não aceita.
CAMPOS_DA_REGUA_NA_EDICAO = CAMPOS_DE_CLASSIFICACAO | {"respostas_do_registro", "produto"}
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
class PlanoDaEdicao:
    """O que a edição vai gravar, já conferido: os campos, as marcas e as faltas que sobram."""

    paisagem: dict
    marcas: frozenset[str]
    respostas: list[RespostaDoRegistro]
    faltas: list[Falta]


def _recusar_o_que_a_edicao_nao_aceita(dados: RegistroEdicao) -> None:
    """Recusa o nome, a classificação e o status "desativado" (só leitura, reclassificar, D11).

    Raises:
        RegraViolada: campo que a edição não grava, com o campo e a frase que diz o caminho.
    """
    extras = set(dados.model_extra or ())
    if "nome" in extras:
        raise RegraViolada(NOME_SO_PARA_LEITURA, campo="nome")
    da_regua = extras & CAMPOS_DA_REGUA_NA_EDICAO
    if da_regua:
        raise RegraViolada(CLASSIFICACAO_SO_PELA_RECLASSIFICACAO, campo=sorted(da_regua)[0])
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


def _plataforma_ligada(sessao: Session, a: Ativo) -> UUID | None:
    pai = de_quem_herda(sessao, a)
    return pai.id if pai else None


def _corpo_do_pedido(sessao: Session, a: Ativo, dados: RegistroEdicao) -> RegistroDeAtivo:
    """O pedido na forma do registro novo, para conferir as marcas pela mesma função.

    Só o que o pedido traz conta como valor (exclusividade valor e marca). A herança de onde
    roda vem do ativo gravado.
    """
    campos = {
        c: getattr(dados, c) for c in dados.model_fields_set & set(RegistroDeAtivo.model_fields)
    }
    dentro = (a.respostas_do_registro or {}).get("dentro")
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
        respostas_do_registro={"fornecedor": dados.fornecedor, "dentro": dentro},
        ferramenta_id=_plataforma_ligada(sessao, a),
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


def _marcas_do_pedido(
    sessao: Session, a: Ativo, dados: RegistroEdicao, paisagem: dict
) -> frozenset[str]:
    """Confere e devolve as marcas que ficam gravadas depois da edição.

    O pedido que traz `campos_nao_sei` diz a lista inteira; sem ela, ficam as gravadas que o
    pedido não respondeu. A conferência é a do registro novo: `marcas_do_corpo`.
    """
    if "campos_nao_sei" in dados.model_fields_set:
        pedidas = list(dados.campos_nao_sei)
    else:
        pedidas = sem_as_respondidas(
            a.campos_nao_sei or (), _respondidos_pelo_pedido(dados, paisagem)
        )
    corpo = _corpo_do_pedido(sessao, a, dados).model_copy(update={"campos_nao_sei": pedidas})
    return marcas_do_corpo(corpo, natureza=a.natureza)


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
    sessao: Session, a: Ativo, dados: RegistroEdicao, marcas: frozenset[str]
) -> bool:
    if "hospedagens" in dados.model_fields_set and "onde_roda" not in marcas:
        resposta = bool(set(dados.hospedagens) - {"confirmar"})
    else:
        resposta = a.hospedagem_confirmada and "onde_roda" not in marcas
    return resposta or _plataforma_ligada(sessao, a) is not None


def _faltas_da_edicao(
    sessao: Session, a: Ativo, dados: RegistroEdicao, p: dict, marcas: frozenset[str]
) -> list[Falta]:
    """Lista o que falta no registro do ativo depois da edição, pela regra do registro novo.

    Monta o `RegistroParaConferir` do ativo gravado com o pedido por cima e chama
    `faltas_do_registro`, a mesma regra do envio. A régua e a gestão ficam de fora: são só
    leitura na edição, e a fila e a reclassificação cuidam delas.
    """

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
            pede_funcoes=a.natureza != "componente",
            # A gestão é só leitura: o ativo na fila já aparece como a classificar, e a
            # falta dela não é desta edição.
            gestao=a.modelo_gestao or GESTAO_NAO_SEI,
            acesso_canal=depois("acesso_canal"),
            onde_roda=_onde_roda_depois(sessao, a, dados, marcas),
            suporte=suporte,
            empresa_terceira=empresa,
            nao_sei=marcas,
            torre_dos_bps=torre_dos_bps.e_a_torre(torre),
        )
    )


def planejar_a_edicao(
    sessao: Session, a: Ativo, dados: RegistroEdicao, autor: UsuarioAtual
) -> PlanoDaEdicao:
    """Confere o pedido de edição do registro sem gravar (marcas, faltas, permissão do Owner).

    O envio e a pré-checagem chamam esta função: as duas calculam as mesmas faltas, e o envio só
    recusa as que a edição cria (`_faltas_que_a_edicao_cria`).

    Args:
        a: o ativo, com a linha travada quando quem chama vai gravar.
    Returns:
        O plano: os campos da paisagem já com o que a marca "Não sei" esvazia, as marcas que
        ficam, as respostas do pedido e as faltas do registro depois da edição.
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
    marcas = _marcas_do_pedido(sessao, a, dados, paisagem)
    for codigo in marcas:
        paisagem |= LIMPA_NA_MARCA.get(codigo, {})
    faltas = _faltas_da_edicao(sessao, a, dados, paisagem, marcas)
    return PlanoDaEdicao(
        paisagem=paisagem, marcas=marcas, respostas=list(dados.respostas_da_ficha), faltas=faltas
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
    return FaltasDoRegistro(
        faltas=[FaltaSaida(campo=f.campo, detalhe=f.detalhe) for f in plano.faltas],
        avisos=avisos_do_owner(sessao, owner_id, dados.owner_informado),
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
    antigo fica na trilha.

    Args:
        dados: só os campos enviados contam; `versao` é a do ativo e vale uma vez.
        como_pendencia: nem a falta que a edição cria recusa o pedido: fica como pendência da
            ficha (planilha de ativos, em que a célula esvaziada apaga o valor).
    Returns:
        A ficha, com a versão seguinte à que a pessoa viu.
    Raises:
        NaoAutorizado: a pessoa não edita este ativo, ou troca o Owner sem ser superusuário.
        Conflito: versão desatualizada.
        RegraViolada: campo que a edição não grava, marca recusada, valor fora da lista, ou
            falta que a edição cria (sem `como_pendencia`).
    """
    a = buscar_ativo(sessao, id, trava=True)
    plano = planejar_a_edicao(sessao, a, dados, autor)
    if not como_pendencia:
        criadas = _faltas_que_a_edicao_cria(sessao, a, plano.faltas)
        if criadas:
            raise RegraViolada.das_faltas(criadas)
    pontas = conferir_blocos_da_ficha(a.id, dados)
    marcar_autor_na_sessao(sessao, autor.id)
    inicial = a.versao
    # O savepoint desfaz o que os blocos já gravaram quando um deles recusa.
    with sessao.begin_nested():
        _gravar_blocos(sessao, a, dados, plano, pontas, autor)
        a.versao = inicial + 1
        sessao.flush()
        return reaplicar_e_montar(sessao, a, autor)
