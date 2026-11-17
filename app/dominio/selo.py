"""§12: o selo de qualidade. O estado é calculado na leitura; a quebra é fato gravado."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime

from app.dominio.relogio import somar_meses

NUNCA = "nunca"
APROVADO = "aprovado"
VERIFICAR = "verificar"
GERIDOS_FORA_DA_TI = frozenset({"fornecedor", "isolada"})
RESPONSAVEL_TECNICO = "responsável técnico"
RESPONSAVEL_DE_NEGOCIO = "responsável de negócio"
CONTINGENCIA = "plataforma"
SITUACAO_FINAL = "desativado"


@dataclass(frozen=True)
class Quebra:
    motivo: str
    ocorrida_em: datetime


@dataclass(frozen=True)
class FatoDatado:
    """Uma tecnologia e a data em que venceu: o suporte dela ou a exceção."""

    nome: str
    em: date


@dataclass(frozen=True)
class EstadoDoSelo:
    estado: str
    motivos: tuple[str, ...] = ()
    vence_em: date | None = None
    dias_para_vencer: int | None = None


def papel_do_aprovador(gestao: str | None) -> str:
    return RESPONSAVEL_DE_NEGOCIO if gestao in GERIDOS_FORA_DA_TI else RESPONSAVEL_TECNICO


def bloqueio(
    *,
    situacao: str,
    na_fila: bool,
    reclassificacao_pendente: bool,
    divergencias_abertas: int,
    pendentes: int = 0,
) -> str | None:
    if situacao == SITUACAO_FINAL:
        return "Sistema descontinuado: não recebe selo."
    if na_fila:
        return (
            "A classificação ainda está na fila da Peers: conclua a classificação antes de aprovar."
        )
    if reclassificacao_pendente:
        return "Há um pedido de reclassificação aguardando a Arquitetura: aprove depois da decisão."
    if divergencias_abertas:
        return "Resolva as divergências antes de aprovar."
    # Refinamento de campos, §6.4: campo aplicável em falta, obrigatória sem resposta ou Não sei.
    if pendentes:
        return (
            "Responda as perguntas obrigatórias desta ficha antes de aprovar "
            f"({pendentes} pendentes)."
        )
    return None


def _br(d: date) -> str:
    return f"{d:%d/%m/%Y}"


def avaliar(
    aprovado_em: datetime | None,
    meses: int,
    hoje: date,
    *,
    quebras: Sequence[Quebra] = (),
    titulos_das_divergencias: Sequence[str] = (),
    excecoes_vencidas: Sequence[FatoDatado] = (),
    sem_suporte: Sequence[FatoDatado] = (),
) -> EstadoDoSelo:
    """Só conta o que veio depois da aprovação: uma nova aprovação zera as anteriores."""
    if aprovado_em is None:
        return EstadoDoSelo(NUNCA)
    # Em UTC, como `hoje`: a conexão pode devolver a hora em outro fuso.
    dia = aprovado_em.astimezone(UTC).date()
    motivos = [q.motivo for q in quebras if q.ocorrida_em > aprovado_em]
    if titulos_das_divergencias:
        motivos.append(
            f"Divergência entre fontes em aberto: {'; '.join(titulos_das_divergencias)}"
        )
    vence = somar_meses(dia, meses)
    if vence < hoje:
        motivos.append(f"Prazo de renovação vencido em {_br(vence)}")
    motivos += [
        f"Exceção de {e.nome} venceu em {_br(e.em)}"
        for e in excecoes_vencidas
        if dia < e.em < hoje
    ]
    motivos += [
        f"{t.nome} ficou sem suporte do fabricante em {_br(t.em)}"
        for t in sem_suporte
        if t.em > dia
    ]
    return EstadoDoSelo(
        VERIFICAR if motivos else APROVADO, tuple(motivos), vence, (vence - hoje).days
    )
