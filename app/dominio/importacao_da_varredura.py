"""O que o importador da varredura confere em cada linha, sem banco (varreduras, V4).

A evidência é curta e não pode trazer e-mail, IP nem segredo: a linha é recusada, e o texto
recusado não volta no relatório.
"""

from __future__ import annotations

import ipaddress
import json
import re
from dataclasses import dataclass
from datetime import date

from app.dominio.dependencias import FLUXOS
from app.dominio.erros import RegraViolada
from app.dominio.uso import MAIOR_CONTAGEM, Medicao

TAMANHO_DA_EVIDENCIA = 200
PREFIXO_EXTERNO = "externo:"

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
#: Candidato a IPv6: dois ou mais ":"; quem decide é o `ipaddress` (hora 10:30:15 não passa).
_IPV6 = re.compile(r"[0-9A-Fa-f]*:[0-9A-Fa-f:]*:[0-9A-Fa-f.]*")
#: Limites de dígito, não `\b`: em `servidor_10.0.0.4` o `_` não separa palavra.
#: Ponto antes ou depois só barra quando vem colado a outro número (versão `1.2.3.4.5`).
_IPV4 = re.compile(r"(?<!\d)(?<!\d\.)(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?!\d)(?!\.\d)")
_GUID = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)
#: Palavra de credencial seguida de valor, ou um token longo de letras e números misturados.
_PALAVRA_DE_SEGREDO = re.compile(
    r"(senha|password|passwd|secret|segredo|token|apikey|api_key|accountkey|sharedaccesskey"
    r"|private[_ ]key|chave privada)",
    re.IGNORECASE,
)
_TOKEN_LONGO = re.compile(r"[A-Za-z0-9+/_=-]{32,}")


def _e_ipv6(candidato: str) -> bool:
    try:
        ipaddress.IPv6Address(candidato)
    except ValueError:
        return False
    return True


def _tem_cara_de_chave(texto: str) -> bool:
    if _PALAVRA_DE_SEGREDO.search(texto):
        return True
    for t in _TOKEN_LONGO.findall(texto):
        if re.search(r"[A-Za-z]", t) and re.search(r"\d", t):
            return True
    return False


def motivo_de_contato(texto: str | None) -> str | None:
    """E-mail ou IP (v4 ou v6) no texto: o motivo da recusa, ou nulo."""
    texto = texto or ""
    if _EMAIL.search(texto):
        return "O texto traz um e-mail."
    if any(all(int(p) <= 255 for p in m.groups()) for m in _IPV4.finditer(texto)) or any(
        _e_ipv6(m.group()) for m in _IPV6.finditer(texto)
    ):
        return "O texto traz um endereço IP."
    return None


def motivo_da_evidencia(evidencia: str | None) -> str | None:
    """Nulo se a evidência pode ser gravada; senão, o motivo da recusa da linha."""
    texto = (evidencia or "").strip()
    if not texto:
        return None
    if len(texto) > TAMANHO_DA_EVIDENCIA:
        return f"A evidência passa de {TAMANHO_DA_EVIDENCIA} caracteres."
    if _EMAIL.search(texto):
        return "A evidência traz um e-mail."
    if any(all(int(p) <= 255 for p in m.groups()) for m in _IPV4.finditer(texto)) or any(
        _e_ipv6(m.group()) for m in _IPV6.finditer(texto)
    ):
        return "A evidência traz um endereço IP."
    # O GUID do aplicativo não é segredo: sai antes de procurar chave.
    if _tem_cara_de_chave(_GUID.sub(" ", texto)):
        return "A evidência parece trazer uma senha, chave ou token."
    return None


def data_da_coleta(texto: str) -> date:
    try:
        return date.fromisoformat((texto or "").strip())
    except ValueError:
        raise RegraViolada("Informe `coletado_em` no formato AAAA-MM-DD.") from None


def _json(texto: str) -> dict:
    try:
        dados = json.loads(texto)
    except (TypeError, ValueError):
        raise RegraViolada("O valor precisa ser um JSON.") from None
    if not isinstance(dados, dict):
        raise RegraViolada("O valor precisa ser um JSON com campos.")
    return dados


@dataclass(frozen=True)
class LigacaoDaLinha:
    """`outro` é o código de um ativo; `externo`, o nome do sistema fora do inventário."""

    tipo: str
    sentido: str
    outro: str | None
    externo: str | None
    fluxo: str | None = None


def ligacao_da_linha(valor: str) -> LigacaoDaLinha:
    """`dados` envia ou recebe; `infra` é da linha que depende, sempre `recebe` (§7.1)."""
    d = _json(valor)
    tipo, sentido = d.get("tipo"), d.get("sentido")
    if tipo not in ("dados", "infra"):
        # `para` não tem o sentido definido no README da varredura (P64).
        raise RegraViolada("A varredura sugere dependência de dados ou infra.")
    if sentido not in ("envia", "recebe"):
        raise RegraViolada("Informe o sentido: envia ou recebe.")
    if tipo == "infra" and sentido != "recebe":
        raise RegraViolada("Em infra, a linha é de quem depende: o sentido é sempre recebe.")
    fluxo = d.get("fluxo") or None
    if fluxo is not None and fluxo not in FLUXOS:
        raise RegraViolada("Escolha um fluxo da lista: negocio, identidade, logs ou arquivos.")
    outro = str(d.get("outro") or "").strip()
    if not outro:
        raise RegraViolada("Informe o `outro`: o código do ativo ou externo:<nome>.")
    if outro.startswith(PREFIXO_EXTERNO):
        nome = outro.removeprefix(PREFIXO_EXTERNO).strip()
        if not nome:
            raise RegraViolada("Informe o nome do sistema externo depois de `externo:`.")
        return LigacaoDaLinha(tipo, sentido, None, nome, fluxo if tipo == "dados" else None)
    return LigacaoDaLinha(tipo, sentido, outro, None, fluxo if tipo == "dados" else None)


def _contagem(d: dict, campo: str) -> int | None:
    v = d.get(campo)
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= MAIOR_CONTAGEM:
        raise RegraViolada(f"`{campo}` é um inteiro de 0 a {MAIOR_CONTAGEM}.")
    return v


def uso_da_linha(valor: str, fonte: str, coletado_em: date) -> Medicao:
    d = _json(valor)
    sem_uso = d.get("sem_uso_90d")
    if not isinstance(sem_uso, bool):
        raise RegraViolada("Informe `sem_uso_90d`: true ou false.")
    return Medicao(
        pessoas_que_usam=_contagem(d, "pessoas_que_usam"),
        acessos_30d=_contagem(d, "acessos_30d"),
        sem_uso_90d=sem_uso,
        medido_em=coletado_em,
        origem="varredura",
        fonte=fonte,
    )
