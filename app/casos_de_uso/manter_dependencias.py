"""Substituir as dependências declaradas numa ficha. As de outra ficha ou de resposta ficam."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.banco.gravar import inserir
from app.banco.tabelas_ativos import Ativo, AtivoImpactoFuncao, Dependencia, Resposta
from app.casos_de_uso.consultar_dependencias import PREFIXO_DA_FICHA
from app.casos_de_uso.edicao_de_ativo import carimbar, conferir_funcoes, para_editar, quebrar_selo
from app.casos_de_uso.ler_ficha import montar_ficha
from app.casos_de_uso.responder_ficha import esvaziar
from app.dominio.dependencias import (
    GRAUS,
    SEM_DADOS,
    SEM_DADOS_COM_INTEGRACAO,
    SEM_IMPACTO,
    SEM_INFRA,
    conferir_ligacao,
    tipos_substituidos,
)
from app.dominio.erros import RegraViolada
from app.dominio.identidade import UsuarioAtual
from app.esquemas.ativos import DependenciasEdicao, Ficha, LigacaoEntrada

_FONTE_POR_TIPO = {"dados": "ficha:d1", "infra": "ficha:d2", "para": "ficha:d3"}
_CAMPOS_OPCIONAIS = ("grau", "fluxo", "meio", "frequencia", "mantido_por")
_PADRAO_DO_CAMPO = {("grau", "para"): "para", ("fluxo", "dados"): "negocio"}
LIGACAO_DECLARADA_AGORA = (
    "Alguém declarou esta mesma ligação enquanto você editava. "
    "Recarregue a página e confira antes de salvar."
)


def _chave(d: Dependencia | LigacaoEntrada) -> tuple:
    externo = (d.destino_externo or "").strip() or None
    return (d.origem_id, d.destino_id, externo, d.tipo, d.sentido_externo)


def _conferir(sessao: Session, a: Ativo, dados: DependenciasEdicao) -> None:
    chaves = set()
    for x in dados.ligacoes:
        conferir_ligacao(
            str(a.id),
            tipo=x.tipo,
            origem=str(x.origem_id),
            destino=str(x.destino_id) if x.destino_id else None,
            destino_externo=x.destino_externo,
            grau=x.grau,
            fluxo=x.fluxo,
            situacao=x.situacao,
            sentido_externo=x.sentido_externo,
            meio=x.meio,
            frequencia=x.frequencia,
        )
        chave = _chave(x)
        if chave in chaves:
            raise RegraViolada("A mesma ligação foi informada duas vezes.")
        chaves.add(chave)

    outros = {i for x in dados.ligacoes for i in (x.origem_id, x.destino_id) if i}
    conhecidos = set(sessao.scalars(select(Ativo.id).where(Ativo.id.in_(outros))))
    if conhecidos != outros:
        raise RegraViolada("Escolha ativos que existam no inventário.")

    pedidas = {f.funcao_id for f in dados.funcoes_afetadas}
    if len(pedidas) != len(dados.funcoes_afetadas):
        raise RegraViolada("A mesma função foi informada duas vezes.")
    if any(f.grau not in GRAUS for f in dados.funcoes_afetadas):
        raise RegraViolada("O grau é para ou degrada.")
    conferir_funcoes(sessao, pedidas, exige_uma=False)

    tipos = {x.tipo for x in dados.ligacoes}
    derruba = any(x.tipo == "para" and x.origem_id == a.id for x in dados.ligacoes)
    # Em `infra`, a origem é o provedor: ser provedor de alguém não é depender de alguém.
    depende = any(
        x.tipo == "infra" and (x.destino_id == a.id or x.destino_externo)
        for x in dados.ligacoes
    )
    if dados.sem_dados and "dados" in tipos:
        raise RegraViolada(SEM_DADOS_COM_INTEGRACAO)
    if dados.sem_infra and depende:
        raise RegraViolada("Marque que não depende de infraestrutura só quando não houver nenhuma.")
    if dados.sem_impacto and (derruba or dados.funcoes_afetadas):
        raise RegraViolada("Marque que nada para junto só quando não houver nada informado.")


def _copiar_campos_opcionais(d: Dependencia, x: LigacaoEntrada, nova: bool) -> None:
    """Grava grau, fluxo, meio, frequência e quem mantém (omitido mantém, nulo esvazia).

    Campo que o pedido não trouxe fica como está na ligação gravada; nulo explícito esvazia (grau
    e fluxo voltam ao padrão do tipo). A ligação nova leva o que veio e o padrão do tipo.
    """
    for campo in _CAMPOS_OPCIONAIS:
        if campo in x.model_fields_set or nova:
            padrao = _PADRAO_DO_CAMPO.get((campo, x.tipo))
            valor = getattr(x, campo)
            setattr(d, campo, (valor or padrao) if padrao else valor)


def _aplicar_ligacoes(
    sessao: Session,
    a: Ativo,
    ligacoes: list[LigacaoEntrada],
    autor: UsuarioAtual,
    tipos: frozenset[str],
) -> None:
    atuais = {
        _chave(d): d
        for d in sessao.scalars(
            select(Dependencia).where(
                or_(Dependencia.origem_id == a.id, Dependencia.destino_id == a.id)
            )
        )
    }
    def e_daqui(d: Dependencia) -> bool:
        return (
            d.declarada_no_ativo == a.id
            and d.fonte.startswith(PREFIXO_DA_FICHA)
            and d.tipo in tipos
        )

    desejadas = {_chave(x) for x in ligacoes}
    for chave, d in atuais.items():
        if e_daqui(d) and chave not in desejadas:
            sessao.delete(d)
    sessao.flush()

    for x in ligacoes:
        d = atuais.get(_chave(x))
        if d is not None and not e_daqui(d):
            # Quem declarou foi a outra ponta, ou nasceu de resposta: fica como está.
            continue
        nova = d is None
        if nova:
            d = Dependencia(
                origem_id=x.origem_id,
                destino_id=x.destino_id,
                destino_externo=(x.destino_externo or "").strip() or None,
                sentido_externo=x.sentido_externo,
                tipo=x.tipo,
                fonte=_FONTE_POR_TIPO[x.tipo],
                declarada_no_ativo=a.id,
                criado_por=autor.id,
            )
        _copiar_campos_opcionais(d, x, nova)
        d.situacao = x.situacao
        d.observacao = x.observacao
        d.dados = x.dados
        if nova:
            # Cada ponta trava a própria ficha: a outra pode ter declarado a mesma ligação agora.
            inserir(sessao, d, ao_colidir=LIGACAO_DECLARADA_AGORA)
    sessao.flush()


def _aplicar_funcoes(sessao: Session, a: Ativo, dados: DependenciasEdicao) -> None:
    atuais = {
        f.funcao_id: f
        for f in sessao.scalars(
            select(AtivoImpactoFuncao).where(AtivoImpactoFuncao.ativo_id == a.id)
        )
    }
    desejadas = {f.funcao_id: f.grau for f in dados.funcoes_afetadas}
    for funcao, linha in atuais.items():
        if funcao not in desejadas:
            sessao.delete(linha)
    for funcao, grau in desejadas.items():
        if funcao in atuais:
            atuais[funcao].grau = grau
        else:
            sessao.add(AtivoImpactoFuncao(ativo_id=a.id, funcao_id=funcao, grau=grau))


def _marcar(
    sessao: Session, a: Ativo, pergunta: str, frase: str, marcado: bool, autor: UsuarioAtual
) -> None:
    """"Não troca dados" é uma resposta: sem ela, a pergunta ficaria pendente para sempre."""
    r = sessao.get(Resposta, (a.id, pergunta))
    if marcado:
        if r is None:
            sessao.add(
                Resposta(
                    ativo_id=a.id,
                    pergunta_id=pergunta,
                    valor=frase,
                    origem="declarada",
                    respondida_por=autor.id,
                    versao=1,
                )
            )
        elif r.valor != frase:
            r.valor = frase
            r.nao_sei = False
            r.origem = "declarada"
            r.derivada_de = None
            r.respondida_por = autor.id
            r.versao += 1
    elif r is not None and r.valor == frase:
        esvaziar(r, autor.id)


def _retrato(sessao: Session, a: Ativo) -> tuple:
    """O que esta ficha declara: salvar a mesma coisa de novo não é edição."""
    ligacoes = sorted(
        
            repr(
                (
                    d.origem_id,
                    d.destino_id,
                    d.destino_externo,
                    d.sentido_externo,
                    d.tipo,
                    d.grau,
                    d.fluxo,
                    d.meio,
                    d.frequencia,
                    d.mantido_por,
                    d.situacao,
                    d.observacao,
                    d.dados,
                )
            )
            for d in sessao.scalars(
                select(Dependencia).where(Dependencia.declarada_no_ativo == a.id)
            )
        
    )
    funcoes = sorted(
        (funcao, grau)
        for funcao, grau in sessao.execute(
            select(AtivoImpactoFuncao.funcao_id, AtivoImpactoFuncao.grau).where(
                AtivoImpactoFuncao.ativo_id == a.id
            )
        )
    )
    marcas = [sessao.get(Resposta, (a.id, p)) for p in ("d1", "d2", "d3")]
    return ligacoes, funcoes, [r.valor if r else "" for r in marcas]


def salvar(sessao: Session, id: UUID, dados: DependenciasEdicao, autor: UsuarioAtual) -> Ficha:
    a = para_editar(sessao, id, autor, dados.versao)
    gravar_dependencias(sessao, a, dados, autor)
    return montar_ficha(sessao, a, autor)


def gravar_dependencias(
    sessao: Session, a: Ativo, dados: DependenciasEdicao, autor: UsuarioAtual
) -> None:
    """Confere e grava as ligações declaradas na ficha (dependências, integrações, sem dados).

    Com `substituir` tudo, o conjunto enviado substitui o que a ficha declarava; com `dados`, só as
    ligações de dados e a marca "sem dados", e o resto fica como está. A ficha fica com quem chama.

    Args:
        a: o ativo, com a linha travada, a permissão de editar a ficha e a versão já conferidas.
        dados: as ligações, as funções afetadas e as marcas "sem dados", "sem infra" e
            "sem impacto"; a `versao` não é conferida aqui.
    Raises:
        RegraViolada: ligação inválida, repetida, ativo fora do inventário, marca incoerente ou
            corpo que `substituir` não aceita.
    """
    trocados = tipos_substituidos(
        dados.substituir, dados.model_fields_set, [x.tipo for x in dados.ligacoes]
    )
    _conferir(sessao, a, dados)
    antes = _retrato(sessao, a)
    _aplicar_ligacoes(sessao, a, dados.ligacoes, autor, trocados)
    _marcar(sessao, a, "d1", SEM_DADOS, dados.sem_dados, autor)
    if dados.substituir == "tudo":
        _aplicar_funcoes(sessao, a, dados)
        _marcar(sessao, a, "d2", SEM_INFRA, dados.sem_infra, autor)
        _marcar(sessao, a, "d3", SEM_IMPACTO, dados.sem_impacto, autor)
    carimbar(a)
    sessao.flush()
    if _retrato(sessao, a) != antes:
        quebrar_selo(sessao, a.id, ["Dependências alteradas"], autor.id)
        sessao.flush()
