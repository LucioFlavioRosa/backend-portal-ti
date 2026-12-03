"""Concluir a classificação da fila, pedir e decidir a reclassificação (§9 e §10)."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.banco.autoria import marcar_autor_na_sessao
from app.banco.gravar import inserir
from app.banco.tabelas_ativos import (
    Ativo,
    AtivoEvento,
    AtivoHospedagem,
    PedidoDeReclassificacao,
    Triagem,
)
from app.banco.tabelas_organizacao import Area
from app.banco.tabelas_vocabulario import ModeloGestao, Natureza, Profundidade
from app.casos_de_uso.consultar_qualidade import saida_do_pedido
from app.casos_de_uso.edicao_de_ativo import (
    carimbar,
    quebrar_selo,
    quebrar_selo_dos_dependentes,
)
from app.casos_de_uso.editar_paisagem import areas_de, trocar_areas, trocar_hospedagens
from app.casos_de_uso.elevar_profundidade import elevar_o_ativo
from app.casos_de_uso.ler_ficha import (
    alvo_da_edicao,
    buscar_ativo,
    esta_na_fila,
    montar_ficha,
    motivo_da_fila,
)
from app.casos_de_uso.registrar_ativo import (
    ClassificacaoCalculada,
    calcular_classificacao,
    exigir_principal_em_uso,
    ligar_quem_usa,
    sistemas_que_usam,
)
from app.casos_de_uso.responder_ficha import reaplicar_derivados
from app.dominio.classificacao import e_produto_digital, falta_saber, produto_vigente
from app.dominio.derivados import origens_da_triagem
from app.dominio.divergencias import MINIMO_DA_JUSTIFICATIVA
from app.dominio.erros import Conflito, NaoEncontrado, RegraViolada
from app.dominio.identidade import UsuarioAtual
from app.dominio.politica import (
    exigir_edicao_da_ficha,
    exigir_no_escopo,
    exigir_pedir_reclassificacao,
)
from app.dominio.profundidade import profundidade_da_triagem
from app.esquemas.ativos import ClassificacaoEntrada, Ficha, PedidoEntrada
from app.esquemas.classificacao import (
    DecisaoEntrada,
    ItemDaFila,
    PedidoDeReclassificacaoSaida,
)

JA_HA_PEDIDO = "Já existe um pedido de reclassificação aguardando a Arquitetura para este ativo."
QUEM_PEDE_NAO_DECIDE = "Quem pediu a reclassificação não decide sobre ela. Peça a outra pessoa."
JA_DECIDIDO = "Este pedido já foi decidido. Recarregue a página."
PRIMEIRO_CONCLUA = "Este ativo ainda está na fila: conclua a classificação em vez de pedir."
FORA_DA_FILA = "Este ativo não está na fila de classificação."
REABRE_A_DIVERGENCIA = ": a divergência que gerou o pedido volta a ficar aberta"
PEDIDO_ENVELHECEU = (
    "A classificação mudou desde o pedido, porque o sistema principal foi alterado. "
    "Recuse e peça de novo."
)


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


def _principal_atual(a: Ativo) -> str | None:
    """O principal que o ativo já tem: na fila, ainda só nas respostas do registro."""
    atual = a.pai_id or a.parte_de_id or (a.respostas_do_registro or {}).get("pai")
    return str(atual) if atual else None


def _aplicar(
    sessao: Session,
    a: Ativo,
    *,
    natureza: str | None,
    pai_id: UUID | None,
    subtipo: str | None,
    parte_de_id: UUID | None,
    respostas: dict,
    gestao: str,
    produto_digital: bool,
    profundidade: str,
    camada: str,
    areas: list[UUID] | None,
    triagem: list[str],
    origem: str,
    respondida_por: UUID,
    principal: Ativo | None,
    decidida_por: UUID,
) -> None:
    a.natureza = natureza
    a.natureza_confirmada = bool(natureza)
    a.pai_id = pai_id
    a.subtipo_extensao = subtipo
    a.parte_de_id = parte_de_id
    a.produto_digital = produto_digital
    a.respostas_do_registro = respostas
    a.modelo_gestao = gestao
    a.gestao_confirmada = True
    a.profundidade = profundidade
    # A criticidade Alta ou Crítica pede no mínimo a Intermediária também aqui (§6.2).
    elevar_o_ativo(sessao, a, decidida_por)
    a.camada_arquitetura = camada
    a.classificacao_origem = origem
    # Sem áreas no pedido, as que o ativo tem ficam: classificar nunca apaga quem usa.
    if areas is not None:
        trocar_areas(sessao, a, areas)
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
            respondida_por=respondida_por,
            vigente=True,
        )
    )
    # Quem respondeu é quem pediu; a mudança só acontece quando alguém decide aplicar.
    _herdar_onde_roda(sessao, a, principal, decidida_por)
    carimbar(a)
    sessao.flush()
    reaplicar_derivados(sessao, a)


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
    return calc.pai if calc.respostas_lidas.dentro == "sim" else None


def _rotulo(sessao: Session, modelo, codigo: str | None, sem: str = "a confirmar") -> str:  # noqa: ANN001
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


def concluir(
    sessao: Session, id: UUID, dados: ClassificacaoEntrada, autor: UsuarioAtual
) -> Ficha:
    a = buscar_ativo(sessao, id, trava=True)
    exigir_no_escopo(autor, a.torre_id)
    if not esta_na_fila(a):
        raise Conflito(FORA_DA_FILA)
    calc = calcular_classificacao(
        sessao,
        dados.respostas_do_registro,
        dados.produto,
        dados.modelo_gestao,
        dados.areas,
        dados.triagem,
    )
    _conferir_sem_ciclo(sessao, a, calc)
    exigir_principal_em_uso(calc.pai, _principal_atual(a))
    if not calc.natureza:
        falta = falta_saber(calc.respostas_lidas) or "Falta saber a natureza."
        raise RegraViolada(f"Para concluir, responda sem “Não sei”. {falta}")
    quem_usa = sistemas_que_usam(sessao, dados.sistemas_que_usam, calc.natureza)
    marcar_autor_na_sessao(sessao, autor.id)
    _aplicar(
        sessao,
        a,
        natureza=calc.natureza,
        pai_id=calc.pai_id,
        subtipo=calc.subtipo,
        parte_de_id=calc.parte_de_id,
        respostas=calc.respostas,
        gestao=calc.gestao,
        produto_digital=calc.produto_digital,
        profundidade=calc.profundidade,
        camada=calc.camada,
        areas=calc.areas,
        triagem=dados.triagem,
        origem="fila",
        respondida_por=autor.id,
        principal=_principal(calc),
        decidida_por=autor.id,
    )
    ligar_quem_usa(sessao, a, quem_usa, autor)
    sessao.add(
        AtivoEvento(
            ativo_id=a.id,
            tipo="classificacao_concluida",
            texto=(
                f"Classificação concluída por {autor.nome}: "
                f"{_rotulo(sessao, Natureza, a.natureza)} "
                f"· {_rotulo(sessao, ModeloGestao, a.modelo_gestao)} "
                f"· {_rotulo(sessao, Profundidade, a.profundidade)}"
            ),
            por=autor.id,
        )
    )
    sessao.flush()
    return montar_ficha(sessao, a, autor)


def _gravar_pedido(
    sessao: Session,
    a: Ativo,
    calc: ClassificacaoCalculada,
    triagem: list[str],
    justificativa: str,
    autor: UsuarioAtual,
    *,
    divergencia_id: str | None = None,
    divergencia_assinatura: str | None = None,
) -> None:
    if esta_na_fila(a):
        raise Conflito(PRIMEIRO_CONCLUA)
    _conferir_sem_ciclo(sessao, a, calc)
    marcar_autor_na_sessao(sessao, autor.id)
    inserir(
        sessao,
        PedidoDeReclassificacao(
            ativo_id=a.id,
            respostas_do_registro=calc.respostas,
            natureza=calc.natureza,
            pai_id=calc.pai_id,
            subtipo_extensao=calc.subtipo,
            parte_de_id=calc.parte_de_id,
            modelo_gestao=calc.gestao,
            triagem=list(triagem),
            profundidade=calc.profundidade,
            # O pedido guarda as áreas de hoje: aprovar reaplica as mesmas, sem apagar nada.
            areas=areas_de(sessao, a) if calc.areas is None else calc.areas,
            justificativa=justificativa,
            divergencia_id=divergencia_id,
            divergencia_assinatura=divergencia_assinatura,
            situacao="pendente",
            pedido_por=autor.id,
        ),
        ao_colidir=JA_HA_PEDIDO,
    )
    sessao.add(
        AtivoEvento(
            ativo_id=a.id,
            tipo="reclassificacao_pedida",
            texto=(
                f"Reclassificação pedida por {autor.nome}: "
                f"{_rotulo(sessao, Natureza, calc.natureza)} "
                f"· {_rotulo(sessao, ModeloGestao, calc.gestao)} "
                f"· {_rotulo(sessao, Profundidade, calc.profundidade)}. Aguarda a Arquitetura"
            ),
            dados={"justificativa": justificativa},
            por=autor.id,
        )
    )
    sessao.flush()


def pedir(sessao: Session, id: UUID, dados: PedidoEntrada, autor: UsuarioAtual) -> Ficha:
    a = buscar_ativo(sessao, id, trava=True)
    exigir_edicao_da_ficha(autor, alvo_da_edicao(sessao, a))
    justificativa = dados.justificativa.strip()
    if len(justificativa) < MINIMO_DA_JUSTIFICATIVA:
        raise RegraViolada("Explique o pedido, com ao menos 10 caracteres.")
    if dados.sistemas_que_usam:
        # O pedido espera a Arquitetura; as ligações se declaram na ficha (P36).
        raise RegraViolada(
            "O pedido não leva os sistemas que usam o componente. "
            "Depois da aprovação, ligue-os em Dependências, na ficha."
        )
    calc = calcular_classificacao(
        sessao,
        dados.respostas_do_registro,
        dados.produto,
        dados.modelo_gestao,
        dados.areas,
        dados.triagem,
    )
    exigir_principal_em_uso(calc.pai, _principal_atual(a))
    _gravar_pedido(sessao, a, calc, dados.triagem, justificativa, autor)
    return montar_ficha(sessao, a, autor)


def pedir_pela_divergencia(
    sessao: Session,
    a: Ativo,
    *,
    titulo: str,
    divergencia_id: str,
    assinatura: str,
    patch: dict,
    autor: UsuarioAtual,
) -> Ficha:
    """A correção muda a classificação: o resto do pedido é o que o ativo já tem."""
    exigir_pedir_reclassificacao(autor, alvo_da_edicao(sessao, a))
    guardadas = dict(a.respostas_do_registro or {})
    produto = produto_vigente(guardadas.pop("produto", None) or {})
    vigente = sessao.scalar(select(Triagem).where(Triagem.ativo_id == a.id, Triagem.vigente))
    # Sem triagem, completar aqui gravaria como declarado o que ninguém respondeu.
    if vigente is None:
        raise RegraViolada(
            "Este ativo não tem triagem: peça a reclassificação respondendo as quatro perguntas."
        )
    triagem = list(vigente.respostas)
    if "pergunta" in patch:
        triagem[int(patch["pergunta"])] = str(patch["valor"])
    gestao = str(patch.get("modelo_gestao") or a.modelo_gestao)
    calc = calcular_classificacao(
        sessao, guardadas, produto, gestao, areas_de(sessao, a), triagem
    )
    exigir_principal_em_uso(calc.pai, _principal_atual(a))
    _gravar_pedido(
        sessao,
        a,
        calc,
        triagem,
        f"Gerado ao resolver divergência: {titulo}.",
        autor,
        divergencia_id=divergencia_id,
        divergencia_assinatura=assinatura,
    )
    return montar_ficha(sessao, a, autor)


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


def decidir(sessao: Session, pid: UUID, dados: DecisaoEntrada, autor: UsuarioAtual) -> Ficha:
    ativo_id = sessao.scalar(
        select(PedidoDeReclassificacao.ativo_id).where(PedidoDeReclassificacao.id == pid)
    )
    if ativo_id is None:
        raise NaoEncontrado("Registro não encontrado.")
    # A trava do ativo fecha a corrida entre duas decisões e com a edição da ficha.
    a = buscar_ativo(sessao, ativo_id, trava=True)
    exigir_no_escopo(autor, a.torre_id)
    p = sessao.get(PedidoDeReclassificacao, pid, populate_existing=True)
    if p.situacao != "pendente":
        raise Conflito(JA_DECIDIDO)
    if p.pedido_por == autor.id:
        raise Conflito(QUEM_PEDE_NAO_DECIDE)
    marcar_autor_na_sessao(sessao, autor.id)
    agora = datetime.now(UTC)
    p.situacao = "aprovado" if dados.aprovar else "recusado"
    p.decidido_por = autor.id
    p.decidido_em = agora
    p.motivo_da_decisao = (dados.motivo or "").strip() or None
    sessao.flush()
    if dados.aprovar:
        _aprovar(sessao, a, p, autor)
    else:
        sessao.add(
            AtivoEvento(
                ativo_id=a.id,
                tipo="reclassificacao_recusada",
                texto=(
                    f"Reclassificação recusada por {autor.nome}"
                    + (REABRE_A_DIVERGENCIA if p.divergencia_id else "")
                ),
                dados={"motivo": p.motivo_da_decisao},
                por=autor.id,
            )
        )
        sessao.flush()
    return montar_ficha(sessao, a, autor)


def _aprovar(
    sessao: Session, a: Ativo, p: PedidoDeReclassificacao, autor: UsuarioAtual
) -> None:
    natureza_antes = _rotulo(sessao, Natureza, a.natureza)
    profundidade_antes = _rotulo(sessao, Profundidade, a.profundidade)
    conhecidas = set(sessao.scalars(select(Area.id).where(Area.id.in_(p.areas))))
    if conhecidas != set(p.areas):
        raise Conflito("Uma das áreas do pedido não existe mais. Peça a reclassificação de novo.")
    respostas = dict(p.respostas_do_registro)
    # Pedido gravado antes do refinamento de campos tem as três respostas antigas.
    produto = produto_vigente(respostas.pop("produto", None) or {})
    calc = calcular_classificacao(
        sessao, respostas, produto, p.modelo_gestao, list(p.areas), list(p.triagem)
    )
    # A Arquitetura decide sobre o que viu: se o cálculo de hoje diverge, não aplica às cegas.
    if (calc.natureza, calc.pai_id, calc.parte_de_id, calc.subtipo) != (
        p.natureza,
        p.pai_id,
        p.parte_de_id,
        p.subtipo_extensao,
    ):
        raise Conflito(PEDIDO_ENVELHECEU)
    _aplicar(
        sessao,
        a,
        natureza=p.natureza,
        pai_id=p.pai_id,
        subtipo=p.subtipo_extensao,
        parte_de_id=p.parte_de_id,
        respostas=p.respostas_do_registro,
        gestao=p.modelo_gestao,
        produto_digital=e_produto_digital(p.natureza, produto),
        profundidade=profundidade_da_triagem(p.triagem),
        camada=calc.camada,
        areas=list(p.areas),
        triagem=list(p.triagem),
        origem="reclassificada",
        respondida_por=p.pedido_por,
        principal=_principal(calc),
        decidida_por=autor.id,
    )
    quebrar_selo(
        sessao,
        a.id,
        ["Classificação alterada (reclassificação aprovada pela Arquitetura)"],
        autor.id,
        veio_de_fora=True,
    )
    sessao.add(
        AtivoEvento(
            ativo_id=a.id,
            tipo="reclassificacao_aprovada",
            texto=(
                f"Reclassificação aprovada por {autor.nome}: "
                f"{natureza_antes} → {_rotulo(sessao, Natureza, a.natureza)} · "
                f"{profundidade_antes} → {_rotulo(sessao, Profundidade, a.profundidade)}"
            ),
            por=autor.id,
        )
    )
    sessao.flush()
