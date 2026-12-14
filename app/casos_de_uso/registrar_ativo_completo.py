"""O registro em fluxo único: o ativo, a paisagem, as respostas e as ligações num passo só."""

from __future__ import annotations

from uuid import UUID, uuid4

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import Ativo
from app.banco.tabelas_organizacao import N2, LiderDaTorre
from app.casos_de_uso import ligacoes_por_resposta
from app.casos_de_uso.editar_paisagem import editar_paisagem
from app.casos_de_uso.manter_dependencias import gravar_dependencias
from app.casos_de_uso.registrar_ativo import (
    com_o_owner_de_quem_registra,
    concluir_registro,
    exigir_pode_registrar,
    registrar,
)
from app.casos_de_uso.registrar_versao_da_documentacao import documentar_no_registro
from app.casos_de_uso.responder_ficha import gravar_resposta
from app.dominio.dados_do_registro import RegistroParaConferir, falta_no_registro
from app.dominio.documentacao import PERGUNTA_DA_DOCUMENTACAO, conferir_link_do_registro
from app.dominio.erros import RegraViolada
from app.dominio.identidade import UsuarioAtual
from app.dominio.registro_completo import (
    Pontas,
    conferir_corpo,
    conferir_opcao_do_registro,
    pontas_da_ligacao,
)
from app.esquemas.ativos import (
    DependenciasEdicao,
    Ficha,
    LigacaoDoRegistro,
    LigacaoEntrada,
    PaisagemEdicao,
    RegistroDeAtivo,
    RespostaEdicao,
)

#: Os campos da paisagem que o registro aceita; os outros da `PATCH /paisagem` vêm da Camada 1.
#: O Owner fica de fora: `registrar` o confere na lista de Owners e o grava com o ativo.
CAMPOS_DA_PAISAGEM_NO_REGISTRO = (
    "n2_id",
    "criticidade",
    "tolerancia",
    "cmdb_codigo",
    "acesso_suporte_url",
    "responsavel_negocio_id",
    "responsavel_negocio_informado",
    "responsavel_tecnico_id",
    "responsavel_tecnico_informado",
    "familia",
    "natureza_declarada",
    "lider_da_torre_id",
    "bp_n2_id",
    "bp_nao_se_aplica",
    "responsavel_negocio_nao_se_aplica",
    "acesso_canal",
    "acesso_outro_canal",
    "tecnologias_texto",
)


def registrar_completo(sessao: Session, dados: RegistroDeAtivo, autor: UsuarioAtual) -> Ficha:
    """Registra o ativo e a ficha num passo (fluxo único, modal, cadastro completo, novo ativo).

    Cada bloco grava pelo mesmo miolo da sua rota individual, com as mesmas mensagens e
    códigos. Qualquer recusa desfaz tudo: o ativo não fica pela metade. Sem bloco novo no
    corpo, o resultado é o de `registrar`.

    Args:
        dados: o corpo do registro, com os blocos da ficha opcionais.
    Returns:
        A ficha do ativo novo.
    Raises:
        NaoAutorizado: a pessoa não registra ativo novo, pergunta restrita ou pessoa nova
            como responsável por quem não é superusuário.
        NaoEncontrado: pergunta que não existe no catálogo.
        RegraViolada: qualquer regra do registro, da paisagem, da resposta ou da ligação.
    """
    exigir_pode_registrar(autor)
    dados = com_o_owner_de_quem_registra(sessao, dados, autor)
    ativo_id = uuid4()
    pontas = conferir_blocos_da_ficha(ativo_id, dados)
    exigir_o_que_o_registro_pergunta(sessao, dados)
    link = _link_da_documentacao(dados)
    # O savepoint desfaz o ativo inteiro mesmo quando quem chama não desfaz a transação.
    with sessao.begin_nested():
        a = registrar(sessao, dados, autor, ativo_id=ativo_id, depois=_o_ativo)
        paisagem = dados.model_fields_set.intersection(CAMPOS_DA_PAISAGEM_NO_REGISTRO)
        if paisagem:
            campos = {c: getattr(dados, c) for c in paisagem}
            paisagem_nova = PaisagemEdicao(versao=a.versao, **campos)
            # Quem registra grava a paisagem do ativo novo mesmo quando o Owner é outro: a
            # permissão já foi conferida por `exigir_pode_registrar`.
            editar_paisagem(
                sessao,
                a.id,
                paisagem_nova,
                autor,
                depois=_o_ativo,
                conferir_quem_edita=_quem_registra_ja_foi_conferido,
            )
        for r in sorted(dados.respostas_da_ficha, key=lambda r: r.pergunta_id):
            valor = None if r.nao_sei else r.valor
            ligacoes_por_resposta.travar_antes_de_responder(sessao, r.pergunta_id, valor)
            resposta = RespostaEdicao(
                valor=r.valor, nao_sei=r.nao_sei, complemento=r.complemento, versao=0
            )
            gravar_resposta(sessao, a, r.pergunta_id, resposta, autor)
            # Depois de gravar: o valor que não existe no catálogo fica com a frase de
            # PUT /respostas (CA-204); o savepoint desfaz a gravação recusada aqui.
            conferir_opcao_do_registro(r.pergunta_id, valor)
        documentar_no_registro(sessao, a.id, link, autor)
        if dados.ligacoes or dados.sem_dados:
            ligacoes = [_ligacao(p, x) for p, x in zip(pontas, dados.ligacoes, strict=True)]
            dependencias = DependenciasEdicao(
                versao=a.versao, ligacoes=ligacoes, sem_dados=dados.sem_dados
            )
            gravar_dependencias(sessao, a, dependencias, autor)
        # A ficha monta dentro do savepoint: se ela falhar, nada do registro fica na sessão.
        return concluir_registro(sessao, a, autor)


def exigir_o_que_o_registro_pergunta(sessao: Session, dados: RegistroDeAtivo) -> None:
    """Recusa o registro novo sem algum dado obrigatório do modal (exigência, falta, completo).

    Vale só para o registro pela rota: o ativo que já existe não é cobrado aqui, e a falta
    dele aparece na completude.

    Raises:
        RegraViolada: a frase do primeiro dado que falta, na ordem do modal.
    """
    suporte = next((r for r in dados.respostas_da_ficha if r.pergunta_id == "o2"), None)
    torre = dados.torre_id
    falta = falta_no_registro(
        RegistroParaConferir(
            familia=dados.familia,
            fornecedor=dados.respostas_do_registro.get("fornecedor"),
            torre_id=torre,
            lider_da_torre_id=dados.lider_da_torre_id,
            torre_tem_lider=_existe(sessao, (LiderDaTorre.torre_id == torre) & LiderDaTorre.ativo),
            n2_id=dados.n2_id,
            torre_tem_n2=_existe(sessao, N2.torre_id == torre),
            owner=bool(dados.owner_id or dados.owner_informado),
            bp_n2_id=dados.bp_n2_id,
            bp_nao_se_aplica=dados.bp_nao_se_aplica,
            negocio=bool(dados.responsavel_negocio_id or dados.responsavel_negocio_informado),
            negocio_nao_se_aplica=dados.responsavel_negocio_nao_se_aplica,
            acesso_canal=dados.acesso_canal,
            onde_roda=bool(
                dados.hospedagens
                or dados.ferramenta_id
                or dados.respostas_do_registro.get("dentro") == "sim"
            ),
            suporte=None if suporte is None or suporte.nao_sei else suporte.valor,
            empresa_terceira=suporte.complemento if suporte else None,
        )
    )
    if falta:
        raise RegraViolada(falta)


def _link_da_documentacao(dados: RegistroDeAtivo) -> str | None:
    """Confere o link da documentação contra a i10 do registro (documentacao_link, Sim, cadastro).

    Returns:
        O link conferido, ou None sem link.
    """
    i10 = next(
        (r for r in dados.respostas_da_ficha if r.pergunta_id == PERGUNTA_DA_DOCUMENTACAO), None
    )
    resposta = None if i10 is None or i10.nao_sei else i10.valor
    return conferir_link_do_registro(dados.documentacao_link, resposta)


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


def _o_ativo(_sessao: Session, a: Ativo, _autor: UsuarioAtual) -> Ativo:
    """O passo final que só devolve o ativo: os derivados e a ficha ficam para o fim."""
    return a


def _quem_registra_ja_foi_conferido(
    _sessao: Session, _a: Ativo, _dados: PaisagemEdicao, _autor: UsuarioAtual
) -> None:
    """A permissão da paisagem do ativo novo: a de quem registra, já conferida no início."""


def _ligacao(pontas: Pontas, x: LigacaoDoRegistro) -> LigacaoEntrada:
    """A integração do registro na forma de `PUT /dependencias`: sempre uma ligação de dados."""
    return LigacaoEntrada(
        tipo="dados",
        origem_id=pontas.origem_id,
        destino_id=pontas.destino_id,
        destino_externo=pontas.destino_externo,
        sentido_externo=pontas.sentido_externo,
        meio=x.meio,
        frequencia=x.frequencia,
        mantido_por=x.mantido_por,
        situacao=x.situacao,
        observacao=x.observacao,
        dados=x.dados,
    )
