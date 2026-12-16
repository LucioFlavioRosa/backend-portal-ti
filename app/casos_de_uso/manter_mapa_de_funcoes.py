"""Consultar e manter o Mapa de funções: divisões, subdivisões e a transferência de ativos.

A divisão é o `bloco_de_capability`; a subdivisão, a `funcao` (a função de negócio). Um ativo
se liga à subdivisão por "Para que serve" (`ativo_funcao`) e pelo impacto de parada
(`ativo_impacto_funcao`).
"""

from __future__ import annotations

from sqlalchemy import Integer, cast, delete, exists, func, or_, select, true, union, update
from sqlalchemy.orm import Session

from app.banco.autoria import marcar_autor_na_sessao
from app.banco.gravar import alterar, inserir
from app.banco.tabelas_ativos import Ativo, AtivoEvento, AtivoFuncao, AtivoImpactoFuncao
from app.banco.tabelas_vocabulario import BlocoDeCapability, Funcao
from app.casos_de_uso.edicao_de_caixas import (
    carimbar,
    contar,
    para_editar,
    proxima_ordem,
    remover_vazia,
    trocar_com_a_vizinha,
)
from app.casos_de_uso.ler_ficha import buscar_ativo
from app.dominio.erros import Conflito, NaoEncontrado, RegraViolada
from app.dominio.identidade import UsuarioAtual
from app.dominio.nome_do_ativo import nome_normalizado
from app.dominio.organizacao import codigo_do_nome
from app.esquemas.mapa_de_funcoes import (
    AtivoNaSubdivisao,
    DivisaoEdicao,
    DivisaoNova,
    DivisaoSaida,
    MapaDeFuncoesSaida,
    SubdivisaoEdicao,
    SubdivisaoNova,
    SubdivisaoSaida,
    Transferencia,
)
from app.esquemas.organizacao import Movimento

ORDEM_DA_DIVISAO = (BlocoDeCapability.ordem, BlocoDeCapability.id)
ORDEM_DA_SUBDIVISAO = (Funcao.ordem, Funcao.id)
#: Serializa quem gera id novo: o próximo `Pnnn` e o código livre da divisão.
_TRAVA_DOS_IDS = "mapa_de_funcoes_ids"

_DIVISAO_REPETIDA = "Já existe uma divisão com este nome. Use outro nome ou edite a existente."
_SUBDIVISAO_REPETIDA = (
    "Já existe uma subdivisão com este nome nesta divisão. Use outro nome ou edite a existente."
)
_DIVISAO_NAO_ENCONTRADA = "Divisão não encontrada."
_SUBDIVISAO_NAO_ENCONTRADA = "Subdivisão não encontrada."
_ESCOLHA_A_DIVISAO = "Escolha uma divisão do Mapa de funções."
_ESCOLHA_O_DESTINO = "Escolha para qual subdivisão do Mapa de funções o ativo vai."
_DESTINO_E_A_ORIGEM = "Escolha uma subdivisão diferente da que o ativo vai deixar."
_ATIVO_FORA_DA_ORIGEM = "Este ativo não está mais nesta subdivisão. Recarregue a página."


# -- leitura ------------------------------------------------------------------------------------


def consultar(sessao: Session) -> MapaDeFuncoesSaida:
    """Lista as divisões com as subdivisões e quantos ativos cada uma tem (mapa, catálogo)."""
    por_divisao = _subdivisoes_por_divisao(sessao)
    return MapaDeFuncoesSaida(
        divisoes=[
            _divisao_saida(b, por_divisao.get(b.id, []))
            for b in sessao.scalars(select(BlocoDeCapability).order_by(*ORDEM_DA_DIVISAO))
        ]
    )


def ativos_da_subdivisao(sessao: Session, id: str) -> list[AtivoNaSubdivisao]:
    """Lista os ativos ligados à subdivisão e por qual ligação (transferir, excluir, vínculos).

    Desativado também entra: ele segue ligado e impede a exclusão.

    Raises:
        NaoEncontrado: a subdivisão não existe.
    """
    if sessao.get(Funcao, id) is None:
        raise NaoEncontrado(_SUBDIVISAO_NAO_ENCONTRADA)
    para_que_serve = Ativo.id.in_(select(AtivoFuncao.ativo_id).where(AtivoFuncao.funcao_id == id))
    impacto = Ativo.id.in_(
        select(AtivoImpactoFuncao.ativo_id).where(AtivoImpactoFuncao.funcao_id == id)
    )
    linhas = sessao.execute(
        select(Ativo.id, Ativo.nome, Ativo.situacao, para_que_serve, impacto)
        .where(or_(para_que_serve, impacto))
        .order_by(Ativo.nome)
    )
    return [
        AtivoNaSubdivisao(id=i, nome=n, situacao=s, para_que_serve=p, impacto=m)
        for i, n, s, p, m in linhas
    ]


# -- divisões -----------------------------------------------------------------------------------


def cadastrar_divisao(sessao: Session, dados: DivisaoNova) -> DivisaoSaida:
    """Cadastra a divisão no fim do mapa (nova divisão, bloco, grupo de funções).

    O id é o código do nome, com `-2`, `-3` se já estiver em uso; a área é o próprio id, e o
    mapa visual põe a área que não conhece no fim, em largura cheia.

    Raises:
        Conflito: já existe divisão com o nome, sem diferenciar caixa e acento.
        RegraViolada: o nome não tem letra nem número.
    """
    _travar_os_ids(sessao)
    id = _codigo_livre(sessao, codigo_do_nome(dados.nome))
    registro = BlocoDeCapability(
        id=id,
        nome=dados.nome,
        nome_normalizado=nome_normalizado(dados.nome),
        area=id,
        ordem=proxima_ordem(sessao, select(func.max(BlocoDeCapability.ordem))),
        versao=1,
    )
    return _divisao_saida(inserir(sessao, registro, ao_colidir=_DIVISAO_REPETIDA), [])


def editar_divisao(sessao: Session, id: str, dados: DivisaoEdicao) -> DivisaoSaida:
    """Renomeia a divisão com versão otimista; o id não muda (renomear, corrigir o nome).

    Raises:
        NaoEncontrado: a divisão não existe.
        Conflito: versão desatualizada, ou o nome já é de outra divisão.
    """
    registro = para_editar(sessao, BlocoDeCapability, id, dados.versao)

    def mudanca() -> None:
        registro.nome = dados.nome
        registro.nome_normalizado = nome_normalizado(dados.nome)
        carimbar(registro)

    alterar(sessao, registro, mudanca, ao_colidir=_DIVISAO_REPETIDA)
    return _divisao_saida(registro, _subdivisoes_por_divisao(sessao, id).get(id, []))


def mover_divisao(sessao: Session, id: str, movimento: Movimento) -> MapaDeFuncoesSaida:
    """Troca a divisão de lugar com a vizinha (ordenar, reordenar, posição no mapa).

    Raises:
        NaoEncontrado: a divisão não existe.
    """
    if sessao.get(BlocoDeCapability, id) is None:
        raise NaoEncontrado(_DIVISAO_NAO_ENCONTRADA)
    trocar_com_a_vizinha(sessao, BlocoDeCapability, true(), ORDEM_DA_DIVISAO, id, movimento)
    return consultar(sessao)


def remover_divisao(sessao: Session, id: str) -> None:
    """Exclui a divisão sem subdivisões (apagar, remover divisão vazia).

    Raises:
        NaoEncontrado: a divisão não existe.
        Conflito: a divisão tem subdivisões; a resposta diz quantas.
    """
    registro = sessao.get(BlocoDeCapability, id, with_for_update=True)
    if registro is None:
        raise NaoEncontrado(_DIVISAO_NAO_ENCONTRADA)
    subdivisoes = contar(sessao, select(func.count()).where(Funcao.bloco_id == id))
    remover_vazia(sessao, registro, "Esta divisão", subdivisoes=subdivisoes)


# -- subdivisões --------------------------------------------------------------------------------


def cadastrar_subdivisao(sessao: Session, dados: SubdivisaoNova) -> SubdivisaoSaida:
    """Cadastra a subdivisão no fim da divisão (função de negócio nova, caixa do mapa).

    O id é o próximo `Pnnn` (o maior `P` mais 1).

    Raises:
        RegraViolada: a divisão não existe.
        Conflito: a divisão já tem subdivisão com o nome, sem diferenciar caixa e acento.
    """
    _exigir_divisao(sessao, dados.divisao_id)
    _travar_os_ids(sessao)
    registro = Funcao(
        id=_proximo_id_de_funcao(sessao),
        bloco_id=dados.divisao_id,
        grupo=dados.grupo,
        nome=dados.nome,
        nome_normalizado=nome_normalizado(dados.nome),
        ordem=_fim_da_divisao(sessao, dados.divisao_id),
        versao=1,
    )
    return _subdivisao_saida(inserir(sessao, registro, ao_colidir=_SUBDIVISAO_REPETIDA), 0)


def editar_subdivisao(sessao: Session, id: str, dados: SubdivisaoEdicao) -> SubdivisaoSaida:
    """Renomeia a subdivisão ou a muda de divisão, com versão otimista (editar, mover, grupo).

    O id não muda: os ativos ligados vão junto para a outra divisão, onde a subdivisão entra
    no fim.

    Raises:
        NaoEncontrado: a subdivisão não existe.
        Conflito: versão desatualizada, ou o nome já está na divisão de destino.
        RegraViolada: a divisão de destino não existe.
    """
    registro = para_editar(sessao, Funcao, id, dados.versao)
    nova_ordem = None
    if dados.divisao_id != registro.bloco_id:
        _exigir_divisao(sessao, dados.divisao_id)
        nova_ordem = _fim_da_divisao(sessao, dados.divisao_id)

    def mudanca() -> None:
        registro.bloco_id = dados.divisao_id
        registro.nome = dados.nome
        registro.nome_normalizado = nome_normalizado(dados.nome)
        registro.grupo = dados.grupo
        if nova_ordem is not None:
            registro.ordem = nova_ordem
        carimbar(registro)

    alterar(sessao, registro, mudanca, ao_colidir=_SUBDIVISAO_REPETIDA)
    return _subdivisao_saida(registro, _ativos_ligados(sessao, id))


def mover_subdivisao(sessao: Session, id: str, movimento: Movimento) -> MapaDeFuncoesSaida:
    """Troca a subdivisão de lugar com a vizinha dentro da divisão (ordenar, reordenar).

    Raises:
        NaoEncontrado: a subdivisão não existe.
    """
    alvo = sessao.get(Funcao, id)
    if alvo is None:
        raise NaoEncontrado(_SUBDIVISAO_NAO_ENCONTRADA)
    irmas = Funcao.bloco_id == alvo.bloco_id
    trocar_com_a_vizinha(sessao, Funcao, irmas, ORDEM_DA_SUBDIVISAO, id, movimento)
    return consultar(sessao)


def remover_subdivisao(sessao: Session, id: str) -> None:
    """Exclui a subdivisão que nenhum ativo usa, em nenhuma das duas ligações (apagar).

    Raises:
        NaoEncontrado: a subdivisão não existe.
        Conflito: algum ativo, desativado inclusive, está ligado; a resposta diz quantos.
    """
    registro = sessao.get(Funcao, id, with_for_update=True)
    if registro is None:
        raise NaoEncontrado(_SUBDIVISAO_NAO_ENCONTRADA)
    remover_vazia(sessao, registro, "Esta subdivisão", ativos=_ativos_ligados(sessao, id))


def transferir_ativo(
    sessao: Session, id: str, dados: Transferencia, autor: UsuarioAtual
) -> list[AtivoNaSubdivisao]:
    """Passa um ativo da subdivisão para outra, nas duas ligações (transferir, trocar, mover).

    Em cada ligação em que o ativo tem a origem: se já tem o destino, só perde a origem; se
    não, a origem vira o destino (o grau do impacto fica). O ativo ganha versão nova, a trilha
    grava a troca e o histórico ganha a frase. `funcoes_confirmadas` e o selo não mudam: é a
    reorganização do mapa, não uma resposta nova.

    Args:
        id: a subdivisão de origem.
    Returns:
        Os ativos que ainda restam na origem.
    Raises:
        NaoEncontrado: a origem ou o ativo não existe.
        RegraViolada: o destino não existe ou é a própria origem.
        Conflito: o ativo não está mais na origem.
    """
    origem = sessao.get(Funcao, id)
    if origem is None:
        raise NaoEncontrado(_SUBDIVISAO_NAO_ENCONTRADA)
    if dados.destino_id == id:
        raise RegraViolada(_DESTINO_E_A_ORIGEM, campo="destino_id")
    destino = sessao.get(Funcao, dados.destino_id)
    if destino is None:
        raise RegraViolada(_ESCOLHA_O_DESTINO, campo="destino_id")
    a = buscar_ativo(sessao, dados.ativo_id, trava=True)
    marcar_autor_na_sessao(sessao, autor.id)
    passadas = [
        _passar_a_ligacao(sessao, tabela, a.id, origem.id, destino.id)
        for tabela in (AtivoFuncao, AtivoImpactoFuncao)
    ]
    if passadas == [None, None]:
        raise Conflito(_ATIVO_FORA_DA_ORIGEM)
    carimbar(a)
    so_saiu = all(p in (None, "so_saiu") for p in passadas)
    texto = f"Função de negócio “{origem.nome}” passou para “{destino.nome}”"
    if so_saiu:
        texto = f"Função de negócio “{origem.nome}” retirada: o ativo já tinha “{destino.nome}”"
    sessao.add(
        AtivoEvento(
            ativo_id=a.id,
            tipo="funcao_transferida",
            texto=f"{texto}, na reorganização do Mapa de funções por {autor.nome}.",
            dados={"origem": origem.id, "destino": destino.id},
            por=autor.id,
        )
    )
    sessao.flush()
    return ativos_da_subdivisao(sessao, id)


# -- apoio --------------------------------------------------------------------------------------


def _passar_a_ligacao(sessao: Session, tabela, ativo_id, origem: str, destino: str) -> str | None:  # noqa: ANN001
    """Passa uma ligação do ativo da origem para o destino (troca, retirada).

    Returns:
        Nulo sem a origem nesta ligação; `so_saiu` quando o ativo já tinha o destino e só
        perdeu a origem; `trocou` quando a origem virou o destino.
    """
    da_origem = (tabela.ativo_id == ativo_id) & (tabela.funcao_id == origem)
    if not sessao.scalar(select(exists().where(da_origem))):
        return None
    tem_destino = exists().where(tabela.ativo_id == ativo_id, tabela.funcao_id == destino)
    if sessao.scalar(select(tem_destino)):
        sessao.execute(delete(tabela).where(da_origem))
        return "so_saiu"
    # Um `update` só: a trilha grava `funcao_id` de antes e de depois numa linha.
    sessao.execute(
        update(tabela).where(da_origem).values(funcao_id=destino),
        execution_options={"synchronize_session": False},
    )
    return "trocou"


def _ligacoes():  # noqa: ANN202
    """As duas ligações de ativo com subdivisão, sem repetir o par (ativo, subdivisão)."""
    return union(
        select(AtivoFuncao.ativo_id, AtivoFuncao.funcao_id),
        select(AtivoImpactoFuncao.ativo_id, AtivoImpactoFuncao.funcao_id),
    ).subquery()


def _ativos_ligados(sessao: Session, id: str) -> int:
    """Conta os ativos distintos ligados à subdivisão por qualquer das duas ligações."""
    ligacoes = _ligacoes()
    return contar(sessao, select(func.count()).where(ligacoes.c.funcao_id == id))


def _subdivisoes_por_divisao(
    sessao: Session, divisao_id: str | None = None
) -> dict[str, list[SubdivisaoSaida]]:
    """Agrupa as subdivisões por divisão, na ordem, com a contagem de ativos de cada uma.

    Args:
        divisao_id: só a desta divisão; nulo traz todas.
    """
    ligacoes = _ligacoes()
    por_subdivisao = dict(
        sessao.execute(
            select(ligacoes.c.funcao_id, func.count()).group_by(ligacoes.c.funcao_id)
        ).all()
    )
    consulta = select(Funcao).order_by(*ORDEM_DA_SUBDIVISAO)
    if divisao_id is not None:
        consulta = consulta.where(Funcao.bloco_id == divisao_id)
    agrupadas: dict[str, list[SubdivisaoSaida]] = {}
    for f in sessao.scalars(consulta):
        saida = _subdivisao_saida(f, por_subdivisao.get(f.id, 0))
        agrupadas.setdefault(f.bloco_id, []).append(saida)
    return agrupadas


def _travar_os_ids(sessao: Session) -> None:
    """Serializa até o fim da transação quem gera id novo de divisão ou de subdivisão."""
    sessao.execute(select(func.pg_advisory_xact_lock(func.hashtext(_TRAVA_DOS_IDS))))


def _codigo_livre(sessao: Session, base: str) -> str:
    """Devolve o código da divisão, com `-2`, `-3`... quando já está em uso por outra."""
    usados = set(
        sessao.scalars(
            select(BlocoDeCapability.id).where(
                or_(BlocoDeCapability.id == base, BlocoDeCapability.id.like(f"{base}-%"))
            )
        )
    )
    n = 1
    codigo = base
    while codigo in usados:
        n += 1
        codigo = f"{base}-{n}"
    return codigo


def _proximo_id_de_funcao(sessao: Session) -> str:
    """Dá o próximo `Pnnn`: o maior número de `P` mais 1 (os `T` técnicos ficam de fora)."""
    numero = cast(func.substring(Funcao.id, 2), Integer)
    maior = sessao.scalar(select(func.max(numero)).where(Funcao.id.regexp_match("^P[0-9]+$")))
    return f"P{(maior or 0) + 1:03d}"


def _fim_da_divisao(sessao: Session, divisao_id: str) -> int:
    return proxima_ordem(
        sessao, select(func.max(Funcao.ordem)).where(Funcao.bloco_id == divisao_id)
    )


def _exigir_divisao(sessao: Session, divisao_id: str) -> None:
    if sessao.get(BlocoDeCapability, divisao_id) is None:
        raise RegraViolada(_ESCOLHA_A_DIVISAO, campo="divisao_id")


def _divisao_saida(b: BlocoDeCapability, subdivisoes: list[SubdivisaoSaida]) -> DivisaoSaida:
    return DivisaoSaida(
        id=b.id,
        nome=b.nome,
        area=b.area or b.id,
        ordem=b.ordem,
        versao=b.versao,
        subdivisoes=subdivisoes,
    )


def _subdivisao_saida(f: Funcao, n_ativos: int) -> SubdivisaoSaida:
    return SubdivisaoSaida(
        id=f.id,
        divisao_id=f.bloco_id,
        grupo=f.grupo,
        nome=f.nome,
        ordem=f.ordem,
        versao=f.versao,
        n_ativos=n_ativos,
    )
