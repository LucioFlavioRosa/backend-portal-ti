"""Importação da varredura pela tela (U1): subir, simular e aplicar os dois CSVs."""

# ruff: noqa: F401, F811, E501

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.banco.tabelas_ativos import DetalheDaVarredura, ImportacaoDaVarredura, Resposta
from app.dominio import arquivo_da_varredura as regra
from app.dominio.erros import Conflito, RegraViolada
from tests import apoio_de_ativos as apoio
from tests.test_detalhes_da_varredura import CABECALHO as CABECALHO_DETALHES
from tests.test_detalhes_da_varredura import _linhas_do_sistema
from tests.test_manter_dependencias import _ativo, _cache_limpo, area, cliente, csrf, sessao
from tests.test_uma_base_so import _da_carga

CABECALHO_SUGESTOES = "ativo;alvo;valor;fonte;coletado_em;evidencia"
URL = "/api/importacoes-da-varredura"


def _csv(cabecalho, *linhas) -> bytes:
    return ("\n".join([cabecalho, *linhas]) + "\n").encode("utf-8-sig")


def _subir(cliente, csrf, conteudo, nome="sugestoes_para_upload.csv"):
    return cliente.post(URL, files={"arquivo": (nome, conteudo, "text/csv")}, headers=csrf)


def _aplicar(cliente, csrf, iid, conteudo):
    return cliente.post(
        f"{URL}/{iid}/aplicacao", files={"arquivo": ("x.csv", conteudo, "text/csv")}, headers=csrf
    )


def _sugestoes(a):
    return _csv(
        CABECALHO_SUGESTOES,
        f"{a['codigo']};resposta:s2;Exterior;azure;2026-11-10;região eastus2",
        f"{a['codigo']};hospedagem;azure;azure;2026-11-10;3 web apps",
        "nao-existe;resposta:s2;Brasil;azure;2026-11-10;",
    )


# -- regra pura -----------------------------------------------------------------------------


def test_o_tipo_sai_do_cabecalho():
    assert regra.tipo_do_arquivo(CABECALHO_SUGESTOES + "\n") == "sugestoes"
    assert regra.tipo_do_arquivo(CABECALHO_DETALHES + "\n") == "detalhes"
    with pytest.raises(RegraViolada, match="Não reconheci"):
        regra.tipo_do_arquivo("ativo;coluna;outra\n")
    with pytest.raises(RegraViolada, match="ponto e vírgula"):
        regra.tipo_do_arquivo("ativo,alvo,valor\n")


def test_tamanho_vazio_e_acima_do_teto():
    with pytest.raises(RegraViolada, match="vazio"):
        regra.conferir_tamanho(0)
    with pytest.raises(RegraViolada, match="MB"):
        regra.conferir_tamanho(regra.TAMANHO_MAXIMO + 1)
    regra.conferir_tamanho(regra.TAMANHO_MAXIMO)


def test_nao_utf8_explica_como_salvar():
    with pytest.raises(RegraViolada, match="UTF-8"):
        regra.decodificar("ativo;alvo\nação".encode("latin-1"))


def test_nome_do_arquivo_sem_caminho():
    assert regra.nome_limpo("C:\\Users\\x\\sugestoes v6.csv") == "sugestoes v6.csv"
    assert regra.nome_limpo("../../etc/passwd") == "passwd"
    assert regra.nome_limpo("") == "arquivo.csv"


def test_so_aplica_o_mesmo_arquivo_uma_vez_e_com_simulacao_recente():
    agora = datetime(2026, 11, 19, 10, tzinfo=UTC)
    base = dict(sha256_simulado="a", sha256_enviado="a", simulada_em=agora, agora=agora)
    regra.conferir_aplicacao(situacao="simulada", **base)
    with pytest.raises(Conflito):
        regra.conferir_aplicacao(situacao="aplicada", **base)
    with pytest.raises(RegraViolada, match="mesmo arquivo"):
        regra.conferir_aplicacao(situacao="simulada", **{**base, "sha256_enviado": "b"})
    with pytest.raises(RegraViolada, match="24 horas"):
        regra.conferir_aplicacao(
            situacao="simulada", **{**base, "simulada_em": agora - timedelta(hours=25)}
        )


# -- pela API -------------------------------------------------------------------------------


@pytest.mark.parametrize("papel", ["comum", None])
def test_so_quem_importa_varredura(cliente, sessao, papel):
    cabecalhos = apoio.entra_com_papel(cliente, sessao, papel)
    assert cliente.get(URL).status_code == 403
    r = _subir(cliente, cabecalhos, _csv(CABECALHO_SUGESTOES))
    assert r.status_code == 403


@pytest.mark.usefixtures("catalogo_antes_da_0042")
def test_simular_nao_grava_e_aplicar_grava(cliente, csrf, area, sessao):
    a = _da_carga()
    conteudo = _sugestoes(a)
    antes = sessao.scalar(select(func.count()).select_from(Resposta))

    r = _subir(cliente, csrf, conteudo)
    assert r.status_code == 201, r.text
    sim = r.json()
    assert sim["tipo"] == "sugestoes"
    assert sim["situacao"] == "simulada"
    assert sim["linhas"] == 3
    assert sim["simulacao"]["por_resultado"] == {"sugerida": 2, "rejeitada": 1}
    assert sim["simulacao"]["ativos"] == 1
    assert sim["simulacao"]["linhas_rejeitadas"] == 1
    assert sim["simulacao"]["por_alvo"]["hospedagem"] == {"sugerida": 1}
    assert [i["resultado"] for i in sim["simulacao"]["itens"]] == ["sugerida", "sugerida", "rejeitada"]
    assert sim["aplicar_ate"] is not None
    assert sessao.scalar(select(func.count()).select_from(Resposta)) == antes, "simular não grava"
    assert sessao.get(Resposta, (a["id"], "s2")) is None

    r = _aplicar(cliente, csrf, sim["id"], conteudo)
    assert r.status_code == 200, r.text
    ap = r.json()
    assert ap["situacao"] == "aplicada"
    assert ap["aplicacao"]["por_resultado"] == {"sugerida": 2, "rejeitada": 1}
    assert ap["por_resultado"] == {"sugerida": 2, "rejeitada": 1}
    assert ap["aplicada_por"] and ap["aplicada_em"]
    assert ap["aplicar_ate"] is None
    resposta = sessao.get(Resposta, (a["id"], "s2"))
    assert resposta is not None and resposta.origem == "varredura"


def test_aplicar_duas_vezes_e_409(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    conteudo = _sugestoes(a)
    iid = _subir(cliente, csrf, conteudo).json()["id"]
    assert _aplicar(cliente, csrf, iid, conteudo).status_code == 200
    r = _aplicar(cliente, csrf, iid, conteudo)
    assert r.status_code == 409
    assert "já foi aplicado" in r.json()["detalhe"]


def test_aplicar_outro_arquivo_e_422(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    iid = _subir(cliente, csrf, _sugestoes(a)).json()["id"]
    outro = _csv(CABECALHO_SUGESTOES, f"{a['codigo']};hospedagem;onprem;illumio;2026-11-21;")
    r = _aplicar(cliente, csrf, iid, outro)
    assert r.status_code == 422
    assert "mesmo arquivo" in r.json()["detalhe"]


def test_simulacao_vencida_e_422(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    conteudo = _sugestoes(a)
    iid = _subir(cliente, csrf, conteudo).json()["id"]
    registro = sessao.get(ImportacaoDaVarredura, iid)
    registro.simulada_em = datetime.now(UTC) - timedelta(hours=25)
    sessao.flush()
    r = _aplicar(cliente, csrf, iid, conteudo)
    assert r.status_code == 422
    assert "24 horas" in r.json()["detalhe"]


def test_detalhes_pelo_mesmo_caminho(cliente, csrf, area, sessao):
    sistema = _ativo(cliente, csrf, area)
    plataforma = _ativo(cliente, csrf, area)
    conteudo = _csv(CABECALHO_DETALHES, *_linhas_do_sistema(sistema, plataforma))
    r = _subir(cliente, csrf, conteudo, nome="detalhes_databricks_para_upload_v7.csv")
    assert r.status_code == 201, r.text
    sim = r.json()
    assert sim["tipo"] == "detalhes"
    assert sim["simulacao"]["por_resultado"] == {"gravado": 1}
    assert sim["simulacao"]["objetos"] == 23
    assert sim["simulacao"]["itens"][0]["tipo"] == "ativo"
    quantos = select(func.count()).select_from(DetalheDaVarredura).where(
        DetalheDaVarredura.ativo_id == sistema["id"]
    )
    assert sessao.scalar(quantos) == 0, "simular não grava"

    r = _aplicar(cliente, csrf, sim["id"], conteudo)
    assert r.status_code == 200, r.text
    assert r.json()["aplicacao"]["por_resultado"] == {"gravado": 1}
    assert sessao.scalar(quantos) == 23


@pytest.mark.parametrize(
    "conteudo,frase",
    [
        (b"", "vazio"),
        ("ativo;coluna\nx;y\n".encode("utf-8-sig"), "Não reconheci"),
        ("ativo;alvo;valor;fonte;coletado_em\nação;x;y;z;w\n".encode("latin-1"), "UTF-8"),
    ],
)
def test_arquivo_recusado_inteiro(cliente, csrf, conteudo, frase):
    r = _subir(cliente, csrf, conteudo)
    assert r.status_code == 422
    assert frase in r.json()["detalhe"]


def test_arquivo_acima_do_teto(cliente, csrf, monkeypatch):
    monkeypatch.setattr(regra, "TAMANHO_MAXIMO", 100)
    r = _subir(cliente, csrf, _csv(CABECALHO_SUGESTOES, *["x;resposta:s2;Brasil;azure;2026-11-10;"] * 10))
    assert r.status_code == 422
    assert "MB" in r.json()["detalhe"]


def test_historico_e_relatorio(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    conteudo = _sugestoes(a)
    iid = _subir(cliente, csrf, conteudo, nome="C:\\Downloads\\sugestoes v6.csv").json()["id"]

    lista = cliente.get(URL).json()
    item = next(x for x in lista if x["id"] == iid)
    assert item["nome_do_arquivo"] == "sugestoes v6.csv"
    assert item["situacao"] == "simulada"
    assert item["simulada_por"]

    assert cliente.get(f"{URL}/{iid}").json()["simulacao"]["total_de_itens"] == 3
    r = cliente.get(f"{URL}/{iid}/relatorio")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    texto = r.content.decode("utf-8-sig")
    assert texto.splitlines()[0].startswith("linha;ativo;alvo")
    assert "região eastus2" not in texto, "a evidência não volta no relatório"
    assert cliente.get(f"{URL}/{iid}/relatorio?de=aplicacao").status_code == 404

    _aplicar(cliente, csrf, iid, conteudo)
    assert cliente.get(f"{URL}/{iid}/relatorio?de=aplicacao").status_code == 200


def test_importacao_inexistente_e_404(cliente, csrf):
    iid = "00000000-0000-0000-0000-000000000000"
    assert cliente.get(f"{URL}/{iid}").status_code == 404
    assert _aplicar(cliente, csrf, iid, _csv(CABECALHO_SUGESTOES)).status_code == 404


# -- revisão do Codex --------------------------------------------------------------------


def test_falha_inesperada_nao_expoe_a_evidencia(cliente, csrf, area, monkeypatch):
    """O motivo de uma falha de gravação é uma frase fixa: nem SQL nem parâmetros."""
    from app.casos_de_uso import importar_varredura as v4

    a = _ativo(cliente, csrf, area)

    def quebra(*_args, **_kw):
        raise RuntimeError("INSERT ... observacao='MARCADOR-XYZ'")

    monkeypatch.setattr(v4, "_evento", quebra)
    r = _subir(
        cliente,
        csrf,
        _csv(CABECALHO_SUGESTOES, f"{a['codigo']};resposta:s2;Exterior;azure;2026-11-10;MARCADOR-XYZ"),
    )
    assert r.status_code == 201, r.text
    assert "MARCADOR" not in r.text
    relatorio = cliente.get(f"{URL}/{r.json()['id']}/relatorio").content.decode("utf-8-sig")
    assert "MARCADOR" not in relatorio


@pytest.mark.parametrize("cabecalho", [CABECALHO_SUGESTOES, CABECALHO_DETALHES])
def test_celula_gigante_e_422_e_nao_500(cliente, csrf, cabecalho):
    gigante = '"' + "x" * 200_000 + '"'
    conteudo = (cabecalho + "\n" + gigante + ";" * cabecalho.count(";") + "\n").encode("utf-8")
    r = _subir(cliente, csrf, conteudo)
    assert r.status_code == 422, r.text
    assert "corrija" in r.json()["detalhe"].lower()


def test_o_teto_do_corpo_da_importacao_e_o_dela():
    """Sem o nginx na frente, o back recusa antes de ler: 10 MB e a margem do multipart."""
    from app.seguranca.protecao_http import teto_do_caminho

    assert teto_do_caminho("/api/importacoes-da-varredura", 501 * 2**20, 2**20) < 12 * 2**20
    assert teto_do_caminho("/api/importacoes-da-varredura/x/aplicacao", 501 * 2**20, 2**20) < 12 * 2**20
    assert teto_do_caminho("/api/ativos/x/evidencias", 501 * 2**20, 2**20) == 501 * 2**20
    assert teto_do_caminho("/api/eu", 501 * 2**20, 2**20) == 2**20