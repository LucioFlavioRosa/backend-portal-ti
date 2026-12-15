"""O aviso de vários nomes chega à tela pelas sugestões e pela ficha (FN-2, C.3, D21, CA-336).

O aviso só informa: a pessoa não é apagada, separada nem ganha e-mail.
"""

from sqlalchemy import select

from app.banco.tabelas_ativos import Ativo
from app.banco.tabelas_organizacao import Pessoa
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao  # noqa: F401


def test_ca336_a_sugestao_de_pessoa_traz_o_aviso(cliente, sessao):  # noqa: F811
    apoio.entra_com_papel(cliente, sessao)
    s = apoio.sufixo()
    apoio.pessoa(sessao, nome=f"Ana {s} e Bia {s}", email=None)
    apoio.pessoa(sessao, nome=f"Caio {s}")
    r = cliente.get("/api/organizacao/sugestoes-de-pessoa", params={"q": s})
    assert r.status_code == 200, r.text
    assert {x["nome"]: x["parece_varias_pessoas"] for x in r.json()} == {
        f"Ana {s} e Bia {s}": True,
        f"Caio {s}": False,
    }


def test_ca336_a_ficha_avisa_no_responsavel_e_nada_muda(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    a = apoio.registrar(cliente, csrf)
    s = apoio.sufixo()
    varias = apoio.pessoa(sessao, nome=f"Ana {s}, Bia {s}", email=None)
    ativo = sessao.get(Ativo, a["id"])
    ativo.responsavel_tecnico_id = varias.id
    sessao.flush()

    ficha = cliente.get(f"/api/ativos/{a['id']}").json()

    assert ficha["paisagem"]["parece_varias_pessoas"] == ["responsavel_tecnico"]
    [gravada] = sessao.scalars(select(Pessoa).where(Pessoa.id == varias.id)).all()
    assert (gravada.nome, gravada.email) == (f"Ana {s}, Bia {s}", None)
    assert sessao.get(Ativo, a["id"]).responsavel_tecnico_id == varias.id


def test_ca336_a_ficha_sem_nome_composto_nao_avisa(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    a = apoio.registrar(cliente, csrf)
    ficha = cliente.get(f"/api/ativos/{a['id']}").json()
    assert ficha["paisagem"]["parece_varias_pessoas"] == []
