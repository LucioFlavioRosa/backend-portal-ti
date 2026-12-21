"""A ficha inteira do ativo. Pendências e completude são calculadas a cada leitura."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from uuid import UUID

from sqlalchemy import exists, or_, select
from sqlalchemy.orm import Session

from app.armazenamento import blob
from app.banco.tabelas_acesso import Usuario
from app.banco.tabelas_ativos import (
    Ativo,
    AtivoAuditoria,
    AtivoEvento,
    AtivoFuncao,
    AtivoHospedagem,
    CamadaDaFicha,
    Dependencia,
    DocumentacaoVersao,
    Evidencia,
    Resposta,
    Triagem,
)
from app.banco.tabelas_organizacao import N2, LiderDaTorre, Pessoa, Torre
from app.banco.tabelas_vocabulario import Pergunta as PerguntaRegistro
from app.banco.tabelas_vocabulario import PerguntaDispensa, PerguntaVariante
from app.casos_de_uso import (
    consultar_catalogo,
    consultar_detalhes_da_varredura,
    consultar_identificadores,
    consultar_qualidade,
    consultar_uso,
    consultar_varredura,
)
from app.casos_de_uso.consultar_dependencias import dependencias_do_ativo
from app.casos_de_uso.torre_dos_bps import ler_torre_dos_bps
from app.configuracao import obter_configuracao
from app.dominio.classificacao import falta_saber, respostas_do_json
from app.dominio.completude import (
    CAMPOS_DA_CAMADA_1,
    FALTA,
    NAO_SEI,
    NAO_SEI_NO_CAMPO,
    PaisagemDoAtivo,
    campos_em_falta,
    completude,
    nome_do_campo,
    respondidas_da_ficha,
    situacao_dos_campos,
)
from app.dominio.dependencias import SEM_DADOS, SEM_IMPACTO, SEM_INFRA, Marcas, resumos
from app.dominio.derivados import FonteDosDerivados, RespostaGravada, reaproveitar
from app.dominio.documentacao import PERGUNTA_DA_DOCUMENTACAO
from app.dominio.erros import NaoAutorizado, NaoEncontrado, RegraViolada
from app.dominio.identidade import UsuarioAtual
from app.dominio.inventario import SITUACAO_FINAL
from app.dominio.links import sem_credenciais
from app.dominio.nome_de_pessoa import parece_varias_pessoas
from app.dominio.perguntas import (
    FERRAMENTA_DA_AUTOMACAO,
    ContextoDoAtivo,
    Dispensa,
    Pergunta,
    Variante,
    herdadas,
    herdam_se_vazias,
    le_o_respondido,
    natureza_casa,
    obrigatorias,
    opcionais,
    pode_ver,
    quem_responde,
    resolver,
)
from app.dominio.politica import (
    OWNER_SEM_EMAIL,
    AlvoDaEdicao,
    e_owner_do_ativo,
    exigir_edicao_da_ficha,
    owner_sem_quem_edite,
    pode_editar_ficha,
)
from app.dominio.relogio import RelogioDoSistema
from app.dominio.torre_dos_bps import TorreDosBps
from app.dominio.varredura import ORIGEM as ORIGEM_DA_VARREDURA
from app.dominio.varredura import PENDENCIA as PENDENCIA_DA_VARREDURA
from app.esquemas.ativos import (
    AtivoLigado,
    CamadaDaFichaSaida,
    CampoDaCamada1,
    ClassificacaoSaida,
    DocumentacaoDoAtivo,
    EvidenciaSaida,
    Ficha,
    ItemDoHistorico,
    PaisagemSaida,
    Pendencia,
    PerguntaDaFicha,
    PermissoesDaFicha,
    TriagemSaida,
    VersaoDaDocumentacao,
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
            destino=p.destino,
            restrita_a=tuple(p.restrita_a or ()),
            aceita_evidencia=p.aceita_evidencia,
            rotulo_do_complemento=p.rotulo_do_complemento,
        )
        for p in sessao.scalars(select(PerguntaRegistro).order_by(PerguntaRegistro.ordem))
    )


def papel_de(usuario: UsuarioAtual) -> str | None:
    return usuario.papel.codigo if usuario.papel else None


def buscar_ativo(sessao: Session, id: UUID, *, trava: bool = False) -> Ativo:
    # Com a trava, relê a linha: um objeto já carregado na sessão viria com os valores de antes.
    ativo = sessao.get(Ativo, id, with_for_update=trava, populate_existing=trava)
    if ativo is None:
        raise NaoEncontrado("Registro não encontrado.")
    return ativo


def documentacao_do_ativo(sessao: Session, ativo_id: UUID) -> DocumentacaoDoAtivo:
    """Lê as versões da documentação do ativo (i10, manual, link, arquivo, versões anteriores).

    O link sai sem usuário nem senha embutidos; o gravado fica como está.

    Returns:
        A versão de número mais alto como atual, e as outras da mais nova à mais velha.
    """
    linhas = sessao.execute(
        select(DocumentacaoVersao, Evidencia.nome, Usuario.nome)
        .outerjoin(Evidencia, Evidencia.id == DocumentacaoVersao.evidencia_id)
        .outerjoin(Usuario, Usuario.id == DocumentacaoVersao.enviada_por)
        .where(DocumentacaoVersao.ativo_id == ativo_id)
        .order_by(DocumentacaoVersao.numero.desc())
    ).all()
    versoes = [
        VersaoDaDocumentacao(
            numero=v.numero,
            tipo=v.tipo,
            url=sem_credenciais(v.url),
            evidencia_id=v.evidencia_id,
            nome=nome_do_arquivo,
            enviada_por=quem,
            enviada_em=v.enviada_em,
        )
        for v, nome_do_arquivo, quem in linhas
    ]
    return DocumentacaoDoAtivo(atual=versoes[0] if versoes else None, anteriores=versoes[1:])


#: O começo do texto da pendência, pelo estado do campo; a pergunta em "Não sei" usa o mesmo.
_PREFIXO_DA_PENDENCIA = {FALTA: "Falta", NAO_SEI_NO_CAMPO: NAO_SEI}
#: As chaves da Camada 1 que a API chama de outro jeito; as demais têm o mesmo nome.
_CAMPO_DA_API_DA_CHAVE = {
    "o_que_faz": "descricao",
    "cmdb": "cmdb_codigo",
    "acesso_suporte": "acesso_suporte_url",
    "tecnologias": "tecnologias_texto",
}


def campo_da_api_da_pendencia(chave: str) -> str:
    """Dá o campo da API de uma pendência de campo (campo, passo, abrir o campo certo)."""
    return _CAMPO_DA_API_DA_CHAVE.get(chave, chave)


def esta_na_fila(a: Ativo) -> bool:
    return (
        a.tipo == "sistema"
        and a.situacao != "desativado"
        and (not a.natureza or not a.modelo_gestao)
    )


def motivo_da_fila(a: Ativo) -> str | None:
    if not esta_na_fila(a):
        return None
    if a.natureza:
        return "modelo de gestão a definir"
    return falta_saber(respostas_do_json(a.respostas_do_registro)) or "sem natureza"


def dados_do_registro_na_completude(  # noqa: PLR0913
    a: Ativo,
    *,
    torre_tem_lider: bool,
    suporte: str | None,
    empresa_terceira: str | None,
    torre_dos_bps: TorreDosBps,
) -> dict:
    """Monta os dados do modal de registro que a completude confere (família, owner, BP, canal).

    Args:
        torre_tem_lider: a torre do ativo tem algum líder cadastrado.
        suporte: a resposta da o2 (quem dá suporte).
        empresa_terceira: o complemento da o2.
        torre_dos_bps: a marca de agora; o BP de negócio que ela não sustenta conta como sem
            resposta.
    Returns:
        Os campos de `PaisagemDoAtivo` que vêm desses dados.
    """
    return {
        "familia": a.familia,
        "fornecedor": (a.respostas_do_registro or {}).get("fornecedor"),
        "torre": a.torre_id,
        "lider_da_torre": str(a.lider_da_torre_id) if a.lider_da_torre_id else None,
        "torre_tem_lider": torre_tem_lider,
        "owner_do_registro": str(a.owner_id) if a.owner_id else None,
        "bp": torre_dos_bps.bp_que_vale(a.bp_n2_id),
        "bp_nao_se_aplica": a.bp_nao_se_aplica,
        "responsavel_negocio_nao_se_aplica": a.responsavel_negocio_nao_se_aplica,
        "acesso_canal": a.acesso_canal,
        "suporte": suporte,
        "empresa_terceira": empresa_terceira,
        "nao_sei": frozenset(a.campos_nao_sei or ()),
        "torre_dos_bps": torre_dos_bps.e_a_torre(a.torre_id),
    }


def _torre_tem_lider(sessao: Session, torre_id: str | None) -> bool:
    if torre_id is None:
        return False
    em_vigor = exists().where(LiderDaTorre.torre_id == torre_id, LiderDaTorre.ativo)
    return bool(sessao.scalar(select(em_vigor)))


def campos_com_varios_nomes(**nomes: str | None) -> list[str]:
    """Lista os campos de pessoa cujo nome parece de várias pessoas (aviso, C.3, vários nomes).

    Args:
        nomes: o nome gravado em cada campo de pessoa, pelo código do campo.
    Returns:
        Os códigos dos campos a avisar, na ordem recebida.
    """
    return [campo for campo, nome in nomes.items() if parece_varias_pessoas(nome)]


def _dados_do_registro(sessao: Session, a: Ativo, torre_dos_bps: TorreDosBps) -> dict:
    """Os dados do protótipo HTML na paisagem, com o nome de quem é escolhido (owner, líder, BP).

    O BP de negócio sai só enquanto vale (item da torre marcada): o
    valor gravado que deixou de valer volta como sem resposta.
    """
    lider = sessao.get(LiderDaTorre, a.lider_da_torre_id) if a.lider_da_torre_id else None
    owner = _pessoa(sessao, a.owner_id)
    bp_id = torre_dos_bps.bp_que_vale(a.bp_n2_id)
    bp = sessao.get(N2, bp_id) if bp_id else None
    return {
        "familia": a.familia,
        "natureza_declarada": a.natureza_declarada,
        "lider_da_torre_id": a.lider_da_torre_id,
        "lider_da_torre_nome": lider.nome_atual if lider else None,
        "owner_id": a.owner_id,
        "owner_nome": owner.nome if owner else None,
        "bp_n2_id": bp_id,
        "bp_nome": bp.nome if bp else None,
        "bp_nao_se_aplica": a.bp_nao_se_aplica,
        "responsavel_negocio_nao_se_aplica": a.responsavel_negocio_nao_se_aplica,
        "acesso_canal": a.acesso_canal,
        "acesso_outro_canal": a.acesso_outro_canal,
        "tecnologias_texto": a.tecnologias_texto,
    }


def _descontinuado_em(sessao: Session, a: Ativo) -> datetime | None:
    """A data vem do evento do histórico: a situação não guarda desde quando."""
    if a.situacao != "desativado":
        return None
    return sessao.scalar(
        select(AtivoEvento.ocorrido_em)
        .where(AtivoEvento.ativo_id == a.id, AtivoEvento.tipo == "desativado")
        .order_by(AtivoEvento.ocorrido_em.desc())
        .limit(1)
    )


def _valor(r: Resposta | None) -> str | None:
    """Resposta limpa guarda valor vazio: para quem lê, é pergunta sem resposta."""
    return (r.valor or None) if r else None


def _nome_de(pessoa: Pessoa | None) -> str | None:
    """Dá o nome da pessoa, ou nulo sem pessoa (responsável, Owner, aviso)."""
    return pessoa.nome if pessoa else None


def _pessoa(sessao: Session, id: UUID | None) -> Pessoa | None:
    return sessao.get(Pessoa, id) if id else None


def _aviso_do_owner_sem_email(owner: Pessoa | None) -> list[Pendencia]:
    """A pendência da ficha quando o Owner não tem e-mail nem conta e só o superusuário edita.

    Args:
        owner: a pessoa do campo Owner; nula sem Owner (a falta do campo é outra pendência).
    Returns:
        Uma pendência `aviso` do campo `owner`, ou nada.
    """
    sem_quem_edite = owner is not None and owner_sem_quem_edite(
        tem_owner=True, email=owner.email, usuario_id=owner.usuario_id
    )
    if not sem_quem_edite:
        return []
    return [Pendencia(tipo="aviso", chave="owner_sem_email", texto=OWNER_SEM_EMAIL, campo="owner")]


def alvo_do_autor(sessao: Session, a: Ativo, autor: UsuarioAtual) -> AlvoDaEdicao:
    """Monta o alvo da permissão para quem pede e liga o Owner à conta no primeiro casamento.

    A pessoa do Owner sem conta ligada e com o e-mail de login de `autor` passa a ficar ligada
    a ele (`pessoa.usuario_id`): depois disso só essa conta é o Owner, e trocar o e-mail da
    conta não leva o direito. Conta já ligada a outra pessoa não casa pelo e-mail.

    Args:
        autor: a conta que pede; só ela pode ser ligada.
    """
    owner = _pessoa(sessao, a.owner_id)
    alvo = alvo_da_edicao(sessao, a)
    if owner is None or owner.usuario_id is not None or not e_owner_do_ativo(autor, alvo):
        return alvo
    if sessao.scalar(select(Pessoa.id).where(Pessoa.usuario_id == autor.id)) is not None:
        return replace(alvo, email_owner=None)
    owner.usuario_id = autor.id
    sessao.flush()
    return replace(alvo, usuario_owner=autor.id)


def travar_para_editar(sessao: Session, id: UUID, autor: UsuarioAtual) -> Ativo:
    """Trava o ativo e confere que o autor pode editá-lo (permissão, bloqueio, edição da ficha).

    A trava vem antes da permissão: a troca do Owner não passa entre conferir e gravar.

    Raises:
        NaoEncontrado: o ativo não existe.
        NaoAutorizado: o autor não é superusuário nem o Owner do ativo.
    """
    a = buscar_ativo(sessao, id, trava=True)
    exigir_edicao_da_ficha(autor, alvo_do_autor(sessao, a, autor))
    return a


def alvo_da_edicao(sessao: Session, a: Ativo) -> AlvoDaEdicao:
    """Monta o ativo para a permissão (alvo, conta e e-mail do Owner, edição, selo)."""
    owner = _pessoa(sessao, a.owner_id)
    return AlvoDaEdicao(
        torre_id=a.torre_id,
        descontinuado=a.situacao == SITUACAO_FINAL,
        usuario_owner=owner.usuario_id if owner else None,
        email_owner=owner.email if owner else None,
    )


#: A ligação que a ferramenta (a `a3`) cria entre o ativo e a plataforma em que ele roda.
FONTE_DA_FERRAMENTA = f"resposta:{FERRAMENTA_DA_AUTOMACAO.id}"
#: A ferramenta escolhida no registro (refinamento de campos, PR 4): liga do mesmo jeito.
FONTE_DA_FERRAMENTA_DO_REGISTRO = "registro:ferramenta"
FONTES_DA_FERRAMENTA = frozenset({FONTE_DA_FERRAMENTA, FONTE_DA_FERRAMENTA_DO_REGISTRO})
NATUREZAS_DENTRO_DO_PAI = frozenset({"modulo", "extensao"})


def de_quem_herda(
    sessao: Session,
    a: Ativo,
    classificacao: tuple[str | None, UUID | None, str | None] | None = None,
) -> Ativo | None:
    """§4.2 do refinamento: módulo e extensão herdam do sistema principal; dados e low-code,
    da plataforma ligada pela ferramenta. Sem de quem herdar, nada é herdado.

    Args:
        classificacao: natureza, principal e `quem` que valem no lugar dos gravados (a edição
            que reclassifica confere a herança de depois); nula, valem os do ativo.
    """
    natureza, pai_id, quem = classificacao or (
        a.natureza,
        a.pai_id,
        (a.respostas_do_registro or {}).get("quem"),
    )
    return de_quem_herda_pela_classificacao(
        sessao, natureza, pai_id, quem, lambda: plataforma_do_ativo(sessao, a)
    )


def de_quem_herda_pela_classificacao(
    sessao: Session,
    natureza: str | None,
    pai_id: UUID | None,
    quem: str | None,
    plataforma: Callable[[], Ativo | None],
) -> Ativo | None:
    """Acha de quem a natureza herda (sistema principal, plataforma, herança, herda_de).

    Módulo e extensão herdam do sistema principal; dados, automação e low-code, da plataforma.

    Args:
        pai_id: o sistema principal; só conta para módulo e extensão.
        quem: quem construiu, de `respostas_do_registro.quem`.
        plataforma: dá a plataforma ligada pela ferramenta; só é chamada quando a natureza
            herda dela.
    Returns:
        O ativo de quem herda, ou nulo quando não há de quem herdar.
    """
    if natureza in NATUREZAS_DENTRO_DO_PAI:
        return sessao.get(Ativo, pai_id) if pai_id else None
    if not herdadas(natureza, quem):
        return None
    return plataforma()


def _resumo(a: Ativo | None) -> AtivoLigado | None:
    return AtivoLigado(id=a.id, nome=a.nome, natureza=a.natureza) if a else None


def plataforma_do_ativo(sessao: Session, a: Ativo) -> Ativo | None:
    """A plataforma ligada pela ferramenta (a `a3` ou a do registro), herde ou não dela."""
    # A ligação nasce da plataforma (origem) para quem roda nela (destino).
    plataforma = sessao.scalar(
        select(Dependencia.origem_id)
        .where(
            Dependencia.destino_id == a.id,
            Dependencia.fonte.in_(FONTES_DA_FERRAMENTA),
        )
        .order_by(Dependencia.criado_em)
        .limit(1)
    )
    return sessao.get(Ativo, plataforma) if plataforma else None


def contexto_do_ativo(
    a: Ativo, hospedagens: tuple[str, ...], herda_de: str | None = None
) -> ContextoDoAtivo:
    """Onde ele roda vem de quem chama: a base já leu todas as hospedagens de uma vez."""
    return ContextoDoAtivo(
        natureza=a.natureza,
        profundidade=a.profundidade,
        gestao=a.modelo_gestao,
        subtipo=a.subtipo_extensao,
        produto_digital=a.produto_digital,
        quem=(a.respostas_do_registro or {}).get("quem"),
        hospedagens=tuple(hospedagens),
        criticidade=a.criticidade,
        herda_de=herda_de,
    )


def contexto_lido(sessao: Session, a: Ativo) -> ContextoDoAtivo:
    pai = de_quem_herda(sessao, a)
    return contexto_do_ativo(a, _hospedagens_de(sessao, a), pai.nome if pai else None)


def _fonte(a: Ativo, triagem: Triagem | None, hospedagens: tuple[str, ...]) -> FonteDosDerivados:
    return FonteDosDerivados(
        triagem=tuple(triagem.respostas) if triagem else (),
        origens=tuple(triagem.origens) if triagem else (),
        gestao=a.modelo_gestao,
        quem=a.respostas_do_registro.get("quem"),
        hospedagens=hospedagens,
        natureza=a.natureza,
    )


def _hospedagens_de(sessao: Session, a: Ativo) -> tuple[str, ...]:
    return tuple(
        sessao.scalars(
            select(AtivoHospedagem.hospedagem)
            .where(AtivoHospedagem.ativo_id == a.id)
            .order_by(AtivoHospedagem.hospedagem)
        )
    )


def triagem_vigente(sessao: Session, a: Ativo) -> Triagem | None:
    """Acha a triagem que vale hoje para o ativo (as quatro respostas, profundidade, vigente)."""
    return sessao.scalar(select(Triagem).where(Triagem.ativo_id == a.id, Triagem.vigente))


def fonte_dos_derivados(sessao: Session, a: Ativo) -> FonteDosDerivados:
    # A sugestão da varredura não gera derivado (§15.2): para eles, onde roda segue a confirmar.
    hospedagens = (
        ("confirmar",)
        if consultar_varredura.hospedagem_da_varredura(a)
        else _hospedagens_de(sessao, a)
    )
    return _fonte(a, triagem_vigente(sessao, a), hospedagens)


def pergunta_que_vale(
    sessao: Session, pergunta_id: str, ctx: ContextoDoAtivo, usuario: UsuarioAtual
) -> Pergunta:
    if pergunta_id == FERRAMENTA_DA_AUTOMACAO.id:
        pergunta = FERRAMENTA_DA_AUTOMACAO
    else:
        pergunta = next((p for p in catalogo_de_perguntas(sessao) if p.id == pergunta_id), None)
    if pergunta is None:
        raise NaoEncontrado("Pergunta não encontrada.")
    if pergunta.destino == "retirada":
        raise RegraViolada("Esta pergunta saiu da ficha e não recebe mais respostas.")
    # A restrita é conferida aqui, no back: esconder na tela não basta.
    if not pode_ver(pergunta, papel_de(usuario)):
        raise NaoAutorizado("Esta pergunta é restrita a quem decide sobre ela.")
    if not natureza_casa(pergunta, ctx):
        raise RegraViolada("Esta pergunta não vale para a natureza deste ativo.")
    return pergunta


def _identificadores_para(sessao: Session, ativo_id: UUID, edita: bool) -> dict[str, object]:
    """Os identificadores técnicos e as sugestões deles: só quem edita vê (None some da ficha)."""
    if not edita:
        return {"identificadores": None, "sugestoes_de_identificador": None}
    return {
        "identificadores": consultar_identificadores.do_ativo(sessao, ativo_id),
        "sugestoes_de_identificador": consultar_identificadores.sugestoes_do_ativo(
            sessao, ativo_id
        ),
    }


def montar_ficha(sessao: Session, a: Ativo, usuario: UsuarioAtual) -> Ficha:
    # Onde roda sugerido pela varredura aparece na ficha, mas não vale para regra nenhuma
    # (suporte, perguntas que se aplicam, divergências) até uma pessoa confirmar.
    hospedagens_na_tela = _hospedagens_de(sessao, a)
    hospedagens = (
        ("confirmar",) if consultar_varredura.hospedagem_da_varredura(a) else hospedagens_na_tela
    )
    funcoes = list(
        sessao.scalars(
            select(AtivoFuncao.funcao_id)
            .where(AtivoFuncao.ativo_id == a.id)
            .order_by(AtivoFuncao.funcao_id)
        )
    )
    triagem = triagem_vigente(sessao, a)
    respostas = {
        r.pergunta_id: r for r in sessao.scalars(select(Resposta).where(Resposta.ativo_id == a.id))
    }
    evidencias: dict[str, list[EvidenciaSaida]] = {}
    for e in sessao.scalars(
        select(Evidencia).where(Evidencia.ativo_id == a.id).order_by(Evidencia.enviada_em)
    ):
        evidencias.setdefault(e.pergunta_id, []).append(EvidenciaSaida.model_validate(e))
    # Por pergunta, como as evidências: a condição dentro de `_pergunta` passaria o limite de
    # complexidade do gate.
    documentacao_por_pergunta = {PERGUNTA_DA_DOCUMENTACAO: documentacao_do_ativo(sessao, a.id)}
    # A sugestão da varredura não conta como resposta (§15.2): fica fora das marcas, das
    # respondidas e das divergências até uma pessoa confirmar.
    confirmadas = {pid: r for pid, r in respostas.items() if r.origem != ORIGEM_DA_VARREDURA}
    marcas = Marcas(
        sem_dados=_valor(confirmadas.get("d1")) == SEM_DADOS,
        sem_infra=_valor(confirmadas.get("d2")) == SEM_INFRA,
        sem_impacto=_valor(confirmadas.get("d3")) == SEM_IMPACTO,
    )
    grafo = dependencias_do_ativo(sessao, a.id, marcas)
    calculadas = resumos(grafo.ligacoes, grafo.funcoes, marcas)
    owner = sessao.scalar(select(N2.owner).where(N2.id == a.n2_id)) if a.n2_id else None

    alvo = alvo_do_autor(sessao, a, usuario)
    edita = pode_editar_ficha(usuario, alvo)
    do_catalogo = consultar_catalogo.da_ficha(sessao, a, hospedagens)
    ferramenta = respostas.get(FERRAMENTA_DA_AUTOMACAO.id)
    torre_dos_bps = ler_torre_dos_bps(sessao)
    paisagem = PaisagemDoAtivo(
        natureza=a.natureza,
        gestao=a.modelo_gestao,
        quem=(a.respostas_do_registro or {}).get("quem"),
        descricao=a.descricao,
        responsavel_tecnico=str(a.responsavel_tecnico_id) if a.responsavel_tecnico_id else None,
        owner=owner,
        cmdb=a.cmdb_codigo,
        acesso_suporte=a.acesso_suporte_url,
        n2=a.n2_id,
        situacao=a.situacao,
        funcoes_confirmadas=a.funcoes_confirmadas,
        tem_funcoes=bool(funcoes),
        hospedagem_confirmada=a.hospedagem_confirmada,
        hospedagem_da_varredura=consultar_varredura.hospedagem_da_varredura(a),
        hospedagens=hospedagens,
        responsavel_negocio=(str(a.responsavel_negocio_id) if a.responsavel_negocio_id else None),
        criticidade=a.criticidade,
        criticidade_origem=a.criticidade_origem,
        tolerancia=a.tolerancia,
        ferramenta_da_automacao=_valor(ferramenta),
        origens_das_tecnologias=do_catalogo.origens,
        tipo=a.tipo,
        tecnologias_na_completude=obter_configuracao().tecnologias_na_completude,
        **dados_do_registro_na_completude(
            a,
            torre_tem_lider=_torre_tem_lider(sessao, a.torre_id),
            suporte=_valor(confirmadas.get("o2")),
            empresa_terceira=getattr(confirmadas.get("o2"), "complemento", None),
            torre_dos_bps=torre_dos_bps,
        ),
    )
    pai = de_quem_herda(sessao, a)
    ctx = contexto_do_ativo(a, hospedagens, pai.nome if pai else None)
    # O herdado é lido do pai agora, nunca copiado: muda junto quando o pai muda.
    herdadas_aqui = herdadas(a.natureza, ctx.quem) if pai else frozenset()
    se_vazias = herdam_se_vazias(a.natureza) if pai else frozenset()
    do_pai = (
        {
            r.pergunta_id: r
            for r in sessao.scalars(
                select(Resposta).where(
                    Resposta.ativo_id == pai.id,
                    Resposta.pergunta_id.in_(herdadas_aqui | se_vazias),
                    Resposta.origem != ORIGEM_DA_VARREDURA,
                )
            )
        }
        if pai
        else {}
    )
    # A d2 do pai sai das ligações dele, como na ficha dele, e não de uma resposta gravada.
    calculadas_do_pai: dict[str, str] = {}
    if pai and "d2" in se_vazias:
        marcas_do_pai = Marcas(sem_infra=_valor(do_pai.get("d2")) == SEM_INFRA)
        g = dependencias_do_ativo(sessao, pai.id, marcas_do_pai)
        calculadas_do_pai = dict(resumos(g.ligacoes, g.funcoes, marcas_do_pai))

    def _valor_do_pai(pid: str) -> str | None:
        r = do_pai.get(pid)
        if r is not None and r.nao_sei:
            return _valor(r)
        return calculadas_do_pai.get(pid) or _valor(r)

    catalogo = catalogo_de_perguntas(sessao)
    pedidas = obrigatorias(catalogo, ctx)
    ids_pedidas = {p.id for p in pedidas}
    ids_opcionais = {p.id for p in opcionais(catalogo, ctx)}

    fonte = fonte_dos_derivados(sessao, a)
    fornecedor = a.respostas_do_registro.get("fornecedor")

    def _pergunta(p: Pergunta) -> PerguntaDaFicha:
        if pai and p.id in herdadas_aqui:
            return _herdada(p)
        gravada = respostas.get(p.id)
        tem_valor = bool(_valor(gravada))
        # "Não sei" é da pessoa; fora isso, d1 a d4 dizem o que as ligações dizem.
        nao_sei = bool(tem_valor and gravada.nao_sei)
        calculada = calculadas.get(p.id) if not nao_sei else None
        if p.id in se_vazias and not tem_valor and not calculada:
            return _do_pai_se_vazia(p, gravada)
        r = reaproveitar(
            resolver(p, ctx),
            fonte,
            resposta=(
                RespostaGravada(gravada.valor, gravada.origem, gravada.derivada_de)
                if tem_valor
                else None
            ),
            fornecedor=fornecedor,
        )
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
            resposta=calculada or _valor(gravada),
            # O texto veio das ligações, não de quem respondeu: não leva a origem dessa pessoa.
            origem=gravada.origem if tem_valor and calculada in (None, "", gravada.valor) else None,
            derivada_de=gravada.derivada_de if tem_valor else None,
            nao_sei=nao_sei,
            versao=gravada.versao if gravada else 0,
            evidencias=evidencias.get(p.id, []),
            documentacao=documentacao_por_pergunta.get(p.id),
            complemento=sem_credenciais(gravada.complemento) if tem_valor else None,
            rotulo_do_complemento=p.rotulo_do_complemento,
            aceita_evidencia=p.aceita_evidencia,
            restrita=p.destino == "restrita",
            varredura=consultar_varredura.da_resposta(gravada) if tem_valor else None,
            herda_se_vazia=p.id in se_vazias,
        )

    def _do_pai_se_vazia(p: Pergunta, gravada: Resposta | None) -> PerguntaDaFicha:
        """Sem resposta própria, a do pai, editável: responder aqui passa a valer no lugar dela."""
        r = resolver(p, ctx)
        do_pai_p = do_pai.get(p.id)
        tem = bool(_valor(do_pai_p))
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
            motivo_da_dispensa=None,
            resposta=_valor_do_pai(p.id),
            nao_sei=bool(tem and do_pai_p.nao_sei),
            # A versão é a do filho: é nela que a resposta própria grava.
            versao=gravada.versao if gravada else 0,
            evidencias=evidencias.get(p.id, []),
            # A documentação é do próprio ativo: a herança é só da resposta.
            documentacao=documentacao_por_pergunta.get(p.id),
            complemento=sem_credenciais(do_pai_p.complemento) if tem else None,
            rotulo_do_complemento=p.rotulo_do_complemento,
            aceita_evidencia=p.aceita_evidencia,
            restrita=p.destino == "restrita",
            herdada_de_id=pai.id,
            herdada_de_nome=pai.nome,
            herda_se_vazia=True,
        )

    def _herdada(p: Pergunta) -> PerguntaDaFicha:
        """O valor do pai, só para leitura; sem resposta no pai, fica vazio e sem pendência."""
        r = resolver(p, ctx)
        do_pai_p = do_pai.get(p.id)
        tem = bool(_valor(do_pai_p))
        return PerguntaDaFicha(
            id=r.id,
            texto=r.texto,
            nivel=r.nivel,
            tipo_resposta=r.tipo_resposta,
            tipo_dependencia=r.tipo_dependencia,
            opcoes=list(r.opcoes) if r.opcoes else None,
            dica=r.dica,
            exemplo=r.exemplo,
            obrigatoria=False,
            opcional=False,
            motivo_da_dispensa=r.motivo_da_dispensa,
            resposta=_valor(do_pai_p),
            nao_sei=bool(tem and do_pai_p.nao_sei),
            complemento=sem_credenciais(do_pai_p.complemento) if tem else None,
            rotulo_do_complemento=p.rotulo_do_complemento,
            aceita_evidencia=False,
            restrita=p.destino == "restrita",
            herdada_de_id=pai.id,
            herdada_de_nome=pai.nome,
        )

    papel = papel_de(usuario)
    camadas = [
        CamadaDaFichaSaida(
            numero=c.numero,
            secao=c.secao,
            titulo=c.titulo,
            quem_responde=quem_responde(c.quem_responde, a.modelo_gestao),
            por_que=c.por_que,
            perguntas=[
                _pergunta(p)
                for p in catalogo
                if p.camada == c.numero and natureza_casa(p, ctx) and pode_ver(p, papel)
            ],
        )
        for c in sessao.scalars(select(CamadaDaFicha).order_by(CamadaDaFicha.numero))
    ]

    tecnico = _pessoa(sessao, a.responsavel_tecnico_id)
    negocio = _pessoa(sessao, a.responsavel_negocio_id)
    registro = _dados_do_registro(sessao, a, torre_dos_bps)
    pai = sessao.get(Ativo, a.pai_id) if a.pai_id else None

    # O herdado entra como a resposta do pai, igual à base.
    para_divergencias = {pid: _valor(r) for pid, r in confirmadas.items()}
    para_divergencias |= {pid: _valor(do_pai.get(pid)) for pid in herdadas_aqui}
    para_divergencias |= {
        pid: _valor_do_pai(pid) for pid in se_vazias if not _valor(respostas.get(pid))
    }
    divergencias = consultar_qualidade.divergencias_abertas(
        sessao, a, triagem, para_divergencias, hospedagens
    )
    situacoes = situacao_dos_campos(paisagem)
    pendencias = [
        Pendencia(
            tipo="campo",
            chave=chave,
            texto=f"{_PREFIXO_DA_PENDENCIA[situacoes[chave]]}: {nome_do_campo(chave, paisagem)}",
            campo=campo_da_api_da_pendencia(chave),
        )
        for chave in campos_em_falta(paisagem)
    ]
    # "Não sei" não conta como respondida: fica pendente como "Não sei" (§6.3, FN-1).
    respondidas = respondidas_da_ficha({p: r.valor for p, r in confirmadas.items()}, calculadas)
    # Em branco no filho, a resposta do pai conta: a pendência fica só se nenhum respondeu.
    respondidas |= respondidas_da_ficha(
        # A sugestão da varredura no filho segura a herança até ser confirmada ou descartada.
        {p: _valor_do_pai(p) for p in se_vazias - respondidas if not _valor(respostas.get(p))},
        {},
    )
    pendencias += [
        Pendencia(
            tipo="pergunta",
            chave=p.id,
            texto=(
                f"{PENDENCIA_DA_VARREDURA}: {p.texto}"
                if p.id in respostas and respostas[p.id].origem == ORIGEM_DA_VARREDURA
                else f"{NAO_SEI}: {p.texto}"
                if p.id in respostas and respostas[p.id].nao_sei
                else p.texto
            ),
            campo=p.id,
        )
        for p in pedidas
        if p.id not in respondidas
    ]
    selo = consultar_qualidade.selo_do_ativo(
        sessao,
        a,
        usuario,
        alvo=alvo,
        owner=_pessoa(sessao, a.owner_id),
        na_fila=esta_na_fila(a),
        abertas_agora=divergencias,
        tecnologias=do_catalogo.tecnologias,
        tecnologias_se_aplicam=do_catalogo.suporte.situacao != "na",
        pendentes=len(pendencias),
    )
    # O aviso do Owner não conta nas pendências do selo: avisa que só o superusuário edita.
    pendencias += _aviso_do_owner_sem_email(_pessoa(sessao, a.owner_id))

    return Ficha(
        id=a.id,
        codigo=a.codigo,
        nome=a.nome,
        tipo=a.tipo,
        versao=a.versao,
        na_fila=esta_na_fila(a),
        motivo_da_fila=motivo_da_fila(a),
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
            parece_varias_pessoas=campos_com_varios_nomes(
                responsavel_tecnico=_nome_de(tecnico),
                responsavel_negocio=_nome_de(negocio),
                owner=registro["owner_nome"],
            ),
            ferramenta_da_automacao=_valor(ferramenta),
            ferramenta_da_automacao_versao=ferramenta.versao if ferramenta else 0,
            opcoes_da_ferramenta=list(FERRAMENTA_DA_AUTOMACAO.opcoes or ()),
            cmdb_codigo=a.cmdb_codigo,
            acesso_suporte_url=a.acesso_suporte_url,
            criticidade=a.criticidade,
            criticidade_origem=a.criticidade_origem,
            tolerancia=a.tolerancia,
            tolerancia_origem=a.tolerancia_origem,
            hospedagens=list(hospedagens_na_tela),
            hospedagem_confirmada=a.hospedagem_confirmada,
            hospedagem_varredura=consultar_varredura.da_hospedagem(a),
            funcoes=funcoes,
            funcoes_confirmadas=a.funcoes_confirmadas,
            descontinuado_em=_descontinuado_em(sessao, a),
            **registro,
        ),
        camada_1=[
            CampoDaCamada1(
                chave=chave,
                nome=nome_do_campo(chave, paisagem),
                situacao=situacao,
                quem_responde=CAMPOS_DA_CAMADA_1[chave][1],
            )
            for chave, situacao in situacoes.items()
        ],
        camadas=camadas,
        pendencias=pendencias,
        campos_nao_sei=list(a.campos_nao_sei),
        completude=completude(paisagem, obrigatorias=ids_pedidas, respondidas=respondidas),
        # Superusuário ou o Owner deste ativo alteram tudo nele; os outros só leem.
        permissoes=PermissoesDaFicha(
            editar_ficha=edita,
            definir_responsaveis=edita,
            aceitar_excecao=edita,
            resolver_divergencia=edita,
            pedir_reclassificacao=edita,
            concluir_classificacao=edita,
        ),
        tamanho_maximo_da_evidencia=blob.tamanho_maximo(),
        tamanho_maximo_da_planilha=blob.tamanho_maximo_da_planilha(),
        **_identificadores_para(sessao, a.id, edita),
        a_confirmar=consultar_varredura.a_confirmar(
            sessao, a, {p.id for p in catalogo if pode_ver(p, papel)}
        ),
        uso=consultar_uso.do_ativo(sessao, a.id, RelogioDoSistema().hoje()),
        login=consultar_uso.login_do_ativo(sessao, a.id),
        uso_90d=consultar_uso.em_90_dias(sessao, a.id),
        detalhes_da_varredura=consultar_detalhes_da_varredura.na_ficha(sessao, a.id),
        plataforma=_resumo(plataforma_do_ativo(sessao, a)),
        partes=[
            _resumo(p)
            for p in sessao.scalars(
                select(Ativo)
                .where(
                    or_(Ativo.pai_id == a.id, Ativo.parte_de_id == a.id),
                    Ativo.situacao != "desativado",
                )
                .order_by(Ativo.nome)
            )
        ],
        dependencias=grafo.saida,
        tecnologias=do_catalogo.tecnologias,
        excecoes_sem_ligacao=do_catalogo.excecoes_sem_ligacao,
        suporte=do_catalogo.suporte,
        divergencias=divergencias,
        selo=selo,
        # A reclassificação vale na hora: não há pedido aguardando (§10).
        reclassificacao_pendente=None,
    )


def ler(sessao: Session, id: UUID, usuario: UsuarioAtual) -> Ficha:
    return montar_ficha(sessao, buscar_ativo(sessao, id), usuario)


def _item_da_trilha(
    x: AtivoAuditoria, nome: str | None, textos: dict[str, str]
) -> ItemDoHistorico | None:
    tipo = "alteracao"
    texto = f"{x.tabela}: {x.campo}"
    campo = x.campo
    if x.tabela == "resposta":
        # `nao_sei` e `origem` mudam junto com o valor: uma linha por resposta basta aqui.
        campo, _, coluna = x.campo.partition(":")
        if coluna != "valor":
            return None
        tipo = "resposta"
        verbo = "Respondeu" if x.valor_novo else "Apagou a resposta"
        texto = f"{verbo}: {textos.get(campo, campo)}"
    return ItemDoHistorico(
        tipo=tipo,
        texto=texto,
        campo=campo,
        valor_anterior=x.valor_anterior,
        valor_novo=x.valor_novo,
        por=nome,
        ocorrido_em=x.ocorrido_em,
    )


#: REGRAS §10 (P86): a justificativa escrita na reclassificação vai para o histórico, depois
#: da frase do evento.
JUSTIFICATIVA_NO_HISTORICO = True


def _texto_do_evento(e: AtivoEvento) -> str:
    justificativa = (e.dados or {}).get("justificativa")
    if JUSTIFICATIVA_NO_HISTORICO and justificativa:
        return f"{e.texto} Justificativa: {justificativa}"
    return e.texto


def historico(sessao: Session, id: UUID, usuario: UsuarioAtual) -> list[ItemDoHistorico]:
    buscar_ativo(sessao, id)
    papel = papel_de(usuario)
    # A restrita some do histórico de quem não a vê, mesmo retirada; a retirada aberta fica.
    escondidas = {p.id for p in catalogo_de_perguntas(sessao) if not le_o_respondido(p, papel)}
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
    textos = {
        FERRAMENTA_DA_AUTOMACAO.id: FERRAMENTA_DA_AUTOMACAO.texto,
        **{i: t for i, t in sessao.execute(select(PerguntaRegistro.id, PerguntaRegistro.texto))},
    }
    itens = [
        ItemDoHistorico(tipo=e.tipo, texto=_texto_do_evento(e), por=nome, ocorrido_em=e.ocorrido_em)
        for e, nome in eventos
        # O evento de evidência diz o nome do arquivo: some junto com a pergunta restrita.
        if (e.dados or {}).get("pergunta_id") not in escondidas
    ]
    da_trilha: list[tuple[AtivoAuditoria, ItemDoHistorico]] = []
    for x, nome in alteracoes:
        item = _item_da_trilha(x, nome, textos)
        if item and not (item.tipo == "resposta" and item.campo in escondidas):
            da_trilha.append((x, item))
    _dar_nome_aos_ids(sessao, da_trilha)
    itens.extend(item for _, item in da_trilha)
    return sorted(itens, key=lambda i: i.ocorrido_em, reverse=True)[:TETO_DO_HISTORICO]


#: As colunas do ativo que guardam o id de uma caixa da estrutura ou de uma pessoa.
_TABELA_DO_ID = {
    "torre_id": Torre,
    "n2_id": N2,
    "bp_n2_id": N2,
    "lider_da_torre_id": LiderDaTorre,
    "owner_id": Pessoa,
    "responsavel_tecnico_id": Pessoa,
    "responsavel_negocio_id": Pessoa,
}


def _dar_nome_aos_ids(
    sessao: Session, da_trilha: list[tuple[AtivoAuditoria, ItemDoHistorico]]
) -> None:
    """Preenche o nome de antes e o de depois nos ids de torre, N2, líder e pessoa (de→para).

    Uma consulta por tabela. O id que não existe mais fica sem nome: a tela mostra o id.

    Args:
        da_trilha: as linhas da trilha com o item do histórico que cada uma virou.
    """
    de_id = [
        (_TABELA_DO_ID[item.campo], item)
        for x, item in da_trilha
        if x.tabela == "ativo" and item.campo in _TABELA_DO_ID
    ]
    por_tabela: dict[type, set[str]] = {}
    for tabela, item in de_id:
        por_tabela.setdefault(tabela, set()).update({item.valor_anterior, item.valor_novo} - {None})
    nomes: dict[tuple[type, str], str] = {}
    for tabela, ids in por_tabela.items():
        chaves = [UUID(i) for i in ids] if tabela in (Pessoa, LiderDaTorre) else list(ids)
        nome_mostrado = LiderDaTorre.nome_atual if tabela is LiderDaTorre else tabela.nome
        consulta = select(tabela.id, nome_mostrado).where(tabela.id.in_(chaves))
        for id, nome in sessao.execute(consulta):
            nomes[(tabela, str(id))] = nome
    for tabela, item in de_id:
        item.valor_anterior_nome = nomes.get((tabela, item.valor_anterior or ""))
        item.valor_novo_nome = nomes.get((tabela, item.valor_novo or ""))
