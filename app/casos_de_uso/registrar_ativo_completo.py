"""O registro em fluxo único: o ativo, a paisagem, as respostas e as ligações num passo só."""

from __future__ import annotations

from uuid import uuid4

from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import Ativo
from app.casos_de_uso import ligacoes_por_resposta
from app.casos_de_uso.conferir_faltas_do_registro import (
    conferir_blocos_da_ficha,
    faltas_do_corpo,
    faltas_dos_valores,
)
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
from app.dominio.documentacao import PERGUNTA_DA_DOCUMENTACAO, conferir_link_do_registro
from app.dominio.erros import RegraViolada
from app.dominio.identidade import UsuarioAtual
from app.dominio.registro_completo import (
    Pontas,
    conferir_opcao_do_registro,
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
#: O `owner_id` fica de fora: `registrar` o confere e o grava com o ativo. O Owner digitado
#: entra aqui, como o técnico, e a paisagem o resolve.
CAMPOS_DA_PAISAGEM_NO_REGISTRO = (
    "owner_informado",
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


def registrar_completo(
    sessao: Session,
    dados: RegistroDeAtivo,
    autor: UsuarioAtual,
    *,
    como_pendencia: bool = False,
) -> Ficha:
    """Registra o ativo e a ficha num passo (fluxo único, modal, cadastro completo, novo ativo).

    Cada bloco grava pelo mesmo miolo da sua rota individual, com as mesmas mensagens e
    códigos. Qualquer recusa desfaz tudo: o ativo não fica pela metade. Sem bloco novo no
    corpo, o resultado é o de `registrar`.

    Args:
        dados: o corpo do registro, com os blocos da ficha opcionais.
        como_pendencia: o que falta no registro não recusa o ativo: vira pendência da ficha
            (planilha de ativos). Valor inválido, Owner fora da lista e nome repetido
            continuam recusando.
    Returns:
        A ficha do ativo novo.
    Raises:
        NaoAutorizado: a pessoa não registra ativo novo, ou pergunta restrita.
        NaoEncontrado: pergunta que não existe no catálogo.
        RegraViolada: qualquer regra do registro, da paisagem, da resposta ou da ligação; a
            resposta da ficha recusada vem como falta com o id da pergunta no campo.
    """
    exigir_pode_registrar(autor)
    # A regra única, antes de qualquer escrita: a pré-checagem chama a mesma.
    faltas = (
        faltas_dos_valores(sessao, dados, autor, como_pendencia=True)
        if como_pendencia
        else faltas_do_corpo(sessao, dados, autor)
    )
    if faltas:
        raise RegraViolada.das_faltas(faltas)
    dados = com_o_owner_de_quem_registra(sessao, dados, autor)
    ativo_id = uuid4()
    pontas = conferir_blocos_da_ficha(ativo_id, dados)
    link = _link_da_documentacao(dados)
    # O savepoint desfaz o ativo inteiro mesmo quando quem chama não desfaz a transação.
    with sessao.begin_nested():
        a = registrar(
            sessao, dados, autor, ativo_id=ativo_id, depois=_o_ativo, como_pendencia=como_pendencia
        )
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
            # Segunda barreira: `faltas_dos_valores` já recusa a opção fora do registro antes
            # de gravar; se um caminho pular a conferência, o savepoint desfaz a gravação.
            # Depois de gravar, o valor fora do catálogo fica com a frase de PUT /respostas
            # (CA-204).
            conferir_opcao_do_registro(r.pergunta_id, valor)
        documentar_no_registro(sessao, a.id, link, autor)
        if dados.ligacoes or dados.sem_dados:
            ligacoes = [ligacao_de_dados(p, x) for p, x in zip(pontas, dados.ligacoes, strict=True)]
            dependencias = DependenciasEdicao(
                versao=a.versao, ligacoes=ligacoes, sem_dados=dados.sem_dados
            )
            gravar_dependencias(sessao, a, dependencias, autor)
        # A ficha monta dentro do savepoint: se ela falhar, nada do registro fica na sessão.
        return concluir_registro(sessao, a, autor)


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


def _o_ativo(_sessao: Session, a: Ativo, _autor: UsuarioAtual) -> Ativo:
    """O passo final que só devolve o ativo: os derivados e a ficha ficam para o fim."""
    return a


def _quem_registra_ja_foi_conferido(
    _sessao: Session, _a: Ativo, _dados: PaisagemEdicao, _autor: UsuarioAtual
) -> None:
    """A permissão da paisagem do ativo novo: a de quem registra, já conferida no início."""


def ligacao_de_dados(pontas: Pontas, x: LigacaoDoRegistro) -> LigacaoEntrada:
    """A integração do registro na forma de `PUT /dependencias`: sempre uma ligação de dados.

    Fluxo, meio, frequência e quem mantém só vão se o pedido os trouxe: o omitido deixa a
    ligação gravada como está (nulo explícito esvazia).
    """
    enviados = {
        c: getattr(x, c)
        for c in ("fluxo", "meio", "frequencia", "mantido_por")
        if c in x.model_fields_set
    }
    return LigacaoEntrada(
        tipo="dados",
        origem_id=pontas.origem_id,
        destino_id=pontas.destino_id,
        destino_externo=pontas.destino_externo,
        sentido_externo=pontas.sentido_externo,
        situacao=x.situacao,
        observacao=x.observacao,
        dados=x.dados,
        **enviados,
    )
