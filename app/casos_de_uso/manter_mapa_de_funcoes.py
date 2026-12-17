"""Consultar e manter o Mapa de funções: divisões, subdivisões e a transferência de ativos.

A divisão é o `bloco_de_capability`; a subdivisão, a `funcao` (a função de negócio). Um ativo
se liga à subdivisão por "Para que serve" (`ativo_funcao`) e pelo impacto de parada
(`ativo_impacto_funcao`).
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import delete, exists, func, or_, select, true, union, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.banco.autoria import marcar_autor_na_sessao
from app.banco.gravar import alterar, inserir
from app.banco.tabelas_ativos import Ativo, AtivoFuncao, AtivoImpactoFuncao
from app.banco.tabelas_vocabulario import BlocoDeCapability, CodigoRetirado, Funcao
from app.casos_de_uso.edicao_de_ativo import anotar_no_historico
from app.casos_de_uso.edicao_de_caixas import (
    ALGUEM_ALTEROU,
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
from app.dominio.organizacao import codigo_do_nome, codigo_livre
from app.esquemas.mapa_de_funcoes import (
    AtivoNaSubdivisao,
    DivisaoEdicao,
    DivisaoNova,
    DivisaoSaida,
    MapaDeFuncoesSaida,
    Nivel,
    SubdivisaoEdicao,
    SubdivisaoNova,
    SubdivisaoSaida,
    Transferencia,
)
from app.esquemas.organizacao import Movimento

ORDEM_DA_DIVISAO = (BlocoDeCapability.ordem, BlocoDeCapability.id)
ORDEM_DA_SUBDIVISAO = (Funcao.ordem, Funcao.id)
#: A trava de toda escrita no mapa, tomada antes de qualquer linha: cadastrar, editar, mover,
#: excluir e transferir esperam uma pela outra, numa ordem só (mapa, ativos, caixa).
_TRAVA_DO_MAPA = "mapa_de_funcoes"
#: Quantas vezes a edição relê as ligações dos ativos antes de desistir com 409.
_VOLTAS_DA_TRAVA = 5
_LIGACOES_MUDANDO = (
    "Os ativos desta subdivisão estão sendo alterados agora. Tente de novo em instantes."
)

_DIVISAO_REPETIDA = "Já existe uma divisão com este nome. Use outro nome ou edite a existente."
_SUBDIVISAO_REPETIDA = (
    "Já existe uma subdivisão com este nome no Mapa de funções. "
    "Use outro nome ou edite a existente."
)
#: Singular e plural do que impede excluir a caixa, na frase do 409.
_ROTULOS_DO_QUE_IMPEDE = {
    "ativos": ("ativo", "ativos"),
    "subdivisoes": ("subdivisão", "subdivisões"),
}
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

    O id é o código do nome, com `-2`, `-3` se já estiver em uso ou foi de divisão excluída;
    a área é o próprio id, e o mapa visual põe a área que não conhece no fim, em largura cheia.

    Raises:
        Conflito: já existe divisão com o nome, sem diferenciar caixa e acento.
        RegraViolada: o nome não tem letra nem número.
    """
    _travar_o_mapa(sessao)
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
    _travar_o_mapa(sessao)
    registro = para_editar(sessao, BlocoDeCapability, id, dados.versao)

    def mudanca() -> None:
        registro.nome = dados.nome
        registro.nome_normalizado = nome_normalizado(dados.nome)
        carimbar(registro)

    alterar(sessao, registro, mudanca, ao_colidir=_DIVISAO_REPETIDA)
    return _divisao_saida(registro, _subdivisoes_por_divisao(sessao, id).get(id, []))


def mover(sessao: Session, nivel: Nivel, id: str, movimento: Movimento) -> MapaDeFuncoesSaida:
    """Troca a divisão ou a subdivisão de lugar com a vizinha (ordenar, reordenar, posição).

    A subdivisão só troca com as irmãs da mesma divisão.

    Raises:
        NaoEncontrado: a caixa não existe.
    """
    _travar_o_mapa(sessao)
    alvo = _achar(sessao, nivel, id)
    if isinstance(alvo, Funcao):
        irmas, ordem = Funcao.bloco_id == alvo.bloco_id, ORDEM_DA_SUBDIVISAO
    else:
        irmas, ordem = true(), ORDEM_DA_DIVISAO
    trocar_com_a_vizinha(sessao, type(alvo), irmas, ordem, id, movimento)
    return consultar(sessao)


def remover(sessao: Session, nivel: Nivel, id: str) -> None:
    """Exclui a divisão sem subdivisões ou a subdivisão sem ativos (apagar, remover vazia).

    Conta como ativo da subdivisão o ligado por "Para que serve" ou pelo impacto, desativado
    inclusive. O id excluído fica em `codigo_retirado` e não volta para caixa nova.

    Raises:
        NaoEncontrado: a caixa não existe.
        Conflito: algo ligado; a resposta diz quantos (`subdivisoes` ou `ativos`).
    """
    _travar_o_mapa(sessao)
    registro = _achar(sessao, nivel, id, trava=True)
    if isinstance(registro, Funcao):
        quem, chegou, retirado = "Esta subdivisão", "um ativo", "subdivisao"
        ligados = {"ativos": _ativos_ligados(sessao, id)}
    else:
        quem, chegou, retirado = "Esta divisão", "uma subdivisão", "divisao"
        ligados = {"subdivisoes": contar(sessao, select(func.count()).where(Funcao.bloco_id == id))}
    remover_vazia(
        sessao,
        registro,
        quem,
        chegou=chegou,
        contagem_na_resposta=True,
        rotulos=_ROTULOS_DO_QUE_IMPEDE,
        **ligados,
    )
    # O código já retirado volta a existir se alguém reaplica a 0043 (não suportado depois de
    # editar o mapa): a segunda exclusão não falha por isso.
    sessao.execute(insert(CodigoRetirado).values(nivel=retirado, id=id).on_conflict_do_nothing())


# -- subdivisões --------------------------------------------------------------------------------


def cadastrar_subdivisao(sessao: Session, dados: SubdivisaoNova) -> SubdivisaoSaida:
    """Cadastra a subdivisão no fim da divisão (função de negócio nova, caixa do mapa).

    O id é `P` com o próximo número de `funcao_numero_seq`: nunca o de uma excluída.

    Raises:
        RegraViolada: a divisão não existe.
        Conflito: alguma subdivisão do mapa, de qualquer divisão, já tem o nome, sem
            diferenciar caixa, acento e espaços.
    """
    _travar_o_mapa(sessao)
    _exigir_divisao(sessao, dados.divisao_id)
    _exigir_nome_livre(sessao, nome_normalizado(dados.nome))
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


def editar_subdivisao(
    sessao: Session, id: str, dados: SubdivisaoEdicao, autor: UsuarioAtual
) -> SubdivisaoSaida:
    """Renomeia a subdivisão ou a muda de divisão, com versão otimista (editar, mover, grupo).

    O id não muda: os ativos ligados vão junto para a outra divisão, onde a subdivisão entra
    no fim. O nome novo não pode ser o de outra subdivisão do mapa; o nome que não muda fica,
    mesmo que já se repita (o "Controle de execução" da carga, P143). Mudar o nome ou a
    divisão dá versão nova a cada ativo ligado: a linha da planilha baixada antes, que diz a
    função pelo nome, passa a ser recusada como desatualizada, e o histórico de cada um diz
    por quê (`funcao_renomeada` ou `funcao_movida`).

    Raises:
        NaoEncontrado: a subdivisão não existe.
        Conflito: versão desatualizada, ou o nome já é de outra subdivisão do mapa.
        RegraViolada: a divisão de destino não existe.
    """
    _travar_o_mapa(sessao)
    # Sob a trava do mapa ninguém mais muda a caixa: confere tudo antes de tocar nos ativos.
    atual = sessao.get(Funcao, id)
    if atual is None:
        raise NaoEncontrado(_SUBDIVISAO_NAO_ENCONTRADA)
    if atual.versao != dados.versao:
        raise Conflito(ALGUEM_ALTEROU)
    if nome_normalizado(dados.nome) != atual.nome_normalizado:
        _exigir_nome_livre(sessao, nome_normalizado(dados.nome))
    muda_de_divisao = dados.divisao_id != atual.bloco_id
    if muda_de_divisao:
        _exigir_divisao(sessao, dados.divisao_id)
    if dados.nome != atual.nome or muda_de_divisao:
        _avisar_os_ativos(sessao, atual, dados, autor)
    registro = para_editar(sessao, Funcao, id, dados.versao)
    nova_ordem = _fim_da_divisao(sessao, dados.divisao_id) if muda_de_divisao else None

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
    # A trava do mapa: ninguém exclui nem renomeia origem e destino até a transferência gravar.
    _travar_o_mapa(sessao)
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
    texto = f"Função de negócio “{origem.nome}” passou para “{destino.nome}”"
    if all(p in (None, "so_saiu") for p in passadas):
        texto = f"Função de negócio “{origem.nome}” retirada: o ativo já tinha “{destino.nome}”"
    anotar_no_historico(
        sessao,
        a,
        autor,
        "funcao_transferida",
        f"{texto}, na reorganização do Mapa de funções por {autor.nome}.",
        {"origem": origem.id, "destino": destino.id},
    )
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


def _avisar_os_ativos(
    sessao: Session, atual: Funcao, dados: SubdivisaoEdicao, autor: UsuarioAtual
) -> None:
    """Dá versão nova e um evento no histórico a cada ativo ligado à subdivisão editada.

    Vale para as duas ligações, conferidas de novo depois das travas. Trava os ativos antes da
    caixa, pela ordem do id, a mesma de quem edita um ativo e da planilha. O evento é
    `funcao_renomeada` quando o nome muda e `funcao_movida` quando só a divisão muda.
    """
    partes = []
    if dados.nome != atual.nome:
        partes.append(f"renomeada para “{dados.nome}”")
    if dados.divisao_id != atual.bloco_id:
        de, para = (sessao.get(BlocoDeCapability, d) for d in (atual.bloco_id, dados.divisao_id))
        partes.append(f"passou da divisão “{de.nome}” para “{para.nome}”")
    tipo = "funcao_renomeada" if dados.nome != atual.nome else "funcao_movida"
    texto = (
        f"Função de negócio “{atual.nome}” {' e '.join(partes)}, "
        f"na reorganização do Mapa de funções por {autor.nome}."
    )
    marcar_autor_na_sessao(sessao, autor.id)
    ligados = _travar_os_ligados(sessao, atual.id)
    for a in sessao.scalars(
        select(Ativo)
        .where(Ativo.id.in_(ligados))
        .order_by(Ativo.id)
        .execution_options(populate_existing=True)
    ):
        carimbar(a)
        anotar_no_historico(
            sessao, a, autor, tipo, texto, {"funcao": atual.id, "divisao": dados.divisao_id}
        )


def _travar_os_ligados(sessao: Session, id: str) -> set[UUID]:
    """Trava os ativos ligados à subdivisão até as ligações pararem de mudar (trava, releitura).

    Cada volta trava, pela ordem do id, num savepoint, e relê as ligações já com as travas: a
    ficha que ligou ou tirou a função enquanto esta esperava já comitou. Se apareceu ativo
    novo, a volta desfaz o savepoint, o que devolve as travas dela, e a seguinte trava tudo de
    novo pela ordem do id: nunca se espera por um id menor segurando um maior. O que se
    desligou fica de fora.

    Returns:
        Os ativos ligados agora, todos travados.
    Raises:
        Conflito: as ligações continuaram mudando depois de algumas voltas.
    """
    ligacoes = _ligacoes()
    ligados = select(ligacoes.c.ativo_id).where(ligacoes.c.funcao_id == id)
    travar = set(sessao.scalars(select(Ativo.id).where(Ativo.id.in_(ligados))))
    for _ in range(_VOLTAS_DA_TRAVA):
        volta = sessao.begin_nested()
        sessao.execute(
            select(Ativo.id).where(Ativo.id.in_(travar)).order_by(Ativo.id).with_for_update()
        )
        agora = set(sessao.scalars(select(Ativo.id).where(Ativo.id.in_(ligados))))
        if agora <= travar:
            volta.commit()
            return agora
        volta.rollback()
        travar |= agora
    raise Conflito(_LIGACOES_MUDANDO)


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


def _travar_o_mapa(sessao: Session) -> None:
    """Serializa até o fim da transação toda escrita no Mapa de funções (trava, fila, ids).

    Vem antes de qualquer trava de linha: cadastro, mudança de divisão e reordenação usam a
    mesma fila, e ninguém espera uma linha segurando a trava na ordem contrária.
    """
    sessao.execute(select(func.pg_advisory_xact_lock(func.hashtext(_TRAVA_DO_MAPA))))


def _codigo_livre(sessao: Session, base: str) -> str:
    """Devolve o código da divisão, com `-2`, `-3`... quando outra o usa como id ou área.

    A divisão nova usa o código também como área; repetir a área de outra a poria no
    lugar dela no mapa visual. O código de divisão excluída também não volta.
    """
    usados: set[str] = set()
    for coluna, filtro in (
        (BlocoDeCapability.id, true()),
        (BlocoDeCapability.area, true()),
        (CodigoRetirado.id, CodigoRetirado.nivel == "divisao"),
    ):
        usados.update(
            sessao.scalars(
                select(coluna).where(filtro, or_(coluna == base, coluna.like(f"{base}-%")))
            )
        )
    return codigo_livre(base, usados)


def _proximo_id_de_funcao(sessao: Session) -> str:
    """Dá o próximo `Pnnn` pela sequência `funcao_numero_seq`, que nunca volta."""
    return f"P{sessao.scalar(select(func.nextval('funcao_numero_seq'))):03d}"


def _fim_da_divisao(sessao: Session, divisao_id: str) -> int:
    return proxima_ordem(
        sessao, select(func.max(Funcao.ordem)).where(Funcao.bloco_id == divisao_id)
    )


def _achar(
    sessao: Session, nivel: Nivel, id: str, *, trava: bool = False
) -> BlocoDeCapability | Funcao:
    """Acha a divisão ou a subdivisão pelo nível da rota, travando a linha se pedido.

    Raises:
        NaoEncontrado: a caixa não existe.
    """
    if nivel == "divisoes":
        tabela, nao_achada = BlocoDeCapability, _DIVISAO_NAO_ENCONTRADA
    else:
        tabela, nao_achada = Funcao, _SUBDIVISAO_NAO_ENCONTRADA
    registro = sessao.get(tabela, id, with_for_update=trava)
    if registro is None:
        raise NaoEncontrado(nao_achada)
    return registro


def _exigir_nome_livre(sessao: Session, normalizado: str) -> None:
    """Recusa o nome de subdivisão que outra do mapa já tem, em qualquer divisão.

    A planilha acha a função pelo nome no mapa todo; nome repetido a deixaria ambígua. Quem
    chama já tem a trava do mapa, que serializa quem cadastra e renomeia.

    Raises:
        Conflito: o nome normalizado já está no mapa.
    """
    if sessao.scalar(select(exists().where(Funcao.nome_normalizado == normalizado))):
        raise Conflito(_SUBDIVISAO_REPETIDA)


def _exigir_divisao(sessao: Session, divisao_id: str) -> None:
    # Sob a trava do mapa ninguém exclui a divisão até a subdivisão gravar.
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
