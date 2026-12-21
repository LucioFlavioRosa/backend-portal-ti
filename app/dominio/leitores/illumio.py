"""Leitor do TrafficData do Illumio na importação bruta. Regra pura, sem banco.

Do arquivo só se leem as aplicações de origem e destino, a porta, o protocolo, os fluxos, o
volume e a primeira e a última detecção. IP, nome, host, usuário, processo, FQDN, contas e
tenants nunca saem daqui: `ler_linha` devolve só o `Fluxo`, e a linha bruta morre com ela.

Cada linha vira, para a área do resultado da importação: o uso de cada aplicação e, entre duas
aplicações diferentes, a ligação origem → destino. A área soma os números e guarda o maior texto;
por isso a primeira detecção vai invertida (`_primeira_invertida`), para o maior texto ser a data
mais antiga.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from app.dominio.erros import RegraViolada
from app.dominio.importacao_da_varredura import motivo_de_contato
from app.dominio.leitor_de_varredura import (
    REJEITADA,
    Achado,
    Contagem,
    Identificador,
    Ponta,
    Valor,
)

FONTE = "illumio"
#: O tipo do catálogo de cabeçalhos da importação bruta (`arquivo_bruto`).
TIPO = "illumio_trafego"
#: O identificador técnico que casa a aplicação do Illumio com o ativo (migration 0030).
IDENTIFICADOR = "illumio_rotulo_app"
GRUPO_LIGACAO = "ligacao_illumio"
GRUPO_USO = "uso_illumio"
#: A ligação que o Illumio vê é de dados, de quem abre a conexão para quem a recebe.
CHAVE_LIGACAO = "dados"
CHAVE_USO = "uso"
#: Contagens só de relatório.
PONTA_SEM_APLICACAO = "ponta_sem_aplicacao"
MESMA_APLICACAO = "mesma_aplicacao"
DATA_NAO_RECONHECIDA = "data_nao_reconhecida"

ORIGEM = "Source Application"
DESTINO = "Destination Application"
PORTA = "Port"
PROTOCOLO = "Protocol"
FLUXOS = "Num Flows"
PRIMEIRA = "First Detected"
ULTIMA = "Last Detected"
BYTES_ENTRADA = "Bytes In"
BYTES_SAIDA = "Bytes Out"
#: Lidas só para comparar com a aplicação da mesma ponta, nunca guardadas: o rótulo igual ao
#: nome da máquina não é aplicação.
_MAQUINA = {
    ORIGEM: ("Source Name", "Source Hostname"),
    DESTINO: ("Destination Name", "Destination Hostname"),
}
#: O mesmo teto do formato do identificador `illumio_rotulo_app` (migration 0030).
TAMANHO_DO_ROTULO = 255
#: O uso em 90 dias conta a partir da data da coleta, inclusive o 90º dia antes dela.
DIAS_DO_USO = 90
#: Portas citadas pelo nome na evidência; as outras viram "e mais N portas".
PORTAS_NA_EVIDENCIA = 3
_PREFIXO_PORTA = "porta:"
_FLUXOS, _VOLUME, _ULTIMA, _PRIMEIRA = "fluxos", "volume", "ultima", "primeira_invertida"
#: Linhas do uso sem a última detecção: com elas, "sem atividade" não se prova.
_SEM_ULTIMA = "sem_ultima"
#: O teto do `bigint` dos acessos: a soma de muitas linhas não estoura o banco.
MAIOR_ACESSO = 2**63 - 1
#: Só protocolos conhecidos: texto livre na coluna poderia ser um nome de máquina.
_PROTOCOLO_POR_NUMERO = {
    "1": "ICMP",
    "6": "TCP",
    "17": "UDP",
    "47": "GRE",
    "50": "ESP",
    "51": "AH",
    "58": "ICMPV6",
    "132": "SCTP",
}
_PROTOCOLOS = frozenset(_PROTOCOLO_POR_NUMERO.values())
#: As portas de serviço citadas pelo número; as outras viram faixa, para o par ter poucas chaves
#: na área do resultado mesmo quando o Illumio vê uma varredura de portas.
PORTAS_DE_SERVICO = frozenset(
    {
        20,
        21,
        22,
        23,
        25,
        53,
        67,
        68,
        80,
        88,
        110,
        123,
        135,
        137,
        138,
        139,
        143,
        161,
        389,
        443,
        445,
        465,
        514,
        587,
        636,
        993,
        995,
        1433,
        1434,
        1521,
        1883,
        2049,
        3268,
        3269,
        3306,
        3389,
        5432,
        5671,
        5672,
        5985,
        5986,
        6379,
        8000,
        8080,
        8081,
        8443,
        8883,
        9000,
        9042,
        9092,
        9200,
        9300,
        9443,
        10000,
        11211,
        27017,
        50000,
    }
)
_FAIXAS_DE_PORTA = ((1023, "0-1023"), (49151, "1024-49151"), (65535, "49152-65535"))
#: Mês/dia/ano, com a hora opcional da tela em inglês ("12/9/2026, 10:15:00 PM").
_DATA_AMERICANA = re.compile(
    r"(\d{1,2})/(\d{1,2})/(\d{4})(,?\s+\d{1,2}:\d{2}(:\d{2})?(\s*[AP]M)?)?", re.IGNORECASE
)
#: Nome de máquina com domínio (FQDN) ou usuário de domínio (`DOMINIO\usuario`).
_FQDN = re.compile(r"[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
_INVERSAO = 99_999_999


@dataclass(frozen=True)
class Fluxo:
    """Guarda o fluxo de uma linha do TrafficData (conexão, tráfego, comunicação, linha lida).

    Sem nenhum dado de pessoa ou de rede. `origem`/`destino` nulos: a ponta não tem rótulo de
    aplicação (lista de IPs, máquina sem rótulo). `porta`/`protocolo`/datas nulos: o arquivo não
    trouxe ou o valor não se reconhece. `volume` é Bytes In + Bytes Out.
    """

    origem: str | None
    destino: str | None
    porta: int | None
    protocolo: str | None
    fluxos: int
    volume: int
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
    if "\\" in texto or _FQDN.fullmatch(texto):
        raise RegraViolada(
            f"A aplicação de {ponta} parece um nome de máquina ou de usuário: a linha não foi lida."
        )
    return texto


#: Inteiro sem sinal, com ou sem vírgula de milhar. Ponto não é aceito: `1.234` seria mil ou um.
#: Até 18 dígitos: cabe no `bigint` e não chega ao teto de conversão do Python.
_INTEIRO = re.compile(r"\d{1,18}|\d{1,3}(,\d{3}){1,5}")


def _aplicacao(campos: Mapping[str, str | None], coluna: str, ponta: str) -> str | None:
    """O rótulo da ponta, ou nulo quando ele é só o nome da máquina da mesma ponta."""
    rotulo = _rotulo(campos.get(coluna), ponta)
    if rotulo is None:
        return None
    maquinas = {(campos.get(c) or "").strip().lower() for c in _MAQUINA[coluna]}
    curtos = {m.split(".", 1)[0] for m in maquinas}
    return None if rotulo.lower() in (maquinas | curtos) - {""} else rotulo


def _inteiro(valor: str | None) -> int | None:
    texto = (valor or "").strip()
    return int(texto.replace(",", "")) if _INTEIRO.fullmatch(texto) else None


def _porta(valor: str | None) -> int | None:
    numero = _inteiro(valor)
    return numero if numero is not None and numero <= 65535 else None


def _protocolo(valor: str | None) -> str | None:
    texto = (valor or "").strip().upper()
    texto = _PROTOCOLO_POR_NUMERO.get(texto, texto)
    return texto if texto in _PROTOCOLOS else None


def _data(valor: str | None) -> date | None:
    """ISO 8601 (o que a API do Illumio exporta) ou mês/dia/ano (a tela em inglês)."""
    texto = (valor or "").strip()
    if not texto:
        return None
    try:
        return datetime.fromisoformat(texto).date()
    except ValueError:
        pass
    if m := _DATA_AMERICANA.fullmatch(texto):
        mes, dia, ano = (int(x) for x in m.groups()[:3])
        try:
            return date(ano, mes, dia)
        except ValueError:
            return None
    return None


def _periodo(
    campos: Mapping[str, str | None], hoje: date | None
) -> tuple[date | None, date | None, bool]:
    """A primeira e a última detecção, e se as duas se reconhecem (período, datas, validade).

    Ilegível, primeira depois da última, ou depois de amanhã: nenhuma das duas vale, porque a
    outra sozinha poderia dar "sem uso". Vazia é só vazia: a outra segue valendo.
    """
    brutas = (campos.get(PRIMEIRA), campos.get(ULTIMA))
    primeira, ultima = (_data(x) for x in brutas)
    teto = hoje + timedelta(days=1) if hoje else date.max
    reconhecida = (
        all(
            d is not None or not (b or "").strip()
            for d, b in zip((primeira, ultima), brutas, strict=True)
        )
        and not any(d and d > teto for d in (primeira, ultima))
        and not (primeira and ultima and primeira > ultima)
    )
    return (primeira, ultima, True) if reconhecida else (None, None, False)


def ler_linha(campos: Mapping[str, str | None], hoje: date | None = None) -> Fluxo:
    """Extrai de uma linha do TrafficData só o fluxo entre aplicações (ler, interpretar, parsear).

    Args:
        campos: a linha pelo nome da coluna do cabeçalho.
        hoje: o dia da leitura; a data de detecção depois dele (com um dia de folga para o fuso)
            não se reconhece, porque o tráfego ainda não pode ter acontecido.
    Returns:
        O fluxo, sem IP, host, nome, usuário nem processo.
    Raises:
        RegraViolada: a linha é rejeitada (fluxos sem número, aplicação com e-mail ou IP, rótulo
            longo demais). A mensagem nunca traz o valor da linha.
    """
    fluxos = _inteiro(campos.get(FLUXOS))
    if fluxos is None:
        raise RegraViolada(
            "Num Flows não é um número inteiro: a linha não foi lida. Exporte o TrafficData de "
            "novo pelo Illumio, sem abrir no Excel."
        )
    primeira, ultima, reconhecida = _periodo(campos, hoje)
    return Fluxo(
        origem=_aplicacao(campos, ORIGEM, "origem"),
        destino=_aplicacao(campos, DESTINO, "destino"),
        porta=_porta(campos.get(PORTA)),
        protocolo=_protocolo(campos.get(PROTOCOLO)),
        fluxos=fluxos,
        volume=(_inteiro(campos.get(BYTES_ENTRADA)) or 0)
        + (_inteiro(campos.get(BYTES_SAIDA)) or 0),
        # Sem a última detecção não se presume nada: a primeira não diz até quando houve tráfego.
        primeira=primeira,
        ultima=ultima,
        data_reconhecida=reconhecida,
    )


def _primeira_invertida(d: date) -> str:
    """A data como texto de 8 dígitos em que o maior texto é a data mais antiga."""
    return f"{_INVERSAO - int(f'{d:%Y%m%d}'):08d}"


def _desinverter(texto: str) -> date | None:
    try:
        bruto = f"{_INVERSAO - int(texto):08d}"
        return date(int(bruto[:4]), int(bruto[4:6]), int(bruto[6:]))
    except ValueError:
        return None


def _porta_agrupada(porta: int | None) -> str | None:
    if porta is None:
        return None
    if porta in PORTAS_DE_SERVICO:
        return str(porta)
    return next(faixa for teto, faixa in _FAIXAS_DE_PORTA if porta <= teto)


def _porta_no_texto(porta: int | None, protocolo: str | None) -> str:
    return "/".join(x for x in (_porta_agrupada(porta), protocolo) if x is not None)


def dados_da_ligacao(f: Fluxo) -> dict[str, Valor]:
    """Monta o que a linha soma na ligação entre duas aplicações (fluxos, volume, porta, período).

    Returns:
        Números que a área do resultado soma e datas em que ela guarda o maior texto.
    """
    dados: dict[str, Valor] = {_FLUXOS: f.fluxos, _VOLUME: f.volume}
    if porta := _porta_no_texto(f.porta, f.protocolo):
        dados[_PREFIXO_PORTA + porta] = f.fluxos
    if f.ultima is not None:
        dados[_ULTIMA] = f.ultima.isoformat()
    if f.primeira is not None:
        dados[_PRIMEIRA] = _primeira_invertida(f.primeira)
    return dados


def dados_do_uso(f: Fluxo) -> dict[str, Valor]:
    """Monta o que a linha soma no uso de cada aplicação (atividade, fluxos, acessos, detecção).

    Sem a última detecção, a primeira prova tráfego naquela data (vale para o "sim"), e a linha
    conta em `sem_ultima`, que impede o "não".
    """
    vista = f.ultima or f.primeira
    dados: dict[str, Valor] = {_FLUXOS: f.fluxos, _SEM_ULTIMA: int(f.ultima is None)}
    if vista is not None:
        dados[_ULTIMA] = vista.isoformat()
    return dados


def _ponta(aplicacao: str) -> Ponta:
    return Ponta((Identificador(IDENTIFICADOR, aplicacao),), nome=aplicacao)


class LeitorDoIllumio:
    """Lê o TrafficData do Illumio para a importação bruta (tráfego, ligação, uso, fluxos)."""

    tipo = TIPO
    grupos = frozenset({GRUPO_LIGACAO, GRUPO_USO})

    def __init__(self, hoje: Callable[[], date] = date.today) -> None:
        """Guarda de onde vem o dia da leitura (o relógio; nos testes, um dia fixo)."""
        self._hoje = hoje

    def ler(self, linha: Mapping[str, str]) -> Iterable[Achado | Contagem]:
        """Transforma uma linha em achados de uso e de ligação (ler, converter, mapear, contar).

        O uso vai para cada aplicação; a ligação, entre duas aplicações diferentes. Ponta sem
        aplicação e a aplicação com ela mesma não viram ligação: só contagem.
        """
        try:
            f = ler_linha(linha, self._hoje())
        except RegraViolada:
            return [REJEITADA]
        saida: list[Achado | Contagem] = [
            Achado(GRUPO_USO, CHAVE_USO, _ponta(app), dados=dados_do_uso(f))
            for app in dict.fromkeys(x for x in (f.origem, f.destino) if x)
        ]
        if f.origem is None or f.destino is None:
            saida.append(Contagem(PONTA_SEM_APLICACAO))
        elif f.origem == f.destino:
            saida.append(Contagem(MESMA_APLICACAO))
        else:
            saida.append(
                Achado(
                    GRUPO_LIGACAO,
                    CHAVE_LIGACAO,
                    _ponta(f.origem),
                    _ponta(f.destino),
                    dados_da_ligacao(f),
                )
            )
        if not f.data_reconhecida:
            saida.append(Contagem(DATA_NAO_RECONHECIDA))
        return saida


def _data_iso(valor: Valor | None) -> date | None:
    try:
        return date.fromisoformat(str(valor)) if valor is not None else None
    except ValueError:
        return None


def _numero(valor: Valor | None) -> int:
    return valor if isinstance(valor, int) and not isinstance(valor, bool) else 0


@dataclass(frozen=True)
class Trafego:
    """Guarda o tráfego somado de uma ligação ou de um uso (fluxos, volume, portas, período)."""

    fluxos: int = 0
    volume: int = 0
    primeira: date | None = None
    ultima: date | None = None
    #: "443/TCP" → fluxos.
    portas: Counter = field(default_factory=Counter)

    @classmethod
    def dos_dados(cls, dados: Mapping[str, Valor]) -> Trafego:
        """Lê o tráfego que a área do resultado somou (converter, decodificar, ler contagens).

        Args:
            dados: o que `dados_da_ligacao` ou `dados_do_uso` montaram, já somado pela área.
        """
        primeira = dados.get(_PRIMEIRA)
        return cls(
            fluxos=_numero(dados.get(_FLUXOS)),
            volume=_numero(dados.get(_VOLUME)),
            primeira=_desinverter(str(primeira)) if primeira is not None else None,
            ultima=_data_iso(dados.get(_ULTIMA)),
            portas=Counter(
                {
                    k.removeprefix(_PREFIXO_PORTA): _numero(v)
                    for k, v in dados.items()
                    if k.startswith(_PREFIXO_PORTA)
                }
            ),
        )


def _milhar(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def _contagem(n: int) -> str:
    """Acima de 1 milhão abrevia: com ponto de milhar, `1.100.200.250` seria lido como IP."""
    if n < 1_000_000:
        return _milhar(n)
    # A escala que deixa a parte inteira abaixo de mil: no máximo três grupos de dígitos.
    escala, nome = next(
        (e, x) for e, x in ((10**12, "tri"), (10**9, "bi"), (10**6, "mi")) if n >= e
    )
    inteiro, decimal = divmod(n * 10 // escala, 10)
    return f"{_milhar(inteiro)},{decimal} {nome}"


def _volume_no_texto(n: int) -> str:
    valor, unidade = float(n), "B"
    for proxima in ("KB", "MB", "GB", "TB"):
        if valor < 1024:
            break
        valor, unidade = valor / 1024, proxima
    if unidade == "B":
        return f"{n} B"
    return f"{valor:.1f}".replace(".", ",") + f" {unidade}"


def _ordem_da_porta(item: tuple[str, int]) -> tuple[int, int, str]:
    """Mais fluxos primeiro; empate pelo número da porta, para o texto ser sempre o mesmo."""
    texto, fluxos = item
    numero = texto.split("/", 1)[0]
    return (-fluxos, int(numero) if numero.isdigit() else 65536, texto)


def evidencia(t: Trafego) -> str:
    """Resume o tráfego para a evidência da ligação (portas, fluxos, volume e período).

    Returns:
        Até 200 caracteres, sem IP, host nem usuário, por exemplo
        "443/TCP, 1433/TCP; 1.237 fluxos; 12,3 MB; 01/10/2026 a 09/12/2026".
    """
    partes = []
    if t.portas:
        ordem = sorted(t.portas.items(), key=_ordem_da_porta)
        texto = ", ".join(p for p, _ in ordem[:PORTAS_NA_EVIDENCIA])
        if (resto := len(ordem) - PORTAS_NA_EVIDENCIA) > 0:
            texto += f" e mais {resto} porta{'s' if resto > 1 else ''}"
        partes.append(texto)
    partes.append(f"{_contagem(t.fluxos)} fluxo{'s' if t.fluxos != 1 else ''}")
    if t.volume:
        partes.append(_volume_no_texto(t.volume))
    if t.primeira and t.ultima:
        partes.append(f"{t.primeira:%d/%m/%Y} a {t.ultima:%d/%m/%Y}")
    return "; ".join(partes)


def atividade_do_uso(dados: Mapping[str, Valor], coletado_em: date) -> bool | None:
    """Diz o uso em 90 dias de um ativo pelo que a área somou (atividade, sim, não, sem dado).

    Args:
        dados: o que `dados_do_uso` montou, somado pela área para o ativo.
    Returns:
        Verdadeiro com tráfego visto nos 90 dias; falso só se toda linha trouxe a última
        detecção e a maior é mais velha; nulo quando o arquivo não prova nem uma coisa nem outra.
    """
    ativa = com_atividade_90d(_data_iso(dados.get(_ULTIMA)), coletado_em)
    if ativa is False and _numero(dados.get(_SEM_ULTIMA)):
        return None
    return ativa


def com_atividade_90d(ultima: date | None, coletado_em: date) -> bool | None:
    """Diz se a aplicação teve tráfego nos 90 dias antes da coleta (uso, atividade, sim/não).

    A detecção depois da data da coleta conta como uso: é tráfego que o Illumio registrou pelo
    próprio relógio, e só diz que a exportação é mais nova que a data informada. Descartá-la
    esconderia, na área que guarda a maior data, outra detecção válida do mesmo ativo.

    Returns:
        Nulo sem data de detecção: a linha não prova nem uso nem falta de uso.
    """
    if ultima is None:
        return None
    return ultima >= coletado_em - timedelta(days=DIAS_DO_USO)
