"""Envio único da varredura bruta, com banco: os dados da sugestão ficam guardados até a decisão.

CA-1 (guarda o dado da ponta que só casa por sugestão), CA-2 (confirmar faz o dado entrar na
hora), CA-3 (descartar apaga), CA-4 (30 dias), CA-5 (nada pessoal; sem sugestão, nada guardado;
recurso da Azure não entra) e CA-6 (ativo desativado não recebe; a coleta mais nova substitui).
Arquivos sintéticos com o cabeçalho dos reais; nomes, GUIDs e e-mails inventados.
"""

# ruff: noqa: F401, F811

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import event, select, text, update

from app.banco.tabelas_ativos import (
    Ativo,
    AtivoEvento,
    DadoDaSugestao,
    Dependencia,
    DetalheDaVarredura,
    ResultadoDaImportacao,
    UsoPorFonte,
)
from app.casos_de_uso import aplicar_coleta_databricks
from app.casos_de_uso import importar_varredura_bruta as importacao_bruta
from app.casos_de_uso.casar_com_ativos import ligacoes_possiveis, sugerir_identificador
from app.casos_de_uso.importar_varredura_bruta import vencer
from app.dominio import grafo_da_coleta as grafo
from app.dominio.casamento_da_varredura import (
    Casamento,
    ChaveTecnica,
    ResultadoDoCasamento,
    chave_em_texto,
)
from app.dominio.erros import RegraViolada
from app.dominio.leitor_de_varredura import GRUPO_DO_GRAFO, Elo
from app.dominio.leitores.entra import chave_do_app
from tests.test_aplicar_varredura_azure_entra import (
    COLETA,
    _da_carga,
    _ficha,
    _identificar,
    _importar,
    _simular,
)
from tests.test_casamento_com_ativos import _decidir
from tests.test_casamento_entre_fontes import (
    APP_DADOS,
    APP_MI,
    AZURE,
    ENTRA,
    PESSOA,
    _principais,
    _recursos,
    _sugestoes,
    _uso_do_aplicativo,
)
from tests.test_coleta_databricks import _arquivo, _detalhes, _linhagem, _tabela, _uso
from tests.test_coleta_databricks import _importar as _importar_databricks
from tests.test_importacao_bruta import URL, _criar, _entrada, _enviar_tudo, _jobs
from tests.test_importacao_bruta import _linha as _linha_do_job
from tests.test_leitores_azure_entra import APPINSIGHTS, SIGNINS
from tests.test_manter_dependencias import _cache_limpo, area, cliente, csrf, sessao


def _guardados(sessao, iid: str | None = None) -> list[DadoDaSugestao]:
    consulta = select(DadoDaSugestao).execution_options(populate_existing=True)
    if iid is not None:
        consulta = consulta.where(DadoDaSugestao.importacao_id == UUID(iid))
    return list(sessao.scalars(consulta))


def test_ca1_ca5_a_simulacao_guarda_a_ponta_pendente_sem_dado_pessoal(
    cliente, csrf, area, sessao
):
    ativo = _da_carga(sessao)
    _identificar(sessao, ativo, ("entra_app_id", APP_DADOS))
    simulada = _simular(cliente, csrf, _uso_do_aplicativo("cat.alfa"))
    guardados = _guardados(sessao, simulada["id"])
    assert {(g.papel, g.grupo, g.chave) for g in guardados} == {
        ("pendente", "detalhe_databricks", "tabela:cat.alfa.tabela"),
        ("pendente", "detalhe_databricks", "tabela_do_aplicativo:cat.alfa.tabela"),
    }
    do_schema = next(g for g in guardados if g.chave.startswith("tabela:"))
    assert (do_schema.ativo_id, do_schema.chaves_da_ponta) == (
        None, ["databricks_schema:cat.alfa", "databricks_catalogo:cat"]
    )
    do_app = next(g for g in guardados if g.chave.startswith("tabela_do_aplicativo:"))
    assert (do_app.ativo_id, do_app.chaves_da_outra) == (
        UUID(ativo["id"]), ["databricks_schema:cat.alfa", "databricks_catalogo:cat"]
    )
    assert all(g.guardado_ate is None for g in guardados)
    texto = json.dumps([[g.chave, g.contagens, g.chaves_da_ponta] for g in guardados])
    assert PESSOA not in texto and "@" not in texto and "fulana" not in texto


def test_ca1_ao_aplicar_fica_30_dias_o_dado_da_sugestao(cliente, csrf, area, sessao):
    ativo = _da_carga(sessao)
    _identificar(sessao, ativo, ("entra_app_id", APP_DADOS))
    antes = datetime.now(UTC)
    aplicada = _importar(cliente, csrf, _uso_do_aplicativo("cat.alfa"))
    guardados = _guardados(sessao, aplicada["id"])
    assert {g.chave for g in guardados} == {
        "tabela:cat.alfa.tabela", "tabela_do_aplicativo:cat.alfa.tabela"
    }
    prazo = timedelta(days=30)
    for g in guardados:
        assert antes + prazo <= g.guardado_ate <= datetime.now(UTC) + prazo
    # Contrato: a sugestão diz quantos dados entram ao confirmar.
    assert _sugestao(cliente, ativo, "cat.alfa")["dados_guardados"] == 2


def test_ca5_sem_sugestao_nada_fica_guardado_ao_aplicar(cliente, csrf, area, sessao):
    _da_carga(sessao)
    simulada = _simular(cliente, csrf, _uso_do_aplicativo("cat.zeta"))
    assert _guardados(sessao, simulada["id"])
    r = cliente.post(f"{URL}/{simulada['id']}/aplicacao", headers=csrf)
    assert r.status_code == 200, r.text
    assert _guardados(sessao, simulada["id"]) == []


def _sugestao(cliente, ativo, valor: str) -> dict:
    return next(s for s in _sugestoes(cliente, ativo) if s["valor"] == valor)


def _confirmar(cliente, csrf, ativo, valor: str, acao: str = "confirmacao") -> dict:
    ref = _sugestao(cliente, ativo, valor)["id"]
    r = _decidir(cliente, csrf, _ficha(cliente, ativo), ref, acao)
    assert r.status_code == 200, r.text
    return r.json()


def _tabelas(sessao, ativo) -> set[str]:
    return {nome for objeto, nome in _detalhes(sessao, UUID(ativo["id"])) if objeto == "tabela"}


def test_ca2_confirmar_faz_o_dado_entrar_sem_apagar_o_que_o_ativo_tinha(
    cliente, csrf, area, sessao
):
    ativo = _da_carga(sessao)
    _identificar(
        sessao, ativo, ("entra_app_id", APP_DADOS), ("databricks_schema", "cat.base")
    )
    _importar(cliente, csrf, _uso_do_aplicativo("cat.base", "cat.alfa", "cat.beta"))
    assert _tabelas(sessao, ativo) == {"cat.base.tabela"}
    assert sessao.get(UsoPorFonte, (UUID(ativo["id"]), "databricks")) is not None

    _confirmar(cliente, csrf, ativo, "cat.alfa")
    assert _tabelas(sessao, ativo) == {"cat.base.tabela", "cat.alfa.tabela"}
    # Uma segunda confirmação no mesmo ativo não apaga a primeira nem o que ele já tinha.
    _confirmar(cliente, csrf, ativo, "cat.beta")
    assert _tabelas(sessao, ativo) == {"cat.base.tabela", "cat.alfa.tabela", "cat.beta.tabela"}
    alfa = _detalhes(sessao, UUID(ativo["id"]))[("tabela", "cat.alfa.tabela")]
    assert alfa.sentido == "leitura"
    eventos = sessao.scalars(
        select(AtivoEvento.texto).where(AtivoEvento.ativo_id == UUID(ativo["id"]))
    ).all()
    assert sum("dados guardados da varredura entraram" in e for e in eventos) == 2
    # Consumidos: nada da chave confirmada fica pendente.
    assert not [g for g in _guardados(sessao) if g.papel == "pendente"]


def test_ca4_o_evento_dos_dados_que_entraram_diz_a_fonte_e_as_contagens_por_grupo(
    cliente, csrf, area, sessao
):
    ativo = _da_carga(sessao)
    _identificar(sessao, ativo, ("entra_app_id", APP_DADOS))
    _importar(cliente, csrf, _uso_do_aplicativo("cat.alfa"))
    _confirmar(cliente, csrf, ativo, "cat.alfa")
    [evento] = [e for e in _eventos_da_varredura(sessao, ativo) if "dados guardados" in e.texto]
    assert evento.texto == (
        "2 dados guardados da varredura entraram com o identificador confirmado "
        "(Databricks: 2 detalhes)"
    )
    # Só contagens: nada do nome do schema, da tabela ou de quem acessou.
    assert evento.dados == {
        "alvo": "identificador",
        "dados": 2,
        "nao_entraram": 0,
        "por_fonte": {"databricks": {"detalhe_databricks": 2}},
    }


def test_ca5_confirmar_sem_dados_guardados_nao_gera_o_evento(cliente, csrf, area, sessao):
    ativo = _da_carga(sessao)
    _sugerir_por_nome(sessao, ativo, "databricks_schema", "cat.sem_dados")
    _confirmar(cliente, csrf, ativo, "cat.sem_dados")
    assert not [e for e in _eventos_da_varredura(sessao, ativo) if "dados guardados" in e.texto]
    assert "dados guardados" not in json.dumps(
        cliente.get(f"/api/ativos/{ativo['id']}/historico").json()
    )


def _importar_em_datas(cliente, csrf, arquivos: dict[str, tuple[bytes, str]]) -> dict:
    """Importa e aplica arquivos do Databricks, cada um com a sua data de coleta."""
    entradas = [
        _entrada(f"{nome}.csv", conteudo, coletado_em=quando)
        for nome, (conteudo, quando) in arquivos.items()
    ]
    imp = _criar(cliente, csrf, *entradas).json()
    for a in imp["arquivos"]:
        _enviar_tudo(cliente, csrf, imp["id"], a["id"], arquivos[a["nome"].removesuffix(".csv")][0])
    r = cliente.post(f"{URL}/{imp['id']}/aplicacao", headers=csrf)
    assert r.status_code == 200, r.text
    return r.json()


def test_ca2_arquivos_de_datas_diferentes_entram_numa_fotografia_so(
    cliente, csrf, area, sessao
):
    ativo = _da_carga(sessao)
    _identificar(
        sessao, ativo, ("entra_app_id", APP_DADOS), ("databricks_schema", "cat.base")
    )
    _, uso = _uso_do_aplicativo("cat.base", "cat.alfa")
    _importar_em_datas(cliente, csrf, {
        "dbx_uso_tabelas_90d": (uso.encode(), "2026-11-04"),
        "dbx_tabelas": (_arquivo("dbx_tabelas", _tabela("cat.alfa.velha")), "2026-11-01"),
    })
    _confirmar(cliente, csrf, ativo, "cat.alfa")
    # A importação entra inteira, como na aplicação: a data mais nova não apaga a mais velha.
    assert _tabelas(sessao, ativo) == {"cat.base.tabela", "cat.alfa.tabela", "cat.alfa.velha"}


def test_ca2_confirmar_em_outro_ativo_nao_encolhe_a_fotografia_do_dono_do_aplicativo(
    cliente, csrf, area, sessao
):
    dono, outro = _da_carga(sessao), _da_carga(sessao)
    _identificar(sessao, dono, ("entra_app_id", APP_DADOS), ("databricks_schema", "cat.base"))
    _importar(cliente, csrf, _uso_do_aplicativo("cat.base", "cat.alfa"))
    # O dono do aplicativo recusa o schema; outro ativo o recebe por nome parecido.
    _confirmar(cliente, csrf, dono, "cat.alfa", "descarte")
    _sugerir_por_nome(sessao, outro, "databricks_schema", "cat.alfa")
    _importar(cliente, csrf, _uso_do_aplicativo("cat.base", "cat.alfa"))
    assert _tabelas(sessao, dono) == {"cat.base.tabela"}
    _confirmar(cliente, csrf, outro, "cat.alfa")
    assert _tabelas(sessao, outro) == {"cat.alfa.tabela"}
    # A tabela que o aplicativo do dono usa entra nele sem apagar o schema que ele já tinha.
    assert _tabelas(sessao, dono) == {"cat.base.tabela", "cat.alfa.tabela"}
    # CA-4: o dono recebeu pela confirmação do outro, e o histórico dele conta o que recebeu.
    [evento] = [e for e in _eventos_da_varredura(sessao, dono) if "pela confirmação" in e.texto]
    assert evento.texto == (
        "Dados guardados da varredura levados ao ativo pela confirmação de um identificador "
        "em outro ativo (Databricks: 1 detalhe)"
    )
    assert evento.dados == {"por_fonte": {"databricks": {"detalhe_databricks": 1}}}


def test_ca2_a_sugestao_que_chega_depois_nao_apaga_o_que_o_ativo_ja_tinha(
    cliente, csrf, area, sessao
):
    dono, outro = _da_carga(sessao), _da_carga(sessao)
    _identificar(sessao, dono, ("entra_app_id", APP_DADOS))
    _identificar(sessao, outro, ("databricks_schema", "cat.dois"))
    _importar(cliente, csrf, _uso_do_aplicativo("cat.alfa", "cat.dois"))
    assert _tabelas(sessao, outro) == {"cat.dois.tabela"}
    # A mesma chave passa a ser sugerida a outro ativo depois da aplicação.
    _sugerir_por_nome(sessao, outro, "databricks_schema", "cat.alfa")
    _confirmar(cliente, csrf, outro, "cat.alfa")
    assert _tabelas(sessao, outro) == {"cat.dois.tabela", "cat.alfa.tabela"}


def _sugerir_por_nome(sessao, ativo, tipo: str, valor: str, fonte: str = "databricks") -> None:
    parecido = Casamento(
        ResultadoDoCasamento.POR_NOME_PARECIDO,
        ativo_id=UUID(ativo["id"]),
        semelhanca=0.7,
        sugestao=ChaveTecnica(tipo, valor),
        nome_na_varredura=ativo["nome"],
    )
    sugerir_identificador(sessao, parecido, fonte=fonte, coletado_em=COLETA)


def test_ca3_descartar_apaga_o_guardado_salvo_se_a_chave_esta_sugerida_a_outro(
    cliente, csrf, area, sessao
):
    ativo, outro = _da_carga(sessao), _da_carga(sessao)
    _identificar(sessao, ativo, ("entra_app_id", APP_DADOS))
    _importar(cliente, csrf, _uso_do_aplicativo("cat.alfa"))
    _sugerir_por_nome(sessao, outro, "databricks_schema", "cat.alfa")
    _confirmar(cliente, csrf, ativo, "cat.alfa", "descarte")
    assert len(_guardados(sessao)) == 2
    _confirmar(cliente, csrf, outro, "cat.alfa", "descarte")
    assert _guardados(sessao) == []


def test_ca4_o_guardado_vence_em_30_dias_e_a_simulacao_em_24_horas(
    cliente, csrf, area, sessao
):
    ativo = _da_carga(sessao)
    _identificar(sessao, ativo, ("entra_app_id", APP_DADOS))
    _importar(cliente, csrf, _uso_do_aplicativo("cat.alfa"))
    simulada = _simular(cliente, csrf, _uso_do_aplicativo("cat.alfa"))
    agora = datetime.now(UTC)
    vencer(sessao, agora + timedelta(hours=25))
    # A simulação vencida perde a guarda; a aplicada fica até os 30 dias.
    assert _guardados(sessao, simulada["id"]) == []
    assert len(_guardados(sessao)) == 2
    vencer(sessao, agora + timedelta(days=30, minutes=1))
    assert _guardados(sessao) == []
    assert _sugestao(cliente, ativo, "cat.alfa")["dados_guardados"] == 0


def test_ca5_recurso_da_azure_nao_fica_guardado_para_entrar(cliente, csrf, area, sessao):
    ativo = _da_carga(sessao)
    _identificar(sessao, ativo, ("entra_app_id", APP_MI))
    aplicada = _importar(cliente, csrf, AZURE, ENTRA)
    assert {s["valor"] for s in _sugestoes(cliente, ativo)} >= {"EXEMPLO", "rg-exemplo"}
    # A ponta do recurso espera a tag, mas o recurso da Azure não entra no ativo (decisão do PO).
    assert _guardados(sessao, aplicada["id"]) == []


def test_ca6_ativo_desativado_nao_recebe(cliente, csrf, area, sessao):
    dono_do_app, outro = _da_carga(sessao), _da_carga(sessao)
    _identificar(sessao, dono_do_app, ("entra_app_id", APP_DADOS))
    _importar(cliente, csrf, _uso_do_aplicativo("cat.alfa"))
    _sugerir_por_nome(sessao, outro, "databricks_schema", "cat.alfa")
    sessao.get(Ativo, UUID(dono_do_app["id"])).situacao = "desativado"
    sessao.flush()
    _confirmar(cliente, csrf, outro, "cat.alfa")
    assert _tabelas(sessao, outro) == {"cat.alfa.tabela"}
    # A tabela vista do aplicativo era do ativo desativado: não entra e sai da guarda.
    assert _tabelas(sessao, dono_do_app) == set()
    assert not [g for g in _guardados(sessao) if g.papel == "pendente"]


def _eventos_da_varredura(sessao, ativo) -> list[AtivoEvento]:
    return list(sessao.scalars(
        select(AtivoEvento).where(
            AtivoEvento.ativo_id == UUID(ativo["id"]), AtivoEvento.tipo == "varredura"
        )
    ))


def test_ca2_o_ativo_que_da_erro_ao_gravar_nao_conta_como_entrou(
    cliente, csrf, area, sessao, monkeypatch
):
    ativo = _da_carga(sessao)
    _identificar(sessao, ativo, ("entra_app_id", APP_DADOS))
    _importar(cliente, csrf, _uso_do_aplicativo("cat.alfa"))

    def recusa(*_args, **_kwargs):
        raise RegraViolada("dado recusado")

    monkeypatch.setattr(aplicar_coleta_databricks, "_gravar_ativo", recusa)
    _confirmar(cliente, csrf, ativo, "cat.alfa")
    assert _tabelas(sessao, ativo) == set()
    [evento] = [
        e for e in _eventos_da_varredura(sessao, ativo) if "dados guardados" in e.texto
    ]
    assert evento.texto.startswith("0 dados guardados da varredura entraram")
    assert "2 não entraram" in evento.texto
    assert (evento.dados["dados"], evento.dados["nao_entraram"]) == (0, 2)


def test_ca6_a_ponta_que_cai_em_ativo_desativado_fica_para_a_outra_sugestao(
    cliente, csrf, area, sessao
):
    vendas, fin, antigo = _da_carga(sessao), _da_carga(sessao), _da_carga(sessao)
    _sugerir_por_nome(sessao, vendas, "databricks_schema", "cat.vendas")
    _sugerir_por_nome(sessao, fin, "databricks_schema", "cat.fin")
    linhagem = _arquivo(
        "dbx_linhagem_tabelas_90d", _linhagem("cat.vendas.pedidos", "cat.fin.razao")
    )
    _importar_databricks(cliente, csrf, {"dbx_linhagem_tabelas_90d": linhagem})
    # Depois da importação, o schema vira identificador de um ativo que é desativado.
    _identificar(sessao, antigo, ("databricks_schema", "cat.vendas"))
    sessao.get(Ativo, UUID(antigo["id"])).situacao = "desativado"
    sessao.flush()
    _confirmar(cliente, csrf, fin, "cat.fin")
    # A ligação não entra no desativado, mas fica: `cat.vendas` ainda está sugerido a Vendas.
    [guardada] = [g for g in _guardados(sessao) if g.grupo == "ligacao_databricks"]
    assert guardada.ativo_id is None
    assert "databricks_schema:cat.vendas" in guardada.chaves_da_ponta
    assert guardada.outro_ativo_id == UUID(fin["id"])
    [evento] = [e for e in _eventos_da_varredura(sessao, fin) if "não entraram" in e.texto]
    assert evento.dados["nao_entraram"] == 1


def test_ca6_a_coleta_mais_nova_substitui_o_guardado_da_mesma_fonte(
    cliente, csrf, area, sessao
):
    ativo = _da_carga(sessao)
    _identificar(sessao, ativo, ("entra_app_id", APP_DADOS))
    nome, conteudo = _uso_do_aplicativo("cat.alfa")
    arquivos = {nome.removesuffix(".csv"): conteudo.encode()}
    velha = _importar_databricks(cliente, csrf, arquivos, coletado_em="2026-12-01")
    nova = _importar_databricks(cliente, csrf, arquivos, coletado_em="2026-12-05")
    assert _guardados(sessao, velha["id"]) == []
    assert len(_guardados(sessao, nova["id"])) == 2
    assert _sugestao(cliente, ativo, "cat.alfa")["dados_guardados"] == 2


def test_ca6_a_coleta_mais_nova_de_outro_schema_nao_apaga_o_guardado(
    cliente, csrf, area, sessao
):
    ativo = _da_carga(sessao)
    _identificar(sessao, ativo, ("entra_app_id", APP_DADOS))
    alfa, beta = (_uso_do_aplicativo(s)[1].encode() for s in ("cat.alfa", "cat.beta"))
    velha = _importar_databricks(
        cliente, csrf, {"dbx_uso_tabelas_90d": alfa}, coletado_em="2026-12-01"
    )
    _importar_databricks(cliente, csrf, {"dbx_uso_tabelas_90d": beta}, coletado_em="2026-12-05")
    # Os dois schemas são do catálogo `cat`, mas só o schema foi sugerido: a coleta de
    # `cat.beta` não substitui o que espera `cat.alfa`.
    assert len(_guardados(sessao, velha["id"])) == 2
    assert _sugestao(cliente, ativo, "cat.alfa")["dados_guardados"] == 2


def test_ca2_a_ligacao_que_entra_com_a_confirmacao_fica_a_confirmar(
    cliente, csrf, area, sessao
):
    vendas, fin = _da_carga(sessao), _da_carga(sessao)
    _identificar(sessao, vendas, ("databricks_schema", "cat.vendas"))
    _sugerir_por_nome(sessao, fin, "databricks_schema", "cat.fin")
    linhagem = _arquivo(
        "dbx_linhagem_tabelas_90d", _linhagem("cat.vendas.pedidos", "cat.fin.razao")
    )
    _importar_databricks(cliente, csrf, {"dbx_linhagem_tabelas_90d": linhagem})
    assert _sugestao(cliente, fin, "cat.fin")["dados_guardados"] > 0
    _confirmar(cliente, csrf, fin, "cat.fin")
    [d] = sessao.scalars(
        select(Dependencia).where(
            Dependencia.origem_id == UUID(vendas["id"]), Dependencia.tipo == "dados"
        )
    ).all()
    assert d.destino_id == UUID(fin["id"])
    assert d.a_confirmar and d.fonte == "varredura:databricks"


def test_ca2_p181_a_ponta_gravada_a_mao_vale_como_confirmada_para_a_ligacao(
    cliente, csrf, area, sessao
):
    vendas, fin = _da_carga(sessao), _da_carga(sessao)
    _sugerir_por_nome(sessao, vendas, "databricks_schema", "cat.vendas")
    _sugerir_por_nome(sessao, fin, "databricks_schema", "cat.fin")
    linhagem = _arquivo(
        "dbx_linhagem_tabelas_90d", _linhagem("cat.vendas.pedidos", "cat.fin.razao")
    )
    _importar_databricks(cliente, csrf, {"dbx_linhagem_tabelas_90d": linhagem})
    # Alguém grava o identificador de uma ponta pela ficha, sem passar pela sugestão: é a
    # palavra de uma pessoa sobre aquele identificador, como a confirmação.
    _identificar(sessao, vendas, ("databricks_schema", "cat.vendas"))
    _confirmar(cliente, csrf, fin, "cat.fin")
    [d] = sessao.scalars(
        select(Dependencia).where(
            Dependencia.origem_id == UUID(vendas["id"]), Dependencia.tipo == "dados"
        )
    ).all()
    assert d.destino_id == UUID(fin["id"]) and d.a_confirmar


def test_a2_passado_o_teto_a_importacao_segue_e_o_relatorio_conta(
    cliente, csrf, area, sessao, monkeypatch
):
    monkeypatch.setattr(importacao_bruta, "MAIOR_GUARDA", 1)
    ativo = _da_carga(sessao)
    _identificar(sessao, ativo, ("entra_app_id", APP_DADOS))
    simulada = _simular(cliente, csrf, _uso_do_aplicativo("cat.alfa"))
    assert simulada["situacao"] == "simulada"
    # As duas linhas podem virar sugestão (o aplicativo confirmado liga o schema): só uma cabe.
    [guardada] = _guardados(sessao, simulada["id"])
    # A mesma tabela vista por uma pessoa soma na linha guardada: não gasta o teto nem se perde.
    assert (guardada.chave, guardada.contagens["acessos"]) == ("tabela:cat.alfa.tabela", 12)
    [arquivo] = simulada["simulacao"]["por_arquivo"]
    assert arquivo["ignoradas_por_motivo"] == {"dados de sugestão além do limite": 1}


def test_ca2_o_identificador_confirmado_entre_simular_e_aplicar_faz_o_dado_entrar(
    cliente, csrf, area, sessao
):
    ativo, outro = _da_carga(sessao), _da_carga(sessao)
    _identificar(sessao, ativo, ("entra_app_id", APP_DADOS))
    _identificar(sessao, outro, ("databricks_schema", "cat.velho"))
    simulada = _simular(cliente, csrf, _uso_do_aplicativo("cat.alfa", "cat.beta"))
    # Depois da simulação e antes de aplicar, alguém confirma o schema (de uma sugestão antiga);
    # o outro ativo, desativado, recebe `cat.beta`, que não entra.
    _identificar(sessao, ativo, ("databricks_schema", "cat.alfa"))
    _identificar(sessao, outro, ("databricks_schema", "cat.beta"))
    sessao.get(Ativo, UUID(outro["id"])).situacao = "desativado"
    sessao.flush()
    r = cliente.post(f"{URL}/{simulada['id']}/aplicacao", headers=csrf)
    assert r.status_code == 200, r.text
    assert _tabelas(sessao, ativo) == {"cat.alfa.tabela"}
    assert _tabelas(sessao, outro) == set()
    # Entraram as duas linhas de `cat.alfa` (a tabela e a tabela vista do aplicativo).
    assert r.json()["aplicacao"]["por_grupo"]["dados_guardados"] == {
        "entraram": 2, "nao_entraram": 2
    }
    chaves = {k for g in _guardados(sessao) for k in g.chaves_da_ponta + g.chaves_da_outra}
    assert "databricks_schema:cat.alfa" not in chaves
    # CA-4: o ativo que recebeu ganha o evento, com a fonte e as contagens; o desativado, não.
    [evento] = [e for e in _eventos_da_varredura(sessao, ativo) if "ados guardados" in e.texto]
    assert evento.texto == (
        "Dados guardados da varredura levados ao ativo ao aplicar a importação "
        "(Databricks: 2 detalhes)"
    )
    assert evento.dados == {
        "importacao_id": simulada["id"], "por_fonte": {"databricks": {"detalhe_databricks": 2}}
    }
    assert not [e for e in _eventos_da_varredura(sessao, outro) if "ados guardados" in e.texto]
    historico = cliente.get(f"/api/ativos/{ativo['id']}/historico").json()
    assert evento.texto in [i["texto"] for i in historico]


def test_p180_a_chave_confirmada_entre_as_partes_sobrevive_a_poda_e_entra_ao_aplicar(
    cliente, csrf, area, sessao, monkeypatch
):
    monkeypatch.setattr(importacao_bruta, "MAIOR_GUARDA", 3)
    ativo = _da_carga(sessao)
    tabelas = _arquivo("dbx_tabelas", _tabela("cat.alfa.pedidos"))
    _, uso = _uso_com_ruido(10)
    arquivos = {"dbx_tabelas": tabelas, "dbx_uso_tabelas_90d": uso.encode()}
    imp = _criar(cliente, csrf, *(_entrada(f"{n}.csv", c) for n, c in arquivos.items())).json()
    primeiro, segundo = imp["arquivos"]
    _enviar_tudo(cliente, csrf, imp["id"], primeiro["id"], arquivos["dbx_tabelas"])
    # Entre uma parte e outra, alguém confirma o schema guardado na primeira.
    _identificar(sessao, ativo, ("databricks_schema", "cat.alfa"))
    _enviar_tudo(cliente, csrf, imp["id"], segundo["id"], arquivos["dbx_uso_tabelas_90d"])
    # O ruído da segunda enche o teto: a poda não apaga o que a chave confirmada já casa.
    assert "tabela:cat.alfa.pedidos" in {g.chave for g in _guardados(sessao, imp["id"])}
    r = cliente.post(f"{URL}/{imp['id']}/aplicacao", headers=csrf)
    assert r.status_code == 200, r.text
    assert "cat.alfa.pedidos" in _tabelas(sessao, ativo)


def _uso_com_ruido(ruido: int) -> tuple[str, str]:
    """Muitas tabelas de schemas que nada liga a um ativo, antes do schema do aplicativo."""
    linhas = [_uso(f"cat.zz_ruido_{i}.tabela", PESSOA, "SELECT", 1) for i in range(ruido)]
    linhas.append(_uso("cat.alfa.tabela", APP_DADOS, "SELECT", 3))
    return "dbx_uso_tabelas_90d.csv", _arquivo("dbx_uso_tabelas_90d", *linhas).decode()


def test_p180_o_achado_que_nao_vira_sugestao_nao_gasta_o_teto(
    cliente, csrf, area, sessao, monkeypatch
):
    monkeypatch.setattr(importacao_bruta, "MAIOR_GUARDA", 4)
    ativo = _da_carga(sessao)
    _identificar(sessao, ativo, ("entra_app_id", APP_DADOS))
    simulada = _simular(cliente, csrf, _uso_com_ruido(30))
    chaves = {g.chave for g in _guardados(sessao, simulada["id"])}
    assert {"tabela:cat.alfa.tabela", "tabela_do_aplicativo:cat.alfa.tabela"} <= chaves
    assert len(chaves) <= 4
    [arquivo] = simulada["simulacao"]["por_arquivo"]
    assert "dados de sugestão além do limite" not in arquivo["ignoradas_por_motivo"]
    # Ao aplicar, fica só o que tem sugestão: o ruído não chega aos 30 dias.
    r = cliente.post(f"{URL}/{simulada['id']}/aplicacao", headers=csrf)
    assert r.status_code == 200, r.text
    assert {g.chave for g in _guardados(sessao, simulada["id"]) if g.papel == "pendente"} == {
        "tabela:cat.alfa.tabela", "tabela_do_aplicativo:cat.alfa.tabela"
    }


# -- a poda lê só a vizinhança dos confirmados (desempenho do envio da linhagem) ---------------

_PIPE = "0e1d2c3b-0000-4000-8000-0000000f1fe0"
_HOMONIMO_A = "0a0a0a0a-0000-4000-8000-00000000aaaa"
_HOMONIMO_B = "0b0b0b0b-0000-4000-8000-00000000bbbb"


def _area_com_elos(cliente, csrf, sessao, elos: list[Elo]) -> UUID:
    """Uma importação recebendo, com os elos dados na área (o grafo da coleta)."""
    imp = _criar(cliente, csrf, _entrada("dbx_jobs.csv", _jobs(_linha_do_job("1")))).json()
    iid = UUID(imp["id"])
    area = importacao_bruta.AreaDoResultado(sessao, iid)
    for elo in elos:
        area.somar(None, GRUPO_DO_GRAFO, elo.chave(), {}, fonte="databricks", coletado_em=COLETA)
    area.gravar()
    return iid


def _ruido(n: int, de: int = 0) -> list[Elo]:
    """Elos de aplicativos e schemas que nenhum identificador confirmado alcança."""
    return [
        Elo(grafo.APP, f"{i:08x}-0000-4000-8000-000000000000", grafo.SCHEMA, f"ruido.s{i}")
        for i in range(de, de + n)
    ]


def _vizinhanca() -> list[Elo]:
    """Sementes com caminhos de um e dois saltos, nó largo e recurso com aplicativos homônimos."""
    return [
        Elo(grafo.APP, APP_DADOS, grafo.SCHEMA, "cat.alfa"),
        Elo(grafo.APP, APP_DADOS, grafo.SCHEMA, "Cat.Beta "),
        # O schema do meio não leva adiante: cat.gama não é alcançado pelo aplicativo.
        Elo(grafo.PIPELINE, _PIPE, grafo.SCHEMA, "cat.alfa"),
        Elo(grafo.PIPELINE, _PIPE, grafo.SCHEMA, "cat.gama"),
        # Dois saltos pelo pipeline: cat.delta é confirmado, cat.eps é alcançado.
        Elo(grafo.PIPELINE, "1f1f1f1f-0000-4000-8000-000000000001", grafo.SCHEMA, "cat.delta"),
        Elo(grafo.PIPELINE, "1f1f1f1f-0000-4000-8000-000000000001", grafo.SCHEMA, "cat.eps"),
        # O recurso com dois aplicativos de mesmo nome não leva adiante; o outro leva.
        Elo(grafo.RECURSO, "Meu Recurso", grafo.GRUPO, "rg-dados"),
        Elo(grafo.RECURSO, "Meu Recurso", grafo.TAG, "TAG-A"),
        Elo.do_nome(grafo.APP, _HOMONIMO_A, "meu  recurso"),
        Elo.do_nome(grafo.APP, _HOMONIMO_B, "Meu Recurso"),
        Elo(grafo.RECURSO, "Outro Recurso", grafo.GRUPO, "rg-dados"),
        Elo(grafo.RECURSO, "Outro Recurso", grafo.TAG, "TAG-B"),
        # Pipeline ao lado de uma semente com mais de 5 schemas: não leva adiante.
        *(Elo(grafo.PIPELINE, "2f2f2f2f-0000-4000-8000-000000000002", grafo.SCHEMA, s)
          for s in ("cat.delta", *(f"cat.largo{i}" for i in range(6)))),
        # O aplicativo de dois ativos não propaga; o do ativo desativado não recebe.
        Elo(grafo.APP, APP_MI, grafo.SCHEMA, "cat.dos_dois"),
        Elo(grafo.SCHEMA, "cat.desligado", grafo.APP, "3f3f3f3f-0000-4000-8000-000000000003"),
    ]


def _semear(sessao) -> None:
    _identificar(sessao, _da_carga(sessao), ("entra_app_id", APP_DADOS))
    _identificar(sessao, _da_carga(sessao), ("databricks_schema", "cat.delta"))
    _identificar(sessao, _da_carga(sessao), ("azure_grupo_de_recursos", "rg-dados"))
    _identificar(sessao, _da_carga(sessao), ("entra_app_id", APP_MI))
    _identificar(sessao, _da_carga(sessao), ("entra_app_id", APP_MI))
    desligado = _da_carga(sessao)
    _identificar(sessao, desligado, ("databricks_schema", "cat.desligado"))
    sessao.get(Ativo, UUID(desligado["id"])).situacao = "desativado"
    sessao.flush()


def _ligadas_lendo_tudo(sessao, iid: UUID) -> set[str]:
    """As candidatas do grafo como a aplicação as acha: o grafo inteiro da área."""
    elos = importacao_bruta._resultados(sessao, iid, GRUPO_DO_GRAFO)
    return {chave_em_texto(s.tipo, s.valor) for s in ligacoes_possiveis(sessao, elos)}


def test_desempenho_ca2_as_candidatas_da_poda_sao_as_do_grafo_inteiro(cliente, csrf, sessao):
    _semear(sessao)
    iid = _area_com_elos(cliente, csrf, sessao, _vizinhanca() + _ruido(40))
    esperadas = _ligadas_lendo_tudo(sessao, iid)
    assert {"databricks_schema:cat.alfa", "databricks_schema:cat.eps",
            "azure_tag_aplicacao:tag-b"} <= esperadas
    assert not {"azure_tag_aplicacao:tag-a", "databricks_schema:cat.largo0",
                "databricks_schema:cat.dos_dois",
                "entra_app_id:3f3f3f3f-0000-4000-8000-000000000003"} & esperadas
    assert importacao_bruta._candidatas(sessao, iid) == esperadas


def test_desempenho_a_confirmacao_no_meio_da_poda_nao_entra_pela_metade(
    cliente, csrf, sessao, monkeypatch
):
    _semear(sessao)
    iid = _area_com_elos(cliente, csrf, sessao, _vizinhanca())
    antes = _ligadas_lendo_tudo(sessao, iid)
    original = importacao_bruta._elos_ao_redor

    def e_alguem_confirma(*args):
        elos = original(*args)
        # Entre a vizinhança e a propagação, o schema vizinho vira identificador confirmado.
        _identificar(sessao, _da_carga(sessao), ("databricks_schema", "cat.alfa"))
        return elos

    monkeypatch.setattr(importacao_bruta, "_elos_ao_redor", e_alguem_confirma)
    # A poda responde pelos confirmados que leu: a vizinhança deles está inteira.
    assert importacao_bruta._candidatas(sessao, iid) == antes


def test_desempenho_a_vizinhanca_e_lida_pelo_indice_dos_nos(cliente, csrf, sessao):
    _semear(sessao)
    iid = _area_com_elos(cliente, csrf, sessao, _vizinhanca() + _ruido(3000))
    sessao.execute(text("analyze resultado_da_importacao"))
    consultas: list[tuple[str, object]] = []

    def guardar(_conexao, _cursor, sql, parametros, _contexto, _varios):
        if "&&" in sql:
            consultas.append((sql, parametros))

    conexao = sessao.connection()
    event.listen(conexao, "before_cursor_execute", guardar)
    try:
        importacao_bruta._candidatas(sessao, iid)
    finally:
        event.remove(conexao, "before_cursor_execute", guardar)
    assert consultas
    cursor = conexao.connection.cursor()
    # A tabela do teste é pequena para o planejador largar a leitura sequencial; sem ela, o
    # índice dos nós ainda precisa vencer o da importação (que leria a área inteira dela).
    cursor.execute("set local enable_seqscan = off; set local enable_indexscan = off")
    for sql, parametros in consultas:
        cursor.execute("explain " + sql, parametros)
        plano = " ".join(linha[0] for linha in cursor.fetchall())
        assert "resultado_da_importacao_por_no" in plano, plano


def test_desempenho_ca1_a_poda_nao_le_o_grafo_que_os_confirmados_nao_alcancam(
    cliente, csrf, sessao, monkeypatch
):
    _semear(sessao)
    ligados: list[Elo] = []
    original = grafo.GrafoDaColeta.ligar

    def contar(self, elo, fonte, coletado_em):
        ligados.append(elo)
        original(self, elo, fonte, coletado_em)

    monkeypatch.setattr(grafo.GrafoDaColeta, "ligar", contar)
    pouco = _area_com_elos(cliente, csrf, sessao, _vizinhanca() + _ruido(20))
    importacao_bruta._candidatas(sessao, pouco)
    lidos_com_pouco, ligados[:] = len(ligados), []
    muito = _area_com_elos(cliente, csrf, sessao, _vizinhanca() + _ruido(400))
    importacao_bruta._candidatas(sessao, muito)
    # O que a poda lê não cresce com o que a área já guardou longe dos confirmados.
    assert len(ligados) == lidos_com_pouco <= len(_vizinhanca())


def test_desempenho_o_elo_gravado_antes_da_0069_faz_a_poda_ler_o_grafo_inteiro(
    cliente, csrf, sessao
):
    _semear(sessao)
    iid = _area_com_elos(cliente, csrf, sessao, _vizinhanca() + _ruido(10))
    # Sem os nós, a vizinhança não se acha pelo índice: a resposta vem do grafo inteiro.
    sessao.execute(
        update(ResultadoDaImportacao)
        .where(ResultadoDaImportacao.importacao_id == iid,
               ResultadoDaImportacao.chave.contains("cat.alfa"))
        .values(nos=None)
    )
    assert importacao_bruta._elos_ao_redor(sessao, iid, set()) is None
    assert importacao_bruta._candidatas(sessao, iid) == _ligadas_lendo_tudo(sessao, iid)
    assert "databricks_schema:cat.alfa" in _ligadas_lendo_tudo(sessao, iid)
    # A mesma chave gravada de novo ganha os nós, e a importação volta a ler só a vizinhança.
    area = importacao_bruta.AreaDoResultado(sessao, iid)
    for elo in _vizinhanca():
        area.somar(None, GRUPO_DO_GRAFO, elo.chave(), {}, fonte="databricks", coletado_em=COLETA)
    area.gravar()
    assert importacao_bruta._elos_ao_redor(sessao, iid, set()) is not None


# -- P178: as pontas achadas pelo nome do recurso ou do aplicativo sugerido -------------------

_CABECALHO_APPINSIGHTS = APPINSIGHTS.split("\r\n", 1)[0]
_CABECALHO_SIGNINS = SIGNINS.split("\r\n", 1)[0]
APP_VENDAS = "5a1e5000-0000-4000-8000-0000000a1e50"
DOIS_RECURSOS = (
    "az_recursos_todos.csv",
    _recursos(("app-origem", "rg-origem", "ORIGEM"), ("api-destino", "rg-destino", "DESTINO")),
)


def _dependencia(origem: str, alvo: str, chamadas: int) -> tuple[str, str]:
    linha = f'"ws";"appi";"{origem}";"HTTP";"https://{alvo}/v1";"{chamadas}";"1";"";""\r\n'
    return "az_appinsights_dependencias_30d.csv", f"{_CABECALHO_APPINSIGHTS}\r\n{linha}"


def _pendentes(sessao, iid: str | None = None) -> set[tuple[str, str]]:
    return {(g.grupo, g.chave) for g in _guardados(sessao, iid) if g.papel == "pendente"}


def _ligacoes_da_azure(sessao, origem) -> list[Dependencia]:
    return list(sessao.scalars(
        select(Dependencia).where(
            Dependencia.origem_id == UUID(origem["id"]), Dependencia.fonte == "varredura:azure"
        )
    ))


def test_p178_ca1_ca5_a_dependencia_entre_recursos_sugeridos_entra_ao_confirmar_as_pontas(
    cliente, csrf, area, sessao
):
    origem, destino = _da_carga(sessao), _da_carga(sessao)
    _sugerir_por_nome(sessao, origem, "azure_tag_aplicacao", "ORIGEM", fonte="azure")
    _sugerir_por_nome(sessao, destino, "azure_tag_aplicacao", "DESTINO", fonte="azure")
    dependencia = _dependencia("app-origem", "api-destino", 40)
    aplicada = _importar(cliente, csrf, DOIS_RECURSOS, dependencia)
    assert _pendentes(sessao, aplicada["id"]) == {
        ("ligacao_azure", "dados"), ("uso_azure", "chamou"), ("uso_azure", "foi_chamado")
    }

    # Com uma ponta confirmada, o uso dela entra e a ligação espera a outra.
    _confirmar(cliente, csrf, origem, "ORIGEM")
    assert _ligacoes_da_azure(sessao, origem) == []
    assert sessao.get(UsoPorFonte, (UUID(origem["id"]), "azure")).acessos == 40
    [ligacao] = [g for g in _guardados(sessao) if g.grupo == "ligacao_azure"]
    assert (ligacao.ativo_id, ligacao.chaves_da_ponta) == (UUID(origem["id"]), [])

    _confirmar(cliente, csrf, destino, "DESTINO")
    [dep] = _ligacoes_da_azure(sessao, origem)
    assert (dep.destino_id, dep.tipo, dep.a_confirmar) == (UUID(destino["id"]), "dados", True)
    assert sessao.get(UsoPorFonte, (UUID(destino["id"]), "azure")).acessos == 40
    assert _pendentes(sessao) == set()
    # CA-5: o recurso sugerido não entra no ativo: nem detalhes da Azure nem onde roda.
    for ativo in (origem, destino):
        assert sessao.scalars(
            select(DetalheDaVarredura).where(DetalheDaVarredura.ativo_id == UUID(ativo["id"]))
        ).all() == []
        assert sessao.get(Ativo, UUID(ativo["id"])).hospedagem_varredura_fonte is None


def test_p178_ca2_o_login_pelo_nome_do_aplicativo_sugerido_entra_ao_confirmar(
    cliente, csrf, area, sessao
):
    ativo = _da_carga(sessao)
    _sugerir_por_nome(sessao, ativo, "entra_app_id", APP_VENDAS, fonte="entra")
    principais = (
        "entra_service_principals.csv",
        _principais((APP_VENDAS, "Sistema Vendas", "Application")),
    )
    logins = (
        "entra_signins_por_aplicacao_30d.csv",
        f'{_CABECALHO_SIGNINS}\r\n"Sistema  vendas";"50";"2";"96";"D30"\r\n',
    )
    aplicada = _importar(cliente, csrf, principais, logins)
    assert ("login_entra", f"entra|{chave_do_app('Sistema Vendas')}") in _pendentes(
        sessao, aplicada["id"]
    )
    assert _ficha(cliente, ativo)["login"] is None
    _confirmar(cliente, csrf, ativo, APP_VENDAS)
    login = _ficha(cliente, ativo)["login"]
    assert (login["fonte"], login["sucesso"], login["falha"]) == ("entra", 50, 2)


def test_p178_ca3_o_indice_vive_so_na_simulacao_e_descartar_apaga_as_linhas(
    cliente, csrf, area, sessao
):
    origem, destino = _da_carga(sessao), _da_carga(sessao)
    _identificar(sessao, origem, ("azure_tag_aplicacao", "ORIGEM"))
    _sugerir_por_nome(sessao, destino, "azure_tag_aplicacao", "DESTINO", fonte="azure")
    arquivos = (DOIS_RECURSOS, _dependencia("app-origem", "api-destino", 40))
    simulada = _simular(cliente, csrf, *arquivos)
    # Só o recurso que espera a sugestão entra no índice, pelo nome; o casado não.
    indice = [g for g in _guardados(sessao, simulada["id"]) if g.papel == "indice"]
    assert [(g.grupo, g.chave, g.ativo_id) for g in indice] == [
        ("recurso_azure", "api-destino", None)
    ]
    assert chave_em_texto("azure_tag_aplicacao", "DESTINO") in indice[0].chaves_da_ponta
    # O relatório conta a ponta pendente como hoje: sem correspondência.
    ligacoes = simulada["simulacao"]["por_arquivo"][1]
    assert ligacoes["casadas"] == 1 and ligacoes["sem_correspondencia"] == 2

    r = cliente.post(f"{URL}/{simulada['id']}/aplicacao", headers=csrf)
    assert r.status_code == 200, r.text
    guardados = _guardados(sessao, simulada["id"])
    # Ao aplicar, o índice sai; ficam as pendentes e a base do uso de quem já casou.
    assert {g.papel for g in guardados} == {"pendente", "base"}
    [ligacao] = [g for g in guardados if g.grupo == "ligacao_azure"]
    assert ligacao.ativo_id == UUID(origem["id"])
    assert chave_em_texto("azure_tag_aplicacao", "DESTINO") in ligacao.chaves_da_outra

    # A simulação que vence leva o índice dela.
    outra = _simular(cliente, csrf, *arquivos)
    assert any(g.papel == "indice" for g in _guardados(sessao, outra["id"]))
    vencer(sessao, datetime.now(UTC) + timedelta(hours=25))
    assert _guardados(sessao, outra["id"]) == []

    _confirmar(cliente, csrf, destino, "DESTINO", "descarte")
    assert _pendentes(sessao) == set()
    assert _ligacoes_da_azure(sessao, origem) == []


def test_p178_ca4_o_nome_casado_vence_o_mesmo_nome_sugerido(cliente, csrf, area, sessao):
    origem, casado, sugerido = _da_carga(sessao), _da_carga(sessao), _da_carga(sessao)
    _identificar(sessao, origem, ("azure_tag_aplicacao", "ORIGEM"))
    _identificar(sessao, casado, ("azure_tag_aplicacao", "CASADO"))
    _sugerir_por_nome(sessao, sugerido, "azure_tag_aplicacao", "SUGERIDO", fonte="azure")
    recursos = (
        "az_recursos_todos.csv",
        _recursos(
            ("app-origem", "rg-origem", "ORIGEM"),
            ("api-destino", "rg-casado", "CASADO"),
            ("api-destino", "rg-sugerido", "SUGERIDO"),
        ),
    )
    aplicada = _importar(cliente, csrf, recursos, _dependencia("app-origem", "api-destino", 40))
    [dep] = _ligacoes_da_azure(sessao, origem)
    assert dep.destino_id == UUID(casado["id"])
    assert _pendentes(sessao, aplicada["id"]) == set()


def test_p178_teto_o_indice_conta_no_teto_da_guarda(cliente, csrf, area, sessao, monkeypatch):
    monkeypatch.setattr(importacao_bruta, "MAIOR_GUARDA", 1)
    _sugerir_por_nome(sessao, _da_carga(sessao), "azure_tag_aplicacao", "ORIGEM", fonte="azure")
    _sugerir_por_nome(sessao, _da_carga(sessao), "azure_tag_aplicacao", "DESTINO", fonte="azure")
    simulada = _simular(cliente, csrf, DOIS_RECURSOS)
    assert len(_guardados(sessao, simulada["id"])) == 1
    [arquivo] = simulada["simulacao"]["por_arquivo"]
    assert arquivo["ignoradas_por_motivo"] == {"dados de sugestão além do limite": 1}

def test_p178_ca1_recursos_sugeridos_distintos_com_o_mesmo_nome_nao_escolhem_um(
    cliente, csrf, area, sessao
):
    origem, vendas, financas = _da_carga(sessao), _da_carga(sessao), _da_carga(sessao)
    _identificar(sessao, origem, ("azure_tag_aplicacao", "ORIGEM"))
    _sugerir_por_nome(sessao, vendas, "azure_tag_aplicacao", "VENDAS", fonte="azure")
    _sugerir_por_nome(sessao, financas, "azure_tag_aplicacao", "FINANCAS", fonte="azure")
    recursos = (
        "az_recursos_todos.csv",
        _recursos(
            ("app-origem", "rg-origem", "ORIGEM"),
            ("api-destino", "rg-vendas", "VENDAS"),
            ("api-destino", "rg-financas", "FINANCAS"),
        ),
    )
    simulada = _simular(cliente, csrf, recursos, _dependencia("app-origem", "api-destino", 40))
    # Como o nome de dois ativos casados: a ligação não espera nenhum dos dois.
    assert simulada["simulacao"]["por_arquivo"][1]["compartilhadas"] == 2
    assert not {g for g in _pendentes(sessao, simulada["id"]) if g[0] == "ligacao_azure"}

def test_p178_teto_a_poda_nao_desfaz_o_nome_de_recursos_distintos(
    cliente, csrf, area, sessao, monkeypatch
):
    monkeypatch.setattr(importacao_bruta, "MAIOR_GUARDA", 3)
    origem = _da_carga(sessao)
    _identificar(sessao, origem, ("azure_tag_aplicacao", "ORIGEM"))
    _sugerir_por_nome(sessao, _da_carga(sessao), "azure_tag_aplicacao", "VENDAS", fonte="azure")
    _sugerir_por_nome(sessao, _da_carga(sessao), "azure_tag_aplicacao", "OUTRO", fonte="azure")
    recursos = (
        "az_recursos_todos.csv",
        _recursos(
            ("app-origem", "rg-origem", "ORIGEM"),
            ("api-destino", "rg-vendas", "VENDAS"),
            ("api-destino", "rg-morto", "MORTO"),
            ("api-outro", "rg-outro", "OUTRO"),
        ),
    )
    _, primeira = _dependencia("app-origem", "api-outro", 5)
    _, segunda = _dependencia("app-origem", "api-destino", 40)
    dependencias = (
        "az_appinsights_dependencias_30d.csv", primeira + segunda.split("\r\n", 1)[1]
    )
    simulada = _simular(cliente, csrf, recursos, dependencias)
    # A primeira linha enche o teto e poda; o índice de `api-destino` sem sugestão fica, e a
    # segunda linha continua sem escolher entre os dois recursos.
    indice = {
        tuple(g.chaves_da_ponta)
        for g in _guardados(sessao, simulada["id"])
        if g.papel == "indice" and g.chave == "api-destino"
    }
    assert len(indice) == 2
    assert simulada["simulacao"]["por_arquivo"][1]["compartilhadas"] == 2

def test_p178_teto_o_segundo_recurso_de_mesmo_nome_que_chega_cheio_nao_fica_com_o_nome(
    cliente, csrf, area, sessao, monkeypatch
):
    monkeypatch.setattr(importacao_bruta, "MAIOR_GUARDA", 2)
    origem = _da_carga(sessao)
    _identificar(sessao, origem, ("azure_tag_aplicacao", "ORIGEM"))
    _sugerir_por_nome(sessao, _da_carga(sessao), "azure_tag_aplicacao", "VENDAS", fonte="azure")
    _sugerir_por_nome(sessao, _da_carga(sessao), "azure_tag_aplicacao", "OUTRO", fonte="azure")
    recursos = (
        "az_recursos_todos.csv",
        _recursos(
            ("app-origem", "rg-origem", "ORIGEM"),
            ("api-destino", "rg-morto", "MORTO"),
            ("api-outro", "rg-outro", "OUTRO"),
            ("api-destino", "rg-vendas", "VENDAS"),
        ),
    )
    simulada = _simular(cliente, csrf, recursos, _dependencia("app-origem", "api-destino", 40))
    # O teto enche antes do segundo `api-destino`: a poda não tira o primeiro para dar lugar a
    # ele, e nada do nome fica à espera da sugestão de vendas.
    vendas = chave_em_texto("azure_tag_aplicacao", "VENDAS")
    guardados = _guardados(sessao, simulada["id"])
    assert {g.chave for g in guardados if g.papel == "indice"} == {"api-destino", "api-outro"}
    assert not [g for g in guardados if vendas in g.chaves_da_ponta + g.chaves_da_outra]
