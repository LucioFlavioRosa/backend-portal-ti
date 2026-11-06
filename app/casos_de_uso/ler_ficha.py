"""A ficha inteira do ativo. Pendências e completude são calculadas a cada leitura."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.banco.tabelas_acesso import Usuario
from app.banco.tabelas_ativos import (
    Ativo,
    AtivoArea,
    AtivoAuditoria,
    AtivoEvento,
    AtivoFuncao,
    AtivoHospedagem,
    CamadaDaFicha,
    Triagem,
)
from app.banco.tabelas_organizacao import N2, Area, Pessoa
from app.banco.tabelas_vocabulario import Pergunta as PerguntaRegistro
from app.banco.tabelas_vocabulario import PerguntaDispensa, PerguntaVariante
from app.dominio.classificacao import classificar, respostas_do_json
from app.dominio.completude import (
    CAMPOS_DA_CAMADA_1,
    FALTA,
    PaisagemDoAtivo,
    completude,
    situacao_dos_campos,
)
from app.dominio.derivados import FonteDosDerivados, reaproveitar
from app.dominio.erros import NaoEncontrado
from app.dominio.identidade import UsuarioAtual
from app.dominio.perguntas import (
    ContextoDoAtivo,
    Dispensa,
    Pergunta,
    Variante,
    natureza_casa,
    obrigatorias,
    opcionais,
    quem_responde,
    resolver,
)
from app.dominio.politica import (
    AlvoDaEdicao,
    pode_definir_responsaveis,
    pode_editar_ficha,
)
from app.esquemas.ativos import (
    AreaDoAtivo,
    CamadaDaFichaSaida,
    CampoDaCamada1,
    ClassificacaoSaida,
    Ficha,
    ItemDoHistorico,
    PaisagemSaida,
    Pendencia,
    PerguntaDaFicha,
    PermissoesDaFicha,
    TriagemSaida,
)

TETO_DO_HISTORICO = 200


def catalogo_de_perguntas(sessao: Session) -> tuple[Pergunta, ...]:
    dispensas: dict[str, list[Dispensa]] = {}
    for d in sessao.scalars(select(PerguntaDispensa)):
        dispensas.setdefault(d.pergunta_id, []).append(Dispensa(d.por, d.codigo, d.motivo))
    variantes: dict[str, list[Variante]] = {}
    for v in sessao.scalars(select(PerguntaVariante)):
        variantes.setdefault(v.pergunta_id, []).append(Variante(v.por, v.codigo, v.texto, v.dica))
    return tuple(
        Pergunta(
            id=p.id,
            camada=p.camada,
            secao=p.secao,
            texto=p.texto,
            nivel=p.nivel,
            opcional_na_basica=p.opcional_na_basica,
            tipo_resposta=p.tipo_resposta,
            tipo_dependencia=p.tipo_dependencia,
            opcoes=tuple(p.opcoes) if p.opcoes else None,
            dica=p.dica,
            exemplo=p.exemplo,
            so_para_naturezas=tuple(p.so_para_naturezas or ()),
            ordem=p.ordem,
            dispensas=tuple(dispensas.get(p.id, ())),
            variantes=tuple(variantes.get(p.id, ())),
        )
        for p in sessao.scalars(select(PerguntaRegistro).order_by(PerguntaRegistro.ordem))
    )


def buscar_ativo(sessao: Session, id: UUID, *, trava: bool = False) -> Ativo:
    ativo = sessao.get(Ativo, id, with_for_update=trava)
    if ativo is None:
        raise NaoEncontrado("Registro não encontrado.")
    return ativo


def esta_na_fila(a: Ativo) -> bool:
    return (
        a.tipo == "sistema"
        and a.situacao != "desativado"
        and (not a.natureza or not a.modelo_gestao)
    )


def _motivo_da_fila(a: Ativo) -> str | None:
    if not esta_na_fila(a):
        return None
    if a.natureza:
        return "modelo de gestão a definir"
    confirmar = classificar(respostas_do_json(a.respostas_do_registro)).confirmar
    if not confirmar:
        return "sem natureza"
    sufixo = "" if confirmar.endswith("a confirmar") else " a confirmar"
    return f"sem natureza: {confirmar}{sufixo}"


def _pessoa(sessao: Session, id: UUID | None) -> Pessoa | None:
    return sessao.get(Pessoa, id) if id else None


def alvo_da_edicao(sessao: Session, a: Ativo) -> AlvoDaEdicao:
    tecnico = _pessoa(sessao, a.responsavel_tecnico_id)
    negocio = _pessoa(sessao, a.responsavel_negocio_id)
    return AlvoDaEdicao(
        torre_id=a.torre_id,
        usuario_tecnico=tecnico.usuario_id if tecnico else None,
        usuario_de_negocio=negocio.usuario_id if negocio else None,
    )


def montar_ficha(sessao: Session, a: Ativo, usuario: UsuarioAtual) -> Ficha:
    areas = list(
        sessao.execute(
            select(AtivoArea, Area.nome)
            .join(Area, Area.id == AtivoArea.area_id)
            .where(AtivoArea.ativo_id == a.id)
            .order_by(AtivoArea.principal.desc(), Area.nome)
        )
    )
    hospedagens = tuple(
        sessao.scalars(
            select(AtivoHospedagem.hospedagem)
            .where(AtivoHospedagem.ativo_id == a.id)
            .order_by(AtivoHospedagem.hospedagem)
        )
    )
    funcoes = list(
        sessao.scalars(
            select(AtivoFuncao.funcao_id)
            .where(AtivoFuncao.ativo_id == a.id)
            .order_by(AtivoFuncao.funcao_id)
        )
    )
    triagem = sessao.scalar(select(Triagem).where(Triagem.ativo_id == a.id, Triagem.vigente))
    owner = sessao.scalar(select(N2.owner).where(N2.id == a.n2_id)) if a.n2_id else None

    paisagem = PaisagemDoAtivo(
        natureza=a.natureza,
        gestao=a.modelo_gestao,
        descricao=a.descricao,
        responsavel_tecnico=str(a.responsavel_tecnico_id) if a.responsavel_tecnico_id else None,
        owner=owner,
        cmdb=a.cmdb_codigo,
        n2=a.n2_id,
        tem_area=bool(areas),
        situacao=a.situacao,
        funcoes_confirmadas=a.funcoes_confirmadas,
        tem_funcoes=bool(funcoes),
        hospedagem_confirmada=a.hospedagem_confirmada,
        hospedagens=hospedagens,
        responsavel_negocio=(str(a.responsavel_negocio_id) if a.responsavel_negocio_id else None),
        criticidade=a.criticidade,
        tolerancia=a.tolerancia,
        tipo=a.tipo,
    )
    ctx = ContextoDoAtivo(
        natureza=a.natureza,
        profundidade=a.profundidade,
        gestao=a.modelo_gestao,
        subtipo=a.subtipo_extensao,
        produto_digital=a.produto_digital,
    )
    catalogo = catalogo_de_perguntas(sessao)
    pedidas = obrigatorias(catalogo, ctx)
    ids_pedidas = {p.id for p in pedidas}
    ids_opcionais = {p.id for p in opcionais(catalogo, ctx)}

    fonte = FonteDosDerivados(
        triagem=tuple(triagem.respostas) if triagem else (),
        origens=tuple(triagem.origens) if triagem else (),
        gestao=a.modelo_gestao,
        quem=a.respostas_do_registro.get("quem"),
        hospedagens=hospedagens,
    )
    nomes_das_areas = tuple(nome for _, nome in areas)
    fornecedor = a.respostas_do_registro.get("fornecedor")

    def _pergunta(p: Pergunta) -> PerguntaDaFicha:
        r = reaproveitar(resolver(p, ctx), fonte, fornecedor=fornecedor, areas=nomes_das_areas)
        return PerguntaDaFicha(
            id=r.id,
            texto=r.texto,
            nivel=r.nivel,
            tipo_resposta=r.tipo_resposta,
            tipo_dependencia=r.tipo_dependencia,
            opcoes=list(r.opcoes) if r.opcoes else None,
            dica=r.dica,
            exemplo=r.exemplo,
            obrigatoria=p.id in ids_pedidas,
            opcional=p.id in ids_opcionais,
            motivo_da_dispensa=r.motivo_da_dispensa,
        )

    camadas = [
        CamadaDaFichaSaida(
            numero=c.numero,
            secao=c.secao,
            titulo=c.titulo,
            quem_responde=quem_responde(c.quem_responde, a.modelo_gestao),
            por_que=c.por_que,
            perguntas=[
                _pergunta(p) for p in catalogo if p.camada == c.numero and natureza_casa(p, ctx)
            ],
        )
        for c in sessao.scalars(select(CamadaDaFicha).order_by(CamadaDaFicha.numero))
    ]

    tecnico = _pessoa(sessao, a.responsavel_tecnico_id)
    negocio = _pessoa(sessao, a.responsavel_negocio_id)
    pai = sessao.get(Ativo, a.pai_id) if a.pai_id else None

    situacoes = situacao_dos_campos(paisagem)
    pendencias = [
        Pendencia(tipo="campo", chave=chave, texto=f"Falta: {CAMPOS_DA_CAMADA_1[chave][0]}")
        for chave, situacao in situacoes.items()
        if situacao == FALTA
    ]
    pendencias += [Pendencia(tipo="pergunta", chave=p.id, texto=p.texto) for p in pedidas]

    return Ficha(
        id=a.id,
        codigo=a.codigo,
        nome=a.nome,
        tipo=a.tipo,
        versao=a.versao,
        na_fila=esta_na_fila(a),
        motivo_da_fila=_motivo_da_fila(a),
        camada_arquitetura=a.camada_arquitetura,
        classificacao=ClassificacaoSaida(
            natureza=a.natureza,
            natureza_confirmada=a.natureza_confirmada,
            pai_id=a.pai_id,
            parte_de_id=a.parte_de_id,
            subtipo_extensao=a.subtipo_extensao,
            produto_digital=a.produto_digital,
            modelo_gestao=a.modelo_gestao,
            gestao_confirmada=a.gestao_confirmada,
            profundidade=a.profundidade,
            origem=a.classificacao_origem,
            respostas_do_registro=a.respostas_do_registro,
            pai_nome=pai.nome if pai else None,
        ),
        triagem=(
            TriagemSaida(
                respostas=triagem.respostas,
                origens=triagem.origens,
                profundidade=triagem.profundidade,
                respondida_em=triagem.respondida_em,
            )
            if triagem
            else None
        ),
        paisagem=PaisagemSaida(
            descricao=a.descricao,
            situacao=a.situacao,
            torre_id=a.torre_id,
            n2_id=a.n2_id,
            responsavel_tecnico_id=a.responsavel_tecnico_id,
            responsavel_negocio_id=a.responsavel_negocio_id,
            responsavel_tecnico_nome=tecnico.nome if tecnico else None,
            responsavel_negocio_nome=negocio.nome if negocio else None,
            cmdb_codigo=a.cmdb_codigo,
            criticidade=a.criticidade,
            criticidade_origem=a.criticidade_origem,
            tolerancia=a.tolerancia,
            tolerancia_origem=a.tolerancia_origem,
            areas=[
                AreaDoAtivo(id=vinculo.area_id, nome=nome, principal=vinculo.principal)
                for vinculo, nome in areas
            ],
            hospedagens=list(hospedagens),
            hospedagem_confirmada=a.hospedagem_confirmada,
            funcoes=funcoes,
            funcoes_confirmadas=a.funcoes_confirmadas,
        ),
        camada_1=[
            CampoDaCamada1(
                chave=chave,
                nome=CAMPOS_DA_CAMADA_1[chave][0],
                situacao=situacao,
                quem_responde=CAMPOS_DA_CAMADA_1[chave][1],
            )
            for chave, situacao in situacoes.items()
        ],
        camadas=camadas,
        pendencias=pendencias,
        completude=completude(paisagem, obrigatorias=ids_pedidas, respondidas=()),
        permissoes=PermissoesDaFicha(
            editar_ficha=pode_editar_ficha(usuario, alvo_da_edicao(sessao, a)),
            definir_responsaveis=pode_definir_responsaveis(usuario, a.torre_id),
        ),
    )


def ler(sessao: Session, id: UUID, usuario: UsuarioAtual) -> Ficha:
    return montar_ficha(sessao, buscar_ativo(sessao, id), usuario)


def historico(sessao: Session, id: UUID) -> list[ItemDoHistorico]:
    buscar_ativo(sessao, id)
    eventos = sessao.execute(
        select(AtivoEvento, Usuario.nome)
        .outerjoin(Usuario, Usuario.id == AtivoEvento.por)
        .where(AtivoEvento.ativo_id == id)
        .order_by(AtivoEvento.ocorrido_em.desc())
        .limit(TETO_DO_HISTORICO)
    )
    alteracoes = sessao.execute(
        select(AtivoAuditoria, Usuario.nome)
        .outerjoin(Usuario, Usuario.id == AtivoAuditoria.usuario_id)
        .where(AtivoAuditoria.ativo_id == id)
        .order_by(AtivoAuditoria.ocorrido_em.desc())
        .limit(TETO_DO_HISTORICO)
    )
    itens = [
        ItemDoHistorico(tipo=e.tipo, texto=e.texto, por=nome, ocorrido_em=e.ocorrido_em)
        for e, nome in eventos
    ] + [
        ItemDoHistorico(
            tipo="alteracao",
            texto=f"{x.tabela}: {x.campo}",
            campo=x.campo,
            valor_anterior=x.valor_anterior,
            valor_novo=x.valor_novo,
            por=nome,
            ocorrido_em=x.ocorrido_em,
        )
        for x, nome in alteracoes
    ]
    return sorted(itens, key=lambda i: i.ocorrido_em, reverse=True)[:TETO_DO_HISTORICO]
