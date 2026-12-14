"""A documentação do ativo (i10): um link ou um arquivo por versão, numeradas 1, 2, 3...

A versão de número mais alto é a atual. Uma versão não se altera nem se apaga.
"""

from __future__ import annotations

from app.dominio.erros import Conflito, RegraViolada
from app.dominio.links import e_link_http, link_com_credenciais

#: "Existe documentação (manual do usuário e documentação técnica)?"
PERGUNTA_DA_DOCUMENTACAO = "i10"
SIM = "Sim"

LINK_INVALIDO = "Informe o link da documentação, começando por http:// ou https://."
LINK_COM_CREDENCIAIS = (
    "O link da documentação não pode trazer usuário nem senha. Informe só o endereço."
)
DOCUMENTACAO_MUDOU = (
    "A documentação mudou enquanto você editava. Recarregue a ficha e tente de novo."
)
LINK_SO_COM_SIM = (
    'O link da documentação só vale com "Sim" em "Existe documentação?". '
    'Responda "Sim" ou tire o link.'
)


DOCUMENTACAO_PELAS_VERSOES = (
    'A documentação se envia por "Atualizar documentação", que guarda as versões.'
)


def exigir_anexo_fora_da_documentacao(pergunta_id: str) -> None:
    """Recusa o anexo avulso na i10, que se documenta por versões (evidência, upload, arquivo).

    Raises:
        RegraViolada: a pergunta é a da documentação.
    """
    if pergunta_id == PERGUNTA_DA_DOCUMENTACAO:
        raise RegraViolada(DOCUMENTACAO_PELAS_VERSOES)


def conferir_link(url: str) -> str:
    """Confere o link da documentação (URL, endereço, manual, wiki): http(s), tamanho, sem senha.

    Returns:
        O link aparado, como se grava.
    Raises:
        RegraViolada: fora de http ou https, com espaço, acima de 2048 caracteres, ou com
            usuário e senha embutidos.
    """
    link = (url or "").strip()
    if not e_link_http(link):
        raise RegraViolada(LINK_INVALIDO)
    if link_com_credenciais(link):
        raise RegraViolada(LINK_COM_CREDENCIAIS)
    return link


def proxima_versao(gravada: int, *, versao_atual: int) -> int:
    """Dá o número da versão nova da documentação (próxima versão, sequência, concorrência).

    Args:
        gravada: o número da versão atual no banco; 0 sem nenhuma.
        versao_atual: o número que a pessoa viu na tela ao enviar.
    Returns:
        O número seguinte ao da atual.
    Raises:
        Conflito: outra versão entrou depois que a pessoa abriu a ficha.
    """
    if gravada != versao_atual:
        raise Conflito(DOCUMENTACAO_MUDOU)
    return gravada + 1


def conferir_link_do_registro(url: str | None, resposta: str | None) -> str | None:
    """Confere o link da documentação enviado no registro (versão 1, i10, cadastro).

    Args:
        url: o `documentacao_link` do corpo; vazio é o mesmo que ausente.
        resposta: o valor da i10 no mesmo registro; nulo quando não respondida ou "Não sei".
    Returns:
        O link aparado, ou None sem link.
    Raises:
        RegraViolada: link com a i10 diferente de "Sim", ou link fora do formato.
    """
    if not (url or "").strip():
        return None
    if resposta != SIM:
        raise RegraViolada(LINK_SO_COM_SIM)
    return conferir_link(url)
