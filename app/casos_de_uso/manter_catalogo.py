"""Cadastrar e editar versões, decidir o radar, ligar a ativos e aceitar exceções (§11)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.banco.autoria import marcar_autor_na_sessao
from app.banco.gravar import inserir
from app.banco.tabelas_ativos import (
    Ativo,
    AtivoEvento,
    AtivoHospedagem,
    AtivoTecnologia,
    ExcecaoDeTecnologia,
    SeloAprovacao,
    Tecnologia,
    TecnologiaEvento,
)
from app.banco.tabelas_vocabulario import Radar, TipoTecnologia
from app.casos_de_uso import consultar_catalogo, consultar_varredura
from app.casos_de_uso.edicao_de_ativo import (
    carimbar,
    para_editar,
    quebrar_selo,
    quebrar_selo_dos_dependentes,
)
from app.casos_de_uso.ler_ficha import alvo_da_edicao, buscar_ativo, montar_ficha
from app.casos_de_uso.sugestoes_da_varredura import ALVO_TECNOLOGIA, registrar_descarte
from app.dominio.catalogo import (
    FONTE_DA_PROPOSTA,
    chave_normalizada,
    conferir_cadastro,
    conferir_datas,
    nome_da_tecnologia,
    proibido_bloqueia,
    proposta_de_radar,
    regra_de_tecnologia,
    situacao_de_suporte,
)
from app.dominio.erros import Conflito, NaoEncontrado, RegraViolada
from app.dominio.identidade import UsuarioAtual
from app.dominio.nome_do_ativo import nome_normalizado
from app.dominio.politica import exigir_aceitar_excecao
from app.dominio.relogio import Relogio, RelogioDoSistema
from app.esquemas.ativos import Ficha
from app.esquemas.catalogo import (
    CadastroDeTecnologia,
    EdicaoDeTecnologia,
    EdicaoDeTecnologiaSaida,
    ExcecaoEntrada,
    LigacaoDeTecnologias,
    PreChecagemSaida,
    RadarEdicao,
    TecnologiaSaida,
)

_SISTEMA = RelogioDoSistema()
TECNOLOGIA_ALTERADA = (
    "Alguém alterou esta tecnologia enquanto você editava. "
    "Recarregue a página e confira antes de salvar."
)
JUSTIFICATIVA_MINIMA = 10


def _duplicado(sessao: Session, produto: str, versao: str) -> Tecnologia | None:
    return sessao.scalar(
        select(Tecnologia).where(Tecnologia.chave_normalizada == chave_normalizada(produto, versao))
    )


def _frase_de_duplicado(t: Tecnologia) -> str:
    return f"{nome_da_tecnologia(t.produto, t.versao, t.fabricante)} já está no catálogo."


def _proposta(sessao: Session, t: Tecnologia, relogio: Relogio) -> str | None:
    hoje = relogio.hoje()
    irmas = sessao.execute(
        select(Tecnologia.fim_suporte_padrao, Tecnologia.fim_suporte_estendido).where(
            Tecnologia.produto == t.produto,
            Tecnologia.fabricante.is_not_distinct_from(t.fabricante),
            Tecnologia.fim_suporte_padrao.is_not(None),
            Tecnologia.id != t.id,
        )
    )
    suportadas = [p for p, e in irmas if situacao_de_suporte(p, e, hoje) == "suportado"]
    return proposta_de_radar(
        t.fim_suporte_padrao, t.fim_suporte_estendido, hoje, irmas=suportadas
    )


def pre_checar(sessao: Session, produto: str, versao: str) -> PreChecagemSaida:
    dup = _duplicado(sessao, produto, versao) if produto.strip() and versao.strip() else None
    ativo = sessao.scalar(
        select(Ativo.nome).where(Ativo.nome_normalizado == nome_normalizado(produto))
    )
    return PreChecagemSaida(
        duplicado=_frase_de_duplicado(dup) if dup else None,
        nome_de_ativo=(
            f"Já existe um ativo com esse nome: {ativo}. "
            "Este catálogo guarda só a versão do software."
            if ativo
            else None
        ),
    )


def cadastrar(
    sessao: Session,
    dados: CadastroDeTecnologia,
    autor: UsuarioAtual,
    relogio: Relogio = _SISTEMA,
) -> TecnologiaSaida:
    conferir_cadastro(
        produto=dados.produto,
        versao=dados.versao,
        fonte=dados.fonte_da_data,
        padrao=dados.fim_suporte_padrao,
        estendido=dados.fim_suporte_estendido,
    )
    if sessao.get(TipoTecnologia, dados.tipo) is None:
        raise RegraViolada("Escolha um tipo de tecnologia da lista.")
    existente = _duplicado(sessao, dados.produto, dados.versao)
    if existente:
        raise Conflito(_frase_de_duplicado(existente))

    t = Tecnologia(
        tipo=dados.tipo,
        fabricante=(dados.fabricante or "").strip() or None,
        produto=dados.produto.strip(),
        versao=dados.versao.strip(),
        chave_normalizada=chave_normalizada(dados.produto, dados.versao),
        fim_suporte_padrao=dados.fim_suporte_padrao,
        fim_suporte_estendido=dados.fim_suporte_estendido,
        fonte_da_data=dados.fonte_da_data.strip(),
        versao_registro=1,
        ativa=True,
        cadastrada_por=autor.id,
    )
    t.radar = _proposta(sessao, t, relogio)
    t.radar_fonte = FONTE_DA_PROPOSTA if t.radar else None
    inserir(sessao, t, ao_colidir=_frase_de_duplicado(t))
    return consultar_catalogo.saida(t, 0, relogio)


def _para_editar(sessao: Session, id: UUID, versao_registro: int) -> Tecnologia:
    t = consultar_catalogo.buscar(sessao, id, trava=True)
    if t.versao_registro != versao_registro:
        raise Conflito(TECNOLOGIA_ALTERADA)
    return t


def _ativos_que_usam(sessao: Session, id: UUID) -> list[UUID]:
    return list(
        sessao.scalars(select(AtivoTecnologia.ativo_id).where(AtivoTecnologia.tecnologia_id == id))
    )


def _selos_aprovados_que_usam(sessao: Session, id: UUID, autor: UsuarioAtual) -> tuple[list, int]:
    """Quem tem aprovação recebe a quebra; só quem está aprovado agora muda de estado."""
    # A trava vem antes de olhar a aprovação: uma em andamento espera, ou entra na conta.
    # Em ordem de id, depois da tecnologia, como nas outras escritas.
    usam = list(
        sessao.scalars(
            select(Ativo)
            .join(AtivoTecnologia, AtivoTecnologia.ativo_id == Ativo.id)
            .where(AtivoTecnologia.tecnologia_id == id)
            .order_by(Ativo.id)
            .with_for_update(of=Ativo)
        )
    )
    ids_aprovados = set(
        sessao.scalars(
            select(SeloAprovacao.ativo_id).where(SeloAprovacao.ativo_id.in_([a.id for a in usam]))
        )
    )
    com_aprovacao = [a for a in usam if a.id in ids_aprovados]
    aprovados = sum(
        1 for a in com_aprovacao if montar_ficha(sessao, a, autor).selo.estado == "aprovado"
    )
    return com_aprovacao, aprovados


def _data_br(d: date | None) -> str:
    return f"{d:%d/%m/%Y}" if d else "—"


def editar(
    sessao: Session,
    id: UUID,
    dados: EdicaoDeTecnologia,
    autor: UsuarioAtual,
    relogio: Relogio = _SISTEMA,
) -> EdicaoDeTecnologiaSaida:
    t = _para_editar(sessao, id, dados.versao_registro)
    enviados = dados.model_fields_set
    padrao = dados.fim_suporte_padrao if "fim_suporte_padrao" in enviados else t.fim_suporte_padrao
    estendido = (
        dados.fim_suporte_estendido
        if "fim_suporte_estendido" in enviados
        else t.fim_suporte_estendido
    )
    conferir_datas(padrao, estendido)
    if "fonte_da_data" in enviados and not (dados.fonte_da_data or "").strip():
        raise RegraViolada("Informe a fonte da data (página do fabricante ou contrato).")

    mudou_a_data = (padrao, estendido) != (t.fim_suporte_padrao, t.fim_suporte_estendido)
    com_aprovacao, aprovados = (
        _selos_aprovados_que_usam(sessao, id, autor) if mudou_a_data else ([], 0)
    )
    antes = f"{_data_br(t.fim_suporte_padrao)} / {_data_br(t.fim_suporte_estendido)}"
    t.fim_suporte_padrao = padrao
    t.fim_suporte_estendido = estendido
    if "fonte_da_data" in enviados:
        t.fonte_da_data = dados.fonte_da_data.strip()
    # O que a Arquitetura decidiu fica; a proposta acompanha as datas.
    if t.radar_decidido_em is None:
        t.radar = _proposta(sessao, t, relogio)
        t.radar_fonte = FONTE_DA_PROPOSTA if t.radar else None
    t.versao_registro += 1
    if com_aprovacao:
        marcar_autor_na_sessao(sessao, autor.id)
        nome = nome_da_tecnologia(t.produto, t.versao, t.fabricante)
        motivo = (
            f"Data de fim de suporte de {nome} alterada "
            f"({antes} → {_data_br(padrao)} / {_data_br(estendido)})"
        )
        for a in com_aprovacao:
            quebrar_selo(sessao, a.id, [motivo], autor.id, veio_de_fora=True)
    sessao.flush()
    n = len(_ativos_que_usam(sessao, id))
    return EdicaoDeTecnologiaSaida(
        **consultar_catalogo.saida(t, n, relogio).model_dump(), selos_que_mudam=aprovados
    )


DESLIGUE_ANTES = "Desligue dos ativos antes."
TECNOLOGIA_EXCLUIDA = "Esta tecnologia foi excluída do catálogo."


def excluir(sessao: Session, id: UUID, versao_registro: int, autor: UsuarioAtual) -> None:
    """Ajustes pós-teste, C3: some do catálogo e fica no histórico; nada é apagado."""
    # `FOR UPDATE`, e não o `key_share` da edição: ligar trava a tecnologia com `FOR SHARE`, e
    # as duas precisam se esperar. Quem liga depois relê `ativa` e recusa (revisão do Codex).
    t = sessao.get(Tecnologia, id, with_for_update=True)
    if t is None or not t.ativa:
        raise NaoEncontrado("Registro não encontrado.")
    if t.versao_registro != versao_registro:
        raise Conflito(TECNOLOGIA_ALTERADA)
    if _ativos_que_usam(sessao, id):
        raise Conflito(DESLIGUE_ANTES)
    t.ativa = False
    t.versao_registro += 1
    sessao.add(
        TecnologiaEvento(tecnologia_id=t.id, texto="Excluída do catálogo", usuario_id=autor.id)
    )
    sessao.flush()


def definir_radar(
    sessao: Session,
    id: UUID,
    dados: RadarEdicao,
    autor: UsuarioAtual,
    relogio: Relogio = _SISTEMA,
) -> TecnologiaSaida:
    t = _para_editar(sessao, id, dados.versao_registro)
    rotulo = "a definir"
    if dados.radar is not None:
        radar = sessao.get(Radar, dados.radar)
        if radar is None:
            raise RegraViolada("Escolha uma posição do radar da lista.")
        rotulo = radar.rotulo
    if not dados.fonte.strip():
        raise RegraViolada("Informe quem decidiu.")
    marcar_autor_na_sessao(sessao, autor.id)
    t.radar = dados.radar
    # "A definir" também é decisão: a proposta não volta quando a data mudar.
    t.radar_fonte = dados.fonte.strip()
    t.radar_decidido_em = datetime.now(UTC)
    t.versao_registro += 1
    usam = _ativos_que_usam(sessao, id)
    nome = nome_da_tecnologia(t.produto, t.versao, t.fabricante)
    sessao.add_all(
        AtivoEvento(
            ativo_id=a,
            tipo="radar",
            texto=f"Padrão de {nome} definido pela Arquitetura: {rotulo}",
            por=autor.id,
        )
        for a in usam
    )
    sessao.flush()
    return consultar_catalogo.saida(t, len(usam), relogio)


def ligar_ao_ativo(
    sessao: Session,
    id: UUID,
    dados: LigacaoDeTecnologias,
    autor: UsuarioAtual,
    relogio: Relogio = _SISTEMA,
) -> Ficha:
    # Tecnologia antes do ativo, a mesma ordem de `definir_radar`, que insere evento no ativo.
    # Sem a trava, uma decisão de proibir em andamento passaria despercebida.
    desejadas = set(dados.tecnologias)
    tecnologias = {
        t.id: t
        for t in sessao.scalars(
            select(Tecnologia)
            .where(Tecnologia.id.in_(desejadas), Tecnologia.ativa)
            .order_by(Tecnologia.id)
            .with_for_update(read=True)
        )
    }
    a = para_editar(sessao, id, autor, dados.versao)
    # Onde roda sugerido pela varredura ainda não vale para a regra (achado da revisão do V2).
    hospedagens = (
        ("confirmar",)
        if consultar_varredura.hospedagem_da_varredura(a)
        else tuple(
            sessao.scalars(
                select(AtivoHospedagem.hospedagem).where(AtivoHospedagem.ativo_id == a.id)
            )
        )
    )
    regra = regra_de_tecnologia(a.natureza, hospedagens)
    if not regra.aplica:
        raise RegraViolada(f"Este ativo não informa tecnologias. {regra.motivo}")

    if set(tecnologias) != desejadas:
        raise RegraViolada("Escolha tecnologias do catálogo.")

    atuais = {
        x.tecnologia_id: x
        for x in sessao.scalars(select(AtivoTecnologia).where(AtivoTecnologia.ativo_id == a.id))
    }
    excecoes = consultar_catalogo.excecoes_validas(sessao, a.id, relogio)
    for tid in desejadas - set(atuais):
        t = tecnologias[tid]
        if proibido_bloqueia(
            t.radar,
            t.radar_decidido_em,
            a.criado_em,
            com_excecao=tid in excecoes,
        ):
            nome = nome_da_tecnologia(t.produto, t.versao, t.fabricante)
            raise Conflito(
                f"{nome} está proibida pela Arquitetura para ativo novo. "
                "Peça uma exceção antes de ligar."
            )
    # A sugestão da varredura não é confirmada: tirá-la ou mantê-la na lista não muda o selo.
    sugeridas = {tid for tid, x in atuais.items() if x.origem == "varredura"}
    if set(atuais) - sugeridas != desejadas - sugeridas:
        quebrar_selo(sessao, a.id, ["Tecnologias de base alteradas"], autor.id)
        quebrar_selo_dos_dependentes(sessao, a, autor.id)
    for tid, x in atuais.items():
        if tid not in desejadas:
            if x.origem == "varredura":
                # Tirar a sugestão pelo editor é descartá-la: ela não volta na rodada seguinte.
                registrar_descarte(
                    sessao,
                    a.id,
                    ALVO_TECNOLOGIA,
                    sessao.get(Tecnologia, tid).chave_normalizada,
                    x.varredura_fonte,
                    autor.id,
                )
            sessao.delete(x)
    sessao.add_all(
        AtivoTecnologia(ativo_id=a.id, tecnologia_id=tid, origem="pessoa", ligada_por=autor.id)
        for tid in desejadas - set(atuais)
    )
    carimbar(a)
    sessao.flush()
    return montar_ficha(sessao, a, autor)


def aceitar_excecao(
    sessao: Session,
    id: UUID,
    dados: ExcecaoEntrada,
    autor: UsuarioAtual,
    relogio: Relogio = _SISTEMA,
) -> Ficha:
    """Vale também antes da ligação: é ela que libera ligar uma tecnologia proibida."""
    a = buscar_ativo(sessao, id, trava=True)
    exigir_aceitar_excecao(autor, alvo_da_edicao(sessao, a).torre_id)
    # Sem trava na tecnologia: travá-la depois do ativo poria a decisão de radar na fila de
    # quem segura o ativo (`test_catalogo_em_paralelo`). Uma exclusão confirmada no meio deixa,
    # no máximo, uma exceção sem efeito numa tecnologia que nenhum ativo usa.
    t = consultar_catalogo.buscar(sessao, dados.tecnologia_id)
    if not t.ativa:
        raise Conflito(TECNOLOGIA_EXCLUIDA)
    if len(dados.justificativa.strip()) < JUSTIFICATIVA_MINIMA:
        raise RegraViolada("Explique a exceção, com ao menos 10 caracteres.")
    if dados.valida_ate < relogio.hoje():
        raise RegraViolada("A exceção precisa valer até hoje ou uma data futura.")
    if t.id in consultar_catalogo.excecoes_validas(sessao, a.id, relogio):
        raise Conflito("Já existe uma exceção válida para esta tecnologia neste ativo.")
    marcar_autor_na_sessao(sessao, autor.id)
    sessao.add(
        ExcecaoDeTecnologia(
            ativo_id=a.id,
            tecnologia_id=t.id,
            valida_ate=dados.valida_ate,
            justificativa=dados.justificativa.strip(),
            aceita_por=autor.id,
        )
    )
    nome = nome_da_tecnologia(t.produto, t.versao, t.fabricante)
    sessao.add(
        AtivoEvento(
            ativo_id=a.id,
            tipo="excecao",
            texto=f"Exceção de {nome} aceita por {autor.nome} até {dados.valida_ate:%d/%m/%Y}",
            por=autor.id,
        )
    )
    sessao.flush()
    return montar_ficha(sessao, a, autor)


def revogar_excecao(sessao: Session, id: UUID, eid: UUID, autor: UsuarioAtual) -> Ficha:
    a = buscar_ativo(sessao, id, trava=True)
    exigir_aceitar_excecao(autor, alvo_da_edicao(sessao, a).torre_id)
    e = sessao.get(ExcecaoDeTecnologia, eid)
    if e is None or e.ativo_id != a.id or e.revogada_em is not None:
        raise NaoEncontrado("Registro não encontrado.")
    marcar_autor_na_sessao(sessao, autor.id)
    e.revogada_em = datetime.now(UTC)
    t = consultar_catalogo.buscar(sessao, e.tecnologia_id)
    nome = nome_da_tecnologia(t.produto, t.versao, t.fabricante)
    sessao.add(
        AtivoEvento(
            ativo_id=a.id,
            tipo="excecao",
            texto=f"Exceção de {nome} revogada por {autor.nome}",
            por=autor.id,
        )
    )
    sessao.flush()
    return montar_ficha(sessao, a, autor)
