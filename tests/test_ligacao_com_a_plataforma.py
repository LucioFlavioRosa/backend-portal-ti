"""A ligação de cada ativo com a plataforma da varredura (Databricks), pela marca na ficha.

Arquivos sintéticos da coleta (os de `test_coleta_databricks`), enviados e aplicados pela API; a
plataforma é marcada pela rota de identificadores, e as duas fichas são lidas pela API.
"""

from __future__ import annotations

from uuid import UUID

import pytest
from sqlalchemy import func, select

from app.banco.sessao import obter_sessao
from app.banco.tabelas_ativos import Ativo, AtivoIdentificador, DetalheDaVarredura
from app.casos_de_uso import sugestoes_da_varredura as sv
from app.dominio.erros import RegraViolada
from main import app
from tests import apoio_de_ativos as apoio
from tests.test_aplicar_varredura_azure_entra import _da_carga, _identificar
from tests.test_aplicar_varredura_azure_entra import _importar as importar_bruta
from tests.test_casamento_entre_fontes import APP_DADOS, _uso_do_aplicativo
from tests.test_coleta_databricks import (
    PROIBIDOS,
    _arquivo,
    _coleta,
    _detalhes,
    _identificador,
    _importar,
    _tabela,
    ativos,
)
from tests.test_dados_da_sugestao import _confirmar
from tests.test_manter_dependencias import _ativo, _cache_limpo, area, cliente, csrf, sessao

__all__ = ["_cache_limpo", "area", "ativos", "cliente", "csrf", "sessao"]

TIPO = "plataforma_da_varredura"
NOME = "Plataforma de Dados Teste"


def _marcar(cliente, csrf, ativo, valor="Databricks"):
    r = cliente.post(
        f"/api/ativos/{ativo['id']}/identificadores",
        json={"tipo": TIPO, "valor": valor},
        headers=csrf,
    )
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture
def plataforma(cliente, csrf, area):
    return _ativo(cliente, csrf, area, nome=NOME)


def _ficha(cliente, ativo):
    r = cliente.get(f"/api/ativos/{ativo['id']}")
    assert r.status_code == 200, r.text
    return r.json()


def _com_a_plataforma(cliente, ativo, plataforma) -> dict[str, list[dict]]:
    """As ligações de dados do ativo com a plataforma, como a ficha dele as mostra."""
    deps = _ficha(cliente, ativo)["dependencias"]
    return {
        "recebe": [d for d in deps["recebe"] if d["origem_id"] == plataforma["id"]],
        "envia": [d for d in deps["envia"] if d["destino_id"] == plataforma["id"]],
    }


def test_ca1_o_formato_aceita_so_databricks(cliente, csrf, plataforma):
    r = cliente.post(
        f"/api/ativos/{plataforma['id']}/identificadores",
        json={"tipo": TIPO, "valor": "snowflake"},
        headers=csrf,
    )
    assert r.status_code == 422, r.text
    # A letra parecida de outro alfabeto passaria no `(?i)` e não seria achada depois.
    r = cliente.post(
        f"/api/ativos/{plataforma['id']}/identificadores",
        json={"tipo": TIPO, "valor": "databr\u0131cks"},
        headers=csrf,
    )
    assert r.status_code == 422, r.text
    assert _marcar(cliente, csrf, plataforma, " DataBricks ")["valor"] == "DataBricks"


def test_ca1_o_sentido_vem_dos_detalhes(cliente, csrf, ativos, plataforma):
    vendas, fin, app = ativos
    _marcar(cliente, csrf, plataforma)
    aplicada = _importar(cliente, csrf, _coleta())

    # Vendas lê e escreve pedidos: as duas ligações.
    v = _com_a_plataforma(cliente, vendas, plataforma)
    (recebe,), (envia,) = v["recebe"], v["envia"]
    assert recebe["a_confirmar"] and envia["a_confirmar"]
    assert recebe["fonte"] == envia["fonte"] == "varredura:databricks"
    assert recebe["varredura"]["em"] == "2026-11-04"
    assert recebe["varredura"]["evidencia"] == "1 job, 1 tabela de leitura na coleta de 04/11/2026"
    # O job 303 escreve em pedidos (linhagem de um arquivo para a tabela).
    assert envia["varredura"]["evidencia"] == "1 job, 1 tabela de escrita na coleta de 04/11/2026"
    # Financeiro só escreve; o job do integrador lê pedidos e escreve a razão.
    f = _com_a_plataforma(cliente, fin, plataforma)
    assert (len(f["recebe"]), len(f["envia"])) == (0, 1)
    a = _com_a_plataforma(cliente, app, plataforma)
    assert a["envia"][0]["varredura"]["evidencia"] == "1 job de escrita na coleta de 04/11/2026"
    assert (len(a["recebe"]), len(a["envia"])) == (1, 1)

    resumo = aplicada["aplicacao"]["por_grupo"]["detalhe_databricks"]
    assert resumo["ligacoes_sugerida"] == 5
    assert "ligacoes_sem_o_ativo_databricks" not in resumo
    # A evidência leva só contagens: nada de pessoa, caminho, schema, tabela ou job.
    evidencias = " ".join(
        d["varredura"]["evidencia"]
        for ativo in (vendas, fin, app)
        for lado in _com_a_plataforma(cliente, ativo, plataforma).values()
        for d in lado
    )
    for proibido in (*PROIBIDOS, "cat.", "pedidos", "razao", "carga silver", "303"):
        assert proibido not in evidencias


def test_ca1_sem_sentido_vale_da_plataforma_para_o_ativo(cliente, csrf, ativos, plataforma):
    vendas, _, _ = ativos
    _marcar(cliente, csrf, plataforma)
    so_tabelas = {
        "dbx_tabelas": _arquivo(
            "dbx_tabelas", _tabela("cat.vendas.pedidos"), _tabela("cat.vendas.clientes")
        )
    }
    _importar(cliente, csrf, so_tabelas)
    v = _com_a_plataforma(cliente, vendas, plataforma)
    assert v["envia"] == []
    (recebe,) = v["recebe"]
    assert recebe["varredura"]["evidencia"] == "2 tabelas na coleta de 04/11/2026"


def test_ca2_as_duas_fichas_leem_a_mesma_ligacao(cliente, csrf, ativos, plataforma):
    vendas, fin, _ = ativos
    _marcar(cliente, csrf, plataforma)
    _importar(cliente, csrf, _coleta())
    # A mesma coleta de novo não repete a caixa.
    _importar(cliente, csrf, _coleta())

    v = _com_a_plataforma(cliente, vendas, plataforma)
    deps = _ficha(cliente, plataforma)["dependencias"]
    envia_para_vendas = [d for d in deps["envia"] if d["destino_id"] == vendas["id"]]
    recebe_de_vendas = [d for d in deps["recebe"] if d["origem_id"] == vendas["id"]]
    assert [d["id"] for d in envia_para_vendas] == [d["id"] for d in v["recebe"]]
    assert [d["id"] for d in recebe_de_vendas] == [d["id"] for d in v["envia"]]
    assert envia_para_vendas[0]["destino_nome"] == vendas["nome"]
    assert any(d["origem_id"] == fin["id"] for d in deps["recebe"])


def test_ca3_marcar_depois_liga_o_que_ja_entrou(cliente, csrf, sessao, ativos, plataforma):
    vendas, _, app = ativos
    aplicada = _importar(cliente, csrf, _coleta())
    assert aplicada["aplicacao"]["por_grupo"]["detalhe_databricks"][
        "ligacoes_sem_o_ativo_databricks"
    ] == 3
    assert _com_a_plataforma(cliente, vendas, plataforma) == {"recebe": [], "envia": []}

    _marcar(cliente, csrf, plataforma)
    sessao.expire_all()
    pedidos = _detalhes(sessao, vendas["id"])[("tabela", "cat.vendas.pedidos")]
    assert str(pedidos.outro_id) == plataforma["id"]
    assert pedidos.ligacao == f"{vendas['nome']} → {NOME}"
    v = _com_a_plataforma(cliente, vendas, plataforma)
    assert (len(v["recebe"]), len(v["envia"])) == (1, 1)
    assert v["recebe"][0]["varredura"]["em"] == "2026-11-04"
    assert len(_com_a_plataforma(cliente, app, plataforma)["recebe"]) == 1


def test_ca4_o_nome_databricks_sem_a_marca_nao_e_a_plataforma(cliente, csrf, sessao, area, ativos):
    vendas, _, _ = ativos
    pelo_nome = _ativo(cliente, csrf, area, nome="Databricks")
    aplicada = _importar(cliente, csrf, _coleta())
    assert _detalhes(sessao, vendas["id"])[("tabela", "cat.vendas.pedidos")].outro_id is None
    resumo = aplicada["aplicacao"]["por_grupo"]["detalhe_databricks"]
    assert resumo["ligacoes_sem_o_ativo_databricks"] == 3
    assert _com_a_plataforma(cliente, vendas, pelo_nome) == {"recebe": [], "envia": []}


def test_ca4_com_duas_marcas_nenhuma_vale(cliente, csrf, sessao, area, ativos, plataforma):
    vendas, _, _ = ativos
    outra = _ativo(cliente, csrf, area, nome="Outra Plataforma Teste")
    _marcar(cliente, csrf, plataforma)
    criado = _marcar(cliente, csrf, outra)
    assert [a["ativo_id"] for a in criado["avisos"]] == [plataforma["id"]]
    aplicada = _importar(cliente, csrf, _coleta())
    resumo = aplicada["aplicacao"]["por_grupo"]["detalhe_databricks"]
    assert resumo["ligacoes_sem_o_ativo_databricks"] == 3
    assert "ligacoes_sugerida" not in resumo
    for p in (plataforma, outra):
        assert _com_a_plataforma(cliente, vendas, p) == {"recebe": [], "envia": []}
    assert _detalhes(sessao, vendas["id"])[("tabela", "cat.vendas.pedidos")].outro_id is None


def test_ca4_a_descartada_nao_volta(cliente, csrf, ativos, plataforma):
    vendas, _, _ = ativos
    _marcar(cliente, csrf, plataforma)
    _importar(cliente, csrf, _coleta())
    (recebe,) = _com_a_plataforma(cliente, vendas, plataforma)["recebe"]
    # O descarte é pela origem da ligação: a plataforma.
    ficha = _ficha(cliente, plataforma)
    r = cliente.post(
        f"/api/ativos/{plataforma['id']}/varredura/descarte",
        json={"versao": ficha["versao"], "itens": [{"alvo": "dependencia", "ref": recebe["id"]}]},
        headers=csrf,
    )
    assert r.status_code == 200, r.text

    nova = _importar(cliente, csrf, _coleta(), coletado_em="2026-11-20")
    assert nova["aplicacao"]["por_grupo"]["detalhe_databricks"]["ligacoes_ja_descartada"] == 1
    assert _com_a_plataforma(cliente, vendas, plataforma)["recebe"] == []


def test_ca3_o_ativo_renomeado_depois_da_importacao_tambem_liga(
    cliente, csrf, sessao, ativos, plataforma
):
    vendas, _, _ = ativos
    _importar(cliente, csrf, _coleta())
    sessao.get(Ativo, vendas["id"]).nome = "Vendas Renomeado Teste"
    sessao.flush()
    _marcar(cliente, csrf, plataforma)
    sessao.expire_all()
    pedidos = _detalhes(sessao, vendas["id"])[("tabela", "cat.vendas.pedidos")]
    assert str(pedidos.outro_id) == plataforma["id"]
    assert pedidos.ligacao == f"Vendas Renomeado Teste → {NOME}"


def test_ca3_os_detalhes_da_propria_plataforma_nao_apontam_para_ela(
    cliente, csrf, sessao, ativos, plataforma
):
    _identificador(sessao, plataforma["id"], "databricks_schema", "cat.plat")
    _marcar(cliente, csrf, plataforma)
    _importar(cliente, csrf, {"dbx_tabelas": _arquivo("dbx_tabelas", _tabela("cat.plat.base"))})
    base = _detalhes(sessao, plataforma["id"])[("tabela", "cat.plat.base")]
    assert base.outro_id is None
    assert _com_a_plataforma(cliente, plataforma, plataforma) == {"recebe": [], "envia": []}


def test_ca3_o_papel_da_aplicacao_atualiza_so_a_outra_ponta(sessao):
    """A suíte roda como superusuário: sem isto, a falta do direito só apareceria implantado."""

    def pode(coluna):
        return sessao.scalar(
            select(
                func.has_column_privilege("painel_app", "detalhe_da_varredura", coluna, "UPDATE")
            )
        )

    assert pode("outro_id") is True
    assert pode("ligacao") is True
    assert pode("nome") is False

def test_ca3_os_detalhes_da_regra_antiga_pelo_nome_passam_para_a_plataforma_marcada(
    cliente, csrf, sessao, area, ativos, plataforma
):
    vendas, _, _ = ativos
    _importar(cliente, csrf, _coleta())
    # Como a regra antiga gravava: a outra ponta era o ativo de nome Databricks.
    pelo_nome = _ativo(cliente, csrf, area, nome="Databricks")
    for d in _detalhes(sessao, vendas["id"]).values():
        d.outro_id = pelo_nome["id"]
        d.ligacao = f"{vendas['nome']} → Databricks"
    sessao.flush()

    _marcar(cliente, csrf, plataforma)
    sessao.expire_all()
    pedidos = _detalhes(sessao, vendas["id"])[("tabela", "cat.vendas.pedidos")]
    assert str(pedidos.outro_id) == plataforma["id"]
    assert pedidos.ligacao == f"{vendas['nome']} → {NOME}"
    assert len(_com_a_plataforma(cliente, vendas, plataforma)["recebe"]) == 1


def test_ca4_o_owner_nao_marca_a_plataforma(cliente, csrf, sessao, plataforma):
    owner = apoio.entra(cliente, apoio.owner(sessao, plataforma["id"]))
    meu = plataforma
    r = cliente.post(
        f"/api/ativos/{meu['id']}/identificadores",
        json={"tipo": TIPO, "valor": "databricks"},
        headers=owner,
    )
    assert r.status_code == 403, r.text
    assert "plataforma da varredura" in r.json()["detalhe"]

def test_ca1_os_dados_guardados_que_entram_ao_confirmar_tambem_ligam(
    cliente, csrf, sessao, plataforma
):
    ativo = _da_carga(sessao)
    _identificar(sessao, ativo, ("entra_app_id", APP_DADOS))
    _marcar(cliente, csrf, plataforma)
    importar_bruta(cliente, csrf, _uso_do_aplicativo("cat.alfa"))
    assert _com_a_plataforma(cliente, ativo, plataforma) == {"recebe": [], "envia": []}

    # Confirmar a sugestão faz o dado guardado entrar pelo aplicador dos detalhes.
    _confirmar(cliente, csrf, ativo, "cat.alfa")
    (recebe,) = _com_a_plataforma(cliente, ativo, plataforma)["recebe"]
    assert recebe["a_confirmar"]
    assert recebe["varredura"]["evidencia"] == "1 tabela de leitura na coleta de 09/12/2026"

def test_ca3_marcar_e_tudo_ou_nada(cliente, csrf, sessao, ativos, plataforma, monkeypatch):
    vendas, _, _ = ativos
    _importar(cliente, csrf, _coleta())
    sugerir = sv.sugerir_dependencia
    chamadas = []

    def recusa_a_segunda(*args, **kwargs):
        chamadas.append(1)
        if len(chamadas) == 2:
            raise RegraViolada("recusada no teste")
        return sugerir(*args, **kwargs)

    def como_na_api():
        # Como `obter_sessao`: a exceção desfaz o pedido inteiro (aqui, num savepoint).
        pedido = sessao.begin_nested()
        try:
            yield sessao
            pedido.commit()
        except Exception:
            pedido.rollback()
            raise

    monkeypatch.setattr(sv, "sugerir_dependencia", recusa_a_segunda)
    monkeypatch.setitem(app.dependency_overrides, obter_sessao, como_na_api)
    r = cliente.post(
        f"/api/ativos/{plataforma['id']}/identificadores",
        json={"tipo": TIPO, "valor": "databricks"},
        headers=csrf,
    )
    assert r.status_code == 422, r.text
    assert "plataforma da varredura" in r.json()["detalhe"]
    monkeypatch.undo()

    # Nada ficou: nem a marca, nem a outra ponta nos detalhes, nem a primeira sugestão.
    marcas = cliente.get(f"/api/ativos/{plataforma['id']}/identificadores").json()
    assert [m for m in marcas if m["tipo"] == TIPO] == []
    sessao.expire_all()
    assert {d.outro_id for d in _detalhes(sessao, vendas["id"]).values()} == {None}
    for a in ativos:
        assert _com_a_plataforma(cliente, a, plataforma) == {"recebe": [], "envia": []}


def test_ca3_o_mesmo_objeto_ja_ligado_a_plataforma_nao_impede_a_marca(
    cliente, csrf, sessao, ativos, plataforma
):
    vendas, _, _ = ativos
    _importar(cliente, csrf, _coleta())
    pedidos = _detalhes(sessao, vendas["id"])[("tabela", "cat.vendas.pedidos")]
    # O conciliador já gravou o mesmo objeto com o texto que a marca daria.
    sessao.add(
        DetalheDaVarredura(
            ativo_id=pedidos.ativo_id,
            outro_id=UUID(plataforma["id"]),
            fonte=pedidos.fonte,
            coletado_em=pedidos.coletado_em,
            ligacao=f"{vendas['nome']} → {NOME}",
            objeto=pedidos.objeto,
            nome=pedidos.nome,
        )
    )
    sessao.flush()
    _marcar(cliente, csrf, plataforma)
    sessao.expire_all()
    textos = sessao.scalars(
        select(DetalheDaVarredura.ligacao).where(
            DetalheDaVarredura.ativo_id == pedidos.ativo_id,
            DetalheDaVarredura.nome == pedidos.nome,
        )
    ).all()
    assert sorted(textos) == [f"{vendas['nome']} → Databricks", f"{vendas['nome']} → {NOME}"]

def test_ca3_o_texto_proprio_do_conciliador_fica_como_veio(
    cliente, csrf, sessao, area, ativos, plataforma
):
    vendas, _, _ = ativos
    _importar(cliente, csrf, _coleta())
    pelo_nome = _ativo(cliente, csrf, area, nome="Databricks")
    for d in _detalhes(sessao, vendas["id"]).values():
        d.outro_id = pelo_nome["id"]
        d.ligacao = "Vendas pelo lakehouse"
    sessao.flush()
    _marcar(cliente, csrf, plataforma)
    sessao.expire_all()
    pedidos = _detalhes(sessao, vendas["id"])[("tabela", "cat.vendas.pedidos")]
    assert (str(pedidos.outro_id), pedidos.ligacao) == (pelo_nome["id"], "Vendas pelo lakehouse")


def test_ca3_a_plataforma_que_apontava_para_si_pela_regra_antiga_deixa_de_apontar(
    cliente, csrf, sessao, plataforma
):
    _identificador(sessao, plataforma["id"], "databricks_schema", "cat.plat")
    _importar(cliente, csrf, {"dbx_tabelas": _arquivo("dbx_tabelas", _tabela("cat.plat.base"))})
    base = _detalhes(sessao, plataforma["id"])[("tabela", "cat.plat.base")]
    base.outro_id = plataforma["id"]
    sessao.flush()
    _marcar(cliente, csrf, plataforma)
    sessao.expire_all()
    assert _detalhes(sessao, plataforma["id"])[("tabela", "cat.plat.base")].outro_id is None


def test_ca4_o_owner_nao_tira_a_marca(cliente, csrf, sessao, plataforma):
    marca = _marcar(cliente, csrf, plataforma)
    owner = apoio.entra(cliente, apoio.owner(sessao, plataforma["id"]))
    r = cliente.delete(
        f"/api/ativos/{plataforma['id']}/identificadores/{marca['id']}", headers=owner
    )
    assert r.status_code == 403, r.text
    assert sessao.get(AtivoIdentificador, UUID(marca["id"])) is not None


def test_ca3_de_dois_textos_antigos_do_mesmo_objeto_so_um_muda(
    cliente, csrf, sessao, ativos, plataforma
):
    vendas, _, _ = ativos
    _importar(cliente, csrf, _coleta())
    pedidos = _detalhes(sessao, vendas["id"])[("tabela", "cat.vendas.pedidos")]
    # O mesmo objeto gravado de novo com o nome que o ativo tinha antes.
    sessao.add(
        DetalheDaVarredura(
            ativo_id=pedidos.ativo_id,
            fonte=pedidos.fonte,
            coletado_em=pedidos.coletado_em,
            ligacao="Nome Antigo → Databricks",
            objeto=pedidos.objeto,
            nome=pedidos.nome,
        )
    )
    sessao.flush()
    _marcar(cliente, csrf, plataforma)
    sessao.expire_all()
    linhas = sessao.execute(
        select(DetalheDaVarredura.ligacao, DetalheDaVarredura.outro_id).where(
            DetalheDaVarredura.ativo_id == pedidos.ativo_id,
            DetalheDaVarredura.nome == pedidos.nome,
        )
    ).all()
    assert len(linhas) == 2
    assert sum(outro == UUID(plataforma["id"]) for _, outro in linhas) == 1
    assert sum(outro is None for _, outro in linhas) == 1


def test_ca3_a_plataforma_deixa_de_apontar_para_o_databricks_da_regra_antiga(
    cliente, csrf, sessao, area, plataforma
):
    _identificador(sessao, plataforma["id"], "databricks_schema", "cat.plat")
    _importar(cliente, csrf, {"dbx_tabelas": _arquivo("dbx_tabelas", _tabela("cat.plat.base"))})
    pelo_nome = _ativo(cliente, csrf, area, nome="Databricks")
    base = _detalhes(sessao, plataforma["id"])[("tabela", "cat.plat.base")]
    base.outro_id = UUID(pelo_nome["id"])
    sessao.flush()
    _marcar(cliente, csrf, plataforma)
    sessao.expire_all()
    base = _detalhes(sessao, plataforma["id"])[("tabela", "cat.plat.base")]
    assert (base.outro_id, base.ligacao) == (None, f"{NOME} → Databricks")
