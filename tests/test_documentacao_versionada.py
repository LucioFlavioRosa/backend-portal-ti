"""A documentação versionada do ativo (DOC-1): link ou arquivo, uma versão por envio.

CA-273 (registro) fica em `test_documentacao_no_registro.py`; aqui, o CA-274.
"""

import pytest

from app.dominio import documentacao
from app.dominio.erros import Conflito, RegraViolada

# -- domínio, sem banco (CA-274) ----------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    ["https://wiki.exemplo/manual", "http://intranet/doc?id=1", "HTTPS://Exemplo/Doc"],
)
def test_ca274_link_http_ou_https_e_aceito(url):
    assert documentacao.conferir_link(f"  {url} ") == url


@pytest.mark.parametrize(
    "url",
    [
        "",
        "wiki.exemplo/manual",
        "ftp://exemplo/manual",
        "https://exemplo/com espaço",
        "javascript:alert(1)",
        "https://" + "a" * 2048,
    ],
)
def test_ca274_link_fora_de_http_ou_https_e_recusado(url):
    with pytest.raises(RegraViolada, match="link da documentação"):
        documentacao.conferir_link(url)


def test_ca274_link_com_usuario_e_senha_e_recusado():
    with pytest.raises(RegraViolada, match="usuário nem senha"):
        documentacao.conferir_link("https://fulano:segredo@wiki.exemplo/manual")


@pytest.mark.parametrize(("gravada", "proxima"), [(0, 1), (1, 2), (7, 8)])
def test_ca274_a_versao_nova_e_a_seguinte_a_atual(gravada, proxima):
    assert documentacao.proxima_versao(gravada, versao_atual=gravada) == proxima


@pytest.mark.parametrize(("gravada", "informada"), [(2, 1), (0, 1), (3, 0)])
def test_ca274_versao_atual_desatualizada_da_conflito(gravada, informada):
    with pytest.raises(Conflito, match="Recarregue a ficha"):
        documentacao.proxima_versao(gravada, versao_atual=informada)


@pytest.mark.parametrize("valor", ["Não", None, ""])
def test_ca273_link_no_registro_so_com_sim(valor):
    with pytest.raises(RegraViolada, match="Sim"):
        documentacao.conferir_link_do_registro("https://wiki.exemplo/manual", valor)


def test_ca273_link_no_registro_com_sim_volta_conferido():
    assert documentacao.conferir_link_do_registro(" https://wiki/x ", "Sim") == "https://wiki/x"
    assert documentacao.conferir_link_do_registro(None, "Sim") is None
    assert documentacao.conferir_link_do_registro("", "Não") is None
