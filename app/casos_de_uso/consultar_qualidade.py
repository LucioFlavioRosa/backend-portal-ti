"""Divergências abertas e estado do selo de um ativo. A ficha lê daqui."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.banco.tabelas_acesso import Usuario
from app.banco.tabelas_ativos import (
    Ativo,
    Dependencia,
    DivergenciaResolvida,
    ExcecaoDeTecnologia,
    PedidoDeReclassificacao,
    SeloAprovacao,
    SeloQuebra,
    Tecnologia,
    Triagem,
)
from app.banco.tabelas_organizacao import Pessoa
from app.banco.tabelas_vocabulario import Criticidade, ModeloGestao, Profundidade, ToleranciaParada
from app.casos_de_uso import consultar_uso, consultar_varredura
from app.dominio.catalogo import nome_da_tecnologia
from app.dominio.divergencias import Divergencia, FatosDaFicha, abertas, divergencias
from app.dominio.identidade import UsuarioAtual
from app.dominio.politica import AlvoDaEdicao, pode_aprovar_selo, pode_decidir_reclassificacao
from app.dominio.relogio import Relogio, RelogioDoSistema
from app.dominio.selo import (
    FatoDatado,
    Quebra,
    avaliar,
    bloqueio,
    papel_do_aprovador,
)
from app.esquemas.catalogo import TecnologiaDaFicha
from app.esquemas.classificacao import PedidoDeReclassificacaoSaida
from app.esquemas.qualidade import (
    AprovadorSaida,
    DivergenciaSaida,
    OpcaoDeCorrecaoSaida,
    SeloSaida,
)

_SISTEMA = RelogioDoSistema()
SEM_CONTAR_COMO_LIGADA = "exemplo"


def pedido_pendente(sessao: Session, ativo_id: UUID) -> PedidoDeReclassificacao | None:
    return sessao.scalar(
        select(PedidoDeReclassificacao).where(
            PedidoDeReclassificacao.ativo_id == ativo_id,
            PedidoDeReclassificacao.situacao == "pendente",
        )
    )


def _nome_do_usuario(sessao: Session, id: UUID | None) -> str | None:
    u = sessao.get(Usuario, id) if id else None
    return u.nome if u else None


def saida_do_pedido(
    sessao: Session, p: PedidoDeReclassificacao, a: Ativo, usuario: UsuarioAtual
) -> PedidoDeReclassificacaoSaida:
    return PedidoDeReclassificacaoSaida(
        id=p.id,
        ativo_id=a.id,
        ativo_nome=a.nome,
        situacao=p.situacao,
        natureza=p.natureza,
        natureza_antes=a.natureza,
        modelo_gestao=p.modelo_gestao,
        gestao_antes=a.modelo_gestao,
        profundidade=p.profundidade,
        profundidade_antes=a.profundidade,
        justificativa=p.justificativa,
        divergencia_id=p.divergencia_id,
        pedido_por=_nome_do_usuario(sessao, p.pedido_por),
        pedido_em=p.pedido_em,
        decidido_por=_nome_do_usuario(sessao, p.decidido_por),
        decidido_em=p.decidido_em,
        motivo_da_decisao=p.motivo_da_decisao,
        pode_decidir=(
            p.situacao == "pendente"
            and pode_decidir_reclassificacao(usuario, a.torre_id)
            and p.pedido_por != usuario.id
        ),
        pedido_por_mim=p.pedido_por == usuario.id,
    )


def _sistemas_que_trocam_dados(sessao: Session, a: Ativo) -> int:
    linhas = sessao.execute(
        select(Dependencia.origem_id, Dependencia.destino_id, Dependencia.destino_externo).where(
            Dependencia.tipo == "dados",
            ~Dependencia.a_confirmar,
            or_(Dependencia.origem_id == a.id, Dependencia.destino_id == a.id),
        )
    )
    outros: set[UUID | str] = set()
    for origem, destino, externo in linhas:
        if externo:
            outros.add(externo)
        else:
            outros.add(destino if origem == a.id else origem)
    return len(outros)


def _abertas(
    sessao: Session,
    a: Ativo,
    triagem: Triagem | None,
    respostas: Mapping[str, str | None],
    hospedagens: Sequence[str],
) -> list[Divergencia]:
    criticidade = sessao.get(Criticidade, a.criticidade) if a.criticidade else None
    tolerancia = sessao.get(ToleranciaParada, a.tolerancia) if a.tolerancia else None
    o2 = respostas.get("o2")
    rotulos = (
        {g.codigo: g.rotulo for g in sessao.scalars(select(ModeloGestao))}
        if o2 and a.gestao_confirmada
        else {}
    )
    achadas = divergencias(
        FatosDaFicha(
            triagem=tuple(triagem.respostas) if triagem else (),
            criticidade=a.criticidade,
            faixa_da_criticidade=criticidade.faixa if criticidade else None,
            criticidade_origem=a.criticidade_origem,
            tolerancia=a.tolerancia,
            horas_da_tolerancia=tolerancia.horas if tolerancia else None,
            tolerancia_origem=a.tolerancia_origem,
            gestao=a.modelo_gestao,
            gestao_confirmada=a.gestao_confirmada,
            rotulos_de_gestao=rotulos,
            hospedagens=hospedagens,
            hospedagem_confirmada=a.hospedagem_confirmada,
            s1=respostas.get("s1"),
            s3=respostas.get("s3"),
            o2=o2,
            sistemas_que_trocam_dados=_sistemas_que_trocam_dados(sessao, a),
            varredura=consultar_varredura.conflitos(
                consultar_varredura.em_conflito(sessao, a.id),
                respostas,
                hospedagens,
                a.hospedagem_confirmada,
                consultar_varredura.assuntos_das_perguntas(sessao),
            ),
            situacao=a.situacao,
            rotulos_de_situacao=consultar_uso.rotulos_de_situacao(sessao),
            uso=consultar_uso.medicao(sessao, a.id),
            hoje=_SISTEMA.hoje(),
        )
    )
    if not achadas:
        return []
    resolvidas = {
        (d, assinatura)
        for d, assinatura in sessao.execute(
            select(DivergenciaResolvida.divergencia_id, DivergenciaResolvida.assinatura).where(
                DivergenciaResolvida.ativo_id == a.id
            )
        )
    }
    # §8.5: só o pedido aprovado resolve. Pendente, a divergência segue aberta e
    # aguardando a Arquitetura; recusado, ela continua aberta.
    resolvidas |= {
        (d, assinatura)
        for d, assinatura in sessao.execute(
            select(
                PedidoDeReclassificacao.divergencia_id,
                PedidoDeReclassificacao.divergencia_assinatura,
            ).where(
                PedidoDeReclassificacao.ativo_id == a.id,
                PedidoDeReclassificacao.situacao == "aprovado",
                PedidoDeReclassificacao.divergencia_id.is_not(None),
            )
        )
    }
    return abertas(achadas, resolvidas)


def divergencias_abertas(
    sessao: Session,
    a: Ativo,
    triagem: Triagem | None,
    respostas: Mapping[str, str | None],
    hospedagens: Sequence[str],
) -> list[DivergenciaSaida]:
    pedido = pedido_pendente(sessao, a.id)
    aguarda = (
        (pedido.divergencia_id, pedido.divergencia_assinatura)
        if pedido and pedido.divergencia_id
        else None
    )
    return [
        DivergenciaSaida(
            id=d.id,
            camada=d.camada,
            titulo=d.titulo,
            descricao=d.descricao,
            fontes=list(d.fontes),
            assinatura=d.assinatura,
            opcoes_de_correcao=[
                OpcaoDeCorrecaoSaida(id=o.id, tipo=o.tipo, rotulo=o.rotulo, patch=dict(o.patch))
                for o in d.opcoes
            ],
            aguardando_reclassificacao=aguarda == (d.id, d.assinatura),
        )
        for d in _abertas(sessao, a, triagem, respostas, hospedagens)
    ]


def _excecoes_mais_recentes(sessao: Session, a: Ativo) -> list[FatoDatado]:
    """Uma por tecnologia: renovada, a anterior não conta mais. Quem compara a data é o selo."""
    linhas = sessao.execute(
        select(ExcecaoDeTecnologia.valida_ate, Tecnologia)
        .join(Tecnologia, Tecnologia.id == ExcecaoDeTecnologia.tecnologia_id)
        .where(ExcecaoDeTecnologia.ativo_id == a.id, ExcecaoDeTecnologia.revogada_em.is_(None))
        .order_by(ExcecaoDeTecnologia.valida_ate)
    )
    ultima = {t.id: (ate, t) for ate, t in linhas}
    return [
        FatoDatado(nome_da_tecnologia(t.produto, t.versao, t.fabricante), ate)
        for ate, t in ultima.values()
    ]


def _sem_suporte(tecnologias: Sequence[TecnologiaDaFicha]) -> list[FatoDatado]:
    return [
        FatoDatado(t.nome, t.fim_suporte_estendido or t.fim_suporte_padrao)
        for t in tecnologias
        if t.situacao == "sem" and not t.excecao and t.origem != SEM_CONTAR_COMO_LIGADA
    ]


def selo_do_ativo(
    sessao: Session,
    a: Ativo,
    usuario: UsuarioAtual,
    *,
    alvo: AlvoDaEdicao,
    tecnico: Pessoa | None,
    negocio: Pessoa | None,
    na_fila: bool,
    reclassificacao_pendente: bool,
    abertas_agora: Sequence[DivergenciaSaida],
    tecnologias: Sequence[TecnologiaDaFicha],
    tecnologias_se_aplicam: bool,
    pendentes: int = 0,
    relogio: Relogio = _SISTEMA,
) -> SeloSaida:
    papel = papel_do_aprovador(a.modelo_gestao)
    responsavel = negocio if papel == "responsável de negócio" else tecnico
    aprovacao = sessao.scalars(
        select(SeloAprovacao)
        .where(SeloAprovacao.ativo_id == a.id)
        .order_by(SeloAprovacao.aprovado_em.desc())
        .limit(1)
    ).first()
    profundidade = aprovacao.profundidade if aprovacao else a.profundidade
    meses = sessao.get(Profundidade, profundidade).meses_do_selo if profundidade else None
    estado = avaliar(
        aprovacao.aprovado_em if aprovacao else None,
        meses or 0,
        relogio.hoje(),
        quebras=(
            [
                Quebra(q.motivo, q.ocorrida_em)
                for q in sessao.scalars(
                    select(SeloQuebra)
                    .where(SeloQuebra.ativo_id == a.id)
                    .order_by(SeloQuebra.ocorrida_em)
                )
            ]
            if aprovacao
            else ()
        ),
        titulos_das_divergencias=[d.titulo for d in abertas_agora],
        excecoes_vencidas=_excecoes_mais_recentes(sessao, a) if aprovacao else (),
        sem_suporte=_sem_suporte(tecnologias) if tecnologias_se_aplicam else (),
    )
    return SeloSaida(
        estado=estado.estado,
        motivos=list(estado.motivos),
        vence_em=estado.vence_em,
        dias_para_vencer=estado.dias_para_vencer,
        aprovado_por=sessao.get(Usuario, aprovacao.aprovado_por).nome if aprovacao else None,
        aprovado_em=aprovacao.aprovado_em if aprovacao else None,
        aprovador=AprovadorSaida(
            nome=responsavel.nome if responsavel else None,
            papel=papel,
            sem_acesso=bool(responsavel and not responsavel.usuario_id),
        ),
        meses_de_validade=meses,
        bloqueio=bloqueio(
            situacao=a.situacao,
            na_fila=na_fila,
            reclassificacao_pendente=reclassificacao_pendente,
            divergencias_abertas=len(abertas_agora),
            pendentes=pendentes,
        ),
        pode_aprovar=pode_aprovar_selo(usuario, alvo, a.modelo_gestao),
    )
