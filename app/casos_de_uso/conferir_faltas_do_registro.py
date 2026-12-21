"""A pré-checagem do registro: o que falta para enviar, pela mesma regra do envio, sem gravar."""

from __future__ import annotations

from collections.abc import Callable
from uuid import UUID, uuid4

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.banco.tabelas_organizacao import N2, LiderDaTorre, Pessoa
from app.casos_de_uso import achar_ou_cadastrar_pessoa
from app.casos_de_uso.edicao_de_ativo import conferir_funcoes
from app.casos_de_uso.editar_paisagem import (
    CAMPO_DA_PESSOA,
    LISTA_OU_NOME,
    RESPONSAVEL_INFORMADO,
    conferir_bp,
    conferir_pessoa_escolhida,
)
from app.casos_de_uso.natureza_que_vale import escolha_da_natureza, natureza_declarada_que_vale
from app.casos_de_uso.registrar_ativo import (
    classificacao_prevista,
    conferir_onde_roda_do_registro,
    conferir_owner_de_quem_registra,
    contexto_do_registro_novo,
    escolha_no_registro_novo,
    exigir_pode_registrar,
    faltas_da_classificacao,
    herda_onde_roda,
    marcas_do_corpo,
    suporte_do_corpo,
)
from app.casos_de_uso.responder_ficha import conferir_resposta
from app.casos_de_uso.torre_dos_bps import ler_torre_dos_bps
from app.dominio.classificacao import gestao_fixa
from app.dominio.dados_do_registro import (
    RegistroParaConferir,
    faltas_do_registro,
    na_ordem_do_modal,
)
from app.dominio.derivados import FonteDosDerivados
from app.dominio.erros import Falta, NaoAutorizado, NaoEncontrado, RegraViolada
from app.dominio.identidade import UsuarioAtual
from app.dominio.perguntas import ContextoDoAtivo
from app.dominio.politica import OWNER_SEM_EMAIL, e_superusuario, owner_sem_quem_edite
from app.dominio.registro_completo import (
    Pontas,
    conferir_corpo,
    conferir_opcao_do_registro,
    pontas_da_ligacao,
)
from app.esquemas.ativos import (
    FaltaSaida,
    FaltasDoRegistro,
    RegistroDeAtivo,
    RespostaDoRegistro,
)
from app.esquemas.organizacao import PessoaNova


def _existe(sessao: Session, condicao) -> bool:  # noqa: ANN001
    return sessao.scalar(select(exists().where(condicao))) or False


def conferir_blocos_da_ficha(ativo_id: UUID, dados: RegistroDeAtivo) -> list[Pontas]:
    """Confere os blocos da ficha do registro antes de gravar (respostas, integrações, ligações).

    Args:
        ativo_id: o id que o ativo novo vai receber; as pontas das ligações apontam para ele.
        dados: o corpo do registro; só `respostas_da_ficha`, `ligacoes` e `sem_dados` contam.
    Returns:
        As pontas de cada ligação, na ordem do corpo.
    Raises:
        RegraViolada: pergunta repetida ou fora do registro, integrações demais, "não troca
            dados" com integração, ou ligação com ativo do inventário sem sentido.
    """
    conferir_corpo(
        perguntas=[r.pergunta_id for r in dados.respostas_da_ficha],
        total_de_ligacoes=len(dados.ligacoes),
        sem_dados=dados.sem_dados,
    )
    return [
        pontas_da_ligacao(
            ativo_id,
            sentido=x.sentido,
            destino_id=x.destino_id,
            destino_externo=x.destino_externo,
        )
        for x in dados.ligacoes
    ]


def _falta_de(conferir: Callable[[], object]) -> list[Falta]:
    """Roda uma conferência e devolve a recusa dela como falta (coletar, sem parar)."""
    try:
        conferir()
    except RegraViolada as erro:
        return [Falta(campo=erro.campo, detalhe=str(erro))]
    return []


def _conferir_responsavel(sessao: Session, dados: RegistroDeAtivo, campo_do_id: str) -> None:
    """Confere o responsável do corpo como a paisagem confere, sem cadastrar ninguém.

    A pessoa digitada (nome, e-mail opcional) passa: o envio a acha ou cadastra. Vale para o
    técnico, o de negócio e o Owner.

    Raises:
        RegraViolada: id e nome juntos, pessoa que não existe, ou nome repetido sem e-mail.
    """
    campo = CAMPO_DA_PESSOA[campo_do_id]
    pessoa_id = getattr(dados, campo_do_id)
    informada = getattr(dados, RESPONSAVEL_INFORMADO[campo_do_id])
    if pessoa_id is not None and informada is not None:
        raise RegraViolada(LISTA_OU_NOME, campo=campo)
    if informada is not None:
        achar_ou_cadastrar_pessoa.achar(sessao, informada, campo)
    elif pessoa_id is not None:
        conferir_pessoa_escolhida(sessao, pessoa_id, campo)


def avisos_do_owner(
    sessao: Session, owner_id: UUID | None, informada: PessoaNova | None
) -> list[FaltaSaida]:
    """Avisa, sem bloquear, que o Owner fica sem e-mail e só o superusuário edita (pendência).

    Args:
        owner_id: a pessoa escolhida; nula quando não há ou quando o Owner vem digitado.
        informada: o Owner digitado; sem e-mail, ele entra no cadastro assim.
    Returns:
        Um aviso do campo `owner`, ou nada quando a pessoa tem e-mail ou conta ligada.
    """
    if informada is not None:
        sem_quem_edite = not informada.email
    else:
        pessoa = sessao.get(Pessoa, owner_id) if owner_id else None
        sem_quem_edite = pessoa is not None and owner_sem_quem_edite(
            tem_owner=True, email=pessoa.email, usuario_id=pessoa.usuario_id
        )
    return [FaltaSaida(campo="owner", detalhe=OWNER_SEM_EMAIL)] if sem_quem_edite else []


def _falta_da_resposta(  # noqa: PLR0913
    sessao: Session,
    r: RespostaDoRegistro,
    ctx: ContextoDoAtivo,
    fonte: FonteDosDerivados,
    autor: UsuarioAtual,
    *,
    acesso_como_falta: bool,
) -> list[Falta]:
    """Confere uma resposta da ficha do corpo como o envio a grava e devolve a recusa como falta.

    A falta leva o id da pergunta no campo.

    Args:
        acesso_como_falta: ver `faltas_das_respostas_da_ficha`.
    """
    try:
        conferir_resposta(
            sessao,
            r.pergunta_id,
            ctx,
            fonte,
            autor,
            valor=r.valor,
            nao_sei=r.nao_sei,
            complemento=r.complemento,
        )
        conferir_opcao_do_registro(r.pergunta_id, None if r.nao_sei else r.valor)
    except RegraViolada as erro:
        return [Falta(campo=r.pergunta_id, detalhe=str(erro))]
    except (NaoAutorizado, NaoEncontrado) as erro:
        if not acesso_como_falta:
            raise
        return [Falta(campo=r.pergunta_id, detalhe=erro.publica(externo=autor.externo))]
    return []


def faltas_das_respostas_da_ficha(
    sessao: Session,
    dados: RegistroDeAtivo,
    autor: UsuarioAtual,
    *,
    como_pendencia: bool,
    acesso_como_falta: bool,
) -> list[Falta]:
    """Lista as respostas da ficha do corpo que o envio recusaria (pergunta, opção, dispensa).

    Confere cada uma contra o contexto previsto do ativo novo, pelas mesmas regras de gravar a
    resposta. Sem o contexto, outra regra do corpo já recusa o envio, e é ela que falta.

    Args:
        como_pendencia: o registro pela planilha, que não pergunta qual natureza vale.
        acesso_como_falta: a pergunta restrita e a que não existe viram falta, com a frase do
            403 e do 404 (pré-checagem). Sem isso, a recusa sobe antes de qualquer falta
            (envio, CA-208).
    Returns:
        Uma falta por resposta recusada, com o id da pergunta no campo.
    Raises:
        NaoAutorizado: pergunta restrita, sem `acesso_como_falta`.
        NaoEncontrado: pergunta que não existe no catálogo, sem `acesso_como_falta`.
    """
    if not dados.respostas_da_ficha:
        return []
    try:
        ctx, fonte = contexto_do_registro_novo(sessao, dados, como_pendencia=como_pendencia)
    except RegraViolada:
        return []
    return [
        falta
        for r in dados.respostas_da_ficha
        for falta in _falta_da_resposta(
            sessao, r, ctx, fonte, autor, acesso_como_falta=acesso_como_falta
        )
    ]


def faltas_dos_valores(
    sessao: Session,
    dados: RegistroDeAtivo,
    autor: UsuarioAtual,
    *,
    como_pendencia: bool = False,
    acesso_como_falta: bool = False,
) -> list[Falta]:
    """Lista os valores do corpo que o envio recusaria (pessoas, BP, funções, onde roda, ficha).

    Só o que veio errado: o que não veio é falta do registro, que `faltas_do_corpo` soma.

    Args:
        como_pendencia: o registro pela planilha, que não pergunta qual natureza vale.
        acesso_como_falta: ver `faltas_das_respostas_da_ficha`.
    Raises:
        NaoAutorizado, NaoEncontrado: ver `faltas_das_respostas_da_ficha`.
    """
    faltas = _falta_de(lambda: conferir_owner_de_quem_registra(sessao, dados, autor))
    for campo_do_id in RESPONSAVEL_INFORMADO:
        faltas += _falta_de(lambda c=campo_do_id: _conferir_responsavel(sessao, dados, c))
    if dados.bp_n2_id is not None:
        faltas += _falta_de(lambda: conferir_bp(sessao, dados.bp_n2_id))
    faltas += _falta_de(lambda: conferir_funcoes(sessao, dados.funcoes, exige_uma=False))
    faltas += _falta_de(lambda: conferir_onde_roda_do_registro(sessao, set(dados.hospedagens)))
    faltas += faltas_das_respostas_da_ficha(
        sessao, dados, autor, como_pendencia=como_pendencia, acesso_como_falta=acesso_como_falta
    )
    return faltas


def faltas_do_corpo(
    sessao: Session, dados: RegistroDeAtivo, autor: UsuarioAtual, *, acesso_como_falta: bool = False
) -> list[Falta]:
    """Lista todas as faltas do corpo do registro, sem gravar (faltas, obrigatórios, Revisão).

    O envio (`registrar_completo`) e a pré-checagem chamam esta função antes de qualquer
    escrita: as duas dão as mesmas faltas para o mesmo corpo. Quem tem o perfil Owner é o
    Owner do ativo novo, e por isso o Owner nunca falta para ele.

    Args:
        acesso_como_falta: a pré-checagem lista como falta a resposta de pergunta restrita ou
            que não existe; o envio a recusa com 403 ou 404 (ver `faltas_das_respostas_da_ficha`).
    Returns:
        As faltas na ordem do modal, uma por campo; vazia quando o envio passa.
    Raises:
        RegraViolada: blocos da ficha inválidos, marca "Não sei" recusada, ou resposta da
            régua fora da lista.
        NaoAutorizado: pergunta restrita, sem `acesso_como_falta`.
        NaoEncontrado: pergunta que não existe no catálogo, sem `acesso_como_falta`.
    """
    conferir_blocos_da_ficha(uuid4(), dados)
    c, r, _pai = classificacao_prevista(sessao, dados.respostas_do_registro)
    escolha = escolha_da_natureza(
        sessao, c.natureza, dados.natureza_declarada, dados.natureza_que_vale
    )
    da_escolha: list[Falta] = []
    try:
        escolhida = natureza_declarada_que_vale(escolha, r)
    except RegraViolada as erro:
        escolhida, da_escolha = None, [Falta(campo=erro.campo, detalhe=str(erro))]
    c = escolhida or c
    nao_sei = marcas_do_corpo(dados, natureza=c.natureza, escolhida=escolhida)
    suporte = suporte_do_corpo(dados)
    torre = dados.torre_id
    do_modal = faltas_do_registro(
        RegistroParaConferir(
            familia=dados.familia,
            natureza_declarada=dados.natureza_declarada,
            fornecedor=dados.respostas_do_registro.get("fornecedor"),
            torre_id=torre,
            lider_da_torre_id=dados.lider_da_torre_id,
            torre_tem_lider=_existe(sessao, (LiderDaTorre.torre_id == torre) & LiderDaTorre.ativo),
            n2_id=dados.n2_id,
            torre_tem_n2=_existe(sessao, N2.torre_id == torre),
            owner=bool(dados.owner_id or dados.owner_informado or not e_superusuario(autor)),
            tecnico=bool(dados.responsavel_tecnico_id or dados.responsavel_tecnico_informado),
            bp_n2_id=dados.bp_n2_id,
            bp_nao_se_aplica=dados.bp_nao_se_aplica,
            negocio=bool(dados.responsavel_negocio_id or dados.responsavel_negocio_informado),
            negocio_nao_se_aplica=dados.responsavel_negocio_nao_se_aplica,
            criticidade=dados.criticidade,
            tolerancia=dados.tolerancia,
            funcoes=bool(dados.funcoes),
            pede_funcoes=c.natureza != "componente",
            gestao=gestao_fixa(c.natureza) or dados.modelo_gestao,
            acesso_canal=dados.acesso_canal,
            onde_roda=bool(dados.hospedagens) or herda_onde_roda(dados, escolhida),
            suporte=None if suporte is None or suporte.nao_sei else suporte.valor,
            empresa_terceira=suporte.complemento if suporte else None,
            nao_sei=nao_sei,
            torre_dos_bps=ler_torre_dos_bps(sessao).e_a_torre(torre),
        )
    )
    da_classificacao = faltas_da_classificacao(
        sessao,
        dados.respostas_do_registro,
        dados.produto,
        dados.modelo_gestao,
        aceita_gestao_nao_sei=True,
        escolhida=escolhida,
    )
    dos_valores = faltas_dos_valores(sessao, dados, autor, acesso_como_falta=acesso_como_falta)
    return na_ordem_do_modal([*da_classificacao, *da_escolha, *do_modal, *dos_valores])


def conferir_faltas(
    sessao: Session, dados: RegistroDeAtivo, autor: UsuarioAtual
) -> FaltasDoRegistro:
    """Diz o que falta para enviar o registro, sem gravar (pré-checagem, Revisão, faltas).

    Raises:
        NaoAutorizado: a pessoa não registra ativo novo.
        RegraViolada: blocos da ficha inválidos, marca "Não sei" recusada, ou resposta da
            régua fora da lista.
    """
    exigir_pode_registrar(autor)
    return FaltasDoRegistro(
        faltas=[
            FaltaSaida(campo=f.campo, detalhe=f.detalhe)
            for f in faltas_do_corpo(sessao, dados, autor, acesso_como_falta=True)
        ],
        avisos=avisos_do_owner(sessao, dados.owner_id, dados.owner_informado),
        natureza_a_escolher=escolha_no_registro_novo(sessao, dados).a_escolher,
    )
