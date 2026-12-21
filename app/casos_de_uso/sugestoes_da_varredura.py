"""Sugestões da varredura (varreduras na plataforma, V2): gravar, confirmar e descartar.

`sugerir_*` é o caminho do importador (V4): nunca grava `declarada`, nunca sobrescreve o que uma
pessoa disse (a sugestão diferente vai para `sugestao_em_conflito` e abre a divergência), respeita
o que foi descartado e deixa a coleta mais nova valer. Não quebra o selo, não gera derivado nem
ligação: nada confirmado mudou. Muda a `versao` do ativo, para a confirmação de uma ficha lida
antes da troca dar 409.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import (
    Ativo,
    AtivoEvento,
    AtivoHospedagem,
    AtivoTecnologia,
    Dependencia,
    Resposta,
    SugestaoDescartada,
    SugestaoEmConflito,
    Tecnologia,
)
from app.banco.tabelas_vocabulario import Hospedagem
from app.casos_de_uso.edicao_de_ativo import carimbar
from app.casos_de_uso.ler_ficha import catalogo_de_perguntas, contexto_lido, fonte_dos_derivados
from app.dominio.derivados import reaproveitar
from app.dominio.erros import RegraViolada
from app.dominio.perguntas import motivo_da_dispensa, natureza_casa, resolver
from app.dominio.respostas import NAO_SEI, valor_da_resposta
from app.dominio.varredura import (
    ORIGEM,
    Atual,
    Resultado,
    Sugestao,
    decidir,
    normalizar,
)

ALVO_HOSPEDAGEM = "hospedagem"
ALVO_TECNOLOGIA = "tecnologia"
ALVO_DEPENDENCIA = "dependencia"
#: d1 dados, d2 infraestrutura, d3 o que para junto: a fonte da dependência confirmada.
FONTE_DA_FICHA_POR_TIPO = {"dados": "ficha:d1", "infra": "ficha:d2", "para": "ficha:d3"}


def alvo_da_resposta(pergunta_id: str) -> str:
    return f"resposta:{pergunta_id}"


def foi_descartada(sessao: Session, ativo_id: UUID, alvo: str, valor: str) -> bool:
    """Diz se uma pessoa já descartou esta sugestão neste ativo (descarte, recusa, não volta)."""
    return sessao.get(SugestaoDescartada, (ativo_id, alvo, normalizar(valor))) is not None


#: Os resultados em que a sugestão é gravada; os outros só são devolvidos.
_GRAVA = (Resultado.SUGERIDA, Resultado.SUBSTITUIU)


def _decidir(
    sessao: Session, ativo_id: UUID, alvo: str, atual: Atual | None, s: Sugestao, valor: str
) -> Resultado:
    """Decide a sugestão contra o que o ativo tem (descarte, divergência, mais nova vence).

    A divergência já sai guardada como conflito; quem chama grava só em `_GRAVA`.
    """
    resultado = decidir(atual, s, descartada=foi_descartada(sessao, ativo_id, alvo, valor))
    if resultado is Resultado.DIVERGENCIA:
        return _guardar_conflito(sessao, ativo_id, alvo, s)
    return resultado


def _guardar_conflito(sessao: Session, ativo_id: UUID, alvo: str, s: Sugestao) -> Resultado:
    """Uma por alvo: só a coleta mais nova substitui; empate fica, senão a rodada alterna (P66)."""
    atual = sessao.get(SugestaoEmConflito, (ativo_id, alvo))
    if atual is None:
        sessao.add(
            SugestaoEmConflito(
                ativo_id=ativo_id,
                alvo=alvo,
                valor=s.valor,
                fonte=s.fonte,
                coletado_em=s.em,
                evidencia=s.evidencia,
            )
        )
    elif s.em > atual.coletado_em:
        atual.valor, atual.fonte, atual.coletado_em = s.valor, s.fonte, s.em
        atual.evidencia = s.evidencia
    return Resultado.DIVERGENCIA


def registrar_descarte(
    sessao: Session, ativo_id: UUID, alvo: str, valor: str, fonte: str | None, autor_id: UUID
) -> None:
    if sessao.get(SugestaoDescartada, (ativo_id, alvo, normalizar(valor))) is None:
        sessao.add(
            SugestaoDescartada(
                ativo_id=ativo_id,
                alvo=alvo,
                valor_normalizado=normalizar(valor),
                fonte=fonte or "",
                descartada_por=autor_id,
            )
        )


# -- resposta --------------------------------------------------------------------------------


def valor_da_sugestao(sessao: Session, a: Ativo, pergunta_id: str, valor: str) -> str:
    """As mesmas regras do PUT de respostas: a pergunta vale para o ativo e o valor é aceito."""
    p = next((x for x in catalogo_de_perguntas(sessao) if x.id == pergunta_id), None)
    if p is None or p.destino == "retirada":
        raise RegraViolada(f"A pergunta {pergunta_id} não existe ou foi retirada da ficha.")
    ctx = contexto_lido(sessao, a)
    if not natureza_casa(p, ctx) or motivo_da_dispensa(p, ctx) is not None:
        raise RegraViolada(f"A pergunta {pergunta_id} não vale para este ativo.")
    # As opções que o PUT aceita: o `reaproveitar` tira as que a triagem já descarta.
    resolvida = reaproveitar(resolver(p, ctx), fonte_dos_derivados(sessao, a))
    gravavel = valor_da_resposta(resolvida, valor, nao_sei=False)
    if not gravavel:
        raise RegraViolada("A sugestão veio sem valor.")
    return gravavel


def sugerir_resposta(
    sessao: Session, a: Ativo, pergunta_id: str, valor: str, s: Sugestao
) -> Resultado:
    valor = valor_da_sugestao(sessao, a, pergunta_id, valor)
    s = Sugestao(valor=valor, fonte=s.fonte, em=s.em, evidencia=s.evidencia)
    alvo = alvo_da_resposta(pergunta_id)
    r = sessao.get(Resposta, (a.id, pergunta_id))
    atual = (
        Atual(
            # "Não sei" é resposta de uma pessoa: a varredura não o sobrescreve, diverge.
            valor=NAO_SEI if r.nao_sei else r.valor,
            origem=r.origem,
            fonte=r.varredura_fonte,
            em=r.varredura_em,
        )
        if r
        else None
    )
    resultado = _decidir(sessao, a.id, alvo, atual, s, valor)
    if resultado not in _GRAVA:
        return resultado
    if r is None:
        sessao.add(
            Resposta(
                ativo_id=a.id,
                pergunta_id=pergunta_id,
                valor=valor,
                origem=ORIGEM,
                versao=1,
                varredura_fonte=s.fonte,
                varredura_em=s.em,
                varredura_evidencia=s.evidencia,
            )
        )
    else:
        r.valor, r.nao_sei, r.complemento = valor, False, None
        r.origem, r.derivada_de, r.respondida_por = ORIGEM, None, None
        r.varredura_fonte, r.varredura_em, r.varredura_evidencia = s.fonte, s.em, s.evidencia
        r.respondida_em = datetime.now(UTC)
        r.versao += 1
    carimbar(a)
    sessao.flush()
    return resultado


# -- onde roda -------------------------------------------------------------------------------


def _hospedagens(sessao: Session, a: Ativo) -> list[str]:
    return sorted(
        sessao.scalars(select(AtivoHospedagem.hospedagem).where(AtivoHospedagem.ativo_id == a.id))
    )


def sugerir_hospedagem(sessao: Session, a: Ativo, codigos: list[str], s: Sugestao) -> Resultado:
    desejadas = sorted({c.strip() for c in codigos if c.strip()})
    conhecidas = set(
        sessao.scalars(select(Hospedagem.codigo).where(Hospedagem.codigo.in_(desejadas)))
    )
    if not desejadas or "confirmar" in desejadas or conhecidas != set(desejadas):
        raise RegraViolada(
            "Informe onde ele roda com um código da lista: saas, azure, onprem ou ot."
        )
    valor = "|".join(desejadas)
    s = Sugestao(valor=valor, fonte=s.fonte, em=s.em, evidencia=s.evidencia)
    atuais = _hospedagens(sessao, a)
    sem_resposta = not atuais or atuais == ["confirmar"]
    if a.hospedagem_confirmada and not sem_resposta:
        atual = Atual(valor="|".join(atuais), origem="declarada")
    elif a.hospedagem_varredura_fonte and not sem_resposta:
        atual = Atual(
            valor="|".join(atuais),
            origem=ORIGEM,
            fonte=a.hospedagem_varredura_fonte,
            em=a.hospedagem_varredura_em,
        )
    else:
        # A proposta do registro (não confirmada, sem fonte) cede lugar à varredura.
        atual = None
    resultado = _decidir(sessao, a.id, ALVO_HOSPEDAGEM, atual, s, valor)
    if resultado not in _GRAVA:
        return resultado
    for h in sessao.scalars(select(AtivoHospedagem).where(AtivoHospedagem.ativo_id == a.id)):
        sessao.delete(h)
    sessao.flush()
    sessao.add_all(AtivoHospedagem(ativo_id=a.id, hospedagem=h) for h in desejadas)
    a.hospedagem_confirmada = False
    a.hospedagem_varredura_fonte, a.hospedagem_varredura_em = s.fonte, s.em
    carimbar(a)
    sessao.flush()
    return resultado


# -- tecnologia ------------------------------------------------------------------------------


def sugerir_tecnologia(sessao: Session, a: Ativo, t: Tecnologia, s: Sugestao) -> Resultado:
    """Tecnologia a mais não contradiz a ficha: ligada por gente, é igual."""
    if foi_descartada(sessao, a.id, ALVO_TECNOLOGIA, t.chave_normalizada):
        return Resultado.JA_DESCARTADA
    ligada = sessao.get(AtivoTecnologia, (a.id, t.id))
    if ligada is not None and ligada.origem != ORIGEM:
        return Resultado.IGUAL
    if ligada is not None:
        if ligada.varredura_em is not None and s.em <= ligada.varredura_em:
            return Resultado.IGUAL
        ligada.varredura_fonte, ligada.varredura_em = s.fonte, s.em
        carimbar(a)
        sessao.flush()
        return Resultado.SUBSTITUIU
    sessao.add(
        AtivoTecnologia(
            ativo_id=a.id,
            tecnologia_id=t.id,
            origem=ORIGEM,
            varredura_fonte=s.fonte,
            varredura_em=s.em,
        )
    )
    carimbar(a)
    sessao.flush()
    return Resultado.SUGERIDA


# -- dependência -----------------------------------------------------------------------------


@dataclass(frozen=True)
class DependenciaSugerida:
    tipo: str  # dados, infra, para
    origem_id: UUID
    destino_id: UUID | None
    destino_externo: str | None = None
    sentido_externo: str | None = None
    fluxo: str | None = None

    def chave(self) -> str:
        outro = str(self.destino_id) if self.destino_id else f"externo:{self.destino_externo}"
        return normalizar(f"{self.tipo}|{self.origem_id}|{outro}|{self.sentido_externo or ''}")


def _mesma_ligacao(sessao: Session, d: DependenciaSugerida) -> Dependencia | None:
    consulta = select(Dependencia).where(
        Dependencia.tipo == d.tipo,
        Dependencia.origem_id == d.origem_id,
    )
    if d.destino_id is not None:
        consulta = consulta.where(Dependencia.destino_id == d.destino_id)
    else:
        consulta = consulta.where(
            Dependencia.destino_externo == d.destino_externo,
            Dependencia.sentido_externo == d.sentido_externo,
        )
    return sessao.scalars(consulta.order_by(Dependencia.a_confirmar)).first()


def sugerir_dependencia(
    sessao: Session, a: Ativo, d: DependenciaSugerida, s: Sugestao
) -> Resultado:
    """A mesma ligação já declarada é igual; a da varredura entra `a_confirmar`."""
    # O descarte é pela origem da ligação: vale venha de qual ponta vier.
    if foi_descartada(sessao, d.origem_id, ALVO_DEPENDENCIA, d.chave()):
        return Resultado.JA_DESCARTADA
    existente = _mesma_ligacao(sessao, d)
    if existente is not None and not existente.a_confirmar:
        return Resultado.IGUAL
    if existente is not None:
        if existente.varredura_em is not None and s.em <= existente.varredura_em:
            return Resultado.IGUAL
        existente.fonte = f"varredura:{s.fonte}"
        existente.varredura_em, existente.varredura_evidencia = s.em, s.evidencia
        if d.tipo == "dados":
            existente.fluxo = d.fluxo
        carimbar(a)
        sessao.flush()
        return Resultado.SUBSTITUIU
    sessao.add(
        Dependencia(
            origem_id=d.origem_id,
            destino_id=d.destino_id,
            destino_externo=d.destino_externo,
            sentido_externo=d.sentido_externo,
            tipo=d.tipo,
            fluxo=d.fluxo if d.tipo == "dados" else None,
            situacao="ativa",
            fonte=f"varredura:{s.fonte}",
            declarada_no_ativo=a.id,
            a_confirmar=True,
            varredura_em=s.em,
            varredura_evidencia=s.evidencia,
        )
    )
    carimbar(a)
    sessao.flush()
    return Resultado.SUGERIDA


def registrar_evento_da_rodada(
    sessao: Session, a: Ativo, fonte_rotulo: str, em: date, sugestoes: int, divergencias: int
) -> None:
    """V4: um evento por ativo e por rodada."""
    partes = [f"{sugestoes} sugest{'ão' if sugestoes == 1 else 'ões'}"]
    if divergencias:
        partes.append(f"{divergencias} divergência{'' if divergencias == 1 else 's'}")
    sessao.add(
        AtivoEvento(
            ativo_id=a.id,
            tipo="varredura",
            texto=f"Varredura {fonte_rotulo} de {em:%d/%m/%Y}: {', '.join(partes)}",
        )
    )
