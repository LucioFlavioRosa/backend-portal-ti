"""Ler do portal o que a planilha de ativos mostra e aceita: os ativos e as listas de valores."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import Ativo, AtivoFuncao, AtivoHospedagem
from app.banco.tabelas_organizacao import N2, LiderDaTorre, Pessoa, Torre
from app.banco.tabelas_vocabulario import (
    CamadaArquitetura,
    Criticidade,
    Funcao,
    Hospedagem,
    SituacaoAtivo,
    ToleranciaParada,
)
from app.casos_de_uso.torre_dos_bps import ler_torre_dos_bps
from app.dominio.planilha_de_ativos import (
    CANAIS_DE_ACESSO,
    ROTULOS,
    AtivoNaPlanilha,
    ListasDaPlanilha,
    Opcoes,
    PessoaDaPlanilha,
    celula_das_escolhas,
)
from app.dominio.torre_dos_bps import TorreDosBps

#: Estas situações a planilha não aceita: descontinuar é por `POST /desativacao`, e "a
#: confirmar" é a falta de resposta, que não se escolhe.
SITUACOES_FORA_DA_LISTA = frozenset({"desativado", "confirmar"})
#: O "Sem resposta" de onde roda: é a falta de resposta, não se escolhe.
HOSPEDAGEM_SEM_RESPOSTA = "confirmar"


@dataclass(frozen=True)
class Rotulos:
    """Os nomes que a planilha mostra no lugar dos ids (torre, N2, líder, situação, pessoa)."""

    torres: dict[str, str]
    n2: dict[str, str]
    lideres: dict[UUID, str]
    situacoes: dict[str, str]
    camadas: dict[str, str]
    pessoas: dict[UUID, PessoaDaPlanilha]
    #: Função de negócio → nome, na ordem do Mapa de Capabilities.
    funcoes: dict[str, str] = field(default_factory=dict)
    #: Onde roda → rótulo, na ordem do dicionário, sem o "Sem resposta".
    hospedagens: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class EscolhasDosAtivos:
    """As escolhas de cada ativo que a planilha mostra (funções de negócio, onde roda)."""

    funcoes: dict[UUID, list[str]] = field(default_factory=dict)
    hospedagens: dict[UUID, list[str]] = field(default_factory=dict)


def carregar_escolhas(sessao: Session, ids: Iterable[UUID] | None = None) -> EscolhasDosAtivos:
    """Lê as funções de negócio e onde roda dos ativos (escolhas, várias, confirmadas).

    Args:
        ids: os ativos a ler; nulo lê todos (download).
    """
    return EscolhasDosAtivos(
        funcoes=_por_ativo(sessao, AtivoFuncao.ativo_id, AtivoFuncao.funcao_id, ids),
        hospedagens=_por_ativo(sessao, AtivoHospedagem.ativo_id, AtivoHospedagem.hospedagem, ids),
    )


def _por_ativo(sessao: Session, ativo, valor, ids: Iterable[UUID] | None) -> dict[UUID, list[str]]:  # noqa: ANN001
    """Agrupa os valores de uma tabela de escolhas pelo ativo."""
    consulta = select(ativo, valor)
    if ids is not None:
        consulta = consulta.where(ativo.in_(list(ids)))
    por_ativo: dict[UUID, list[str]] = {}
    for ativo_id, codigo in sessao.execute(consulta):
        por_ativo.setdefault(ativo_id, []).append(codigo)
    return por_ativo


def _funcoes_por_nome(sessao: Session) -> list[tuple[str, str]]:
    return list(sessao.execute(select(Funcao.nome, Funcao.id).order_by(Funcao.ordem, Funcao.nome)))


def _hospedagens_por_rotulo(sessao: Session) -> list[tuple[str, str]]:
    consulta = (
        select(Hospedagem.rotulo, Hospedagem.codigo)
        .where(Hospedagem.codigo != HOSPEDAGEM_SEM_RESPOSTA)
        .order_by(Hospedagem.ordem)
    )
    return list(sessao.execute(consulta))


def carregar_rotulos(sessao: Session) -> Rotulos:
    """Lê os nomes que a planilha mostra no lugar dos ids (rótulos, torre, N2, pessoa)."""
    return Rotulos(
        funcoes={i: nome for nome, i in _funcoes_por_nome(sessao)},
        hospedagens={codigo: rotulo for rotulo, codigo in _hospedagens_por_rotulo(sessao)},
        torres=dict(sessao.execute(select(Torre.id, Torre.nome)).all()),
        n2=dict(sessao.execute(select(N2.id, N2.nome)).all()),
        lideres=dict(sessao.execute(select(LiderDaTorre.id, LiderDaTorre.nome_atual)).all()),
        situacoes=dict(sessao.execute(select(SituacaoAtivo.codigo, SituacaoAtivo.rotulo)).all()),
        camadas=dict(
            sessao.execute(select(CamadaArquitetura.codigo, CamadaArquitetura.rotulo)).all()
        ),
        pessoas={
            i: PessoaDaPlanilha(nome, email)
            for i, nome, email in sessao.execute(select(Pessoa.id, Pessoa.nome, Pessoa.email))
        },
    )


def ativo_na_planilha(
    a: Ativo, r: Rotulos, torre_dos_bps: TorreDosBps, escolhas: EscolhasDosAtivos
) -> AtivoNaPlanilha:
    """Dá o ativo com os rótulos que a planilha mostra (linha do download, base da comparação).

    O BP de negócio gravado que não vale mais (torre que perdeu a marca) aparece vazio, como
    a ficha o lê. Funções de negócio e onde roda só aparecem confirmados: a proposta que
    ninguém confirmou fica vazia.
    """
    bp = torre_dos_bps.bp_que_vale(a.bp_n2_id)
    funcoes = escolhas.funcoes.get(a.id, []) if a.funcoes_confirmadas else []
    hospedagens = escolhas.hospedagens.get(a.id, []) if a.hospedagem_confirmada else []
    return AtivoNaPlanilha.de(
        codigo=a.codigo,
        versao=a.versao,
        nome=a.nome,
        descricao=a.descricao,
        situacao=r.situacoes.get(a.situacao, a.situacao),
        criticidade=a.criticidade or "",
        tolerancia=a.tolerancia or "",
        camada=r.camadas.get(a.camada_arquitetura or "", ""),
        cmdb_codigo=a.cmdb_codigo or "",
        acesso=_rotulo_do_canal(a.acesso_canal),
        torre=r.torres.get(a.torre_id or "", ""),
        n2=r.n2.get(a.n2_id or "", ""),
        lider=r.lideres.get(a.lider_da_torre_id, "") if a.lider_da_torre_id else "",
        bp=r.n2.get(bp or "", ""),
        bp_nao_se_aplica=a.bp_nao_se_aplica,
        owner=r.pessoas.get(a.owner_id) if a.owner_id else None,
        tecnico=r.pessoas.get(a.responsavel_tecnico_id) if a.responsavel_tecnico_id else None,
        negocio=r.pessoas.get(a.responsavel_negocio_id) if a.responsavel_negocio_id else None,
        negocio_nao_se_aplica=a.responsavel_negocio_nao_se_aplica,
        familia=a.familia or "",
        fornecedor=(a.respostas_do_registro or {}).get("fornecedor") or "",
        acesso_outro_canal=a.acesso_outro_canal or "",
        acesso_suporte_url=a.acesso_suporte_url or "",
        tecnologias_texto=a.tecnologias_texto or "",
        funcoes=celula_das_escolhas(_na_ordem(r.funcoes, funcoes)),
        hospedagens=celula_das_escolhas(_na_ordem(r.hospedagens, hospedagens)),
        marcas=frozenset(a.campos_nao_sei or ()),
    )


def _na_ordem(rotulos: dict[str, str], codigos: Iterable[str]) -> list[str]:
    """Os rótulos dos códigos, na ordem da lista; o código fora dela (`confirmar`) não aparece."""
    escolhidos = set(codigos)
    return [rotulo for codigo, rotulo in rotulos.items() if codigo in escolhidos]


def _rotulo_do_canal(codigo: str | None) -> str:
    return next((r for r, c in CANAIS_DE_ACESSO.items() if c == codigo), "")


def ativos_da_planilha(sessao: Session) -> list[AtivoNaPlanilha]:
    """Lista todos os ativos como a planilha os mostra, por nome (download, inventário, base)."""
    rotulos = carregar_rotulos(sessao)
    torre_dos_bps = ler_torre_dos_bps(sessao)
    escolhas = carregar_escolhas(sessao)
    ativos = sessao.scalars(select(Ativo).order_by(Ativo.nome, Ativo.codigo))
    return [ativo_na_planilha(a, rotulos, torre_dos_bps, escolhas) for a in ativos]


def carregar_listas(sessao: Session) -> ListasDaPlanilha:
    """Lê os valores válidos de cada coluna (aba Listas, situação, torre, N2, BP, pessoas)."""
    situacoes = (
        select(SituacaoAtivo.rotulo, SituacaoAtivo.codigo)
        .where(SituacaoAtivo.codigo.not_in(SITUACOES_FORA_DA_LISTA))
        .order_by(SituacaoAtivo.ordem)
    )
    criticidades = select(Criticidade.rotulo, Criticidade.codigo).order_by(Criticidade.ordem)
    tolerancias = select(ToleranciaParada.rotulo, ToleranciaParada.codigo).order_by(
        ToleranciaParada.ordem
    )
    torres = select(Torre.nome, Torre.id).where(Torre.ativo).order_by(Torre.ordem, Torre.nome)
    lideres = (
        select(LiderDaTorre.torre_id, LiderDaTorre.nome_atual, LiderDaTorre.id)
        .where(LiderDaTorre.ativo)
        .order_by(LiderDaTorre.ordem)
    )
    n2 = sessao.execute(select(N2.torre_id, N2.nome, N2.id).order_by(N2.ordem, N2.nome)).all()
    camadas = select(CamadaArquitetura.rotulo, CamadaArquitetura.codigo).order_by(
        CamadaArquitetura.rotulo
    )
    itens_dos_bps = ler_torre_dos_bps(sessao).itens
    return ListasDaPlanilha(
        situacoes=Opcoes.de("Situação", sessao.execute(situacoes).tuples()),
        criticidades=Opcoes.de("Criticidade", sessao.execute(criticidades).tuples()),
        tolerancias=Opcoes.de("Tempo limite de parada", sessao.execute(tolerancias).tuples()),
        torres=Opcoes.de("Torre", sessao.execute(torres).tuples()),
        camadas=Opcoes.de("Camada", sessao.execute(camadas).tuples()),
        n2_por_torre=_opcoes_por_torre("N2 ou BP", n2),
        lideres_por_torre=_opcoes_por_torre(
            "Líder da torre", ((t, n, str(i)) for t, n, i in sessao.execute(lideres))
        ),
        bps=Opcoes.de("BP de negócio", ((nome, i) for _, nome, i in n2 if i in itens_dos_bps)),
        funcoes=Opcoes.de(ROTULOS["funcoes"], _funcoes_por_nome(sessao)),
        hospedagens=Opcoes.de(ROTULOS["hospedagens"], _hospedagens_por_rotulo(sessao)),
        pessoas_por_email={
            email.lower(): str(i)
            for i, email in sessao.execute(select(Pessoa.id, Pessoa.email)).tuples()
            if email
        },
    )


def _opcoes_por_torre(coluna: str, linhas: Iterable[tuple[str, str, str]]) -> dict[str, Opcoes]:
    """Agrupa as linhas (torre, rótulo, código) em opções por torre."""
    por_torre: dict[str, list[tuple[str, str]]] = {}
    for torre_id, rotulo, codigo in linhas:
        por_torre.setdefault(torre_id, []).append((rotulo, codigo))
    return {t: Opcoes.de(coluna, pares) for t, pares in por_torre.items()}
