"""Nomes para os campos de pessoa da estrutura: pessoas cadastradas e contas com acesso.

A busca é por palavras, em qualquer ordem, sem acento nem caixa: "Pessoa Grupo 1" acha
"Pessoa do Grupo 1".
"""

# ruff: noqa: F401, F811

from uuid import uuid4

from sqlalchemy import select

from app.banco.tabelas_acesso import Papel, Usuario
from app.banco.tabelas_organizacao import Pessoa
from tests.test_organizacao_http import _cache_limpo, _entra, _sufixo, cliente, sessao

ROTA = "/api/organizacao/sugestoes-de-pessoa"


def _conta(sessao, nome: str, *, papel: str | None = "leitura", ativo: bool = True) -> Usuario:
    p = sessao.scalars(select(Papel).where(Papel.codigo == papel)).first() if papel else None
    u = Usuario(
        entra_object_id=f"oid-{uuid4().hex}",
        email=f"{uuid4().hex[:10]}@exemplo.invalid",
        nome=nome,
        papel_id=p.id if p else None,
        ativo=ativo,
    )
    sessao.add(u)
    sessao.flush()
    return u


def _sugestoes(cliente, q: str) -> list[dict]:
    r = cliente.get(ROTA, params={"q": q})
    assert r.status_code == 200, r.text
    return r.json()


def test_conta_com_acesso_e_sugerida_pelas_palavras_em_qualquer_ordem(cliente, sessao):
    _entra(cliente, sessao)
    marca = _sufixo()
    conta = _conta(sessao, f"Pessoa do Grupo {marca}")
    achados = _sugestoes(cliente, f"Pessoa Grupo {marca}")
    assert [(s["nome"], s["email"], s["origem"]) for s in achados] == [
        (conta.nome, conta.email, "acesso")
    ]
    assert [s["nome"] for s in _sugestoes(cliente, f"{marca} grupo")] == [conta.nome]


def test_pessoa_cadastrada_e_achada_sem_acento_nem_caixa(cliente, sessao):
    _entra(cliente, sessao)
    marca = _sufixo()
    sessao.add(Pessoa(nome=f"Joana Conceição {marca}"))
    sessao.flush()
    achados = _sugestoes(cliente, f"CONCEICAO joana {marca}")
    assert [(s["nome"], s["origem"]) for s in achados] == [(f"Joana Conceição {marca}", "pessoa")]


def test_quem_esta_nas_duas_listas_aparece_uma_vez_como_pessoa(cliente, sessao):
    _entra(cliente, sessao)
    marca = _sufixo()
    conta = _conta(sessao, f"Dupla {marca}")
    sessao.add(Pessoa(nome=f"Dupla {marca}", email=conta.email.upper()))
    sessao.flush()
    assert [s["origem"] for s in _sugestoes(cliente, f"dupla {marca}")] == ["pessoa"]


def test_conta_sem_papel_ou_desativada_nao_e_sugerida(cliente, sessao):
    _entra(cliente, sessao)
    marca = _sufixo()
    _conta(sessao, f"Sem Papel {marca}", papel=None)
    _conta(sessao, f"Desativada {marca}", ativo=False)
    assert _sugestoes(cliente, marca) == []


def test_o_que_se_digita_e_texto_e_nao_curinga(cliente, sessao):
    _entra(cliente, sessao)
    marca = _sufixo()
    _conta(sessao, f"Carla 100% {marca}")
    assert [s["nome"] for s in _sugestoes(cliente, f"100% {marca}")] == [f"Carla 100% {marca}"]
    assert _sugestoes(cliente, f"%{marca}") == []
    assert _sugestoes(cliente, f"_{marca[1:]}") == []


def test_sem_texto_nao_sugere_ninguem(cliente, sessao):
    _entra(cliente, sessao)
    assert _sugestoes(cliente, "   ") == []


def test_so_quem_mantem_a_estrutura_ve_as_contas(cliente, sessao):
    _entra(cliente, sessao, "leitura")
    assert cliente.get(ROTA, params={"q": "a"}).status_code == 403


def test_busca_de_pessoas_tambem_e_por_palavras(cliente, sessao):
    """Os responsáveis dos ativos usam `/api/pessoas`: mesma regra de busca."""
    _entra(cliente, sessao, "leitura")
    marca = _sufixo()
    sessao.add(Pessoa(nome=f"Pessoa do Cadastro {marca}"))
    sessao.flush()
    r = cliente.get("/api/pessoas", params={"q": f"cadastro pessoa {marca}"})
    nomes = [p["nome"] for p in r.json()]
    assert nomes == [f"Pessoa do Cadastro {marca}"]
