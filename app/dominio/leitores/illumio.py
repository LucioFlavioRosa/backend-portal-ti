"""Leitor do TrafficData do Illumio (varreduras brutas, etapa 4). Regra pura, sem banco.

Do arquivo só se leem as aplicações de origem e destino, o ambiente, a porta, o protocolo, os
fluxos, o volume e a primeira e a última detecção. IP, nome, host, usuário, processo, FQDN, contas
e tenants nunca saem daqui: `ler_linha` devolve só o `Fluxo`, e a linha bruta morre com ela.
"""

from __future__ import annotations

import csv
import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from app.dominio.erros import RegraViolada
from app.dominio.importacao_da_varredura import motivo_de_contato

FONTE = "illumio"
SEPARADOR = ","
ORIGEM = "Source Application"
DESTINO = "Destination Application"
PORTA = "Port"
PROTOCOLO = "Protocol"
FLUXOS = "Num Flows"
PRIMEIRA = "First Detected"
ULTIMA = "Last Detected"
BYTES_ENTRADA = "Bytes In"
BYTES_SAIDA = "Bytes Out"
#: As colunas que reconhecem o TrafficData. As demais (ambiente, volume) podem faltar.
MARCA = frozenset({ORIGEM, DESTINO, PORTA, PROTOCOLO, FLUXOS, PRIMEIRA, ULTIMA})
#: O mesmo teto do formato do identificador `illumio_rotulo_app` (migration 0030).
TAMANHO_DO_ROTULO = 255
#: O uso em 90 dias conta a partir da data da coleta, inclusive o 90º dia antes dela.
DIAS_DO_USO = 90
#: Portas citadas pelo nome na evidência; as outras viram "e mais N portas".
PORTAS_NA_EVIDENCIA = 3
#: Teto de memória por par de aplicações: as portas acima disso somam só nos fluxos.
PORTAS_POR_PAR = 200
_PROTOCOLO_POR_NUMERO = {"1": "ICMP", "6": "TCP", "17": "UDP", "58": "ICMPV6"}
_PROTOCOLO = re.compile(r"[A-Z0-9-]{1,12}")
_DATA_AMERICANA = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{4})\b")
_DATA_NO_NOME = re.compile(r"(?<!\d)(\d{1,2})_(\d{1,2})_(\d{4})(?!\d)")

SALVO_PELO_EXCEL = (
    "Este TrafficData do Illumio foi aberto e salvo de novo no Excel: cada linha ficou entre "
    "aspas, com vírgulas sobrando no fim, e as colunas não se separam. Exporte de novo pelo "
    "Illumio (Explorer → Exportar → CSV) e suba o arquivo como veio, sem abrir no Excel."
)
NAO_E_TRAFFICDATA = (
    "Não reconheci o TrafficData do Illumio: faltam as colunas Source Application, Destination "
    "Application, Port, Protocol, Num Flows, First Detected e Last Detected. Exporte de novo pelo "
    "Illumio (Explorer → Exportar → CSV), sem mudar o cabeçalho."
)


def reconhece(colunas: list[str]) -> bool:
    """Diz se o cabeçalho é o do TrafficData do Illumio (reconhecer, identificar, detectar)."""
    return MARCA <= {c.strip().lstrip("﻿") for c in colunas}


def conferir_cabecalho(primeira_linha: str) -> list[str]:
    """Confere a primeira linha do TrafficData e devolve as colunas (validar cabeçalho, formato).

    Raises:
        RegraViolada: o arquivo foi salvo de novo pelo Excel, ou não é o TrafficData.
    """
    try:
        colunas = next(csv.reader([primeira_linha.lstrip("﻿")]), [])
    except csv.Error:
        colunas = []
    colunas = [c.strip() for c in colunas]
    if reconhece(colunas):
        return colunas
    # O Excel junta a linha toda numa célula entre aspas e completa com vírgulas vazias.
    if colunas and SEPARADOR in colunas[0] and reconhece(colunas[0].split(SEPARADOR)):
        raise RegraViolada(SALVO_PELO_EXCEL)
    raise RegraViolada(NAO_E_TRAFFICDATA)


@dataclass(frozen=True)
class Fluxo:
    """O que uma linha do TrafficData diz, sem nenhum dado de pessoa ou de rede.

    `origem`/`destino` nulos: a ponta não tem rótulo de aplicação (lista de IPs, máquina sem
    rótulo). `porta`/`protocolo`/datas nulos: o arquivo não trouxe ou o valor não se reconhece.
    """

    origem: str | None
    destino: str | None
    porta: int | None
    protocolo: str | None
    fluxos: int
    bytes: int
    primeira: date | None
    ultima: date | None
    data_reconhecida: bool = True


def _rotulo(valor: str | None, ponta: str) -> str | None:
    texto = " ".join((valor or "").split())
    if not texto:
        return None
    if len(texto) > TAMANHO_DO_ROTULO:
        raise RegraViolada(
            f"A aplicação de {ponta} passa de {TAMANHO_DO_ROTULO} caracteres: a linha não foi lida."
        )
    if motivo_de_contato(texto):
        raise RegraViolada(
            f"A aplicação de {ponta} traz um e-mail ou endereço IP: a linha não foi lida."
        )
    return texto


def _inteiro(valor: str | None) -> int | None:
    texto = (valor or "").strip().replace(",", "")
    if not texto:
        return None
    try:
        numero = int(float(texto))
    except (ValueError, OverflowError):
        return None
    return numero if numero >= 0 else None


def _porta(valor: str | None) -> int | None:
    numero = _inteiro(valor)
    return numero if numero is not None and numero <= 65535 else None


def _protocolo(valor: str | None) -> str | None:
    texto = (valor or "").strip().upper()
    texto = _PROTOCOLO_POR_NUMERO.get(texto, texto)
    return texto if _PROTOCOLO.fullmatch(texto) else None


def _data(valor: str | None) -> date | None:
    """ISO 8601 (o que a API do Illumio exporta) ou mês/dia/ano (a tela em inglês)."""
    texto = (valor or "").strip()
    if not texto:
        return None
    try:
        return datetime.fromisoformat(texto).date()
    except ValueError:
        pass
    if m := _DATA_AMERICANA.match(texto):
        mes, dia, ano = (int(x) for x in m.groups())
        try:
            return date(ano, mes, dia)
        except ValueError:
            return None
    return None


def ler_linha(campos: Mapping[str, str | None]) -> Fluxo:
    """Extrai de uma linha do TrafficData só o fluxo entre aplicações (ler, interpretar, parsear).

    Args:
        campos: a linha pelo nome da coluna do cabeçalho.
    Returns:
        O fluxo, sem IP, host, nome, usuário nem processo.
    Raises:
        RegraViolada: a linha é rejeitada (fluxos sem número, aplicação com e-mail ou IP, rótulo
            longo demais). A mensagem nunca traz o valor da linha.
    """
    fluxos = _inteiro(campos.get(FLUXOS))
    if fluxos is None:
        raise RegraViolada("Num Flows não é um número inteiro: a linha não foi lida.")
    brutas = (campos.get(PRIMEIRA), campos.get(ULTIMA))
    primeira, ultima = (_data(x) for x in brutas)
    reconhecida = all(
        d is not None or not (b or "").strip()
        for d, b in zip((primeira, ultima), brutas, strict=True)
    )
    return Fluxo(
        origem=_rotulo(campos.get(ORIGEM), "origem"),
        destino=_rotulo(campos.get(DESTINO), "destino"),
        porta=_porta(campos.get(PORTA)),
        protocolo=_protocolo(campos.get(PROTOCOLO)),
        fluxos=fluxos,
        bytes=(_inteiro(campos.get(BYTES_ENTRADA)) or 0) + (_inteiro(campos.get(BYTES_SAIDA)) or 0),
        primeira=primeira,
        ultima=ultima,
        data_reconhecida=reconhecida,
    )


def _menor(a: date | None, b: date | None) -> date | None:
    return min((x for x in (a, b) if x is not None), default=None)


def _maior(a: date | None, b: date | None) -> date | None:
    return max((x for x in (a, b) if x is not None), default=None)


@dataclass
class EstatisticaDoPar:
    """O tráfego somado entre duas aplicações, ou entre dois ativos (fluxos, volume, período)."""

    fluxos: int = 0
    bytes: int = 0
    primeira: date | None = None
    ultima: date | None = None
    #: (porta, protocolo) → fluxos.
    portas: Counter = field(default_factory=Counter)

    def _porta(self, chave: tuple[int | None, str | None], fluxos: int) -> None:
        if chave in self.portas or len(self.portas) < PORTAS_POR_PAR:
            self.portas[chave] += fluxos

    def somar(self, f: Fluxo) -> None:
        """Soma uma linha do TrafficData ao par."""
        self.fluxos += f.fluxos
        self.bytes += f.bytes
        self.primeira = _menor(self.primeira, f.primeira or f.ultima)
        self.ultima = _maior(self.ultima, f.ultima or f.primeira)
        if f.porta is not None or f.protocolo is not None:
            self._porta((f.porta, f.protocolo), f.fluxos)

    def juntar(self, outra: EstatisticaDoPar) -> None:
        """Junta o tráfego de outro par (dois rótulos que casam com os mesmos dois ativos)."""
        self.fluxos += outra.fluxos
        self.bytes += outra.bytes
        self.primeira = _menor(self.primeira, outra.primeira)
        self.ultima = _maior(self.ultima, outra.ultima)
        for chave, fluxos in outra.portas.items():
            self._porta(chave, fluxos)


@dataclass
class TrafegoDaAplicacao:
    """O tráfego de uma aplicação, de origem ou de destino: base do uso em 90 dias."""

    fluxos: int = 0
    ultima: date | None = None

    def somar(self, fluxos: int, ultima: date | None) -> None:
        self.fluxos += fluxos
        self.ultima = _maior(self.ultima, ultima)


@dataclass
class Trafego:
    """O TrafficData somado por par de aplicações e por aplicação (agregar, consolidar, somar).

    A memória cresce com as aplicações distintas, não com as linhas: o arquivo inteiro passa
    por aqui uma linha por vez.
    """

    pares: dict[tuple[str, str], EstatisticaDoPar] = field(default_factory=dict)
    aplicacoes: dict[str, TrafegoDaAplicacao] = field(default_factory=dict)
    linhas: int = 0
    #: Linhas em que ao menos uma ponta não tem aplicação: não viram ligação.
    sem_aplicacao: int = 0
    #: Linhas de uma aplicação com ela mesma: só contam no uso.
    mesma_aplicacao: int = 0
    datas_nao_reconhecidas: int = 0

    def somar(self, f: Fluxo) -> None:
        """Soma uma linha já lida por `ler_linha`."""
        self.linhas += 1
        if not f.data_reconhecida:
            self.datas_nao_reconhecidas += 1
        ultima = f.ultima or f.primeira
        for app in {f.origem, f.destino} - {None}:
            self.aplicacoes.setdefault(app, TrafegoDaAplicacao()).somar(f.fluxos, ultima)
        if f.origem is None or f.destino is None:
            self.sem_aplicacao += 1
        elif f.origem == f.destino:
            self.mesma_aplicacao += 1
        else:
            self.pares.setdefault((f.origem, f.destino), EstatisticaDoPar()).somar(f)


def _milhar(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def _contagem(n: int) -> str:
    """Acima de 1 milhão abrevia: com ponto de milhar, `1.100.200.250` seria lido como IP."""
    if n < 1_000_000:
        return _milhar(n)
    inteiro, decimal = divmod(round(n / 100_000), 10)
    return f"{_milhar(inteiro)},{decimal} mi"


def _volume(n: int) -> str:
    valor, unidade = float(n), "B"
    for proxima in ("KB", "MB", "GB", "TB"):
        if valor < 1024:
            break
        valor, unidade = valor / 1024, proxima
    if unidade == "B":
        return f"{n} B"
    return f"{valor:.1f}".replace(".", ",") + f" {unidade}"


def _porta_no_texto(porta: int | None, protocolo: str | None) -> str:
    return "/".join(str(x) for x in (porta, protocolo) if x is not None)


def evidencia(e: EstatisticaDoPar) -> str:
    """Resume o tráfego para a evidência da ligação (portas, fluxos, volume e período).

    Returns:
        Até 200 caracteres, sem IP, host nem usuário, por exemplo
        "443/TCP, 1433/TCP; 1.237 fluxos; 12,3 MB; 01/10/2026 a 09/12/2026".
    """
    partes = []
    if e.portas:
        # Mais fluxos primeiro; empate pela porta, para o texto não mudar entre importações.
        ordem = sorted(e.portas.items(), key=lambda x: (-x[1], x[0][0] or 0, x[0][1] or ""))
        nomes = [_porta_no_texto(*chave) for chave, _ in ordem[:PORTAS_NA_EVIDENCIA]]
        texto = ", ".join(nomes)
        if (resto := len(ordem) - PORTAS_NA_EVIDENCIA) > 0:
            texto += f" e mais {resto} porta{'s' if resto > 1 else ''}"
        partes.append(texto)
    partes.append(f"{_contagem(e.fluxos)} fluxo{'s' if e.fluxos != 1 else ''}")
    if e.bytes:
        partes.append(_volume(e.bytes))
    if e.primeira and e.ultima:
        partes.append(f"{e.primeira:%d/%m/%Y} a {e.ultima:%d/%m/%Y}")
    elif e.ultima:
        partes.append(f"até {e.ultima:%d/%m/%Y}")
    return "; ".join(partes)


def com_atividade_90d(ultima: date | None, coletado_em: date) -> bool | None:
    """Diz se a aplicação teve tráfego nos 90 dias antes da coleta (uso, atividade, sim/não).

    Returns:
        Nulo sem data de detecção: a linha não prova nem uso nem falta de uso.
    """
    if ultima is None:
        return None
    return ultima >= coletado_em - timedelta(days=DIAS_DO_USO)


def coletado_em_pelo_nome(nome: str) -> date | None:
    """Lê a data da coleta no nome do arquivo exportado (`TrafficData 12_10_2026, …`, mês_dia_ano).

    Returns:
        Nulo se o nome não traz uma data válida: a tela pergunta, não se inventa.
    """
    if not (m := _DATA_NO_NOME.search(nome or "")):
        return None
    mes, dia, ano = (int(x) for x in m.groups())
    try:
        return date(ano, mes, dia)
    except ValueError:
        return None
