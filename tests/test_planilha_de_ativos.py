"""Planilha de ativos: baixar, simular e aplicar pela API (CA-380 a CA-384)."""

# ruff: noqa: F401, F811

import io
import re
import time
import zipfile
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
    """O cabeçalho da coluna fixa; o que não é chave fixa já é o cabeçalho (pergunta)."""
    return p.ROTULOS.get(chave, chave)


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
    return {c: sessao.scalar(select(Ativo.versao).where(Ativo.codigo == c)) for c in codigos}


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
    assert cabecalho[: len(p.COLUNAS)] == [c.rotulo for c in p.COLUNAS]
    assert all(r.endswith(")") for r in cabecalho[len(p.COLUNAS) :]), "as perguntas da ficha"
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


def test_ca405_sem_camada_a_linha_nova_so_com_nome_e_o_que_faz_vai_para_a_classificacao(
    cliente, csrf, area, sessao
):
    assert "Camada (não editar)" not in _cabecalho_baixado(cliente)
    nova = {"nome": "Só o mínimo", "descricao": "Faz uma coisa útil"}
    conteudo = _editar(_baixar(cliente), novas=[nova])
    sim = _subir(cliente, csrf, conteudo).json()
    assert next(i for i in sim["itens"] if i["nome"] == "Só o mínimo")["acao"] == "cria"
    assert _aplicar(cliente, csrf, sim["id"], conteudo).status_code == 200
    criado = sessao.scalar(select(Ativo).where(Ativo.nome == "Só o mínimo"))
    fila = cliente.get("/api/fila-de-classificacao")
    assert fila.status_code == 200
    assert str(criado.id) in {i["id"] for i in fila.json()}, "na fila de classificação"
    assert criado.natureza is None and criado.situacao == "confirmar"
    assert criado.pai_id is None
    # Sem natureza, a planilha não escolhe camada: fica a que o registro dá a todo ativo
    # sem classificação (`camada_de` é nula e `registrar_completo` grava "app"), como no modal.
    assert criado.camada_arquitetura == "app"
    assert criado.torre_id is None and criado.owner_id is None
    assert cliente.get(f"/api/ativos/{criado.id}").json()["pendencias"]


def test_ca405_linha_nova_sem_o_que_faz_e_recusada_sem_pedir_camada(cliente, csrf, area):
    conteudo = _editar(_baixar(cliente), novas=[{"nome": "Só o nome"}])
    sim = _subir(cliente, csrf, conteudo).json()
    item = next(i for i in sim["itens"] if i["nome"] == "Só o nome")
    assert item["acao"] == "recusada"
    assert "O que faz" in item["motivo"] and "Camada" not in item["motivo"]


# -- CA-404: só as colunas do modal de registro ------------------------------------------------


def _pergunta_a_mais_no_catalogo(sessao) -> str:
    """Põe no catálogo uma pergunta ativa fora do modal; dá o cabeçalho que ela teria."""
    from app.banco.tabelas_vocabulario import Pergunta

    molde = sessao.get(Pergunta, "i8")
    sessao.add(
        Pergunta(
            id="x404", camada=molde.camada, secao=molde.secao, nivel=molde.nivel,
            texto="Pergunta a mais do teste", tipo_resposta="texto", ordem=1, destino="ficha",
        )
    )  # fmt: skip
    sessao.flush()
    return "Pergunta a mais do teste (x404)"


def _ids_das_perguntas(cabecalho: list[str]) -> list[str]:
    """O código entre parênteses de cada coluna de pergunta, depois das fixas."""
    return [re.search(r"\((\w+)\)$", h).group(1) for h in cabecalho[len(p.COLUNAS) :]]


def test_ca404_a_planilha_so_traz_as_colunas_do_modal_mesmo_com_pergunta_a_mais_no_catalogo(
    cliente, csrf, area, sessao, catalogo_antes_da_0042
):
    a_mais = _pergunta_a_mais_no_catalogo(sessao)
    pasta = load_workbook(io.BytesIO(_baixar(cliente)))
    cabecalho = [c.value for c in pasta["Ativos"][1]]
    assert cabecalho[: len(p.COLUNAS)] == [c.rotulo for c in p.COLUNAS]
    assert _ids_das_perguntas(cabecalho) == ["o2", "o2", "s4", "o3", "i8", "i10"]
    assert a_mais not in cabecalho and "Camada (não editar)" not in cabecalho
    listas = [c.value for c in pasta["Listas"][1]]
    assert a_mais not in listas and "Camada" not in listas
    apoio.entra_com_papel(cliente, sessao, "comum")
    assert _ids_das_perguntas(_cabecalho_baixado(cliente)) == ["o2", "o2", "s4", "o3", "i8", "i10"]


def test_ca404_documentacao_sim_sem_link_grava_so_a_resposta(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    i10 = _cabecalho(sessao, "i10")
    conteudo = _editar(_baixar(cliente), {a["codigo"]: {i10: "Sim"}})
    sim = _subir(cliente, csrf, conteudo)
    assert _itens(sim)[a["codigo"]]["campos"] == [i10], _itens(sim)[a["codigo"]]
    assert _aplicar(cliente, csrf, sim.json()["id"], conteudo).status_code == 200
    assert _resposta(sessao, a["codigo"], "i10").valor == "Sim"
    assert _itens(_subir(cliente, csrf, _baixar(cliente)))[a["codigo"]]["acao"] == "sem_mudanca"


# -- CA-406: planilha antiga, com colunas que saíram -------------------------------------------


def _com_colunas_antigas(conteudo: bytes, por_codigo: dict[str, dict[str, str]]) -> bytes:
    """O download com colunas que a planilha não tem, preenchidas por código (cabeçalho → texto)."""
    pasta = load_workbook(io.BytesIO(conteudo))
    aba = pasta[p.ABA_DOS_ATIVOS]
    cabecalhos = list(dict.fromkeys(c for antigas in por_codigo.values() for c in antigas))
    for cabecalho in cabecalhos:
        coluna = aba.max_column + 1
        aba.cell(row=1, column=coluna, value=cabecalho)
        for linha in aba.iter_rows(min_row=2):
            texto = por_codigo.get(linha[0].value, {}).get(cabecalho)
            if texto:
                aba.cell(row=linha[0].row, column=coluna, value=texto)
    saida = io.BytesIO()
    pasta.save(saida)
    return saida.getvalue()


def _conferir_sem_vazar(cliente, iid, de: str, resultado, codigo: str, proibidos) -> dict:
    """Confere um resultado e o CSV dele: 200, a linha com o aviso genérico e nenhum texto
    `proibido` (texto, código e resposta da restrita). Dá o item da linha."""
    item = _itens(resultado)[codigo]
    assert item["aviso"] == p.COLUNAS_IGNORADAS_SEM_NOME, de
    relatorio = cliente.get(f"/api/ativos/planilha/{iid}/relatorio?de={de}")
    assert relatorio.status_code == 200, de
    csv = relatorio.content.decode("utf-8-sig")
    linha = next(li for li in csv.splitlines() if f";{codigo};" in li)
    assert p.COLUNAS_IGNORADAS_SEM_NOME in linha, de
    for vazou in (resultado.text, csv):
        assert not [x for x in proibidos if x in vazou], f"a pergunta restrita vaza em {de}"
    return item


def _simular_e_aplicar_sem_vazar(
    cliente, csrf, conteudo, codigo: str, proibidos
) -> tuple[dict, dict]:
    """Simula e confere o sigilo antes de aplicar; aplica e confere de novo.

    Returns:
        O item da linha na simulação e na aplicação.
    """
    sim = _subir(cliente, csrf, conteudo)
    assert sim.status_code == 201, sim.text
    iid = sim.json()["id"]
    simulado = _conferir_sem_vazar(cliente, iid, "simulacao", sim, codigo, proibidos)
    aplicado = _aplicar(cliente, csrf, iid, conteudo)
    assert aplicado.status_code == 200, aplicado.text
    return simulado, _conferir_sem_vazar(cliente, iid, "aplicacao", aplicado, codigo, proibidos)


@pytest.mark.parametrize(
    "papel", ["plataforma", "superusuario"], ids=["sem_o_papel", "com_o_papel"]
)
def test_ca406_restrita_fora_do_modal_numa_planilha_antiga_e_ignorada_sem_vazar(
    cliente, csrf, area, sessao, catalogo_antes_da_0042, papel
):
    from app.banco.tabelas_vocabulario import Pergunta

    a = _ativo(cliente, csrf, area)
    o9 = sessao.get(Pergunta, "o9")
    o9.restrita_a = [papel]
    sessao.flush()
    texto = o9.texto
    conteudo = _com_colunas_antigas(
        _editar(_baixar(cliente), {a["codigo"]: {"cmdb_codigo": "CI-ANTIGA"}}),
        {a["codigo"]: {f"{texto} (o9)": "Até R$ 100 mil"}},
    )
    for item in _simular_e_aplicar_sem_vazar(
        cliente, csrf, conteudo, a["codigo"], (texto, "o9", "Até R$ 100 mil")
    ):
        assert item["acao"] == "atualiza" and item["campos"] == ["Código na CMDB"], item
    assert _resposta(sessao, a["codigo"], "o9") is None
    sessao.expire_all()
    cmdb = sessao.scalar(select(Ativo.cmdb_codigo).where(Ativo.codigo == a["codigo"]))
    assert cmdb == "CI-ANTIGA"


def test_ca406_planilha_antiga_com_colunas_que_sairam_e_aceita_e_avisa_as_ignoradas(
    cliente, csrf, area, sessao, catalogo_antes_da_0042
):
    from app.banco.tabelas_ativos import Resposta
    from app.banco.tabelas_vocabulario import Pergunta

    a, b = _ativo(cliente, csrf, area), _ativo(cliente, csrf, area)
    ativo = sessao.scalar(select(Ativo).where(Ativo.codigo == a["codigo"]))
    camada_antes = ativo.camada_arquitetura
    sessao.add(
        Resposta(ativo_id=ativo.id, pergunta_id="a2", valor="Agenda fixa", origem="declarada")
    )
    sessao.flush()
    a2 = f"{sessao.get(Pergunta, 'a2').texto} (a2)"
    conteudo = _com_colunas_antigas(
        _editar(_baixar(cliente), {a["codigo"]: {"cmdb_codigo": "CI-406"}}),
        {
            a["codigo"]: {"Camada (não editar)": "Dados", a2: "Outra resposta"},
            b["codigo"]: {"Camada (não editar)": "Dados"},
        },
    )
    sim = _subir(cliente, csrf, conteudo)
    assert sim.status_code == 201, sim.text
    itens = _itens(sim)
    assert itens[a["codigo"]]["acao"] == "atualiza", itens[a["codigo"]]
    assert itens[a["codigo"]]["campos"] == ["Código na CMDB"]
    assert itens[a["codigo"]]["aviso"] == p.COLUNAS_IGNORADAS_SEM_NOME, "a pergunta não é citada"
    assert itens[b["codigo"]]["acao"] == "sem_mudanca"
    assert "Camada (não editar)" in itens[b["codigo"]]["aviso"], "a coluna fixa que saiu é citada"
    assert _aplicar(cliente, csrf, sim.json()["id"], conteudo).status_code == 200
    sessao.expire_all()
    gravado = sessao.scalar(select(Ativo).where(Ativo.codigo == a["codigo"]))
    assert gravado.cmdb_codigo == "CI-406"
    assert gravado.camada_arquitetura == camada_antes
    assert _resposta(sessao, a["codigo"], "a2").valor == "Agenda fixa"


def test_ca406_cabecalho_antigo_de_restrita_do_modal_com_texto_mudado_e_ignorado_sem_vazar(
    cliente, csrf, area, sessao
):
    a = _ativo(cliente, csrf, area)
    _restrita(sessao, "o3", "plataforma")
    antigo = "Texto antigo do vencimento do contrato (o3)"
    conteudo = _com_colunas_antigas(
        _editar(_baixar(cliente), {a["codigo"]: {"cmdb_codigo": "CI-O3"}}),
        {a["codigo"]: {antigo: "2031-07"}},
    )
    for item in _simular_e_aplicar_sem_vazar(
        cliente, csrf, conteudo, a["codigo"], ("Texto antigo", "o3", "2031-07")
    ):
        assert item["acao"] == "atualiza" and item["campos"] == ["Código na CMDB"], item
    assert _resposta(sessao, a["codigo"], "o3") is None
    sessao.expire_all()
    cmdb = sessao.scalar(select(Ativo.cmdb_codigo).where(Ativo.codigo == a["codigo"]))
    assert cmdb == "CI-O3"


def test_ca404_complemento_que_o_catalogo_da_a_outra_pergunta_nao_vira_coluna_nem_grava(
    cliente, csrf, area, sessao
):
    a = _ativo(cliente, csrf, area)
    i8 = _ajustar_pergunta(sessao, "i8", rotulo_do_complemento="Onde fica o plano")
    assert "Onde fica o plano (i8)" not in _cabecalho_baixado(cliente)
    conteudo = _com_colunas_antigas(
        _editar(_baixar(cliente), {a["codigo"]: {i8: "Sim, testada"}}),
        {a["codigo"]: {"Onde fica o plano (i8)": "Num lugar"}},
    )
    sim = _subir(cliente, csrf, conteudo)
    item = _itens(sim)[a["codigo"]]
    assert item["acao"] == "atualiza" and item["campos"] == [i8], item
    assert _aplicar(cliente, csrf, sim.json()["id"], conteudo).status_code == 200
    resposta = _resposta(sessao, a["codigo"], "i8")
    assert resposta.valor == "Sim, testada" and not resposta.complemento


def test_ca404_complemento_gravado_sem_coluna_na_planilha_nao_e_apagado(
    cliente, csrf, area, sessao
):
    from app.banco.tabelas_ativos import Resposta

    a = _ativo(cliente, csrf, area)
    i10 = _ajustar_pergunta(sessao, "i10", rotulo_do_complemento="Onde está a documentação")
    ativo = sessao.scalar(select(Ativo).where(Ativo.codigo == a["codigo"]))
    sessao.add(
        Resposta(
            ativo_id=ativo.id, pergunta_id="i10", valor="Não", complemento="Na pasta do time",
            origem="declarada",
        )
    )  # fmt: skip
    sessao.flush()
    conteudo = _editar(_baixar(cliente), {a["codigo"]: {i10: "Sim"}})
    sim = _subir(cliente, csrf, conteudo)
    assert _itens(sim)[a["codigo"]]["campos"] == [i10], _itens(sim)[a["codigo"]]
    assert _aplicar(cliente, csrf, sim.json()["id"], conteudo).status_code == 200
    resposta = _resposta(sessao, a["codigo"], "i10")
    assert resposta.valor == "Sim" and resposta.complemento == "Na pasta do time"


# -- CA-400: campos de valor único e de várias escolhas -----------------------------------------


def _funcoes(sessao, codigo) -> set[str]:
    from app.banco.tabelas_ativos import AtivoFuncao

    a = sessao.scalar(select(Ativo).where(Ativo.codigo == codigo))
    return set(sessao.scalars(select(AtivoFuncao.funcao_id).where(AtivoFuncao.ativo_id == a.id)))


def _hospedagens(sessao, codigo) -> set[str]:
    from app.banco.tabelas_ativos import AtivoHospedagem

    a = sessao.scalar(select(Ativo).where(Ativo.codigo == codigo))
    consulta = select(AtivoHospedagem.hospedagem).where(AtivoHospedagem.ativo_id == a.id)
    return set(sessao.scalars(consulta))


def _duas_funcoes(sessao) -> list[tuple[str, str]]:
    from app.banco.tabelas_vocabulario import Funcao

    return list(sessao.execute(select(Funcao.id, Funcao.nome).order_by(Funcao.id).limit(2)))


def test_ca400_campos_de_valor_unico_gravam_como_pela_ficha(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    novos = {
        "familia": "Família de Teste",
        "fornecedor": "Fornecedor de Teste",
        "acesso_suporte_url": "https://suporte.exemplo.invalid/pedir",
        "acesso_outro_canal": "Portal do fornecedor",
        "tecnologias_texto": "Java, Postgres",
    }
    conteudo = _editar(_baixar(cliente), {a["codigo"]: novos})
    sim = _subir(cliente, csrf, conteudo)
    item = _itens(sim)[a["codigo"]]
    assert item["acao"] == "atualiza", item
    assert set(item["campos"]) == {_rotulo(c) for c in novos}
    assert _aplicar(cliente, csrf, sim.json()["id"], conteudo).status_code == 200
    sessao.expire_all()
    gravado = sessao.scalar(select(Ativo).where(Ativo.codigo == a["codigo"]))
    assert gravado.familia == "Família de Teste"
    assert gravado.respostas_do_registro["fornecedor"] == "Fornecedor de Teste"
    assert gravado.acesso_suporte_url == "https://suporte.exemplo.invalid/pedir"
    assert gravado.acesso_outro_canal == "Portal do fornecedor"
    assert gravado.tecnologias_texto == "Java, Postgres"
    de_novo = _subir(cliente, csrf, _baixar(cliente))
    assert _itens(de_novo)[a["codigo"]]["acao"] == "sem_mudanca"


def test_ca400_funcoes_e_onde_roda_em_uma_celula_separadas_por_ponto_e_virgula(
    cliente, csrf, area, sessao
):
    a = _ativo(cliente, csrf, area)
    (id1, nome1), (id2, nome2) = _duas_funcoes(sessao)
    conteudo = _editar(
        _baixar(cliente),
        {
            a["codigo"]: {
                "funcoes": f"{nome1.upper()} ; {nome2}",
                "hospedagens": "SaaS do fornecedor;assinatura azure da aegea",
            }
        },
    )
    pasta = load_workbook(io.BytesIO(conteudo))
    listas = [c.value for c in pasta["Listas"][1]]
    assert _rotulo("funcoes") in listas and _rotulo("hospedagens") in listas
    sim = _subir(cliente, csrf, conteudo)
    item = _itens(sim)[a["codigo"]]
    assert item["acao"] == "atualiza", item
    assert _aplicar(cliente, csrf, sim.json()["id"], conteudo).status_code == 200
    sessao.expire_all()
    assert _funcoes(sessao, a["codigo"]) == {id1, id2}
    assert _hospedagens(sessao, a["codigo"]) == {"saas", "azure"}
    gravado = sessao.scalar(select(Ativo).where(Ativo.codigo == a["codigo"]))
    assert gravado.funcoes_confirmadas and gravado.hospedagem_confirmada
    de_novo = _subir(cliente, csrf, _baixar(cliente))
    assert _itens(de_novo)[a["codigo"]]["acao"] == "sem_mudanca"


def test_ca400_nao_sei_nas_funcoes_e_em_onde_roda_marca_o_campo(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    conteudo = _editar(
        _baixar(cliente), {a["codigo"]: {"funcoes": "Não sei", "hospedagens": "não sei"}}
    )
    sim = _subir(cliente, csrf, conteudo)
    assert _itens(sim)[a["codigo"]]["acao"] == "atualiza", _itens(sim)[a["codigo"]]
    assert _aplicar(cliente, csrf, sim.json()["id"], conteudo).status_code == 200
    sessao.expire_all()
    marcas = sessao.scalar(select(Ativo.campos_nao_sei).where(Ativo.codigo == a["codigo"]))
    assert {"funcoes", "onde_roda"} <= set(marcas)
    assert _funcoes(sessao, a["codigo"]) == set()
    de_novo = _subir(cliente, csrf, _baixar(cliente))
    assert _itens(de_novo)[a["codigo"]]["acao"] == "sem_mudanca"


@pytest.mark.parametrize(
    ("chave", "texto"),
    [("funcoes", "Função que não existe"), ("hospedagens", "SaaS do fornecedor; Nuvem pirata")],
)
def test_ca400_valor_fora_da_lista_recusa_a_linha_com_o_motivo(
    cliente, csrf, area, sessao, chave, texto
):
    a = _ativo(cliente, csrf, area)
    conteudo = _editar(_baixar(cliente), {a["codigo"]: {chave: texto}})
    item = _itens(_subir(cliente, csrf, conteudo))[a["codigo"]]
    assert item["acao"] == "recusada"
    assert _rotulo(chave) in item["motivo"] and "não está na lista" in item["motivo"]


# -- CA-401: as perguntas da ficha --------------------------------------------------------------


def _cabecalho(sessao, pid: str, *, complemento: bool = False) -> str:
    """O cabeçalho da coluna da pergunta (ou do complemento dela), como o catálogo o monta."""
    from app.casos_de_uso.ler_ficha import catalogo_de_perguntas

    chave = p.chave_da_pergunta(pid, complemento=complemento)
    colunas = p.colunas_das_perguntas(catalogo_de_perguntas(sessao))
    return next(c.rotulo for c in colunas if c.chave == chave)


def _resposta(sessao, codigo: str, pid: str):
    from app.banco.tabelas_ativos import Resposta

    sessao.expire_all()
    a = sessao.scalar(select(Ativo).where(Ativo.codigo == codigo))
    return sessao.get(Resposta, (a.id, pid))


def _cabecalho_baixado(cliente) -> list[str]:
    return [c.value for c in load_workbook(io.BytesIO(_baixar(cliente)))["Ativos"][1]]


def test_ca401_a_resposta_de_uma_pergunta_da_ficha_grava_como_pela_ficha(
    cliente, csrf, area, sessao
):
    a, b = _ativo(cliente, csrf, area), _ativo(cliente, csrf, area)
    o2, empresa = _cabecalho(sessao, "o2"), _cabecalho(sessao, "o2", complemento=True)
    i8, o3 = _cabecalho(sessao, "i8"), _cabecalho(sessao, "o3")
    cabecalho = _cabecalho_baixado(cliente)
    assert cabecalho.index(empresa) == cabecalho.index(o2) + 1, "o complemento vem logo depois"
    conteudo = _editar(
        _baixar(cliente),
        {
            a["codigo"]: {
                o2: "fabrica de software contratada",
                empresa: "Empresa Terceira de Teste",
                i8: "Sim, testada",
                o3: "2027-03",
            },
            b["codigo"]: {i8: "Não sei"},
        },
    )
    sim = _subir(cliente, csrf, conteudo)
    itens = _itens(sim)
    assert itens[a["codigo"]]["acao"] == "atualiza", itens[a["codigo"]]
    assert set(itens[a["codigo"]]["campos"]) == {o2, empresa, i8, o3}
    assert itens[b["codigo"]]["acao"] == "atualiza", itens[b["codigo"]]
    assert _aplicar(cliente, csrf, sim.json()["id"], conteudo).status_code == 200

    suporte = _resposta(sessao, a["codigo"], "o2")
    assert suporte.valor == "Fábrica de software contratada"
    assert suporte.complemento == "Empresa Terceira de Teste"
    assert _resposta(sessao, a["codigo"], "i8").valor == "Sim, testada"
    assert _resposta(sessao, a["codigo"], "o3").valor == "2027-03"
    assert _resposta(sessao, b["codigo"], "i8").nao_sei
    de_novo = _itens(_subir(cliente, csrf, _baixar(cliente)))
    assert de_novo[a["codigo"]]["acao"] == de_novo[b["codigo"]]["acao"] == "sem_mudanca"


def test_ca401_so_o_complemento_muda_e_a_resposta_gravada_vai_junto(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    o2, empresa = _cabecalho(sessao, "o2"), _cabecalho(sessao, "o2", complemento=True)
    primeira = _editar(_baixar(cliente), {a["codigo"]: {o2: "AMS (sustentação terceirizada)"}})
    sim = _subir(cliente, csrf, primeira).json()
    assert _aplicar(cliente, csrf, sim["id"], primeira).status_code == 200
    segunda = _editar(_baixar(cliente), {a["codigo"]: {empresa: "Outra Empresa de Teste"}})
    sim = _subir(cliente, csrf, segunda)
    assert _itens(sim)[a["codigo"]]["campos"] == [empresa]
    assert _aplicar(cliente, csrf, sim.json()["id"], segunda).status_code == 200
    suporte = _resposta(sessao, a["codigo"], "o2")
    assert suporte.valor == "AMS (sustentação terceirizada)"
    assert suporte.complemento == "Outra Empresa de Teste"
    terceira = _editar(_baixar(cliente), {a["codigo"]: {empresa: "Não sei"}})
    sim = _subir(cliente, csrf, terceira)
    assert _aplicar(cliente, csrf, sim.json()["id"], terceira).status_code == 200
    suporte = _resposta(sessao, a["codigo"], "o2")
    assert suporte.valor == "AMS (sustentação terceirizada)" and not suporte.complemento
    ativo = sessao.scalar(select(Ativo).where(Ativo.codigo == a["codigo"]))
    assert "empresa_terceira" in (ativo.campos_nao_sei or [])


def test_ca401_a_sugestao_da_varredura_nao_aparece_como_resposta(cliente, csrf, area, sessao):
    from app.banco.tabelas_ativos import Resposta
    from app.dominio.varredura import ORIGEM

    a = _ativo(cliente, csrf, area)
    i8 = _cabecalho(sessao, "i8")
    ativo = sessao.scalar(select(Ativo).where(Ativo.codigo == a["codigo"]))
    sessao.add(
        Resposta(
            ativo_id=ativo.id, pergunta_id="i8", valor="Sim, testada", origem=ORIGEM,
            varredura_fonte="azure", varredura_em=datetime.now(UTC),
        )
    )  # fmt: skip
    sessao.flush()
    aba = load_workbook(io.BytesIO(_baixar(cliente)))["Ativos"]
    coluna = [c.value for c in aba[1]].index(i8)
    linha = next(r for r in aba.iter_rows(min_row=2, values_only=True) if r[0] == a["codigo"])
    assert linha[coluna] in (None, ""), "a sugestão não confirmada fica vazia, como na ficha"


def test_ca401_opcao_fora_da_lista_da_pergunta_recusa_a_linha_com_o_motivo(
    cliente, csrf, area, sessao
):
    a = _ativo(cliente, csrf, area)
    i8 = _cabecalho(sessao, "i8")
    item = _itens(_subir(cliente, csrf, _editar(_baixar(cliente), {a["codigo"]: {i8: "Talvez"}})))
    assert item[a["codigo"]]["acao"] == "recusada"
    assert "Talvez" in item[a["codigo"]]["motivo"] and "aba Listas" in item[a["codigo"]]["motivo"]


def _ajustar_pergunta(sessao, pid: str, **campos) -> str:
    """Muda campos da pergunta no catálogo (natureza, destino, restrita_a); dá o cabeçalho dela."""
    from app.banco.tabelas_vocabulario import Pergunta

    pergunta = sessao.get(Pergunta, pid)
    for campo, valor in campos.items():
        setattr(pergunta, campo, valor)
    sessao.flush()
    return _cabecalho(sessao, pid)


def _so_para_automacao(sessao, pid: str) -> str:
    """Faz a pergunta do modal valer só para automação; dá o cabeçalho dela."""
    return _ajustar_pergunta(sessao, pid, so_para_naturezas=["automacao"])


def test_ca401_pergunta_que_nao_vale_para_a_natureza_fica_cinza_e_e_ignorada(
    cliente, csrf, area, sessao
):
    a = _ativo(cliente, csrf, area)
    so_automacao = _so_para_automacao(sessao, "i8")
    pasta = load_workbook(io.BytesIO(_baixar(cliente)))
    aba = pasta["Ativos"]
    coluna = [c.value for c in aba[1]].index(so_automacao) + 1
    linha = next(r[0].row for r in aba.iter_rows(min_row=2) if r[0].value == a["codigo"])
    assert aba.cell(row=linha, column=coluna).fill.fgColor.rgb.endswith("D9D9D9")
    conteudo = _editar(_baixar(cliente), {a["codigo"]: {so_automacao: "Sim, testada"}})
    sim = _subir(cliente, csrf, conteudo)
    assert _itens(sim)[a["codigo"]]["acao"] == "sem_mudanca"
    assert _aplicar(cliente, csrf, sim.json()["id"], conteudo).status_code == 200
    assert _resposta(sessao, a["codigo"], "i8") is None


def test_ca400_ca401_linha_nova_grava_os_campos_novos_e_as_perguntas(cliente, csrf, area, sessao):
    (id1, nome1), _ = _duas_funcoes(sessao)
    nova = {
        "nome": "Sistema novo com tudo",
        "descricao": "Faz uma coisa útil",
        "fornecedor": "Fornecedor Novo de Teste",
        "funcoes": nome1,
        _cabecalho(sessao, "i8"): "Sim, nunca testada",
    }
    conteudo = _editar(_baixar(cliente), novas=[nova])
    sim = _subir(cliente, csrf, conteudo).json()
    item = next(i for i in sim["itens"] if i["nome"] == nova["nome"])
    assert item["acao"] == "cria", item
    assert _aplicar(cliente, csrf, sim["id"], conteudo).status_code == 200
    criado = sessao.scalar(select(Ativo).where(Ativo.nome == nova["nome"]))
    assert criado.respostas_do_registro["fornecedor"] == "Fornecedor Novo de Teste"
    assert _funcoes(sessao, criado.codigo) == {id1}
    assert _resposta(sessao, criado.codigo, "i8").valor == "Sim, nunca testada"


# -- CA-399: baixar e subir sem mudança, com todas as colunas novas -----------------------------


def test_ca399_download_com_todas_as_colunas_novas_subido_sem_mudanca_nao_altera_nada(
    cliente, csrf, area, sessao
):
    a = _ativo(cliente, csrf, area)
    (_, nome1), (_, nome2) = _duas_funcoes(sessao)
    preenchido = {
        "familia": "Família de Teste",
        "fornecedor": "Fornecedor de Teste",
        "acesso_suporte_url": "https://suporte.exemplo.invalid/pedir",
        "acesso_outro_canal": "Portal do fornecedor",
        "tecnologias_texto": "Java",
        "funcoes": f"{nome1}; {nome2}",
        "hospedagens": "SaaS do fornecedor",
        _cabecalho(sessao, "o2"): "Fornecedor do produto",
        _cabecalho(sessao, "o2", complemento=True): "Empresa de Teste",
        _cabecalho(sessao, "o3"): "2028-01",
        _cabecalho(sessao, "i8"): "Não sei",
        _cabecalho(sessao, "i10"): "Não",
        _cabecalho(sessao, "s4"): "SSO pelo Microsoft Entra ID",
    }
    conteudo = _editar(_baixar(cliente), {a["codigo"]: preenchido})
    sim = _subir(cliente, csrf, conteudo).json()
    item = next(i for i in sim["itens"] if i["codigo"] == a["codigo"])
    assert item["acao"] == "atualiza", item
    assert _aplicar(cliente, csrf, sim["id"], conteudo).status_code == 200

    antes = _versoes(sessao, a["codigo"])
    auditorias = sessao.scalar(select(func.count()).select_from(AtivoAuditoria))
    baixado = _baixar(cliente)
    sim = _subir(cliente, csrf, baixado)
    assert sim.json()["resumo"]["recusada"] == 0 and sim.json()["resumo"]["atualiza"] == 0
    assert _aplicar(cliente, csrf, sim.json()["id"], baixado).status_code == 200
    assert _versoes(sessao, a["codigo"]) == antes
    assert sessao.scalar(select(func.count()).select_from(AtivoAuditoria)) == auditorias


# -- CA-402: perguntas restritas por papel ------------------------------------------------------


def _restrita(sessao, pid: str, *papeis: str) -> str:
    """Restringe a pergunta do modal aos papéis; dá o cabeçalho dela."""
    return _ajustar_pergunta(sessao, pid, destino="restrita", restrita_a=list(papeis))


def test_ca402_a_coluna_restrita_so_vem_para_o_papel_que_a_le_na_ficha(
    cliente, csrf, area, sessao
):
    a = _ativo(cliente, csrf, area)
    restrita = _restrita(sessao, "o3", "superusuario")
    assert restrita in _cabecalho_baixado(cliente), "o superusuário lê a o3 na ficha"
    conteudo = _editar(_baixar(cliente), {a["codigo"]: {restrita: "2031-07"}})
    sim = _subir(cliente, csrf, conteudo)
    assert _itens(sim)[a["codigo"]]["acao"] == "atualiza", _itens(sim)[a["codigo"]]
    assert _aplicar(cliente, csrf, sim.json()["id"], conteudo).status_code == 200
    assert _resposta(sessao, a["codigo"], "o3").valor == "2031-07"
    for papel in ("comum", "owner"):
        apoio.entra_com_papel(cliente, sessao, papel)
        pasta = load_workbook(io.BytesIO(_baixar(cliente)))
        assert restrita not in [c.value for c in pasta["Ativos"][1]], papel
        assert restrita not in [c.value for c in pasta["Listas"][1]], papel
        valores = [c for r in pasta["Ativos"].iter_rows(min_row=2, values_only=True) for c in r]
        assert "2031-07" not in valores, "a resposta restrita não vaza"


def test_ca402_coluna_restrita_subida_por_quem_nao_tem_o_papel_recusa_a_linha(
    cliente, csrf, area, sessao
):
    com_valor, sem_valor = _ativo(cliente, csrf, area), _ativo(cliente, csrf, area)
    restrita = _restrita(sessao, "o3", "plataforma")
    assert restrita not in _cabecalho_baixado(cliente), "o superusuário não lê esta o3"
    conteudo = _com_colunas_antigas(
        _editar(_baixar(cliente), {sem_valor["codigo"]: {"cmdb_codigo": "CI-SEM-O3"}}),
        {com_valor["codigo"]: {restrita: "2031-07"}},
    )
    sim = _subir(cliente, csrf, conteudo)
    itens = _itens(sim)
    assert itens[com_valor["codigo"]]["acao"] == "recusada"
    assert itens[com_valor["codigo"]]["motivo"] == p.COLUNA_QUE_O_PAPEL_NAO_GRAVA
    assert itens[com_valor["codigo"]]["aviso"] is None, "a restrita não é coluna ignorada"
    assert itens[sem_valor["codigo"]]["acao"] == "atualiza"
    texto_da_o3 = restrita.removesuffix(" (o3)")
    relatorio = cliente.get(f"/api/ativos/planilha/{sim.json()['id']}/relatorio?de=simulacao")
    for vazou in (sim.text, relatorio.content.decode("utf-8-sig")):
        assert texto_da_o3 not in vazou and "(o3)" not in vazou, "a pergunta restrita não vaza"
    assert _aplicar(cliente, csrf, sim.json()["id"], conteudo).status_code == 200
    assert _resposta(sessao, com_valor["codigo"], "o3") is None


def test_ca401_a_aplicacao_recusa_a_linha_que_o_catalogo_mudou_depois_da_simulacao(
    cliente, csrf, area, sessao
):
    from sqlalchemy import text

    a = _ativo(cliente, csrf, area)
    i8 = _cabecalho(sessao, "i8")
    conteudo = _editar(_baixar(cliente), {a["codigo"]: {i8: "Sim, testada"}})
    sim = _subir(cliente, csrf, conteudo)
    assert _itens(sim)[a["codigo"]]["acao"] == "atualiza"
    sessao.execute(
        text("update pergunta set so_para_naturezas = array['automacao'] where id = 'i8'")
    )
    sessao.flush()
    aplicado = _aplicar(cliente, csrf, sim.json()["id"], conteudo)
    assert aplicado.status_code == 200, aplicado.text
    item = _itens(aplicado)[a["codigo"]]
    assert item["acao"] == "recusada" and "Simule de novo" in item["motivo"], item
    assert _resposta(sessao, a["codigo"], "i8") is None


def test_ca400_celula_de_varias_escolhas_sem_escolha_valida_recusa_a_linha(
    cliente, csrf, area, sessao
):
    a = _ativo(cliente, csrf, area)
    (_, nome1), _ = _duas_funcoes(sessao)
    preenchido = {"funcoes": nome1, "hospedagens": "SaaS do fornecedor"}
    conteudo = _editar(_baixar(cliente), {a["codigo"]: preenchido})
    sim = _subir(cliente, csrf, conteudo).json()
    assert _aplicar(cliente, csrf, sim["id"], conteudo).status_code == 200
    for chave in preenchido:
        vazia = _editar(_baixar(cliente), {a["codigo"]: {chave: "; ;"}})
        item = _itens(_subir(cliente, csrf, vazia))[a["codigo"]]
        assert item["acao"] == "recusada", item
        assert p.ROTULOS[chave] in item["motivo"], item


def test_ca399_texto_nao_sei_gravado_sem_a_marca_volta_sem_mudanca(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    sessao.execute(
        Ativo.__table__.update()
        .where(Ativo.codigo == a["codigo"])
        .values(familia="Não sei", respostas_do_registro={"fornecedor": "Não sei"})
    )
    sessao.expire_all()
    baixado = _baixar(cliente)
    item = _itens(_subir(cliente, csrf, baixado))[a["codigo"]]
    assert item["acao"] == "sem_mudanca", item


def test_ca401_cabecalho_que_parece_formula_vai_como_texto(cliente, csrf, area, sessao):
    from sqlalchemy import text

    _ativo(cliente, csrf, area)
    sessao.execute(text("update pergunta set texto = '=1+1 testada?' where id = 'i8'"))
    sessao.flush()
    pasta = load_workbook(io.BytesIO(_baixar(cliente)))
    for aba in (pasta["Ativos"], pasta["Listas"]):
        cabecalhos = [c for c in aba[1] if str(c.value or "").startswith(("=", "'="))]
        assert cabecalhos, aba.title
        assert all(c.data_type == "s" for c in cabecalhos), aba.title
    sim = _subir(cliente, csrf, _baixar(cliente))
    assert sim.status_code == 201, sim.text


def test_ca401_linha_nova_avisa_as_perguntas_ignoradas_por_natureza(
    cliente, csrf, area, sessao
):
    so_automacao = _so_para_automacao(sessao, "i8")
    nova = {
        "nome": "Sistema novo com pergunta de automação",
        "descricao": "Faz uma coisa útil",
        so_automacao: "Sim, testada",
    }
    sim = _subir(cliente, csrf, _editar(_baixar(cliente), novas=[nova])).json()
    item = next(i for i in sim["itens"] if i["nome"] == nova["nome"])
    assert item["acao"] == "cria", item
    assert so_automacao in item["aviso"] and "classificado" in item["aviso"]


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


def _subir_a_versao_do_ativo(sessao, codigo, versao):
    sessao.execute(Ativo.__table__.update().where(Ativo.codigo == codigo).values(versao=versao))
    sessao.expire_all()


def test_ca383_a_aplicacao_nao_grava_a_linha_que_a_simulacao_recusou(cliente, csrf, area, sessao):
    """A linha diz versão 4 e o ativo está na 3: recusada. Se ele chega à 4, segue recusada."""
    a = _ativo(cliente, csrf, area)
    futura = str(a["versao"] + 1)
    conteudo = _editar(_baixar(cliente), {a["codigo"]: {"versao": futura, "criticidade": "Alta"}})
    sim = _subir(cliente, csrf, conteudo).json()
    assert next(i for i in sim["itens"] if i["codigo"] == a["codigo"])["acao"] == "recusada"
    _subir_a_versao_do_ativo(sessao, a["codigo"], a["versao"] + 1)

    ap = _aplicar(cliente, csrf, sim["id"], conteudo)
    assert ap.status_code == 200
    item = next(i for i in ap.json()["itens"] if i["codigo"] == a["codigo"])
    assert item["acao"] == "recusada" and "alterado no portal" in item["motivo"].lower()
    assert sessao.scalar(select(Ativo.criticidade).where(Ativo.codigo == a["codigo"])) != "Alta"


def test_ca383_ativo_que_mudou_depois_da_simulacao_e_recusado_sem_gravar(
    cliente, csrf, area, sessao
):
    a = _ativo(cliente, csrf, area)
    conteudo = _editar(_baixar(cliente), {a["codigo"]: {"cmdb_codigo": "CI-NOVO"}})
    sim = _subir(cliente, csrf, conteudo).json()
    assert next(i for i in sim["itens"] if i["codigo"] == a["codigo"])["acao"] == "atualiza"
    _subir_a_versao_do_ativo(sessao, a["codigo"], a["versao"] + 1)

    ap = _aplicar(cliente, csrf, sim["id"], conteudo).json()
    item = next(i for i in ap["itens"] if i["codigo"] == a["codigo"])
    assert item["acao"] == "recusada" and "Simule de novo" in item["motivo"]
    assert sessao.scalar(select(Ativo.cmdb_codigo).where(Ativo.codigo == a["codigo"])) != "CI-NOVO"


def test_ca383_torre_inexistente_nome_repetido_e_owner_fora_da_lista(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    outro = _ativo(cliente, csrf, area)
    from app.banco.tabelas_organizacao import Pessoa

    owner = sessao.get(Pessoa, cliente.get(f"/api/ativos/{a['id']}").json()["paisagem"]["owner_id"])
    base = {
        "descricao": "Faz uma coisa",
        "torre": "Torre que não existe",
        "owner": owner.email,
    }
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
    assert "cadastro de pessoas" in outro_item["motivo"]


# -- CA-403: o Owner segue a regra do responsável técnico --------------------------------------


def _owner(sessao, codigo):
    from app.banco.tabelas_organizacao import Pessoa

    sessao.expire_all()
    owner_id = sessao.scalar(select(Ativo.owner_id).where(Ativo.codigo == codigo))
    return sessao.get(Pessoa, owner_id)


def test_ca403_o_owner_aceita_qualquer_pessoa_cadastrada_ou_nome_com_email_opcional(
    cliente, csrf, area, sessao
):
    from app.banco.tabelas_organizacao import Pessoa

    cadastrada = Pessoa(nome="Pessoa Sem Perfil Owner", email="sem.perfil@exemplo.invalid")
    sessao.add(cadastrada)
    sessao.flush()
    pelo_email, com_email, so_nome = (_ativo(cliente, csrf, area) for _ in range(3))
    conteudo = _editar(
        _baixar(cliente),
        {
            pelo_email["codigo"]: {"owner": cadastrada.email},
            com_email["codigo"]: {"owner": "Pessoa Digitada <digitada@exemplo.invalid>"},
            so_nome["codigo"]: {"owner": "Pessoa Só Com Nome"},
        },
    )
    sim = _subir(cliente, csrf, conteudo)
    itens = _itens(sim)
    for a in (pelo_email, com_email, so_nome):
        assert itens[a["codigo"]]["acao"] == "atualiza", itens[a["codigo"]]
        assert itens[a["codigo"]]["campos"] == ["Owner"]
    assert _aplicar(cliente, csrf, sim.json()["id"], conteudo).status_code == 200
    assert _owner(sessao, pelo_email["codigo"]).id == cadastrada.id
    assert _owner(sessao, com_email["codigo"]).email == "digitada@exemplo.invalid"
    assert _owner(sessao, so_nome["codigo"]).nome == "Pessoa Só Com Nome"


def test_nome_de_ativo_existente_nao_muda_pela_planilha(cliente, csrf, area):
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
    torre = next(c for c in pasta["Ativos"][1] if c.value == "Torre")
    torre.value = "Torre da TI"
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


def test_arquivo_vazio_e_recusado(cliente, csrf):
    assert _subir(cliente, csrf, b"").status_code == 422


def test_xlsx_valido_acima_de_10_mb_e_recusado_pelo_tamanho(cliente, csrf):
    grande = io.BytesIO(_baixar(cliente))
    with zipfile.ZipFile(grande, "a") as zip_:
        zip_.writestr("docProps/lixo.bin", b"0" * (10 * 1024 * 1024 + 10), zipfile.ZIP_STORED)
    r = _subir(cliente, csrf, grande.getvalue())
    assert r.status_code == 422 and "passa de 10 MB" in r.json()["detalhe"]


def test_planilha_esparsa_com_dimensao_enorme_e_recusada_sem_gastar_memoria(cliente, csrf):
    pasta = Workbook()
    aba = pasta.active
    aba.title = "Ativos"
    aba.append([c.rotulo for c in p.COLUNAS])
    aba.cell(row=1_000_000, column=3, value="no fim do mundo")
    saida = io.BytesIO()
    pasta.save(saida)
    inicio = time.monotonic()
    r = _subir(cliente, csrf, saida.getvalue())
    assert r.status_code == 422 and "2000" in r.json()["detalhe"]
    assert time.monotonic() - inicio < 10


def test_planilha_esparsa_com_colunas_a_perder_de_vista_le_so_as_colunas_do_limite(cliente, csrf):
    pasta = Workbook()
    aba = pasta.active
    aba.title = "Ativos"
    aba.append([c.rotulo for c in p.COLUNAS])
    aba.cell(row=2, column=16_000, value="muito longe")
    saida = io.BytesIO()
    pasta.save(saida)
    r = _subir(cliente, csrf, saida.getvalue())
    assert r.status_code == 201 and r.json()["linhas"] == 0


def _com_a_aba_trocada(base: bytes, xml_da_aba: str) -> bytes:
    """O download, com o XML da aba Ativos trocado pelo que o teste manda."""
    origem = zipfile.ZipFile(io.BytesIO(base))
    saida = io.BytesIO()
    with zipfile.ZipFile(saida, "w", zipfile.ZIP_DEFLATED) as novo:
        for parte in origem.infolist():
            dado = origem.read(parte.filename)
            if parte.filename == "xl/worksheets/sheet1.xml":
                dado = xml_da_aba.encode()
            novo.writestr(parte.filename, dado)
    return saida.getvalue()


def _aba_com_doctype(entidades: str, texto: str) -> str:
    return (
        f'<?xml version="1.0"?><!DOCTYPE x [{entidades}]>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
        f'<row r="1"><c r="A1" t="inlineStr"><is><t>{texto}</t></is></c></row>'
        "</sheetData></worksheet>"
    )


#: Cada entidade vale dez da anterior: nove níveis dão um bilhão de "lol".
BILHAO_DE_RISADAS = _aba_com_doctype(
    '<!ENTITY l0 "lol">' + "".join(f'<!ENTITY l{n} "{f"&l{n - 1};" * 10}">' for n in range(1, 10)),
    "&l9;",
)
ENTIDADE_EXTERNA = _aba_com_doctype('<!ENTITY xxe SYSTEM "file:///etc/passwd">', "&xxe;")


@pytest.mark.parametrize("xml", [BILHAO_DE_RISADAS, ENTIDADE_EXTERNA], ids=["risadas", "xxe"])
def test_entidades_do_xml_nao_expandem_nem_leem_arquivo_e_a_recusa_e_limpa(cliente, csrf, xml):
    inicio = time.monotonic()
    r = _subir(cliente, csrf, _com_a_aba_trocada(_baixar(cliente), xml))
    assert r.status_code == 422
    assert "root:" not in r.text
    assert time.monotonic() - inicio < 10
