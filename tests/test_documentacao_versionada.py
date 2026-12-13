"""A documentação versionada do ativo (DOC-1): link ou arquivo, uma versão por envio.

CA-273 (registro) fica em `test_documentacao_no_registro.py`; aqui, o CA-274.
"""

from uuid import uuid4

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.armazenamento import blob
from app.banco.tabelas_ativos import AtivoEvento, Evidencia, Resposta
from app.configuracao import Configuracao
from app.dominio import documentacao, links
from app.dominio.erros import Conflito, RegraViolada
from app.seguranca.cache_de_autorizacao import limpar_todos
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, ficha, sessao  # noqa: F401
from tests.test_derivacao_e_heranca_na_ficha import INTERMEDIARIA, _modulo_de
from tests.test_derivacao_e_heranca_na_ficha import _registrar as _registrar_pai
from tests.test_evidencia_no_blob import AZURITE, PDF, blob_ligado, precisa_do_azurite  # noqa: F401
from tests.test_permissoes_por_rota import PODEM, _cenario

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
        "https:///x",
        "http://[::1",
    ],
)
def test_ca274_link_fora_de_http_ou_https_e_recusado(url):
    with pytest.raises(RegraViolada, match="link da documentação"):
        documentacao.conferir_link(url)


def test_ca274_link_ilegivel_conta_como_suspeito_de_credencial():
    assert links.link_com_credenciais("http://[::1")


@pytest.mark.parametrize(
    ("gravado", "mostrado"),
    [
        ("https://u:p@host/x", "https://host/x"),
        ("HTTP://so-usuario@host:8080/x?y=1", "HTTP://host:8080/x?y=1"),
        ("https://a@b:c@host/x", "https://host/x"),
        ("https://host/x@y", "https://host/x@y"),
        ("https://host/x", "https://host/x"),
    ],
)
def test_ca274_o_link_sai_sem_usuario_nem_senha(gravado, mostrado):
    assert links.sem_credenciais(gravado) == mostrado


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


# -- pela API, com banco (CA-274) -----------------------------------------------------------


def _documentar(cliente, csrf, ativo_id, url, versao_atual):  # noqa: F811
    return cliente.post(
        f"/api/ativos/{ativo_id}/documentacao",
        json={"url": url, "versao_atual": versao_atual},
        headers=csrf,
    )


def _i10(cliente, ativo_id):  # noqa: F811
    ficha = cliente.get(f"/api/ativos/{ativo_id}").json()  # noqa: F811
    return next(p for c in ficha["camadas"] for p in c["perguntas"] if p["id"] == "i10")


def test_ca274_link_novo_cria_a_versao_seguinte_e_a_ficha_mostra(cliente, sessao, ficha):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    assert _i10(cliente, ficha["id"])["documentacao"] == {"atual": None, "anteriores": []}

    r1 = _documentar(cliente, csrf, ficha["id"], "https://wiki.exemplo/v1", 0)
    assert r1.status_code == 201, r1.text
    assert r1.json()["atual"]["numero"] == 1
    r2 = _documentar(cliente, csrf, ficha["id"], "https://wiki.exemplo/v2", 1)
    assert r2.status_code == 201, r2.text

    doc = _i10(cliente, ficha["id"])["documentacao"]
    assert doc["atual"]["numero"] == 2
    assert doc["atual"]["tipo"] == "link"
    assert doc["atual"]["url"] == "https://wiki.exemplo/v2"
    assert doc["atual"]["evidencia_id"] is None
    assert doc["atual"]["enviada_por"] == "Pessoa de Teste"
    assert doc["atual"]["enviada_em"]
    assert [v["url"] for v in doc["anteriores"]] == ["https://wiki.exemplo/v1"]
    eventos = sessao.scalars(
        select(AtivoEvento.texto).where(
            AtivoEvento.ativo_id == ficha["id"], AtivoEvento.tipo == "documentacao"
        )
    ).all()
    assert len(eventos) == 2


def test_ca275_link_antigo_com_credencial_sai_sem_ela(cliente, sessao, ficha):  # noqa: F811
    """A 0046 pode ter levado um link com usuário e senha: o gravado fica, a leitura corta."""
    sessao.execute(
        text(
            "insert into documentacao_versao (ativo_id, numero, tipo, url) "
            "values (:a, 1, 'link', 'https://u:p@host/x')"
        ),
        {"a": ficha["id"]},
    )
    csrf = apoio.entra_com_papel(cliente, sessao)
    assert _i10(cliente, ficha["id"])["documentacao"]["atual"]["url"] == "https://host/x"
    r = _documentar(cliente, csrf, ficha["id"], "https://wiki/v2", 1)
    assert r.json()["anteriores"][0]["url"] == "https://host/x"
    gravado = sessao.scalar(
        text("select url from documentacao_versao where ativo_id = :a and numero = 1"),
        {"a": ficha["id"]},
    )
    assert gravado == "https://u:p@host/x"


def _link_antigo(sessao, ativo_id):  # noqa: F811
    sessao.add(
        Resposta(
            ativo_id=ativo_id,
            pergunta_id="i10",
            valor="Sim",
            complemento="https://u:p@host/x",
            origem="carga",
            versao=1,
        )
    )
    sessao.flush()


def test_ca275_complemento_antigo_com_credencial_sai_sem_ela(cliente, sessao, ficha):  # noqa: F811
    _link_antigo(sessao, ficha["id"])
    apoio.entra_com_papel(cliente, sessao, "comum")
    assert _i10(cliente, ficha["id"])["complemento"] == "https://host/x"
    assert sessao.get(Resposta, (ficha["id"], "i10")).complemento == "https://u:p@host/x"


def test_ca275_complemento_herdado_com_credencial_sai_sem_ela(cliente, sessao):  # noqa: F811
    pai, csrf = _registrar_pai(cliente, sessao, triagem=INTERMEDIARIA)
    _link_antigo(sessao, pai["id"])
    modulo = _modulo_de(cliente, csrf, sessao, pai)
    i10 = _i10(cliente, modulo["id"])
    assert i10["herdada_de_id"] == pai["id"]
    assert i10["complemento"] == "https://host/x"


def test_ca274_versao_atual_desatualizada_da_409(cliente, sessao, ficha):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    assert _documentar(cliente, csrf, ficha["id"], "https://wiki/v1", 0).status_code == 201
    r = _documentar(cliente, csrf, ficha["id"], "https://wiki/outra", 0)
    assert r.status_code == 409
    assert "Recarregue a ficha" in r.json()["detalhe"]
    assert _i10(cliente, ficha["id"])["documentacao"]["atual"]["url"] == "https://wiki/v1"


def test_ca274_link_invalido_da_422(cliente, sessao, ficha):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    r = _documentar(cliente, csrf, ficha["id"], "ftp://wiki/v1", 0)
    assert r.status_code == 422
    assert "link da documentação" in r.json()["detalhe"]


def test_ca274_leitor_e_anonimo_nao_documentam(cliente, sessao, ficha):  # noqa: F811
    """O owner e o superusuário ficam na matriz de `test_permissoes_por_rota.py`."""
    csrf = apoio.entra_com_papel(cliente, sessao, "comum")
    r = _documentar(cliente, csrf, ficha["id"], "https://wiki/v1", 0)
    assert r.status_code == 403
    cliente.cookies.clear()
    assert _documentar(cliente, {}, ficha["id"], "https://wiki/v1", 0).status_code == 401
    apoio.entra_com_papel(cliente, sessao)
    assert _i10(cliente, ficha["id"])["documentacao"]["atual"] is None


# -- arquivo, contra o Azurite (CA-274) -----------------------------------------------------


def _enviar(cliente, csrf, ativo_id, versao_atual, *, nome="manual.pdf", dados=PDF, tipo=None):  # noqa: F811
    return cliente.post(
        f"/api/ativos/{ativo_id}/documentacao/arquivo",
        data={"versao_atual": str(versao_atual)},
        files={"arquivo": (nome, dados, tipo or "application/pdf")},
        headers=csrf,
    )


@precisa_do_azurite
def test_ca274_arquivo_cria_a_versao_seguinte_e_qualquer_leitor_baixa(
    cliente, sessao, ficha, blob_ligado  # noqa: F811
):
    csrf = apoio.entra_com_papel(cliente, sessao)
    assert _documentar(cliente, csrf, ficha["id"], "https://wiki/v1", 0).status_code == 201
    r = _enviar(cliente, csrf, ficha["id"], 1)
    assert r.status_code == 201, r.text
    atual = r.json()["atual"]
    assert (atual["numero"], atual["tipo"], atual["nome"], atual["url"]) == (
        2,
        "arquivo",
        "manual.pdf",
        None,
    )
    assert [v["tipo"] for v in r.json()["anteriores"]] == ["link"]
    tipos = sessao.scalars(
        select(AtivoEvento.tipo).where(AtivoEvento.ativo_id == ficha["id"])
    ).all()
    assert tipos.count("documentacao") == 2
    assert "evidencia" not in tipos

    apoio.entra_com_papel(cliente, sessao, "comum")
    baixado = cliente.get(f"/api/ativos/{ficha['id']}/evidencias/{atual['evidencia_id']}")
    assert baixado.status_code == 200
    assert baixado.content == PDF


@precisa_do_azurite
def test_ca274_arquivo_com_versao_desatualizada_da_409_sem_guardar(
    cliente, sessao, ficha, blob_ligado  # noqa: F811
):
    csrf = apoio.entra_com_papel(cliente, sessao)
    assert _documentar(cliente, csrf, ficha["id"], "https://wiki/v1", 0).status_code == 201
    r = _enviar(cliente, csrf, ficha["id"], 0)
    assert r.status_code == 409
    assert "Recarregue a ficha" in r.json()["detalhe"]
    total = sessao.scalar(
        select(func.count()).select_from(Evidencia).where(Evidencia.ativo_id == ficha["id"])
    )
    assert total == 0


@precisa_do_azurite
def test_ca274_arquivo_fora_do_tipo_ou_do_tamanho_e_recusado(
    cliente, sessao, ficha, monkeypatch  # noqa: F811
):
    monkeypatch.setattr(
        blob,
        "obter_configuracao",
        lambda: Configuracao(
            _env_file=None,
            blob_url=AZURITE,
            blob_contenedor="evidencias-teste",
            blob_tamanho_maximo=10,
        ),
    )
    csrf = apoio.entra_com_papel(cliente, sessao)
    texto = _enviar(cliente, csrf, ficha["id"], 0, nome="x.txt", dados=b"oi", tipo="text/plain")
    assert texto.status_code == 422
    grande = _enviar(cliente, csrf, ficha["id"], 0)
    assert grande.status_code == 422
    assert "limite" in grande.json()["detalhe"]
    assert _i10(cliente, ficha["id"])["documentacao"]["atual"] is None


@precisa_do_azurite
def test_ca274_arquivo_acima_de_1_mib_passa_como_evidencia(cliente, sessao, ficha, blob_ligado):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    r = _enviar(cliente, csrf, ficha["id"], 0, dados=PDF + b"x" * (3 * 1024 * 1024))
    assert r.status_code == 201, r.text


def test_ca274_o_envio_da_documentacao_tem_o_tratamento_de_arquivo():
    """O teto do corpo, a sessão antes do corpo e a fila de arquivos da evidência."""
    from app.api.sessao_antes_do_corpo import ENVIOS
    from app.seguranca.limite_de_concorrencia import _ARQUIVOS
    from app.seguranca.protecao_http import _fora_do_limite_de_corpo

    url = "/api/ativos/x/documentacao/arquivo"
    assert ENVIOS.match(url) and _ARQUIVOS.match(url) and _fora_do_limite_de_corpo(url)
    link = "/api/ativos/x/documentacao"
    assert not ENVIOS.match(link) and not _ARQUIVOS.match(link)
    assert not _fora_do_limite_de_corpo(link)


def test_ca274_o_anexo_generico_recusa_a_i10(cliente, sessao, ficha):  # noqa: F811
    """Nenhum arquivo da i10 fica fora das versões."""
    csrf = apoio.entra_com_papel(cliente, sessao)
    r = cliente.post(
        f"/api/ativos/{ficha['id']}/evidencias",
        data={"pergunta_id": "i10"},
        files={"arquivo": ("manual.pdf", PDF, "application/pdf")},
        headers=csrf,
    )
    assert r.status_code == 422
    assert "Atualizar documentação" in r.json()["detalhe"]


def _guardar_e_depois(monkeypatch, depois):
    """Guarda de verdade no Blob e roda `depois`, como se outro pedido entrasse no meio."""
    original = blob.guardar

    def guardar(caminho, dados, tipo):
        original(caminho, dados, tipo)
        depois()

    monkeypatch.setattr(blob, "guardar", guardar)


def _guardados(ativo_id):
    return blob.listar(f"ativos/{ativo_id}/")


@precisa_do_azurite
def test_ca274_conflito_depois_do_envio_apaga_o_arquivo(
    cliente, sessao, ficha, blob_ligado, monkeypatch  # noqa: F811
):
    inserir = text(
        "insert into documentacao_versao (ativo_id, numero, tipo, url) "
        "values (:a, 1, 'link', 'https://wiki/outro')"
    )
    _guardar_e_depois(monkeypatch, lambda: sessao.execute(inserir, {"a": ficha["id"]}))
    csrf = apoio.entra_com_papel(cliente, sessao)
    r = _enviar(cliente, csrf, ficha["id"], 0)
    assert r.status_code == 409, r.text
    assert _guardados(ficha["id"]) == []
    total = sessao.scalar(
        select(func.count()).select_from(Evidencia).where(Evidencia.ativo_id == ficha["id"])
    )
    assert total == 0


@precisa_do_azurite
def test_ca274_perder_a_edicao_durante_o_envio_da_403_e_apaga_o_arquivo(
    cliente, sessao, ficha, blob_ligado, monkeypatch  # noqa: F811
):
    conta = apoio.owner(sessao, ficha["id"])
    outra = apoio.pessoa(sessao)
    trocar = text("update ativo set responsavel_tecnico_id = :p where id = :a")
    _guardar_e_depois(
        monkeypatch, lambda: sessao.execute(trocar, {"p": outra.id, "a": ficha["id"]})
    )
    csrf = apoio.entra(cliente, conta)
    r = _enviar(cliente, csrf, ficha["id"], 0)
    assert r.status_code == 403, r.text
    assert _guardados(ficha["id"]) == []


def test_ca274_numero_repetido_no_banco_vira_409(cliente, sessao, ficha, monkeypatch):  # noqa: F811
    """A unique fecha a corrida que a trava deixasse passar: a mesma frase do 409."""
    from app.casos_de_uso import registrar_versao_da_documentacao as caso

    csrf = apoio.entra_com_papel(cliente, sessao)
    assert _documentar(cliente, csrf, ficha["id"], "https://wiki/v1", 0).status_code == 201
    monkeypatch.setattr(caso, "numero_da_versao_atual", lambda _s, _a: 0)
    r = _documentar(cliente, csrf, ficha["id"], "https://wiki/v2", 0)
    assert r.status_code == 409, r.text
    assert "Recarregue a ficha" in r.json()["detalhe"]


@precisa_do_azurite
@pytest.mark.parametrize("caso", sorted(PODEM))
def test_ca274_owner_e_superusuario_enviam_link_e_arquivo(
    cliente, sessao, blob_ligado, caso  # noqa: F811
):
    ficha_do_caso, pede = _cenario(cliente, sessao, caso)  # noqa: F811
    limpar_todos()
    csrf = apoio.entra(cliente, pede)
    assert _documentar(cliente, csrf, ficha_do_caso["id"], "https://wiki/v1", 0).status_code == 201
    r = _enviar(cliente, csrf, ficha_do_caso["id"], 1)
    assert r.status_code == 201, r.text
    assert r.json()["atual"]["numero"] == 2


@precisa_do_azurite
def test_ca274_leitor_baixa_a_versao_anterior(cliente, sessao, ficha, blob_ligado):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    primeira = _enviar(cliente, csrf, ficha["id"], 0).json()["atual"]
    assert _documentar(cliente, csrf, ficha["id"], "https://wiki/v2", 1).status_code == 201
    apoio.entra_com_papel(cliente, sessao, "comum")
    doc = _i10(cliente, ficha["id"])["documentacao"]
    assert doc["anteriores"][0]["evidencia_id"] == primeira["evidencia_id"]
    baixado = cliente.get(f"/api/ativos/{ficha['id']}/evidencias/{primeira['evidencia_id']}")
    assert baixado.status_code == 200
    assert baixado.content == PDF


def test_ca274_ativo_que_nao_existe_da_404(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    assert _documentar(cliente, csrf, uuid4(), "https://wiki/v1", 0).status_code == 404
    assert _enviar(cliente, csrf, uuid4(), 0).status_code == 404


def test_ca274_sem_o_token_csrf_da_403(cliente, sessao, ficha):  # noqa: F811
    apoio.entra_com_papel(cliente, sessao)
    assert _documentar(cliente, {}, ficha["id"], "https://wiki/v1", 0).status_code == 403
    assert _enviar(cliente, {}, ficha["id"], 0).status_code == 403
    assert _i10(cliente, ficha["id"])["documentacao"]["atual"] is None


def test_ca274_corpo_acima_do_teto_da_413(cliente, sessao, ficha):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    r = cliente.post(
        f"/api/ativos/{ficha['id']}/documentacao/arquivo",
        content=b"x",
        headers={
            **csrf,
            "Content-Length": str(1024 * 1024 * 1024),
            "Content-Type": "multipart/form-data",
        },
    )
    assert r.status_code == 413


def test_ca274_leitor_e_anonimo_nao_enviam_arquivo(cliente, sessao, ficha):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao, "comum")
    assert _enviar(cliente, csrf, ficha["id"], 0).status_code == 403
    cliente.cookies.clear()
    assert _enviar(cliente, {}, ficha["id"], 0).status_code == 401


def test_ca274_o_banco_recusa_numero_repetido_e_versao_incoerente(sessao, ficha):  # noqa: F811
    """A unique do número fecha a corrida que a trava deixasse passar."""
    sql = text(
        "insert into documentacao_versao (ativo_id, numero, tipo, url) values (:a, :n, :t, :u)"
    )
    sessao.execute(sql, {"a": ficha["id"], "n": 1, "t": "link", "u": "https://wiki/x"})
    recusadas = [
        (1, "link", "https://wiki/y"),
        (2, "link", "wiki sem protocolo"),
        (3, "arquivo", None),
        (4, "arquivo", "https://wiki/z"),
        (0, "link", "https://wiki/w"),
    ]
    for numero, tipo, url in recusadas:
        with pytest.raises(IntegrityError), sessao.begin_nested():
            sessao.execute(sql, {"a": ficha["id"], "n": numero, "t": tipo, "u": url})
