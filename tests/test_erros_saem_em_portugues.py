"""Todo erro sai com `detalhe`: é o único campo que o front lê."""

from fastapi.testclient import TestClient
from pydantic import BaseModel

from main import criar_app


class Corpo(BaseModel):
    nome: str


app = criar_app()


@app.post("/api/_teste_validacao", include_in_schema=False)
def _rota(corpo: Corpo) -> dict[str, str]:
    return {"nome": corpo.nome}


cliente = TestClient(app)


def test_rota_inexistente_tem_detalhe():
    resposta = cliente.get("/api/nao-existe")
    assert resposta.status_code == 404
    assert "detalhe" in resposta.json() and "detail" not in resposta.json()


def test_validacao_tem_detalhe_e_campo():
    resposta = cliente.post("/api/_teste_validacao", json={})
    assert resposta.status_code == 422
    corpo = resposta.json()
    assert corpo["campo"] == "nome"
    assert corpo["detalhe"]
    assert "detail" not in corpo


def test_sso_desligado_tem_detalhe():
    resposta = cliente.get("/api/auth/callback", follow_redirects=False)
    assert resposta.status_code == 503
    assert "SSO" in resposta.json()["detalhe"]


def test_entrar_com_sso_desligado_volta_para_a_tela_com_um_codigo():
    resposta = cliente.get("/api/auth/login", follow_redirects=False)
    assert resposta.status_code == 303
    assert resposta.headers["location"] == "/?erro=sso_indisponivel"
