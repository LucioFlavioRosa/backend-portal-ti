"""CA-288: o histórico da ficha manda os nomes junto dos ids de torre, N2, líder e pessoas."""

# ruff: noqa: F401, F811

from app.banco.tabelas_ativos import Ativo
from app.banco.tabelas_organizacao import Torre
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao


def _alteracao(historico, campo, valor_novo=None):
    # Na transação do teste, toda a trilha tem o mesmo horário: o valor novo escolhe a linha.
    return next(
        i
        for i in historico
        if i["tipo"] == "alteracao"
        and i["campo"] == campo
        and (valor_novo is None or i["valor_novo"] == str(valor_novo))
    )


def test_ca288_campos_de_id_trazem_o_nome_de_antes_e_o_de_depois(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    ativo = sessao.get(Ativo, ficha["id"])
    torre_antes = ativo.torre_id
    nome_da_torre_antes = sessao.get(Torre, torre_antes).nome
    torre = apoio.torre(sessao)
    n2 = apoio.n2(sessao, torre.id)
    lider = apoio.lider(sessao, torre.id, "Líder Novo")
    owner = apoio.pessoa(sessao, nome="Owner Novo")
    tecnico = apoio.pessoa(sessao, nome="Técnica Nova")

    ativo.torre_id, ativo.n2_id, ativo.lider_da_torre_id = torre.id, n2.id, lider.id
    ativo.owner_id, ativo.responsavel_tecnico_id = owner.id, tecnico.id
    ativo.bp_n2_id = n2.id
    sessao.flush()

    h = cliente.get(f"/api/ativos/{ficha['id']}/historico").json()

    item = _alteracao(h, "torre_id", torre.id)
    assert (item["valor_anterior"], item["valor_novo"]) == (torre_antes, torre.id)
    assert (item["valor_anterior_nome"], item["valor_novo_nome"]) == (
        nome_da_torre_antes,
        torre.nome,
    )
    assert _alteracao(h, "n2_id", n2.id)["valor_novo_nome"] == n2.nome
    assert _alteracao(h, "bp_n2_id", n2.id)["valor_novo_nome"] == n2.nome
    assert _alteracao(h, "lider_da_torre_id", lider.id)["valor_novo_nome"] == "Líder Novo"
    assert _alteracao(h, "owner_id", owner.id)["valor_novo_nome"] == "Owner Novo"
    assert _alteracao(h, "responsavel_tecnico_id", tecnico.id)["valor_novo_nome"] == "Técnica Nova"


def test_ca288_campo_que_nao_e_id_vem_sem_nome(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    sessao.get(Ativo, ficha["id"]).descricao = "Outra descrição do ativo para o histórico"
    sessao.flush()

    item = _alteracao(cliente.get(f"/api/ativos/{ficha['id']}/historico").json(), "descricao")

    assert item["valor_novo"] == "Outra descrição do ativo para o histórico"
    assert item["valor_anterior_nome"] is None and item["valor_novo_nome"] is None
