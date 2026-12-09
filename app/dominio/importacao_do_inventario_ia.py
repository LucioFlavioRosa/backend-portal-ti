"""Regras da importação do Inventário de Agentes de IA, sem banco (envio, confirmação, situação).

A leitura do arquivo está em `leitura_do_inventario_ia`; aqui ficam as regras do caminho de uma
importação (`06-upload-e-importacao.md`): a data de referência sugerida, os avisos que só o
histórico conhece, os estados que cada ação aceita e a situação de cada tipo na página Arquivos.
"""

from __future__ import annotations

import re
from datetime import date

from app.dominio.erros import Conflito, RegraViolada
from app.dominio.leitura_do_inventario_ia import AvisoEmitido, Resultado

#: Estados em que a importação não muda mais (fim do caminho).
FINAIS = frozenset({"concluido", "rejeitado", "cancelado", "falhou"})

#: Quantas linhas rejeitadas a importação guarda, com número e motivo (06, regra 10).
ERROS_GUARDADOS = 100

#: Quantas importações concluídas de cada tipo mantêm as linhas no banco (IA-D11).
CONCLUIDAS_COM_LINHAS = 5

#: Meses que o original fica no Blob (IA-D11).
MESES_DO_ORIGINAL = 12

#: Extensões aceitas no envio; o tipo continua saindo do conteúdo (IA-V12).
EXTENSOES = (".csv", ".html", ".htm")

_DATA_NO_NOME = re.compile(r"(\d{4})-(\d{2})-(\d{2})")

#: Ação -> o estado em que a importação precisa estar e o que dizer quando não está.
_ACOES = {
    "confirmar": ("aguardando_confirmacao", "Só se confirma importação que aguarda confirmação"),
    "cancelar": ("aguardando_confirmacao", "Só se cancela importação que aguarda confirmação"),
    "reativar": ("concluido", "Só se reativa importação concluída"),
}

_ROTULOS = {
    "recebido": "recebida",
    "validando": "em validação",
    "aguardando_confirmacao": "aguardando confirmação",
    "processando": "em processamento",
    "concluido": "concluída",
    "rejeitado": "rejeitada",
    "cancelado": "cancelada",
    "falhou": "com falha",
}


def exigir_extensao(nome: str | None) -> None:
    """Recusa arquivo que não termina em .csv ou .html (extensão, formato, tipo de arquivo).

    Raises:
        RegraViolada: outra extensão, ou nome vazio (422).
    """
    if not (nome or "").lower().endswith(EXTENSOES):
        raise RegraViolada(
            "Envie o export em .csv ou o painel do Base360 em .html, como saíram da origem."
        )


def data_de_referencia_sugerida(nome: str | None, hoje: date) -> date:
    """Sugere a data de referência do export (data do arquivo, competência, corte).

    Args:
        nome: nome do arquivo enviado; a primeira data `AAAA-MM-DD` válida nele vale.
        hoje: data do envio, usada quando o nome não traz data.
    """
    for achado in _DATA_NO_NOME.finditer(nome or ""):
        try:
            return date(*(int(parte) for parte in achado.groups()))
        except ValueError:
            continue
    return hoje


def avisos_do_envio(
    resultado: Resultado,
    *,
    repetido: bool,
    data_referencia: date,
    data_da_ativa: date | None,
) -> list[AvisoEmitido]:
    """Junta os avisos de uma importação (alerta, ressalva, confirmação, pendência).

    Args:
        resultado: o que a leitura achou; traz os avisos do próprio arquivo.
        repetido: o mesmo SHA-256 de uma importação já concluída.
        data_referencia: a data de referência desta importação.
        data_da_ativa: a da importação ativa do mesmo tipo; nula quando não há.
    Returns:
        Os avisos na ordem da tela: linhas rejeitadas, os do arquivo, repetido e data anterior.
    """
    avisos = []
    if resultado.rejeitadas:
        rejeitadas = len(resultado.rejeitadas)
        avisos.append(
            AvisoEmitido(
                "linhas_rejeitadas",
                f"{rejeitadas} de {resultado.lidas} linhas foram rejeitadas e não serão "
                "importadas. Os motivos estão na lista de erros.",
                rejeitadas,
                True,
            )
        )
    avisos += resultado.avisos
    if repetido:
        avisos.append(
            AvisoEmitido(
                "arquivo_repetido",
                "Este arquivo é idêntico a um já importado. Importe de novo só se quiser "
                "voltar a estes dados.",
                None,
                True,
            )
        )
    if data_da_ativa and data_referencia < data_da_ativa:
        avisos.append(
            AvisoEmitido(
                "data_referencia_anterior",
                f"A data de referência ({data_referencia:%d/%m/%Y}) é anterior à da importação "
                f"ativa deste tipo ({data_da_ativa:%d/%m/%Y}). Ao importar, os dados mais novos "
                "deixam de aparecer.",
                None,
                True,
            )
        )
    return avisos


def exigir_estado(acao: str, estado: str) -> None:
    """Confere se a importação aceita a ação (confirmar, cancelar, reativar; transição, fluxo).

    Raises:
        Conflito: a importação está em outro estado (409).
    """
    esperado, frase = _ACOES[acao]
    if estado != esperado:
        raise Conflito(f"{frase}; esta está {_ROTULOS[estado]}. Atualize a página.")


def situacao_da_fonte(
    data_da_ativa: date | None,
    com_avisos: bool,
    data_do_inventario: date | None,
    dias_para_desatualizar: int,
) -> str:
    """Diz a situação de um tipo de arquivo na página Arquivos (carregado, aviso, atraso).

    Args:
        data_da_ativa: data de referência da importação ativa do tipo; nula se nunca houve.
        com_avisos: a importação ativa tem avisos.
        data_do_inventario: data de referência do inventário ativo; nula sem inventário.
        dias_para_desatualizar: atraso, em dias, acima do qual a fonte está desatualizada.
    Returns:
        `nao_enviado`, `desatualizado`, `carregado_com_aviso` ou `carregado`.
    """
    if data_da_ativa is None:
        return "nao_enviado"
    if data_do_inventario and (data_do_inventario - data_da_ativa).days > dias_para_desatualizar:
        return "desatualizado"
    return "carregado_com_aviso" if com_avisos else "carregado"
