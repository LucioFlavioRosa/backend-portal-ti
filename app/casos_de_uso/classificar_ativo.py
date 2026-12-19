"""Concluir a classificação da fila e reclassificar na hora, sem aprovação (§9 e §10)."""

from __future__ import annotations

from dataclasses import replace
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.banco.autoria import marcar_autor_na_sessao
from app.banco.tabelas_ativos import (
    Ativo,
    AtivoHospedagem,
    PedidoDeReclassificacao,
    Triagem,
)
from app.banco.tabelas_vocabulario import ModeloGestao, Natureza, Profundidade
from app.casos_de_uso.consultar_qualidade import saida_do_pedido
from app.casos_de_uso.edicao_de_ativo import anotar_no_historico as _anotar_no_historico
from app.casos_de_uso.edicao_de_ativo import (
    carimbar,
    quebrar_selo,
    quebrar_selo_dos_dependentes,
)
from app.casos_de_uso.editar_paisagem import trocar_hospedagens
from app.casos_de_uso.elevar_profundidade import elevar_o_ativo
from app.casos_de_uso.ler_ficha import (
    alvo_do_autor,
    buscar_ativo,
    esta_na_fila,
    montar_ficha,
    motivo_da_fila,
    triagem_vigente,
)
from app.casos_de_uso.registrar_ativo import (
    ClassificacaoCalculada,
    calcular_classificacao,
    exigir_principal_em_uso,
    gestao_escolhida,
    ligar_quem_usa,
    montar_a_classificacao,
    principal_da_escolhida,
    sistemas_que_usam,
)
from app.casos_de_uso.responder_ficha import reaplicar_derivados
from app.dominio.classificacao import (
    CAMPO_DO_PRINCIPAL,
    NATUREZAS_COM_PRINCIPAL,
    Classificacao,
    RespostasDoRegistro,
    classificacao_da_natureza,
    falta_saber,
    gestao_fixa,
    produto_vigente,
    respostas_do_json,
)
from app.dominio.derivados import origens_da_triagem
from app.dominio.erros import Conflito, RegraViolada
from app.dominio.identidade import UsuarioAtual
from app.dominio.politica import exigir_edicao_da_ficha
from app.esquemas.ativos import ClassificacaoEntrada, Ficha, PedidoEntrada
from app.esquemas.classificacao import (
    ItemDaFila,
    PedidoDeReclassificacaoSaida,
)

PRIMEIRO_CONCLUA = "Este ativo ainda está na fila: conclua a classificação em vez de reclassificar."
FORA_DA_FILA = "Este ativo não está na fila de classificação."
MOTIVO_DA_QUEBRA = "Classificação alterada (reclassificação)"


def _conferir_sem_ciclo(sessao: Session, a: Ativo, calc: ClassificacaoCalculada) -> None:
    """Módulo do próprio módulo travaria a simulação de parada; `parte_de` também fecha ciclo."""
    # Os dois vínculos de cada ancestral: o banco aceita um módulo com `pai_id` e `parte_de_id`.
    a_visitar = {x for x in (calc.pai_id, calc.parte_de_id) if x is not None}
    vistos: set[UUID] = set()
    while a_visitar:
        if a.id in a_visitar:
            raise RegraViolada("Um ativo não pode estar dentro dele mesmo.")
        vistos |= a_visitar
        acima = sessao.execute(
            select(Ativo.pai_id, Ativo.parte_de_id).where(Ativo.id.in_(a_visitar))
        ).all()
        a_visitar = {x for linha in acima for x in linha if x is not None} - vistos


def principal_atual(a: Ativo) -> str | None:
    """Acha o principal que o ativo já tem (pai, parte de, sistema principal, plataforma-pai).

    Sem um ligado, vale o respondido na régua, e só com a resposta de que ele roda dentro de
    outro sistema (na fila, ele ainda está só ali).

    Returns:
        O id em texto, ou nulo sem principal.
    """
    atual = a.pai_id or a.parte_de_id or principal_da_regua(a)
    return str(atual) if atual else None


def principal_da_regua(a: Ativo) -> UUID | None:
    """Acha o sistema principal respondido na régua gravada (pai, dentro de outro, respondido).

    Só conta com a resposta de que ele roda dentro de outro sistema.
    """
    return principal_respondido(respostas_do_json(a.respostas_do_registro or {}))


def principal_respondido(r: RespostasDoRegistro) -> UUID | None:
    """Acha o sistema principal de uma régua (pai, dentro de outro, respondido, régua).

    Só conta com a resposta de que ele roda dentro de outro sistema.
    """
    return id_ou_nulo(r.pai) if r.dentro == "sim" else None


def natureza_no_ativo(
    a: Ativo,
    natureza: str,
    *,
    respostas: RespostasDoRegistro,
    principal: str | None,
    herda_o_principal: bool = True,
) -> Classificacao:
    """Monta a natureza escolhida para o ativo (principal, subtipo, parte de, escolhida).

    Args:
        natureza: o código, já conferido no dicionário.
        respostas: a régua que vale; o `quemDentro` dela dá o subtipo da extensão nova.
        principal: o escolhido; nulo, o que o ativo já tem (`principal_atual`).
        herda_o_principal: falso quando a pessoa disse onde ele roda e não disse o principal:
            o que o ativo já tem não entra no lugar.
    Raises:
        RegraViolada: módulo ou extensão sem principal, com o campo `principal_id`.
    """
    herdado = principal_atual(a) if herda_o_principal else None
    return classificacao_da_natureza(
        natureza,
        principal=principal or herdado,
        atual=classificacao_da_ficha(a),
        quem_dentro=respostas.quem_dentro,
    )


def id_ou_nulo(texto: str | None) -> UUID | None:
    """Lê o id em texto que a régua guarda (uuid, identificador, chave, converter).

    Returns:
        O id; nulo com texto vazio ou que não é um id.
    """
    try:
        return UUID(texto) if texto else None
    except ValueError:
        return None


def classificacao_da_ficha(a: Ativo) -> Classificacao:
    """Dá a classificação gravada no ativo (vigente, atual, da ficha, a que ele tem)."""
    return Classificacao(
        natureza=a.natureza,
        pai=str(a.pai_id) if a.pai_id else None,
        subtipo=a.subtipo_extensao,
        parte_de=str(a.parte_de_id) if a.parte_de_id else None,
    )


FORA_DA_LISTA_DE_NATUREZAS = "Escolha o tipo entre as opções da lista."
PRINCIPAL_SO_DENTRO_DE_OUTRO = "O sistema principal vale só para módulo e extensão."
PRINCIPAL_QUE_NAO_EXISTE = "Escolha um sistema principal que exista no inventário."
SO_A_NATUREZA = "Mande só o tipo, sem as respostas da régua e a triagem."
PRINCIPAL_SO_COM_A_NATUREZA = "O sistema principal vai junto com o tipo escolhido."
#: Os campos do pedido pela régua, que não vão junto com a natureza escolhida.
CAMPOS_DA_REGUA_NO_PEDIDO = frozenset({"respostas_do_registro", "triagem", "produto"})


def natureza_em_uso(sessao: Session, codigo: str | None) -> str | None:
    """Acha a natureza em uso no dicionário (código, lista, conferir, natureza).

    Returns:
        O código; nulo sem código, fora do dicionário ou desativada.
    """
    natureza = sessao.get(Natureza, codigo) if codigo else None
    return natureza.codigo if natureza is not None and natureza.ativo else None


def _natureza_do_dicionario(sessao: Session, codigo: str) -> str:
    natureza = natureza_em_uso(sessao, codigo)
    if natureza is None:
        raise RegraViolada(FORA_DA_LISTA_DE_NATUREZAS, campo="natureza")
    return natureza


def _gestao_pela_natureza(
    sessao: Session, a: Ativo, natureza: str, enviada: str | None
) -> str | None:
    """Confere a gestão que fica com a natureza escolhida (enviada, gravada, fixa do componente).

    Returns:
        A enviada ou a gravada; nula só no componente sem gestão, que fica com a da TI.
    Raises:
        RegraViolada: gestão enviada fora da lista, ou nenhuma gestão, com o campo
            `modelo_gestao`.
    """
    gestao = enviada if enviada is not None else a.modelo_gestao
    if enviada is not None or not gestao_fixa(natureza):
        gestao_escolhida(sessao, gestao, aceita_nao_sei=False)
    return gestao


def classificacao_pela_natureza(
    sessao: Session, a: Ativo, dados: ClassificacaoEntrada
) -> ClassificacaoCalculada:
    """Calcula a classificação só pela natureza escolhida (reclassificar, concluir, tipo, campo).

    A régua, a triagem e a resposta de produto do ativo ficam como estão, e a profundidade só
    muda pela criticidade (§6.2); o principal sem `principal_id` é o que o ativo já tem. A
    camada fica quando a natureza e o principal não mudam.

    Args:
        dados: `natureza`, e opcionais `principal_id` e `modelo_gestao`.
    Raises:
        RegraViolada: natureza fora do dicionário, principal que falta, sobra ou não existe,
            gestão sem resposta ou fora da lista, cada uma com o campo.
    """
    natureza = _natureza_do_dicionario(sessao, dados.natureza or "")
    if dados.principal_id is not None and natureza not in NATUREZAS_COM_PRINCIPAL:
        raise RegraViolada(PRINCIPAL_SO_DENTRO_DE_OUTRO, campo=CAMPO_DO_PRINCIPAL)
    gravadas = a.respostas_do_registro or {}
    respostas = respostas_do_json(gravadas)
    enviado = str(dados.principal_id) if dados.principal_id else None
    atual = classificacao_da_ficha(a)
    c = natureza_no_ativo(a, natureza, respostas=respostas, principal=enviado)
    pai = principal_da_escolhida(sessao, c)
    if (c.pai or c.parte_de) and pai is None:
        raise RegraViolada(PRINCIPAL_QUE_NAO_EXISTE, campo=CAMPO_DO_PRINCIPAL)
    mesma = (c.natureza, c.pai, c.parte_de) == (atual.natureza, atual.pai, atual.parte_de)
    return montar_a_classificacao(
        sessao,
        c,
        respostas,
        None,
        pai=pai,
        produto=produto_vigente(gravadas.get("produto") or {}),
        modelo_gestao=_gestao_pela_natureza(sessao, a, natureza, dados.modelo_gestao),
        profundidade=None,
        camada=a.camada_arquitetura if mesma else None,
    )


def _classificacao_do_pedido(
    sessao: Session, a: Ativo, dados: ClassificacaoEntrada
) -> tuple[ClassificacaoCalculada, list[str] | None]:
    """Calcula a classificação pela natureza escolhida ou pela régua (pedido, corpo, escolha).

    Returns:
        A classificação e a triagem que passa a valer; nula pela natureza (a gravada fica).
    Raises:
        RegraViolada: a natureza com a régua, o principal sem a natureza, ou nenhuma das duas,
            com o campo; e as recusas de cada uma.
    """
    if dados.natureza is not None:
        if dados.model_fields_set & CAMPOS_DA_REGUA_NO_PEDIDO:
            raise RegraViolada(SO_A_NATUREZA, campo="natureza")
        return classificacao_pela_natureza(sessao, a, dados), None
    if dados.respostas_do_registro is None or dados.triagem is None:
        raise RegraViolada("Escolha o tipo.", campo="natureza")
    if dados.principal_id is not None:
        raise RegraViolada(PRINCIPAL_SO_COM_A_NATUREZA, campo=CAMPO_DO_PRINCIPAL)
    calc = calcular_classificacao(
        sessao,
        dados.respostas_do_registro,
        dados.produto,
        dados.modelo_gestao,
        dados.triagem,
    )
    return calc, dados.triagem


def _aplicar(
    sessao: Session,
    a: Ativo,
    calc: ClassificacaoCalculada,
    *,
    triagem: list[str] | None,
    origem: str,
    autor_id: UUID,
) -> None:
    """Grava no ativo a classificação calculada (natureza, gestão, profundidade, triagem).

    Args:
        triagem: as quatro respostas da triagem que passam a valer; nula, a gravada fica.
        origem: `fila` (conclusão) ou `reclassificada`.
        autor_id: quem respondeu e decidiu; vai para a triagem e para as quebras de selo.
    """
    a.natureza = calc.natureza
    a.natureza_confirmada = bool(calc.natureza)
    a.pai_id = calc.pai_id
    a.subtipo_extensao = calc.subtipo
    a.parte_de_id = calc.parte_de_id
    a.produto_digital = calc.produto_digital
    if calc.respostas is not None:
        # O fornecedor não muda a classificação: sem ele na resposta nova, o gravado fica.
        fornecedor = (a.respostas_do_registro or {}).get("fornecedor")
        sem_ele = "fornecedor" not in calc.respostas
        manter = {"fornecedor": fornecedor} if fornecedor and sem_ele else {}
        a.respostas_do_registro = {**calc.respostas, **manter}
    a.modelo_gestao = calc.gestao
    # A gestão em "Não sei" (edição do registro) fica sem código e sem confirmar.
    a.gestao_confirmada = calc.gestao is not None
    if calc.profundidade is not None:
        a.profundidade = calc.profundidade
    # A criticidade Alta ou Crítica pede no mínimo a Intermediária também aqui (§6.2).
    elevar_o_ativo(sessao, a, autor_id)
    a.camada_arquitetura = calc.camada
    a.classificacao_origem = origem
    if triagem is not None:
        _trocar_a_triagem(sessao, a, triagem, calc.profundidade, autor_id)
    _herdar_onde_roda(sessao, a, _principal(calc), autor_id)
    carimbar(a)
    sessao.flush()
    reaplicar_derivados(sessao, a)


def _trocar_a_triagem(
    sessao: Session, a: Ativo, triagem: list[str], profundidade: str | None, autor_id: UUID
) -> None:
    """Grava a triagem respondida como a vigente (triagem nova, respostas, profundidade)."""
    # A anterior fica no histórico; o índice só aceita uma vigente, então ela sai antes.
    anterior = sessao.scalar(select(Triagem).where(Triagem.ativo_id == a.id, Triagem.vigente))
    if anterior is not None:
        anterior.vigente = False
        sessao.flush()
    sessao.add(
        Triagem(
            ativo_id=a.id,
            respostas=list(triagem),
            # A pergunta 3 marcada pelo SaaS segue derivada, como no registro (§4.3).
            origens=origens_da_triagem(triagem, _hospedagens(sessao, a.id)),
            profundidade=profundidade,
            respondida_por=autor_id,
            vigente=True,
        )
    )


def _hospedagens(sessao: Session, ativo_id: UUID) -> set[str]:
    return set(
        sessao.scalars(
            select(AtivoHospedagem.hospedagem).where(AtivoHospedagem.ativo_id == ativo_id)
        )
    )


def _herdar_onde_roda(
    sessao: Session, a: Ativo, principal: Ativo | None, autor_id: UUID | None
) -> None:
    """Dentro de outro sistema, a proposta segue o principal; o que foi confirmado fica.

    Mudou onde roda: quebra o selo, dele e de quem está dentro dele, como na edição da ficha.
    """
    if principal is None or a.hospedagem_confirmada:
        return
    do_principal = _hospedagens(sessao, principal.id)
    if not do_principal or do_principal == _hospedagens(sessao, a.id):
        return
    trocar_hospedagens(sessao, a, do_principal)
    quebrar_selo(sessao, a.id, ["Onde roda alterado"], autor_id)
    quebrar_selo_dos_dependentes(sessao, a, autor_id)


def _principal(calc: ClassificacaoCalculada) -> Ativo | None:
    # A natureza mantida pela escolha (edição) traz o principal dela, mesmo com a régua dizendo
    # que ele não roda dentro de outro.
    ligado = calc.pai_id or calc.parte_de_id
    return calc.pai if calc.respostas_lidas.dentro == "sim" or ligado else None


def _rotulo(sessao: Session, modelo, codigo: str | None, sem: str = "sem resposta") -> str:  # noqa: ANN001
    return sessao.get(modelo, codigo).rotulo if codigo else sem


def listar_fila(sessao: Session) -> list[ItemDaFila]:
    return [
        ItemDaFila(
            id=a.id,
            nome=a.nome,
            torre_id=a.torre_id,
            situacao=a.situacao,
            motivo=motivo_da_fila(a),
        )
        for a in sessao.scalars(
            select(Ativo)
            .where(
                Ativo.tipo == "sistema",
                Ativo.situacao != "desativado",
                or_(Ativo.natureza.is_(None), Ativo.modelo_gestao.is_(None)),
            )
            .order_by(Ativo.nome)
        )
    ]


def concluir(sessao: Session, id: UUID, dados: ClassificacaoEntrada, autor: UsuarioAtual) -> Ficha:
    a = buscar_ativo(sessao, id, trava=True)
    exigir_edicao_da_ficha(autor, alvo_do_autor(sessao, a, autor))
    if not esta_na_fila(a):
        raise Conflito(FORA_DA_FILA)
    calc, triagem = _classificacao_do_pedido(sessao, a, dados)
    _conferir_sem_ciclo(sessao, a, calc)
    exigir_principal_em_uso(calc.pai, principal_atual(a))
    if not calc.natureza:
        falta = falta_saber(calc.respostas_lidas) or "Falta saber a natureza."
        raise RegraViolada(f"Para concluir, responda sem “Não sei”. {falta}")
    quem_usa = sistemas_que_usam(sessao, dados.sistemas_que_usam, calc.natureza)
    aplicar_a_classificacao(sessao, a, calc, triagem, autor)
    ligar_quem_usa(sessao, a, quem_usa, autor)
    return montar_ficha(sessao, a, autor)


def _classificacao_em_texto(sessao: Session, a: Ativo) -> str:
    """Escreve a classificação do ativo em frase (natureza, gestão, profundidade, resumo)."""
    return (
        f"{_rotulo(sessao, Natureza, a.natureza, 'na fila de classificação')} "
        f"· {_rotulo(sessao, ModeloGestao, a.modelo_gestao)} "
        f"· {_rotulo(sessao, Profundidade, a.profundidade)}"
    )


def _reclassificar(
    sessao: Session,
    a: Ativo,
    calc: ClassificacaoCalculada,
    triagem: list[str] | None,
    autor: UsuarioAtual,
    *,
    justificativa: str | None,
) -> None:
    """Aplica a nova classificação na hora (reclassificar, mudar natureza, gestão, triagem).

    Sem pedido nem aprovação.

    Args:
        triagem: as quatro respostas da triagem que passam a valer; nula, a gravada fica.
        justificativa: o porquê escrito por quem reclassifica; vazio fica fora do histórico.
    Raises:
        Conflito: o ativo ainda está na fila de classificação.
        RegraViolada: o ativo ficaria dentro dele mesmo.
    """
    if esta_na_fila(a):
        raise Conflito(PRIMEIRO_CONCLUA)
    aplicar_a_classificacao(sessao, a, calc, triagem, autor, justificativa=justificativa)


def aplicar_a_classificacao(  # noqa: PLR0913
    sessao: Session,
    a: Ativo,
    calc: ClassificacaoCalculada,
    triagem: list[str] | None,
    autor: UsuarioAtual,
    *,
    justificativa: str | None = None,
) -> None:
    """Grava a classificação e conta no histórico (concluir a fila, reclassificar, editar).

    O ativo na fila conclui a classificação (origem `fila`), ou segue nela quando a natureza ou
    a gestão ficam sem resposta. Fora dela, é uma reclassificação:
    o selo quebra e o evento diz o antes e o depois. A trilha do banco guarda cada campo que
    mudou, com o valor anterior, o novo, quem e quando.

    Args:
        triagem: as quatro respostas da triagem que passam a valer; nula, a gravada fica.
        justificativa: o porquê escrito por quem reclassifica; vazio fica fora do histórico.
    Raises:
        RegraViolada: o ativo ficaria dentro dele mesmo.
    """
    _conferir_sem_ciclo(sessao, a, calc)
    marcar_autor_na_sessao(sessao, autor.id)
    if esta_na_fila(a):
        _aplicar(sessao, a, calc, triagem=triagem, origem="fila", autor_id=autor.id)
        # Na edição do registro, a régua ou a gestão em "Não sei" deixa o ativo na fila.
        tipo, frase = (
            ("classificacao_atualizada_na_fila", "Classificação atualizada na fila")
            if esta_na_fila(a)
            else ("classificacao_concluida", "Classificação concluída")
        )
        _anotar_no_historico(
            sessao,
            a,
            autor,
            tipo,
            f"{frase} por {autor.nome}: {_classificacao_em_texto(sessao, a)}",
        )
        return
    antes = _classificacao_em_texto(sessao, a)
    _aplicar(sessao, a, calc, triagem=triagem, origem="reclassificada", autor_id=autor.id)
    quebrar_selo(sessao, a.id, [MOTIVO_DA_QUEBRA], autor.id, veio_de_fora=True)
    _anotar_no_historico(
        sessao,
        a,
        autor,
        "reclassificacao_feita",
        f"Reclassificação feita por {autor.nome}: {antes} → {_classificacao_em_texto(sessao, a)}",
        {"justificativa": justificativa} if justificativa else None,
    )


def reclassificar(sessao: Session, id: UUID, dados: PedidoEntrada, autor: UsuarioAtual) -> Ficha:
    """Reclassifica o ativo na hora, sem aprovação (reclassificação direta, mudar classificação).

    Quem pode editar o ativo reclassifica. A justificativa é opcional.

    Args:
        dados: a natureza escolhida (e o principal), ou a régua e a triagem; o modelo de gestão
            e, se houver, o porquê.
    Raises:
        NaoAutorizado: quem chama não pode reclassificar este ativo.
        RegraViolada: a reclassificação leva os sistemas que usam o componente.
    """
    a = buscar_ativo(sessao, id, trava=True)
    exigir_edicao_da_ficha(autor, alvo_do_autor(sessao, a, autor))
    # A fila responde antes do corpo: o ativo nela é concluído, seja qual for o pedido.
    if esta_na_fila(a):
        raise Conflito(PRIMEIRO_CONCLUA)
    if dados.sistemas_que_usam:
        raise RegraViolada(
            "A reclassificação não leva os sistemas que usam o componente: "
            "ligue-os em Dependências, na ficha."
        )
    calc, triagem = _classificacao_do_pedido(sessao, a, dados)
    exigir_principal_em_uso(calc.pai, principal_atual(a))
    _reclassificar(
        sessao, a, calc, triagem, autor, justificativa=dados.justificativa.strip() or None
    )
    return montar_ficha(sessao, a, autor)


def corrigir_a_classificacao(
    sessao: Session, a: Ativo, *, patch: dict, autor: UsuarioAtual
) -> None:
    """Aplica a correção de divergência na classificação (ajustar, consertar, mudar a gestão).

    O resto da classificação é o que o ativo já tem, inclusive a natureza, o principal e a
    camada: muda só a resposta da triagem ou o modelo de gestão que a correção indica. A
    correção da gestão não toca a triagem.

    Args:
        a: o ativo, já travado por quem chama.
        patch: `pergunta` e `valor` da triagem, ou `modelo_gestao`.
    Raises:
        NaoAutorizado: quem chama não pode editar a ficha deste ativo.
        RegraViolada: a correção de uma pergunta da triagem num ativo sem triagem.
    """
    exigir_edicao_da_ficha(autor, alvo_do_autor(sessao, a, autor))
    guardadas = dict(a.respostas_do_registro or {})
    produto = produto_vigente(guardadas.pop("produto", None) or {})
    triagem = None
    if "pergunta" in patch:
        vigente = triagem_vigente(sessao, a)
        # Sem triagem, completar aqui gravaria como declarado o que ninguém respondeu.
        if vigente is None:
            raise RegraViolada(
                "Este ativo não tem triagem: responda as quatro perguntas na edição do registro."
            )
        triagem = list(vigente.respostas)
        triagem[int(patch["pergunta"])] = str(patch["valor"])
    gestao = str(patch.get("modelo_gestao") or a.modelo_gestao)
    # A natureza que vale é a da ficha: a régua gravada pode dar outra (CA-443, CA-446).
    mantida = classificacao_da_ficha(a) if a.natureza else None
    calc = calcular_classificacao(
        sessao,
        guardadas,
        produto,
        gestao,
        triagem,
        escolhida=mantida,
        camada=a.camada_arquitetura if mantida else None,
        aceita_sem_produto=True,
    )
    exigir_principal_em_uso(calc.pai, principal_atual(a))
    # A correção não responde a régua nem o produto: o gravado fica como está.
    _reclassificar(sessao, a, replace(calc, respostas=None), triagem, autor, justificativa=None)


def listar_pedidos(
    sessao: Session, situacao: str | None, usuario: UsuarioAtual
) -> list[PedidoDeReclassificacaoSaida]:
    consulta = (
        select(PedidoDeReclassificacao, Ativo)
        .join(Ativo, Ativo.id == PedidoDeReclassificacao.ativo_id)
        .order_by(PedidoDeReclassificacao.pedido_em)
    )
    if situacao:
        consulta = consulta.where(PedidoDeReclassificacao.situacao == situacao)
    # A caixa da Arquitetura é de quem decide; os outros acompanham só os próprios pedidos
    # (ajustes pós-teste, C1, revisão do Codex).
    if not usuario.pode("decide_reclassificacao"):
        consulta = consulta.where(PedidoDeReclassificacao.pedido_por == usuario.id)
    return [saida_do_pedido(sessao, p, a, usuario) for p, a in sessao.execute(consulta)]
