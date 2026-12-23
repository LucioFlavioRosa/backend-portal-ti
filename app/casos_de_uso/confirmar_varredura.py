"""Confirmar e descartar o que veio da varredura (varreduras na plataforma, V2).

Confirmar é de uma pessoa com edição no ativo: a resposta vira `declarada` com o mesmo valor, a
hospedagem fica confirmada, a tecnologia vira `pessoa` e a dependência sai de `a_confirmar`. Gera
derivados e ligações. Confirmar o mesmo valor não quebra o selo: nada confirmado mudou de valor.
Descartar guarda o que foi descartado, para a rodada seguinte não trazer de novo.
A pergunta restrita só aparece, e só se confirma, para quem a vê.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.banco.autoria import marcar_autor_na_sessao
from app.banco.tabelas_ativos import (
    Ativo,
    AtivoEvento,
    AtivoHospedagem,
    AtivoTecnologia,
    Dependencia,
    Resposta,
    SugestaoDeIdentificador,
    Tecnologia,
)
from app.casos_de_uso import ligacoes_por_resposta
from app.casos_de_uso.aplicar_coleta_databricks import travar_a_plataforma
from app.casos_de_uso.consultar_identificadores import ja_tem, tipos_do_dominio
from app.casos_de_uso.consultar_varredura import itens_pendentes
from app.casos_de_uso.dados_da_sugestao import podar_dados_guardados
from app.casos_de_uso.entrar_dados_guardados import (
    LEVADOS_PELA_CONFIRMACAO,
    DadosQueEntraram,
    entrar_dados_guardados,
    registrar_nos_que_receberam,
)
from app.casos_de_uso.ler_ficha import (
    alvo_do_autor,
    buscar_ativo,
    catalogo_de_perguntas,
    montar_ficha,
    papel_de,
)
from app.casos_de_uso.manter_identificadores import gravar_identificador
from app.casos_de_uso.responder_ficha import esvaziar, limpar_varredura, reaplicar_derivados
from app.casos_de_uso.sugestoes_da_varredura import (
    ALVO_DEPENDENCIA,
    ALVO_HOSPEDAGEM,
    ALVO_TECNOLOGIA,
    FONTE_DA_FICHA_POR_TIPO,
    DependenciaSugerida,
    alvo_da_resposta,
    registrar_descarte,
)
from app.dominio.casamento_da_varredura import ALVO_IDENTIFICADOR, chave_em_texto
from app.dominio.dados_que_entraram import texto_das_contagens
from app.dominio.erros import Conflito, RegraViolada
from app.dominio.identidade import UsuarioAtual
from app.dominio.identificadores import conferir
from app.dominio.perguntas import pode_ver
from app.dominio.politica import exigir_edicao_da_ficha
from app.dominio.varredura import ORIGEM, texto_do_confirmado
from app.esquemas.ativos import Ficha
from app.esquemas.varredura import ItemDaVarredura

DESATUALIZADA = (
    "A ficha mudou enquanto você revisava as sugestões. Recarregue a página e confira de novo."
)
SEM_SUGESTAO = "Este item não tem sugestão da varredura para confirmar."
SUGESTAO_DE_IDENTIFICADOR_MUDOU = (
    "Esta sugestão de identificador mudou ou já foi decidida. Atualize a ficha e escolha uma "
    "sugestão pendente deste ativo."
)
DESCARTADA = "Sugestão da varredura descartada"
DADOS_ENTRARAM = "{} dados guardados da varredura entraram com o identificador confirmado"
#: O que ficou de fora vai junto, no mesmo evento, para o histórico não dizer só o que entrou.
DADOS_DE_FORA = (
    "{} não entraram (identificador de mais de um ativo, ativo desativado ou erro ao gravar)"
)
ALVO_DESCONHECIDO = "Escolha resposta, hospedagem, tecnologia, dependência ou identificador."


def perguntas_visiveis(sessao: Session, autor: UsuarioAtual) -> frozenset[str]:
    """As que esta pessoa vê: a restrita só para `restrita_a`; a retirada, para ninguém."""
    papel = papel_de(autor)
    return frozenset(p.id for p in catalogo_de_perguntas(sessao) if pode_ver(p, papel))


def _travar_provedores(sessao: Session, id: UUID, itens: list[ItemDaVarredura] | None) -> None:
    """Provedor antes do ativo, como no PUT de respostas: na ordem inversa, os dois se esperam.

    Lê sem trava; a versão do ativo, conferida depois com ele travado, pega o que mudou.
    """
    consulta = select(Resposta.pergunta_id, Resposta.valor).where(
        Resposta.ativo_id == id, Resposta.origem == ORIGEM
    )
    if itens is not None:
        consulta = consulta.where(
            Resposta.pergunta_id.in_([i.ref for i in itens if i.alvo == "resposta"])
        )
    for pid, valor in sorted(sessao.execute(consulta)):
        ligacoes_por_resposta.travar_antes_de_responder(sessao, pid, valor)


def _para_editar(sessao: Session, id: UUID, versao: int, autor: UsuarioAtual) -> Ativo:
    exigir_edicao_da_ficha(autor, alvo_do_autor(sessao, buscar_ativo(sessao, id), autor))
    a = buscar_ativo(sessao, id, trava=True)
    exigir_edicao_da_ficha(autor, alvo_do_autor(sessao, a, autor))
    if a.versao != versao:
        raise Conflito(DESATUALIZADA)
    marcar_autor_na_sessao(sessao, autor.id)
    return a


def _evento(sessao: Session, a: Ativo, texto: str, autor: UsuarioAtual, **dados: object) -> None:
    sessao.add(AtivoEvento(ativo_id=a.id, tipo="varredura", texto=texto, dados=dados, por=autor.id))


def _evento_dos_dados_guardados(
    sessao: Session, a: Ativo, n: DadosQueEntraram, autor: UsuarioAtual
) -> None:
    """Conta no histórico os dados guardados que entraram e os que ficaram de fora (envio único)."""
    if not (n.entraram or n.nao_entraram):
        return
    por_fonte = n.por_fonte()
    contagens = texto_das_contagens(por_fonte)
    partes = [DADOS_ENTRARAM.format(n.entraram) + (f" ({contagens})" if contagens else "")]
    if n.nao_entraram:
        partes.append(DADOS_DE_FORA.format(n.nao_entraram))
    _evento(
        sessao, a, "; ".join(partes), autor,
        alvo=ALVO_IDENTIFICADOR, dados=n.entraram, nao_entraram=n.nao_entraram,
        por_fonte=por_fonte,
    )
    # A linha cuja chave confirmada é a da outra ponta entra noutro ativo: ele também conta.
    registrar_nos_que_receberam(sessao, n, autor, LEVADOS_PELA_CONFIRMACAO, exceto=a.id)


def _resposta(sessao: Session, a: Ativo, ref: str, visiveis: frozenset[str]) -> Resposta:
    r = sessao.get(Resposta, (a.id, ref)) if ref in visiveis else None
    if r is None or r.origem != ORIGEM:
        raise RegraViolada(SEM_SUGESTAO)
    return r


def _dependencia(sessao: Session, a: Ativo, ref: str) -> Dependencia:
    """Travada e relida: as duas pontas veem a mesma sugestão e só uma decide."""
    try:
        d = sessao.get(Dependencia, UUID(ref), with_for_update=True, populate_existing=True)
    except ValueError:
        d = None
    if d is None or not d.a_confirmar or a.id not in (d.origem_id, d.destino_id):
        raise RegraViolada(SEM_SUGESTAO)
    return d


def _tecnologia(sessao: Session, a: Ativo, ref: str) -> AtivoTecnologia:
    try:
        ligada = sessao.get(AtivoTecnologia, (a.id, UUID(ref)))
    except ValueError:
        ligada = None
    if ligada is None or ligada.origem != ORIGEM:
        raise RegraViolada(SEM_SUGESTAO)
    return ligada


def _sugestao_de_identificador(sessao: Session, a: Ativo, ref: str) -> SugestaoDeIdentificador:
    """Relida com o ativo já travado: a importação e outra aba travam o mesmo ativo antes."""
    try:
        sugestao_id = UUID(ref)
    except ValueError:
        raise RegraViolada(SUGESTAO_DE_IDENTIFICADOR_MUDOU) from None
    pendente = sessao.scalar(
        select(SugestaoDeIdentificador)
        .where(SugestaoDeIdentificador.id == sugestao_id, SugestaoDeIdentificador.ativo_id == a.id)
        .execution_options(populate_existing=True)
    )
    if pendente is None:
        raise RegraViolada(SUGESTAO_DE_IDENTIFICADOR_MUDOU)
    return pendente


def _confirmar_identificador(sessao: Session, a: Ativo, ref: str, autor: UsuarioAtual) -> str:
    """Vira identificador técnico do ativo; o que o ativo já tem só tira a sugestão.

    Returns:
        A chave confirmada (`tipo:valor normalizado`), para os dados guardados dela entrarem.
    """
    s = _sugestao_de_identificador(sessao, a, ref)
    if not ja_tem(sessao, a.id, s.tipo, s.valor_normalizado):
        tipo = tipos_do_dominio(sessao)[s.tipo]
        gravar_identificador(sessao, a.id, tipo, conferir(tipo, s.valor, None), autor.id)
    sessao.delete(s)
    return chave_em_texto(s.tipo, s.valor)


def _em_ordem(itens: list[ItemDaVarredura]) -> list[ItemDaVarredura]:
    """Ordem estável: as travas das dependências, num lote, saem sempre na mesma sequência."""
    return sorted(itens, key=lambda i: (i.alvo, i.ref))


def _confirmar_um(
    sessao: Session,
    a: Ativo,
    item: ItemDaVarredura,
    autor: UsuarioAtual,
    visiveis: frozenset[str],
    identificadores: list[str],
) -> str | None:
    """Devolve a pergunta confirmada, para as ligações por resposta.

    Args:
        identificadores: recebe a chave de cada identificador confirmado (dados guardados).
    """
    agora = datetime.now(UTC)
    if item.alvo == "resposta":
        r = _resposta(sessao, a, item.ref, visiveis)
        _evento(
            sessao,
            a,
            texto_do_confirmado(r.varredura_fonte, r.varredura_em),
            autor,
            alvo=alvo_da_resposta(item.ref),
            # O histórico esconde, pela pergunta, o evento de quem não vê a restrita.
            pergunta_id=item.ref,
        )
        r.origem, r.respondida_por, r.respondida_em = "declarada", autor.id, agora
        limpar_varredura(r)
        r.versao += 1
        return item.ref
    if item.alvo == "hospedagem":
        if not a.hospedagem_varredura_fonte or a.hospedagem_confirmada:
            raise RegraViolada(SEM_SUGESTAO)
        _evento(
            sessao,
            a,
            texto_do_confirmado(a.hospedagem_varredura_fonte, a.hospedagem_varredura_em),
            autor,
            alvo=ALVO_HOSPEDAGEM,
        )
        a.hospedagem_confirmada = True
        a.hospedagem_varredura_fonte = a.hospedagem_varredura_em = None
        return None
    if item.alvo == "tecnologia":
        ligada = _tecnologia(sessao, a, item.ref)
        _evento(
            sessao,
            a,
            texto_do_confirmado(ligada.varredura_fonte, ligada.varredura_em),
            autor,
            alvo=ALVO_TECNOLOGIA,
        )
        ligada.origem, ligada.ligada_por, ligada.ligada_em = "pessoa", autor.id, agora
        ligada.varredura_fonte = ligada.varredura_em = None
        return None
    if item.alvo == "dependencia":
        d = _dependencia(sessao, a, item.ref)
        fonte = d.fonte.removeprefix("varredura:")
        _evento(sessao, a, texto_do_confirmado(fonte, d.varredura_em), autor, alvo=ALVO_DEPENDENCIA)
        d.a_confirmar = False
        # A ligação de dados vira a da d1 da ficha. As outras guardam a fonte da varredura, porque
        # o Impacto não conta as declaradas nas seções d2 e d3 (P90).
        if d.tipo == "dados":
            d.fonte = FONTE_DA_FICHA_POR_TIPO[d.tipo]
        d.declarada_no_ativo = a.id
        # A fonte, a data e a evidência dizem na ficha de onde ela veio; a edição não as apaga.
        d.varredura_fonte = fonte
        return None
    if item.alvo == ALVO_IDENTIFICADOR:
        identificadores.append(_confirmar_identificador(sessao, a, item.ref, autor))
        return None
    raise RegraViolada(ALVO_DESCONHECIDO)


def confirmar(
    sessao: Session,
    id: UUID,
    versao: int,
    itens: list[ItemDaVarredura] | None,
    autor: UsuarioAtual,
    *,
    todos: bool = False,
) -> Ficha:
    # Antes de travar o ativo: os dados guardados que entram podem ligar à plataforma, e quem a
    # marca trava a fila primeiro e os ativos depois.
    travar_a_plataforma(sessao, para_marcar=False)
    _travar_provedores(sessao, id, None if todos else list(itens or []))
    a = _para_editar(sessao, id, versao, autor)
    visiveis = perguntas_visiveis(sessao, autor)
    escolhidos = itens_pendentes(sessao, a, visiveis) if todos else list(itens or [])
    if not escolhidos:
        raise RegraViolada("Não há sugestão da varredura para confirmar.")
    identificadores: list[str] = []
    confirmadas = (
        _confirmar_um(sessao, a, i, autor, visiveis, identificadores)
        for i in _em_ordem(escolhidos)
    )
    perguntas = [p for p in confirmadas if p]
    a.versao += 1
    sessao.flush()
    for pid in perguntas:
        r = sessao.get(Resposta, (a.id, pid))
        ligacoes_por_resposta.recalcular(sessao, a, pid, r.valor, autor)
    if identificadores:
        entrada = entrar_dados_guardados(sessao, identificadores, autor)
        _evento_dos_dados_guardados(sessao, a, entrada, autor)
    reaplicar_derivados(sessao, a)
    sessao.flush()
    return montar_ficha(sessao, a, autor)


def chave_do_descarte(d: Dependencia) -> tuple[UUID, str]:
    """O ativo e o valor do descarte da dependência: os mesmos, venha de qual ponta vier."""
    sugerida = DependenciaSugerida(
        tipo=d.tipo,
        origem_id=d.origem_id,
        destino_id=d.destino_id,
        destino_externo=d.destino_externo,
        sentido_externo=d.sentido_externo,
    )
    return d.origem_id, sugerida.chave()


def _descartar_um(
    sessao: Session,
    a: Ativo,
    item: ItemDaVarredura,
    autor: UsuarioAtual,
    visiveis: frozenset[str],
) -> None:
    dono, extra = a.id, {}
    if item.alvo == "resposta":
        r = _resposta(sessao, a, item.ref, visiveis)
        alvo, valor, fonte = alvo_da_resposta(item.ref), r.valor, r.varredura_fonte
        extra = {"pergunta_id": item.ref}
        # A resposta não se apaga: fica vazia, com a versão andando.
        esvaziar(r, autor.id)
    elif item.alvo == "hospedagem":
        if not a.hospedagem_varredura_fonte or a.hospedagem_confirmada:
            raise RegraViolada(SEM_SUGESTAO)
        linhas = list(
            sessao.scalars(select(AtivoHospedagem).where(AtivoHospedagem.ativo_id == a.id))
        )
        alvo, fonte = ALVO_HOSPEDAGEM, a.hospedagem_varredura_fonte
        valor = "|".join(sorted(h.hospedagem for h in linhas))
        for h in linhas:
            sessao.delete(h)
        sessao.flush()
        # Volta ao que era antes da sugestão: onde roda a confirmar (P55).
        sessao.add(AtivoHospedagem(ativo_id=a.id, hospedagem="confirmar"))
        a.hospedagem_varredura_fonte = a.hospedagem_varredura_em = None
    elif item.alvo == "tecnologia":
        ligada = _tecnologia(sessao, a, item.ref)
        t = sessao.get(Tecnologia, ligada.tecnologia_id)
        alvo, valor, fonte = ALVO_TECNOLOGIA, t.chave_normalizada, ligada.varredura_fonte
        sessao.delete(ligada)
    elif item.alvo == "dependencia":
        d = _dependencia(sessao, a, item.ref)
        alvo, fonte = ALVO_DEPENDENCIA, d.fonte.removeprefix("varredura:")
        dono, valor = chave_do_descarte(d)
        sessao.delete(d)
    elif item.alvo == ALVO_IDENTIFICADOR:
        s = _sugestao_de_identificador(sessao, a, item.ref)
        alvo, fonte = ALVO_IDENTIFICADOR, s.fonte
        valor = chave_em_texto(s.tipo, s.valor)
        sessao.delete(s)
        sessao.flush()
        # O dado guardado da chave sai junto, a não ser que ela esteja sugerida a outro ativo.
        podar_dados_guardados(sessao)
    else:
        raise RegraViolada(ALVO_DESCONHECIDO)
    registrar_descarte(sessao, dono, alvo, valor, fonte, autor.id)
    _evento(sessao, a, DESCARTADA, autor, alvo=alvo, **extra)


def descartar(
    sessao: Session, id: UUID, versao: int, itens: list[ItemDaVarredura], autor: UsuarioAtual
) -> Ficha:
    a = _para_editar(sessao, id, versao, autor)
    if not itens:
        raise RegraViolada("Escolha o que descartar.")
    visiveis = perguntas_visiveis(sessao, autor)
    for item in _em_ordem(itens):
        _descartar_um(sessao, a, item, autor, visiveis)
    a.versao += 1
    sessao.flush()
    reaplicar_derivados(sessao, a)
    sessao.flush()
    return montar_ficha(sessao, a, autor)
