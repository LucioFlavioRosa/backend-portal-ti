"""Planilha de ativos: baixar, simular e aplicar pela API (CA-380 a CA-384)."""

# ruff: noqa: F401, F811

import io
import re
from datetime import UTC, datetime, timedelta

import pytest
from openpyxl import Workbook, load_workbook
from sqlalchemy import func, select

from app.banco.tabelas_ativos import Ativo, AtivoAuditoria, ImportacaoDaVarredura
from app.dominio import planilha_de_ativos as p
from tests import apoio_de_ativos as apoio
from tests.test_manter_dependencias import _ativo, _cache_limpo, area, cliente, csrf, sessao

BAIXAR = "/api/ativos/planilha"
SIMULAR = "/api/ativos/planilha/simulacao"
HISTORICO = "/api/ativos/planilha/importacoes"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _rotulo(chave: str) -> str:
    return p.ROTULOS[chave]


def _baixar(cliente) -> bytes:
    r = cliente.get(BAIXAR)
    assert r.status_code == 200, r.text
    return r.content


def _editar(conteudo: bytes, edicoes: dict[str, dict[str, str]] | None = None, novas=()) -> bytes:
    """Muda células do download: `edicoes` por código do ativo (chave → texto) e linhas novas."""
    pasta = load_workbook(io.BytesIO(conteudo))
    aba = pasta[p.ABA_DOS_ATIVOS]
    coluna = {c.value: c.column for c in aba[1]}
    for linha in aba.iter_rows(min_row=2):
        codigo = linha[coluna[_rotulo("codigo")] - 1].value
        for chave, texto in (edicoes or {}).get(codigo, {}).items():
            aba.cell(row=linha[0].row, column=coluna[_rotulo(chave)], value=texto)
    for nova in novas:
        ultima = aba.max_row + 1
        for chave, texto in nova.items():
            aba.cell(row=ultima, column=coluna[_rotulo(chave)], value=texto)
    saida = io.BytesIO()
    pasta.save(saida)
    return saida.getvalue()


def _subir(cliente, csrf, conteudo, nome="ativos.xlsx"):
    return cliente.post(SIMULAR, files={"arquivo": (nome, conteudo, XLSX)}, headers=csrf)


def _aplicar(cliente, csrf, iid, conteudo):
    return cliente.post(
        f"/api/ativos/planilha/{iid}/aplicacao",
        files={"arquivo": ("ativos.xlsx", conteudo, XLSX)},
        headers=csrf,
    )


def _itens(resposta) -> dict[str, dict]:
    """Os itens por código, ou por nome nas linhas novas."""
    return {i["codigo"] or i["nome"]: i for i in resposta.json()["itens"]}


def _versoes(sessao, *codigos) -> dict[str, int]:
    return {
        c: sessao.scalar(select(Ativo.versao).where(Ativo.codigo == c)) for c in codigos
    }


# -- baixar ---------------------------------------------------------------------------------


def test_baixar_traz_as_tres_abas_o_nome_do_arquivo_e_as_listas_suspensas(
    cliente, csrf, area, sessao
):
    a = _ativo(cliente, csrf, area)
    r = cliente.get(BAIXAR)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith(XLSX)
    assert re.fullmatch(
        r'attachment; filename="ativos-\d{4}-\d{2}-\d{2}\.xlsx"', r.headers["content-disposition"]
    )
    pasta = load_workbook(io.BytesIO(r.content))
    assert pasta.sheetnames == ["Ativos", "Listas", "Como preencher"]
    ativos = pasta["Ativos"]
    cabecalho = [c.value for c in ativos[1]]
    assert cabecalho[:2] == ["Código (não editar)", "Versão (não editar)"]
    assert cabecalho == [c.rotulo for c in p.COLUNAS]
    assert ativos.data_validations.dataValidation, "as listas viram lista suspensa"
    linha = next(r for r in ativos.iter_rows(min_row=2, values_only=True) if r[0] == a["codigo"])
    assert linha[1] == a["versao"] and linha[2] == a["nome"]


def test_baixar_e_para_todos_que_leem_e_exige_sessao(cliente, sessao, csrf):
    assert cliente.get(BAIXAR).status_code == 200
    for papel in ("comum", "owner"):
        apoio.entra_com_papel(cliente, sessao, papel)
        assert cliente.get(BAIXAR).status_code == 200
    cliente.cookies.clear()
    assert cliente.get(BAIXAR).status_code == 401


def test_texto_que_parece_formula_sai_protegido_e_volta_sem_mudar(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area, descricao="=1+1 e mais texto")
    pasta = load_workbook(io.BytesIO(_baixar(cliente)))
    valores = [c for r in pasta["Ativos"].iter_rows(min_row=2, values_only=True) for c in r]
    assert "'=1+1 e mais texto" in valores
    conteudo = _baixar(cliente)
    r = _subir(cliente, csrf, conteudo)
    assert _itens(r)[a["codigo"]]["acao"] == "sem_mudanca"


# -- CA-384: quem sobe ----------------------------------------------------------------------


@pytest.mark.parametrize("papel", ["comum", "owner", None])
def test_ca384_so_o_superusuario_sobe_e_os_outros_levam_403(cliente, csrf, area, sessao, papel):
    conteudo = _baixar(cliente)
    cabecalhos = apoio.entra_com_papel(cliente, sessao, papel)
    assert _subir(cliente, cabecalhos, conteudo).status_code == 403
    qualquer = "00000000-0000-0000-0000-000000000001"
    assert _aplicar(cliente, cabecalhos, qualquer, conteudo).status_code == 403
    assert cliente.get(HISTORICO).status_code == 403
    assert cliente.get(f"/api/ativos/planilha/{qualquer}/relatorio").status_code == 403


def test_ca384_o_superusuario_sobe_e_ve_o_historico(cliente, csrf, area):
    r = _subir(cliente, csrf, _baixar(cliente))
    assert r.status_code == 201, r.text
    historico = cliente.get(HISTORICO)
    assert historico.status_code == 200
    assert historico.json()[0]["id"] == r.json()["id"]
    assert historico.json()[0]["situacao"] == "simulada"


# -- CA-380: sem mudança, nada muda ----------------------------------------------------------


def test_ca380_a_planilha_baixada_e_subida_sem_mudanca_nao_altera_nenhum_ativo(
    cliente, csrf, area, sessao
):
    a, b = _ativo(cliente, csrf, area), _ativo(cliente, csrf, area)
    codigos = (a["codigo"], b["codigo"])
    antes = _versoes(sessao, *codigos)
    auditorias = sessao.scalar(select(func.count()).select_from(AtivoAuditoria))
    conteudo = _baixar(cliente)

    sim = _subir(cliente, csrf, conteudo)
    assert sim.status_code == 201, sim.text
    resumo = sim.json()["resumo"]
    assert resumo["sem_mudanca"] >= 2 and resumo["atualiza"] == resumo["cria"] == 0
    assert resumo["recusada"] == 0, [i for i in sim.json()["itens"] if i["acao"] == "recusada"]

    ap = _aplicar(cliente, csrf, sim.json()["id"], conteudo)
    assert ap.status_code == 200, ap.text
    assert ap.json()["resumo"]["sem_mudanca"] >= 2 and ap.json()["resumo"]["atualiza"] == 0
    assert _versoes(sessao, *codigos) == antes
    assert sessao.scalar(select(func.count()).select_from(AtivoAuditoria)) == auditorias


def test_simular_nao_grava_nas_fichas_e_aplicar_grava(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area, criticidade="Média")
    conteudo = _editar(_baixar(cliente), {a["codigo"]: {"criticidade": "Alta"}})
    sim = _subir(cliente, csrf, conteudo)
    assert _itens(sim)[a["codigo"]]["acao"] == "atualiza"
    assert sessao.scalar(select(Ativo.criticidade).where(Ativo.codigo == a["codigo"])) == "Média"
    assert _aplicar(cliente, csrf, sim.json()["id"], conteudo).status_code == 200
    sessao.expire_all()
    assert sessao.scalar(select(Ativo.criticidade).where(Ativo.codigo == a["codigo"])) == "Alta"


# -- CA-381: editar uma célula muda só aquele campo, com o autor ------------------------------


def test_ca381_editar_uma_celula_muda_so_aquele_campo_e_o_historico_diz_quem(
    cliente, csrf, area, sessao
):
    a = _ativo(cliente, csrf, area, criticidade="Média", tolerancia="Até 1 dia")
    antes = cliente.get(f"/api/ativos/{a['id']}").json()
    conteudo = _editar(_baixar(cliente), {a["codigo"]: {"criticidade": "Alta"}})
    sim = _subir(cliente, csrf, conteudo).json()
    item = next(i for i in sim["itens"] if i["codigo"] == a["codigo"])
    assert item["acao"] == "atualiza" and item["campos"] == ["Criticidade"]

    assert _aplicar(cliente, csrf, sim["id"], conteudo).status_code == 200
    depois = cliente.get(f"/api/ativos/{a['id']}").json()
    assert depois["versao"] == antes["versao"] + 1
    assert depois["paisagem"]["criticidade"] == "Alta"
    for campo in ("descricao", "tolerancia", "torre_id", "owner_id", "cmdb_codigo", "situacao"):
        assert depois["paisagem"][campo] == antes["paisagem"][campo], campo
    mudou = sessao.execute(
        select(AtivoAuditoria.campo, AtivoAuditoria.usuario_id).where(
            AtivoAuditoria.ativo_id == a["id"], AtivoAuditoria.tabela == "ativo"
        )
    ).all()
    assert ("criticidade", sessao.scalar(select(ImportacaoDaVarredura.simulada_por))) in mudou


def test_celula_vazia_mantem_o_valor_e_nao_sei_marca_o_campo(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area, cmdb_codigo="CI-77")
    conteudo = _editar(
        _baixar(cliente),
        {a["codigo"]: {"cmdb_codigo": "", "tecnico": "Não sei", "criticidade": "não sei"}},
    )
    sim = _subir(cliente, csrf, conteudo).json()
    item = next(i for i in sim["itens"] if i["codigo"] == a["codigo"])
    assert item["campos"] == ["Criticidade", "Responsável técnico"]
    assert _aplicar(cliente, csrf, sim["id"], conteudo).status_code == 200
    ficha = cliente.get(f"/api/ativos/{a['id']}").json()
    assert ficha["paisagem"]["cmdb_codigo"] == "CI-77"
    assert ficha["paisagem"]["criticidade"] is None
    assert {"criticidade", "responsavel_tecnico"} <= set(
        sessao.scalar(select(Ativo.campos_nao_sei).where(Ativo.codigo == a["codigo"]))
    )
    # Subir o mesmo estado de novo não muda nada.
    de_novo = _subir(cliente, csrf, _baixar(cliente)).json()
    assert next(i for i in de_novo["itens"] if i["codigo"] == a["codigo"])["acao"] == "sem_mudanca"


def test_ativo_com_faltas_no_registro_aceita_a_mudanca_de_um_campo(cliente, csrf, area, sessao):
    """As faltas do registro viram pendência da ficha e não travam a planilha."""
    a = _ativo(cliente, csrf, area)
    sessao.execute(Ativo.__table__.update().where(Ativo.codigo == a["codigo"]).values(familia=None))
    sessao.expire_all()
    conteudo = _editar(_baixar(cliente), {a["codigo"]: {"cmdb_codigo": "CI-1"}})
    sim = _subir(cliente, csrf, conteudo).json()
    assert next(i for i in sim["itens"] if i["codigo"] == a["codigo"])["acao"] == "atualiza"


# -- CA-382: linha nova cria o ativo com pendências ---------------------------------------------


def test_ca382_linha_nova_cria_o_ativo_com_pendencias_e_classificacao_a_confirmar(
    cliente, csrf, area, sessao
):
    existente = _ativo(cliente, csrf, area)
    base = cliente.get(f"/api/ativos/{existente['id']}").json()
    torre = sessao.scalar(select(Ativo.torre_id).where(Ativo.codigo == existente["codigo"]))
    from app.banco.tabelas_organizacao import Pessoa, Torre

    nome_da_torre = sessao.get(Torre, torre).nome
    owner = sessao.get(Pessoa, base["paisagem"]["owner_id"])
    nova = {
        "nome": "Sistema criado pela planilha",
        "descricao": "Controla alguma coisa útil",
        "torre": nome_da_torre,
        "owner": owner.email,
    }
    conteudo = _editar(_baixar(cliente), novas=[nova])
    sim = _subir(cliente, csrf, conteudo).json()
    item = next(i for i in sim["itens"] if i["nome"] == nova["nome"])
    assert item["acao"] == "cria" and item["codigo"] is None, item
    com_o_nome = select(func.count()).select_from(Ativo).where(Ativo.nome == nova["nome"])
    assert sessao.scalar(com_o_nome) == 0

    assert _aplicar(cliente, csrf, sim["id"], conteudo).status_code == 200
    criado = sessao.scalar(select(Ativo).where(Ativo.nome == nova["nome"]))
    assert criado is not None
    assert criado.natureza is None and criado.situacao == "confirmar"
    assert str(criado.owner_id) == base["paisagem"]["owner_id"]
    ficha = cliente.get(f"/api/ativos/{criado.id}").json()
    assert ficha["pendencias"], "o que faltou vira pendência"
    # Subir de novo: o ativo agora existe, e a linha sem Código é nome repetido.
    repetida = _subir(cliente, csrf, conteudo).json()
    assert next(i for i in repetida["itens"] if i["nome"] == nova["nome"])["acao"] == "recusada"


def test_ca382_linha_nova_sem_o_minimo_e_recusada_com_o_que_falta(cliente, csrf, area):
    conteudo = _editar(_baixar(cliente), novas=[{"nome": "Só o nome"}])
    sim = _subir(cliente, csrf, conteudo).json()
    item = next(i for i in sim["itens"] if i["nome"] == "Só o nome")
    assert item["acao"] == "recusada"
    assert "O que faz" in item["motivo"] and "Torre" in item["motivo"] and "Owner" in item["motivo"]


# -- CA-383: a linha recusada sozinha, com o motivo -------------------------------------------


def test_ca383_versao_velha_e_valor_invalido_recusam_so_a_propria_linha(
    cliente, csrf, area, sessao
):
    velha, invalida, boa = (_ativo(cliente, csrf, area) for _ in range(3))
    conteudo = _editar(
        _baixar(cliente),
        {
            velha["codigo"]: {"criticidade": "Alta"},
            invalida["codigo"]: {"criticidade": "Altíssima"},
            boa["codigo"]: {"cmdb_codigo": "CI-BOA"},
        },
    )
    # Alguém altera o ativo no portal depois do download.
    sessao.execute(
        Ativo.__table__.update()
        .where(Ativo.codigo == velha["codigo"])
        .values(versao=velha["versao"] + 1)
    )
    sim = _subir(cliente, csrf, conteudo)
    itens = _itens(sim)
    assert itens[velha["codigo"]]["acao"] == "recusada"
    assert "alterado no portal depois do download" in itens[velha["codigo"]]["motivo"].lower()
    assert itens[invalida["codigo"]]["acao"] == "recusada"
    assert "Altíssima" in itens[invalida["codigo"]]["motivo"]
    assert itens[boa["codigo"]]["acao"] == "atualiza"

    ap = _aplicar(cliente, csrf, sim.json()["id"], conteudo)
    assert ap.status_code == 200
    sessao.expire_all()
    assert sessao.scalar(select(Ativo.cmdb_codigo).where(Ativo.codigo == boa["codigo"])) == "CI-BOA"
    assert sessao.scalar(select(Ativo.criticidade).where(Ativo.codigo == velha["codigo"])) != "Alta"

    relatorio = cliente.get(f"/api/ativos/planilha/{sim.json()['id']}/relatorio?de=aplicacao")
    assert relatorio.status_code == 200
    assert relatorio.headers["content-type"].startswith("text/csv")
    texto = relatorio.content.decode("utf-8-sig")
    assert "alterado no portal depois do download" in texto.lower()
    assert "Altíssima" in texto


def test_ca383_torre_inexistente_nome_repetido_e_owner_fora_da_lista(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    outro = _ativo(cliente, csrf, area)
    from app.banco.tabelas_organizacao import Pessoa

    owner = sessao.get(Pessoa, cliente.get(f"/api/ativos/{a['id']}").json()["paisagem"]["owner_id"])
    base = {"descricao": "Faz uma coisa", "torre": "Torre que não existe", "owner": owner.email}
    conteudo = _editar(
        _baixar(cliente),
        {outro["codigo"]: {"owner": "ninguem@fora-da-lista.invalid"}},
        novas=[
            {"nome": "Nome da torre errada", **base},
            {"nome": a["nome"], **base | {"torre": "x"}},
        ],
    )
    itens = _subir(cliente, csrf, conteudo).json()["itens"]
    por_nome = {i["nome"]: i for i in itens}
    assert por_nome["Nome da torre errada"]["acao"] == "recusada"
    assert "Torre" in por_nome["Nome da torre errada"]["motivo"]
    outro_item = next(i for i in itens if i["codigo"] == outro["codigo"])
    assert outro_item["acao"] == "recusada"
    assert "perfil Owner" in outro_item["motivo"]


def test_nome_e_camada_de_ativo_existente_nao_mudam_pela_planilha(cliente, csrf, area):
    a = _ativo(cliente, csrf, area)
    conteudo = _editar(_baixar(cliente), {a["codigo"]: {"nome": "Outro nome"}})
    item = _itens(_subir(cliente, csrf, conteudo))[a["codigo"]]
    assert item["acao"] == "recusada" and "nome não muda" in item["motivo"]


def test_codigo_que_nao_existe_e_recusado(cliente, csrf, area):
    conteudo = _editar(
        _baixar(cliente),
        novas=[{"codigo": "nao-existe", "versao": "1", "nome": "Fantasma"}],
    )
    itens = _subir(cliente, csrf, conteudo).json()["itens"]
    fantasma = next(i for i in itens if i["codigo"] == "nao-existe")
    assert fantasma["acao"] == "recusada" and "não existe" in fantasma["motivo"]


# -- aplicar: o mesmo arquivo, uma vez, até 24 horas -------------------------------------------


def test_aplicar_exige_o_mesmo_arquivo_e_so_uma_vez(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    conteudo = _editar(_baixar(cliente), {a["codigo"]: {"cmdb_codigo": "CI-X"}})
    sim = _subir(cliente, csrf, conteudo).json()
    outro = _editar(_baixar(cliente), {a["codigo"]: {"cmdb_codigo": "CI-Y"}})
    r = _aplicar(cliente, csrf, sim["id"], outro)
    assert r.status_code == 422 and "mesmo arquivo" in r.json()["detalhe"]
    assert _aplicar(cliente, csrf, sim["id"], conteudo).status_code == 200
    assert _aplicar(cliente, csrf, sim["id"], conteudo).status_code == 409


def test_simulacao_com_mais_de_24_horas_nao_se_aplica(cliente, csrf, area, sessao):
    conteudo = _baixar(cliente)
    sim = _subir(cliente, csrf, conteudo).json()
    sessao.execute(
        ImportacaoDaVarredura.__table__.update().values(
            simulada_em=datetime.now(UTC) - timedelta(hours=25)
        )
    )
    r = _aplicar(cliente, csrf, sim["id"], conteudo)
    assert r.status_code == 422 and "24 horas" in r.json()["detalhe"]


def test_a_planilha_nao_aparece_na_importacao_da_varredura_e_vice_versa(cliente, csrf, area):
    sim = _subir(cliente, csrf, _baixar(cliente)).json()
    assert cliente.get("/api/importacoes-da-varredura").json() == []
    assert cliente.get(f"/api/importacoes-da-varredura/{sim['id']}").status_code == 404


# -- o arquivo ---------------------------------------------------------------------------------


def test_arquivo_que_nao_e_xlsx_e_422_com_frase_clara(cliente, csrf):
    r = _subir(cliente, csrf, b"ativo;alvo\n1;2\n", nome="ativos.csv")
    assert r.status_code == 422 and ".xlsx" in r.json()["detalhe"]
    r = _subir(cliente, csrf, b"PK\x03\x04lixo que nao e zip")
    assert r.status_code == 422 and ".xlsx" in r.json()["detalhe"]


def test_cabecalho_renomeado_ou_faltando_e_422_com_a_coluna(cliente, csrf):
    pasta = load_workbook(io.BytesIO(_baixar(cliente)))
    pasta["Ativos"]["K1"] = "Torre da TI"
    saida = io.BytesIO()
    pasta.save(saida)
    r = _subir(cliente, csrf, saida.getvalue())
    assert r.status_code == 422 and "Falta: Torre" in r.json()["detalhe"]


def test_planilha_sem_a_aba_ativos_e_422(cliente, csrf):
    pasta = Workbook()
    pasta.active.title = "Outra"
    saida = io.BytesIO()
    pasta.save(saida)
    r = _subir(cliente, csrf, saida.getvalue())
    assert r.status_code == 422 and "aba" in r.json()["detalhe"]


def test_mais_de_2000_linhas_e_422(cliente, csrf):
    pasta = Workbook()
    aba = pasta.active
    aba.title = "Ativos"
    aba.append([c.rotulo for c in p.COLUNAS])
    for i in range(p.LIMITE_DE_LINHAS + 1):
        aba.append(["", "", f"Ativo {i}"])
    saida = io.BytesIO()
    pasta.save(saida)
    r = _subir(cliente, csrf, saida.getvalue())
    assert r.status_code == 422 and "2000" in r.json()["detalhe"]


def test_arquivo_vazio_e_acima_de_10_mb_sao_422(cliente, csrf):
    assert _subir(cliente, csrf, b"").status_code == 422
    assert _subir(cliente, csrf, b"PK\x03\x04" + b"0" * (10 * 1024 * 1024 + 10)).status_code == 422
