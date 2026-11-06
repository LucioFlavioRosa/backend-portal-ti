"""Editar a Camada 1, as funções, a hospedagem, e desativar. A classificação não muda aqui."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import Text, cast, delete, select
from sqlalchemy.orm import Session

from app.banco.autoria import marcar_autor_na_sessao
from app.banco.tabelas_ativos import (
    Ativo,
    AtivoArea,
    AtivoEvento,
    AtivoFuncao,
    AtivoHospedagem,
)
from app.banco.tabelas_organizacao import N2, Area, Pessoa, Torre
from app.banco.tabelas_vocabulario import (
    CamadaArquitetura,
    Criticidade,
    Funcao,
    Hospedagem,
    SituacaoAtivo,
    ToleranciaParada,
)
from app.casos_de_uso.ler_ficha import buscar_ativo, montar_ficha
from app.dominio.erros import Conflito, RegraViolada
from app.dominio.identidade import UsuarioAtual
from app.dominio.nome_do_ativo import DESCRICAO_MINIMA
from app.dominio.politica import (
    AlvoDaEdicao,
    exigir_definir_responsaveis,
    exigir_edicao_da_ficha,
)
from app.esquemas.ativos import (
    AtivoResumo,
    Ficha,
    FuncoesEdicao,
    HospedagemEdicao,
    PaisagemEdicao,
)

#: Quem pode mudar estes é `define_responsaveis`, não quem só edita a ficha.
CAMPOS_DE_RESPONSABILIDADE = (
    "torre_id",
    "n2_id",
    "responsavel_tecnico_id",
    "responsavel_negocio_id",
)
CAMPOS_DE_CLASSIFICACAO = frozenset(
    {"natureza", "modelo_gestao", "profundidade", "pai_id", "triagem"}
)
TETO_DA_LISTA = 50


def _alvo(sessao: Session, a: Ativo) -> AlvoDaEdicao:
    def usuario(pessoa_id: UUID | None) -> UUID | None:
        if pessoa_id is None:
            return None
        return sessao.scalar(select(Pessoa.usuario_id).where(Pessoa.id == pessoa_id))

    return AlvoDaEdicao(
        torre_id=a.torre_id,
        usuario_tecnico=usuario(a.responsavel_tecnico_id),
        usuario_de_negocio=usuario(a.responsavel_negocio_id),
    )


def _conferir_versao(a: Ativo, versao: int) -> None:
    if a.versao != versao:
        raise Conflito(
            "Alguém alterou esta ficha enquanto você editava. "
            "Recarregue a página e confira antes de salvar."
        )


def _carimbar(a: Ativo) -> None:
    a.versao += 1
    a.atualizado_em = datetime.now(UTC)


def _para_editar(sessao: Session, id: UUID, autor: UsuarioAtual, versao: int) -> Ativo:
    """A trava de linha fecha a corrida entre conferir a versão e gravar."""
    a = buscar_ativo(sessao, id, trava=True)
    exigir_edicao_da_ficha(autor, _alvo(sessao, a))
    _conferir_versao(a, versao)
    marcar_autor_na_sessao(sessao, autor.id)
    return a


def _exigir_no_dicionario(sessao: Session, tabela, codigo: str | None, frase: str) -> None:  # noqa: ANN001
    if codigo is not None and sessao.get(tabela, codigo) is None:
        raise RegraViolada(frase)


def editar_paisagem(sessao: Session, id: UUID, dados: PaisagemEdicao, autor: UsuarioAtual) -> Ficha:
    a = buscar_ativo(sessao, id, trava=True)
    exigir_edicao_da_ficha(autor, _alvo(sessao, a))

    extras = set(dados.model_extra or ())
    if extras & CAMPOS_DE_CLASSIFICACAO:
        raise RegraViolada("A classificação muda por pedido de reclassificação.")
    if extras:
        raise RegraViolada(f"Campo desconhecido: {sorted(extras)[0]}.")
    _conferir_versao(a, dados.versao)

    enviados = dados.model_fields_set - {"versao"}
    mudam = {
        c for c in enviados & set(CAMPOS_DE_RESPONSABILIDADE) if getattr(dados, c) != getattr(a, c)
    }
    if mudam:
        nova_torre = dados.torre_id if "torre_id" in enviados else a.torre_id
        exigir_definir_responsaveis(autor, a.torre_id, nova_torre)

    _conferir_valores(sessao, a, dados, enviados)
    marcar_autor_na_sessao(sessao, autor.id)

    if "descricao" in enviados:
        a.descricao = (dados.descricao or "").strip()
    for campo in ("situacao", "cmdb_codigo", "camada_arquitetura"):
        if campo in enviados:
            setattr(a, campo, getattr(dados, campo))
    if "criticidade" in enviados and dados.criticidade != a.criticidade:
        a.criticidade = dados.criticidade
        a.criticidade_origem = "Plataforma" if dados.criticidade else None
    if "tolerancia" in enviados and dados.tolerancia != a.tolerancia:
        a.tolerancia = dados.tolerancia
        a.tolerancia_origem = "Plataforma" if dados.tolerancia else None
    _aplicar_responsabilidade(sessao, a, dados, enviados)
    if "areas" in enviados:
        _trocar_areas(sessao, a, dados.areas or [])

    _carimbar(a)
    sessao.flush()
    return montar_ficha(sessao, a)


def _conferir_valores(sessao: Session, a: Ativo, dados: PaisagemEdicao, enviados: set[str]) -> None:
    if "descricao" in enviados and len((dados.descricao or "").strip()) < DESCRICAO_MINIMA:
        raise RegraViolada("Descreva o que ele faz, com ao menos 5 caracteres.")
    if "situacao" in enviados:
        if dados.situacao == "desativado":
            raise RegraViolada("Use a desativação para descontinuar um ativo.")
        if dados.situacao is None or sessao.get(SituacaoAtivo, dados.situacao) is None:
            raise RegraViolada("Escolha uma situação da lista.")
    _exigir_no_dicionario(
        sessao, Criticidade, dados.criticidade, "Escolha uma criticidade da lista."
    )
    _exigir_no_dicionario(
        sessao, ToleranciaParada, dados.tolerancia, "Escolha uma tolerância da lista."
    )
    _exigir_no_dicionario(
        sessao, CamadaArquitetura, dados.camada_arquitetura, "Escolha uma camada da lista."
    )
    _exigir_no_dicionario(sessao, Torre, dados.torre_id, "Escolha uma torre cadastrada.")
    for campo in ("responsavel_tecnico_id", "responsavel_negocio_id"):
        pessoa_id = getattr(dados, campo)
        if pessoa_id is not None and sessao.get(Pessoa, pessoa_id) is None:
            raise RegraViolada("Escolha uma pessoa cadastrada.")
    if "areas" in enviados:
        areas = dados.areas or []
        if not areas:
            raise RegraViolada("Escolha ao menos uma área usuária.")
        conhecidas = set(sessao.scalars(select(Area.id).where(Area.id.in_(areas))))
        if conhecidas != set(areas):
            raise RegraViolada("Escolha áreas usuárias cadastradas.")
    if dados.n2_id is not None:
        n2 = sessao.get(N2, dados.n2_id)
        torre = dados.torre_id if "torre_id" in enviados else a.torre_id
        if n2 is None or n2.torre_id != torre:
            raise RegraViolada("Escolha um N2 da torre deste ativo.")


def _aplicar_responsabilidade(
    sessao: Session, a: Ativo, dados: PaisagemEdicao, enviados: set[str]
) -> None:
    for campo in CAMPOS_DE_RESPONSABILIDADE:
        if campo in enviados:
            setattr(a, campo, getattr(dados, campo))
    # Mudou de torre sem dizer o N2: o antigo não pertence mais a ela.
    if "torre_id" in enviados and "n2_id" not in enviados and a.n2_id is not None:
        n2 = sessao.get(N2, a.n2_id)
        if n2 is not None and n2.torre_id != a.torre_id:
            a.n2_id = None


def _trocar_areas(sessao: Session, a: Ativo, areas: list[UUID]) -> None:
    desejadas = list(dict.fromkeys(areas))
    atuais = {
        v.area_id: v for v in sessao.scalars(select(AtivoArea).where(AtivoArea.ativo_id == a.id))
    }
    for area_id, vinculo in atuais.items():
        if area_id not in desejadas:
            sessao.delete(vinculo)
    for i, area_id in enumerate(desejadas):
        if area_id in atuais:
            atuais[area_id].principal = i == 0
        else:
            sessao.add(AtivoArea(ativo_id=a.id, area_id=area_id, principal=i == 0))


def _trocar_filhos(sessao: Session, modelo, coluna, a: Ativo, desejados: set[str]) -> None:  # noqa: ANN001
    """Só o que mudou: apagar e regravar tudo encheria a trilha de ruído."""
    atuais = set(sessao.scalars(select(coluna).where(modelo.ativo_id == a.id)))
    if atuais - desejados:
        sessao.execute(
            delete(modelo).where(modelo.ativo_id == a.id, coluna.in_(atuais - desejados))
        )
    sessao.add_all(modelo(ativo_id=a.id, **{coluna.key: d}) for d in desejados - atuais)


def editar_funcoes(sessao: Session, id: UUID, dados: FuncoesEdicao, autor: UsuarioAtual) -> Ficha:
    a = _para_editar(sessao, id, autor, dados.versao)
    desejadas = set(dados.funcoes)
    conhecidas = set(sessao.scalars(select(Funcao.id).where(Funcao.id.in_(desejadas))))
    if conhecidas != desejadas:
        raise RegraViolada("Escolha funções do mapa de processos.")
    _trocar_filhos(sessao, AtivoFuncao, AtivoFuncao.funcao_id, a, desejadas)
    a.funcoes_confirmadas = dados.funcoes_confirmadas
    _carimbar(a)
    sessao.flush()
    return montar_ficha(sessao, a)


def editar_hospedagem(
    sessao: Session, id: UUID, dados: HospedagemEdicao, autor: UsuarioAtual
) -> Ficha:
    a = _para_editar(sessao, id, autor, dados.versao)
    desejadas = set(dados.hospedagens)
    # "A confirmar" é a ausência de resposta: não convive com uma resposta.
    if len(desejadas) > 1:
        desejadas.discard("confirmar")
    conhecidas = set(
        sessao.scalars(select(Hospedagem.codigo).where(Hospedagem.codigo.in_(desejadas)))
    )
    if conhecidas != desejadas:
        raise RegraViolada("Escolha onde ele roda entre as opções da lista.")
    _trocar_filhos(sessao, AtivoHospedagem, AtivoHospedagem.hospedagem, a, desejadas)
    a.hospedagem_confirmada = dados.hospedagem_confirmada
    _carimbar(a)
    sessao.flush()
    return montar_ficha(sessao, a)


def desativar(sessao: Session, id: UUID, versao: int, autor: UsuarioAtual) -> Ficha:
    """Nada se apaga: a situação muda e o histórico fica."""
    a = buscar_ativo(sessao, id, trava=True)
    exigir_definir_responsaveis(autor, a.torre_id)
    if a.situacao == "desativado":
        raise Conflito("Este ativo já está descontinuado.")
    _conferir_versao(a, versao)
    marcar_autor_na_sessao(sessao, autor.id)
    a.situacao = "desativado"
    _carimbar(a)
    sessao.add(
        AtivoEvento(
            ativo_id=a.id,
            tipo="desativado",
            texto=f"Ativo descontinuado por {autor.nome}",
            por=autor.id,
        )
    )
    sessao.flush()
    return montar_ficha(sessao, a)


def listar(sessao: Session, q: str | None) -> list[AtivoResumo]:
    """A lista mínima para escolher um ativo. Os filtros de leitura entram na etapa 9."""
    consulta = select(Ativo).order_by(Ativo.nome).limit(TETO_DA_LISTA)
    termo = (q or "").strip()
    if termo:
        padrao = "%" + termo.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        consulta = consulta.where(cast(Ativo.nome, Text).ilike(padrao, escape="\\"))
    return [
        AtivoResumo(
            id=a.id,
            nome=a.nome,
            natureza=a.natureza,
            torre_id=a.torre_id,
            situacao=a.situacao,
            camada_arquitetura=a.camada_arquitetura,
        )
        for a in sessao.scalars(consulta)
    ]
