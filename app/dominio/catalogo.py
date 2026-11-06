"""O catálogo de tecnologias (§11 das regras). Sem banco; a data de hoje vem de fora."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from app.dominio.erros import RegraViolada
from app.dominio.nome_do_ativo import nome_normalizado

JANELA_DO_PROXIMO = timedelta(days=365)
MESES_DO_ESTENDIDO_PERTO = 24
FONTE_DA_PROPOSTA = "Proposta Peers"
SEM_SUPORTE = frozenset({"sem", "estendido"})
_GRAVIDADE = {"suportado": 0, "desconhecida": 1, "proximo": 2, "estendido": 3, "sem": 4}
_GRAVIDADE_DO_RADAR = {"adotar": 0, "manter": 1, "evitar": 2, "proibido": 3}
HERDA_DO_PRINCIPAL = "modulo"


@dataclass(frozen=True)
class TecnologiaDoAtivo:
    situacao: str
    com_excecao: bool = False
    radar: str | None = None


@dataclass(frozen=True)
class RegraDeTecnologia:
    aplica: bool
    motivo: str


def chave_normalizada(produto: str, versao: str) -> str:
    """O separador impede que "a b" + "c" e "a" + "b c" virem a mesma versão."""
    return f"{nome_normalizado(produto)}|{nome_normalizado(versao)}"


def nome_da_tecnologia(produto: str, versao: str, fabricante: str | None) -> str:
    nome = f"{produto.strip()} {versao.strip()}"
    return f"{nome} ({fabricante.strip()})" if fabricante and fabricante.strip() else nome


def conferir_cadastro(
    *,
    produto: str,
    versao: str,
    fonte: str,
    padrao: date | None,
    estendido: date | None,
) -> None:
    if not produto.strip() or not versao.strip():
        raise RegraViolada("Informe produto e versão.")
    if not fonte.strip():
        raise RegraViolada("Informe a fonte da data (página do fabricante ou contrato).")
    conferir_datas(padrao, estendido)


def conferir_datas(padrao: date | None, estendido: date | None) -> None:
    if padrao and estendido and estendido < padrao:
        raise RegraViolada("O suporte estendido não pode terminar antes do padrão.")


def situacao_de_suporte(padrao: date | None, estendido: date | None, hoje: date) -> str:
    if padrao is None:
        return "desconhecida"
    if padrao > hoje + JANELA_DO_PROXIMO:
        return "suportado"
    if padrao > hoje:
        return "proximo"
    if estendido and estendido > hoje:
        return "estendido"
    return "sem"


def _so_em_saas(hospedagens: Sequence[str]) -> bool:
    return bool(hospedagens) and all(h == "saas" for h in hospedagens)


def regra_de_tecnologia(natureza: str | None, hospedagens: Sequence[str]) -> RegraDeTecnologia:
    """Decisão P13: extensão feita pela Aegea informa tecnologias, ao contrário do protótipo."""
    if natureza == HERDA_DO_PRINCIPAL:
        return RegraDeTecnologia(False, "Módulo: usa a tecnologia de base do sistema principal.")
    if _so_em_saas(hospedagens):
        return RegraDeTecnologia(
            False,
            "SaaS: o fornecedor mantém a tecnologia; o suporte vale enquanto o contrato "
            "estiver vigente.",
        )
    if natureza == "extensao":
        return RegraDeTecnologia(True, "Extensão: a versão dela tem fim de suporte próprio.")
    if "confirmar" in hospedagens:
        return RegraDeTecnologia(
            True, "Onde roda ainda não foi confirmado: a pergunta vale até alguém marcar SaaS."
        )
    return RegraDeTecnologia(
        True, "Instalado na Aegea: banco, sistema operacional e versão têm data de fim de suporte."
    )


def situacao_do_ativo(
    natureza: str | None, hospedagens: Sequence[str], tecnologias: Sequence[TecnologiaDoAtivo]
) -> str:
    if not regra_de_tecnologia(natureza, hospedagens).aplica:
        return "na"
    if not tecnologias:
        return "sem-dado"
    contam = [t for t in tecnologias if not t.com_excecao]
    pior = max((t.situacao for t in contam), key=_GRAVIDADE.__getitem__, default=None)
    if len(contam) < len(tecnologias) and pior not in SEM_SUPORTE:
        return "excecao"
    return pior or "excecao"


def pior_radar(
    natureza: str | None, hospedagens: Sequence[str], tecnologias: Sequence[TecnologiaDoAtivo]
) -> str | None:
    if not regra_de_tecnologia(natureza, hospedagens).aplica:
        return None
    radares = [t.radar for t in tecnologias if t.radar and not t.com_excecao]
    return max(radares, key=_GRAVIDADE_DO_RADAR.__getitem__, default=None)


def _daqui_a_meses(hoje: date, meses: int) -> date:
    ano = hoje.year + (hoje.month - 1 + meses) // 12
    mes = (hoje.month - 1 + meses) % 12 + 1
    try:
        return hoje.replace(year=ano, month=mes)
    except ValueError:
        return hoje.replace(year=ano, month=mes, day=28)


def proposta_de_radar(
    padrao: date | None,
    estendido: date | None,
    hoje: date,
    *,
    irmas: Iterable[date] = (),
) -> str | None:
    """`radarProp`. `irmas`: fim do padrão das outras versões suportadas do mesmo produto."""
    situacao = situacao_de_suporte(padrao, estendido, hoje)
    if situacao == "sem":
        return "proibido"
    if situacao == "estendido":
        perto = estendido <= _daqui_a_meses(hoje, MESES_DO_ESTENDIDO_PERTO)
        return "evitar" if perto else "manter"
    if situacao == "proximo":
        return "manter"
    if situacao != "suportado":
        return None
    return "adotar" if all(i <= padrao for i in irmas) else "manter"


def proibido_bloqueia(
    radar: str | None,
    decidido_em: datetime | None,
    ativo_registrado_em: datetime,
    *,
    com_excecao: bool,
) -> bool:
    """§11.3. Proposta não é decisão: só o radar decidido pela Arquitetura barra."""
    if radar != "proibido" or decidido_em is None or com_excecao:
        return False
    return ativo_registrado_em > decidido_em
