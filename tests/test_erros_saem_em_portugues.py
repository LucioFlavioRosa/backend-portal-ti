"""Todo erro sai com `detalhe`: é o único campo que o front lê."""

from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.api.erros import frase_da_validacao
from app.esquemas.organizacao import Nome, PessoaNova
from main import criar_app


class Corpo(BaseModel):
    nome: str


class CorpoComRegras(BaseModel):
    nome: Nome
    torre_id: UUID
    quantidade: int = 0


app = criar_app()


@app.post("/api/_teste_validacao", include_in_schema=False)
def _rota(corpo: Corpo) -> dict[str, str]:
    return {"nome": corpo.nome}


@app.post("/api/_teste_pessoa", include_in_schema=False)
def _rota_pessoa(corpo: PessoaNova) -> dict[str, str | None]:
    return {"email": corpo.email}


@app.post("/api/_teste_regras", include_in_schema=False)
def _rota_regras(corpo: CorpoComRegras) -> dict[str, str]:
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


# -- a frase do 422 diz o campo e o que fazer (rodada de correções, item 13) -------------


def test_email_invalido_diz_o_campo_e_o_formato():
    resposta = cliente.post("/api/_teste_pessoa", json={"nome": "Fulana", "email": "fulana@"})

    assert resposta.status_code == 422
    assert resposta.json()["detalhe"] == "Confira o e-mail: use o formato nome@empresa.com."
    assert resposta.json()["campo"] == "email"


@pytest.mark.parametrize(
    ("corpo", "campo", "frase"),
    [
        ({"torre_id": str(UUID(int=1))}, "nome", "Preencha o campo “nome”."),
        (
            {"nome": "x", "torre_id": str(UUID(int=1))},
            "nome",
            "Confira o campo “nome”: use pelo menos 2 caracteres.",
        ),
        (
            {"nome": "x" * 201, "torre_id": str(UUID(int=1))},
            "nome",
            "Confira o campo “nome”: use no máximo 200 caracteres.",
        ),
        ({"nome": "Fulana", "torre_id": "abc"}, "torre_id", "Confira o campo “torre”."),
        (
            {"nome": "Fulana", "torre_id": str(UUID(int=1)), "quantidade": "muitos"},
            "quantidade",
            "Confira o campo “quantidade”.",
        ),
    ],
)
def test_validacao_diz_o_campo_sem_termo_tecnico(corpo, campo, frase):
    resposta = cliente.post("/api/_teste_regras", json=corpo)

    assert resposta.status_code == 422
    assert resposta.json()["campo"] == campo
    assert resposta.json()["detalhe"] == frase

@pytest.mark.parametrize(
    ("campo", "frase"),
    [
        ("bp_n2_id", "Preencha o campo “BP”."),
        ("n2_id", "Preencha o campo “N2”."),
        ("responsavel_tecnico_id", "Preencha o campo “responsável técnico”."),
        ("lider_da_torre_id", "Preencha o campo “líder da torre”."),
        ("descricao", "Preencha o campo “descrição”."),
        ("versao", "Preencha o campo “versão”."),
    ],
)
def test_o_rotulo_do_campo_sai_com_acento_e_sem_sigla_tecnica(campo, frase):
    assert frase_da_validacao({"type": "missing", "loc": ("body", campo)}) == frase


def test_sem_o_limite_no_ctx_a_frase_nao_quebra():
    erro = {"type": "string_too_short", "loc": ("body", "nome"), "ctx": {}}

    assert frase_da_validacao(erro) == "Confira o campo “nome”."


def test_a_frase_do_validador_vem_do_erro_e_nao_do_texto_do_pydantic():
    erro = {
        "type": "value_error",
        "loc": ("body", "nome"),
        "msg": "outro prefixo qualquer",
        "ctx": {"error": ValueError("Use um nome que diga o que o sistema faz.")},
    }

    assert frase_da_validacao(erro) == "Use um nome que diga o que o sistema faz."