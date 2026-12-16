"""Ler do portal o que a planilha de ativos mostra e aceita: os ativos e as listas de valores."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import Ativo, AtivoFuncao, AtivoHospedagem, Resposta
from app.banco.tabelas_organizacao import N2, LiderDaTorre, Pessoa, Torre
from app.banco.tabelas_vocabulario import (
    Criticidade,
    Funcao,
    Hospedagem,
    SituacaoAtivo,
    ToleranciaParada,
)
from app.casos_de_uso.ler_ficha import catalogo_de_perguntas, contexto_do_ativo
from app.casos_de_uso.torre_dos_bps import ler_torre_dos_bps
from app.dominio.planilha_de_ativos import (
    CANAIS_DE_ACESSO,
    NAO_SEI,
    ROTULOS,
    AtivoNaPlanilha,
    Coluna,
    ListasDaPlanilha,
    Opcoes,
    PessoaDaPlanilha,
    celula_das_escolhas,
    chave_da_pergunta,
    colunas_das_perguntas,
    colunas_que_o_papel_le,
    fora_da_natureza,
)
from app.dominio.torre_dos_bps import TorreDosBps
from app.dominio.varredura import ORIGEM as ORIGEM_DA_VARREDURA

#: Estas situações a planilha não aceita: descontinuar é por `POST /desativacao`, e "a
#: confirmar" é a falta de resposta, que não se escolhe.
SITUACOES_FORA_DA_LISTA = frozenset({"desativado", "confirmar"})
#: O "Sem resposta" de onde roda: é a falta de resposta, não se escolhe.
HOSPEDAGEM_SEM_RESPOSTA = "confirmar"
#: Os textos livres da paisagem que vêm do ativo com o mesmo nome da coluna.
TEXTOS_DA_PAISAGEM = ("familia", "acesso_outro_canal", "acesso_suporte_url", "tecnologias_texto")


@dataclass(frozen=True)
class Rotulos:
    """Os nomes que a planilha mostra no lugar dos ids (torre, N2, líder, situação, pessoa)."""

    torres: dict[str, str]
    n2: dict[str, str]
    lideres: dict[UUID, str]
    situacoes: dict[str, str]
    pessoas: dict[UUID, PessoaDaPlanilha]
    #: Função de negócio → nome, na ordem do Mapa de Capabilities.
    funcoes: dict[str, str] = field(default_factory=dict)
    #: Onde roda → rótulo, na ordem do dicionário, sem o "Sem resposta".
    hospedagens: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class EscolhasDosAtivos:
    """O que cada ativo respondeu e a planilha mostra (funções, onde roda, respostas da ficha)."""

    funcoes: dict[UUID, list[str]] = field(default_factory=dict)
    hospedagens: dict[UUID, list[str]] = field(default_factory=dict)
    #: Ativo → pergunta → a resposta gravada.
    respostas: dict[UUID, dict[str, Resposta]] = field(default_factory=dict)


def carregar_escolhas(sessao: Session, ids: Iterable[UUID] | None = None) -> EscolhasDosAtivos:
    """Lê funções de negócio, onde roda e respostas da ficha (escolhas, seleções, respondidas).

    A sugestão da varredura não conta como resposta, como na ficha: fica fora até uma pessoa
    confirmar.

    Args:
        ids: os ativos a ler; nulo lê todos (download).
    """
    ids = None if ids is None else list(ids)
    respostas: dict[UUID, dict[str, Resposta]] = {}
    consulta = select(Resposta).where(Resposta.origem.is_distinct_from(ORIGEM_DA_VARREDURA))
    if ids is not None:
        consulta = consulta.where(Resposta.ativo_id.in_(ids))
    for r in sessao.scalars(consulta):
        respostas.setdefault(r.ativo_id, {})[r.pergunta_id] = r
    return EscolhasDosAtivos(
        funcoes=_por_ativo(sessao, AtivoFuncao.ativo_id, AtivoFuncao.funcao_id, ids),
        hospedagens=_por_ativo(sessao, AtivoHospedagem.ativo_id, AtivoHospedagem.hospedagem, ids),
        respostas=respostas,
    )


def _celulas_das_respostas(
    gravadas: dict[str, Resposta], perguntas: Sequence[Coluna]
) -> dict[str, str]:
    """O texto de cada coluna de pergunta: a resposta ("Não sei" se for) ou o complemento.

    O complemento gravado da pergunta que o catálogo diz ter complemento, mas sem coluna na
    planilha, vem na chave dele, fora das colunas: a ficha grava resposta e complemento juntos,
    e assim mudar a resposta não o apaga.
    """
    celulas = {}
    chaves = {c.chave for c in perguntas}
    for c in perguntas:
        r = gravadas.get(c.pergunta.id) if c.pergunta else None
        if r is None:
            continue
        if c.complemento:
            celulas[c.chave] = r.complemento or ""
            continue
        celulas[c.chave] = NAO_SEI if r.nao_sei else str(r.valor or "")
        do_complemento = chave_da_pergunta(c.pergunta.id, complemento=True)
        if c.pergunta.rotulo_do_complemento and do_complemento not in chaves and r.complemento:
            celulas[do_complemento] = r.complemento
    return celulas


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
        pessoas={
            i: PessoaDaPlanilha(nome, email)
            for i, nome, email in sessao.execute(select(Pessoa.id, Pessoa.nome, Pessoa.email))
        },
    )


def ativo_na_planilha(
    a: Ativo,
    r: Rotulos,
    torre_dos_bps: TorreDosBps,
    escolhas: EscolhasDosAtivos,
    perguntas: Sequence[Coluna] = (),
) -> AtivoNaPlanilha:
    """Dá o ativo com os rótulos que a planilha mostra (linha do download, base da comparação).

    O BP de negócio gravado que não vale mais (torre que perdeu a marca) aparece vazio, como
    a ficha o lê. Funções de negócio e onde roda só aparecem confirmados: a proposta que
    ninguém confirmou fica vazia.

    Args:
        perguntas: as colunas de pergunta da ficha que a planilha tem (as que o papel lê).
    """
    bp = torre_dos_bps.bp_que_vale(a.bp_n2_id)
    return AtivoNaPlanilha.de(
        codigo=a.codigo,
        versao=a.versao,
        nome=a.nome,
        descricao=a.descricao,
        situacao=r.situacoes.get(a.situacao, a.situacao),
        criticidade=a.criticidade or "",
        tolerancia=a.tolerancia or "",
        cmdb_codigo=a.cmdb_codigo or "",
        acesso=_rotulo_do_canal(a.acesso_canal),
        torre=r.torres.get(a.torre_id or "", ""),
        n2=r.n2.get(a.n2_id or "", ""),
        lider=r.lideres.get(a.lider_da_torre_id, "") if a.lider_da_torre_id else "",
        bp=r.n2.get(bp or "", ""),
        bp_nao_se_aplica=a.bp_nao_se_aplica,
        owner=r.pessoas.get(a.owner_id),
        tecnico=r.pessoas.get(a.responsavel_tecnico_id),
        negocio=r.pessoas.get(a.responsavel_negocio_id),
        negocio_nao_se_aplica=a.responsavel_negocio_nao_se_aplica,
        **_textos_da_paisagem(a),
        **_escolhas_confirmadas(a, r, escolhas),
        marcas=frozenset(a.campos_nao_sei or ()),
        perguntas=perguntas,
        respostas=_celulas_das_respostas(escolhas.respostas.get(a.id, {}), perguntas),
        fora_da_natureza=fora_da_natureza(perguntas, contexto_do_ativo(a, ())),
    )


def _textos_da_paisagem(a: Ativo) -> dict[str, str]:
    """As células de texto livre da paisagem: família, fornecedor, acesso e tecnologias."""
    textos = {c: getattr(a, c) or "" for c in TEXTOS_DA_PAISAGEM}
    return {**textos, "fornecedor": (a.respostas_do_registro or {}).get("fornecedor") or ""}


def _escolhas_confirmadas(a: Ativo, r: Rotulos, escolhas: EscolhasDosAtivos) -> dict[str, str]:
    """As células de funções e onde roda; a proposta que ninguém confirmou fica vazia."""
    funcoes = escolhas.funcoes.get(a.id, []) if a.funcoes_confirmadas else []
    hospedagens = escolhas.hospedagens.get(a.id, []) if a.hospedagem_confirmada else []
    return {
        "funcoes": celula_das_escolhas(_na_ordem(r.funcoes, funcoes)),
        "hospedagens": celula_das_escolhas(_na_ordem(r.hospedagens, hospedagens)),
    }


def _na_ordem(rotulos: dict[str, str], codigos: Iterable[str]) -> list[str]:
    """Os rótulos dos códigos, na ordem da lista; o código fora dela (`confirmar`) não aparece."""
    escolhidos = set(codigos)
    return [rotulo for codigo, rotulo in rotulos.items() if codigo in escolhidos]


def _rotulo_do_canal(codigo: str | None) -> str:
    return next((r for r, c in CANAIS_DE_ACESSO.items() if c == codigo), "")


def ativos_da_planilha(sessao: Session, perguntas: Sequence[Coluna] = ()) -> list[AtivoNaPlanilha]:
    """Lista todos os ativos como a planilha os mostra, por nome (download, inventário, base).

    Args:
        perguntas: as colunas de pergunta da ficha que a planilha tem (as que o papel lê).
    """
    rotulos = carregar_rotulos(sessao)
    torre_dos_bps = ler_torre_dos_bps(sessao)
    escolhas = carregar_escolhas(sessao)
    ativos = sessao.scalars(select(Ativo).order_by(Ativo.nome, Ativo.codigo))
    return [ativo_na_planilha(a, rotulos, torre_dos_bps, escolhas, perguntas) for a in ativos]


def colunas_das_perguntas_do_papel(
    sessao: Session, papel: str | None
) -> tuple[tuple[Coluna, ...], tuple[Coluna, ...]]:
    """Lê as colunas de pergunta que o papel lê e as restritas (perfil, permissão, visibilidade).

    São só as perguntas do modal de registro (`colunas_das_perguntas`), seja qual for o resto
    do catálogo.

    Returns:
        As colunas que o papel lê e grava, e as das perguntas restritas que ele não lê.
    """
    return colunas_que_o_papel_le(colunas_das_perguntas(catalogo_de_perguntas(sessao)), papel)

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
    itens_dos_bps = ler_torre_dos_bps(sessao).itens
    return ListasDaPlanilha(
        situacoes=Opcoes.de("Situação", sessao.execute(situacoes).tuples()),
        criticidades=Opcoes.de("Criticidade", sessao.execute(criticidades).tuples()),
        tolerancias=Opcoes.de("Tempo limite de parada", sessao.execute(tolerancias).tuples()),
        torres=Opcoes.de("Torre", sessao.execute(torres).tuples()),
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
