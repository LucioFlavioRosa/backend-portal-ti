"""O grafo da coleta e a propagação a partir do identificador confirmado (regra pura, sem banco).

CA-1 (identidade gerenciada), CA-2 (schemas do aplicativo), CA-3 (largura e ambiguidade).
Dados sintéticos: nomes e GUIDs inventados para o teste.
"""

from __future__ import annotations

from datetime import date
from uuid import UUID

from app.dominio import grafo_da_coleta as g
from app.dominio.leitor_de_varredura import Elo
from app.dominio.leitores.azure import LEITORES_DA_AZURE
from app.dominio.leitores.databricks import LeitorDeJobs, LeitorDeLinhagem, LeitorDeUso
from app.dominio.leitores.entra import LEITORES_DO_ENTRA

A = UUID("00000000-0000-4000-8000-00000000000a")
B = UUID("00000000-0000-4000-8000-00000000000b")
APP_1 = "11111111-1111-4111-8111-111111111111"
APP_2 = "22222222-2222-4222-8222-222222222222"
COLETA = date(2026, 12, 9)


def _grafo(*elos: tuple[Elo, str]) -> g.GrafoDaColeta:
    grafo = g.GrafoDaColeta()
    for elo, fonte in elos:
        grafo.ligar(elo, fonte, COLETA)
    return grafo


def _recurso(nome: str, grupo: str, tag: str | None = None) -> list[tuple[Elo, str]]:
    elos = [(Elo(g.RECURSO, nome, g.GRUPO, grupo), "azure")]
    if tag:
        elos.append((Elo(g.RECURSO, nome, g.TAG, tag), "azure"))
    return elos


def _identidade(nome: str, app_id: str) -> tuple[Elo, str]:
    return Elo(g.RECURSO, nome, g.APP, app_id), "entra"


def _nome(app_id: str, nome: str) -> tuple[Elo, str]:
    return Elo.do_nome(g.APP, app_id, nome), "entra"


def _uso(app_id: str, schema: str) -> tuple[Elo, str]:
    return Elo(g.APP, app_id, g.SCHEMA, schema), "databricks"


def _sugestoes(grafo, donos, recebem=(A,)):
    return {
        (s.ativo_id, s.tipo, s.valor): s
        for s in g.propagar(grafo, {k: frozenset(v) for k, v in donos.items()}, recebem)
    }


def test_ca1_tag_confirmada_sugere_o_aplicativo_da_identidade_gerenciada():
    grafo = _grafo(*_recurso("func-exemplo", "rg-exemplo", "EXEMPLO"),
                   _identidade("func-exemplo", APP_1), _nome(APP_1, "func-exemplo"))
    s = _sugestoes(grafo, {(g.TAG, "exemplo"): {A}})
    app = s[(A, g.APP, APP_1)]
    assert (app.nome_na_varredura, app.fonte, app.coletado_em) == ("func-exemplo", "entra", COLETA)
    assert app.ligacao == "identidade gerenciada do recurso “func-exemplo” da Azure"
    # O grupo do recurso também é sugerido (dois saltos, pelo recurso).
    assert s[(A, g.GRUPO, "rg-exemplo")].ligacao == "grupo do recurso “func-exemplo” da Azure"


def test_ca1_grupo_confirmado_sugere_o_aplicativo_e_a_tag():
    grafo = _grafo(*_recurso("func-exemplo", "rg-exemplo", "EXEMPLO"),
                   _identidade("func-exemplo", APP_1))
    s = _sugestoes(grafo, {(g.GRUPO, "rg-exemplo"): {A}})
    assert set(s) == {(A, g.APP, APP_1), (A, g.TAG, "EXEMPLO")}
    assert s[(A, g.TAG, "EXEMPLO")].ligacao == "tag do recurso “func-exemplo” da Azure"


def test_ca1_aplicativo_confirmado_sugere_o_grupo_e_a_tag_do_recurso():
    grafo = _grafo(*_recurso("func-exemplo", "rg-exemplo", "EXEMPLO"),
                   _identidade("func-exemplo", APP_1))
    s = _sugestoes(grafo, {(g.APP, APP_1): {A}})
    assert set(s) == {(A, g.GRUPO, "rg-exemplo"), (A, g.TAG, "EXEMPLO")}


def test_ca2_aplicativo_confirmado_sugere_os_schemas_que_ele_usa():
    grafo = _grafo(*(_uso(APP_1, f"cat.schema_{i}") for i in range(5)))
    s = _sugestoes(grafo, {(g.APP, APP_1): {A}})
    assert {k[2] for k in s} == {f"cat.schema_{i}" for i in range(5)}
    um = s[(A, g.SCHEMA, "cat.schema_0")]
    assert (um.fonte, um.nome_na_varredura) == ("databricks", "cat.schema_0")
    assert um.ligacao == f"usado pelo aplicativo “{APP_1}” do Entra ID"


def test_ca2_dois_saltos_por_um_no_que_nao_e_do_ativo_dizem_o_caminho_inteiro():
    pipeline = "33333333-3333-4333-8333-333333333333"
    grafo = _grafo(
        (Elo(g.APP, APP_1, g.PIPELINE, pipeline), "databricks"),
        (Elo(g.PIPELINE, pipeline, g.SCHEMA, "cat.destino"), "databricks"),
    )
    s = _sugestoes(grafo, {(g.APP, APP_1): {A}})
    assert s[(A, g.SCHEMA, "cat.destino")].ligacao == (
        f"lido ou escrito pelo pipeline “{pipeline}” do Databricks, "
        f"executado pelo aplicativo “{APP_1}” do Entra ID"
    )


def test_tres_saltos_nao_chegam():
    # tag → recurso → aplicativo → schema: o schema está a três saltos.
    grafo = _grafo(*_recurso("func-exemplo", "rg-exemplo", "EXEMPLO"),
                   _identidade("func-exemplo", APP_1), _uso(APP_1, "cat.longe"))
    s = _sugestoes(grafo, {(g.TAG, "exemplo"): {A}})
    assert (A, g.SCHEMA, "cat.longe") not in s


def test_ca3_aplicativo_com_mais_de_5_schemas_nao_propaga():
    grafo = _grafo(*(_uso(APP_1, f"cat.schema_{i}") for i in range(6)))
    assert _sugestoes(grafo, {(g.APP, APP_1): {A}}) == {}


def test_ca3_chave_ligada_a_mais_de_5_ativos_nao_propaga():
    # O schema de A é usado por seis aplicativos de outros ativos e por um sem dono.
    outros = {f"{i:08d}-0000-4000-8000-000000000000": UUID(int=i + 100) for i in range(6)}
    grafo = _grafo(*(_uso(app, "cat.s") for app in outros), _uso(APP_1, "cat.s"))
    donos = {(g.SCHEMA, "cat.s"): {A}, **{(g.APP, app): {o} for app, o in outros.items()}}
    assert _sugestoes(grafo, donos) == {}
    # Com cinco aplicativos no schema (quatro com dono), propaga o sem dono.
    quatro = dict(list(outros.items())[:4])
    grafo = _grafo(*(_uso(app, "cat.s") for app in quatro), _uso(APP_1, "cat.s"))
    donos = {(g.SCHEMA, "cat.s"): {A}, **{(g.APP, app): {o} for app, o in quatro.items()}}
    assert set(_sugestoes(grafo, donos)) == {(A, g.APP, APP_1)}


def test_ca3_aplicativo_que_chega_a_6_schemas_pelos_pipelines_nao_propaga():
    # Dois pipelines de três schemas cada; um schema já é de B: a chave de A alcança seis.
    elos = [(Elo(g.APP, APP_1, g.PIPELINE, p), "databricks") for p in ("p1", "p2")]
    elos += [(Elo(g.PIPELINE, p, g.SCHEMA, f"cat.{p}_{i}"), "databricks")
             for p in ("p1", "p2") for i in range(3)]
    s = _sugestoes(_grafo(*elos), {(g.APP, APP_1): {A}, (g.SCHEMA, "cat.p1_0"): {B}})
    assert not {k for k in s if k[1] == g.SCHEMA}


def test_ca3_identidade_gerenciada_com_o_nome_de_outro_aplicativo_nao_liga():
    grafo = _grafo(*_recurso("func-exemplo", "rg-exemplo", "EXEMPLO"),
                   _identidade("func-exemplo", APP_1), _nome(APP_1, "func-exemplo"),
                   _nome(APP_2, "func-exemplo"))
    s = _sugestoes(grafo, {(g.TAG, "exemplo"): {A}})
    assert not {k for k in s if k[1] == g.APP}


def test_cada_semente_caminha_sozinha():
    # O grupo largo de A não esconde a tag que o aplicativo de A alcança sozinho.
    apps = [f"{i:08d}-1111-4111-8111-111111111111" for i in range(6)]
    elos = [e for i in range(6) for e in _recurso(f"func-{i}", "rg-grande", f"TAG{i}")]
    grafo = _grafo(*elos, *(_identidade(f"func-{i}", app) for i, app in enumerate(apps)))
    s = _sugestoes(grafo, {(g.GRUPO, "rg-grande"): {A}, (g.APP, apps[0]): {A}})
    assert set(s) == {(A, g.TAG, "TAG0")}


def test_ca2_o_aplicativo_aparece_pelo_nome_que_o_entra_da():
    grafo = _grafo(_uso(APP_1, "cat.vendas"), _nome(APP_1, "app-exemplo"))
    s = _sugestoes(grafo, {(g.APP, APP_1): {A}})
    schema = s[(A, g.SCHEMA, "cat.vendas")]
    assert schema.ligacao == "usado pelo aplicativo “app-exemplo” do Entra ID"
    s = _sugestoes(grafo, {(g.SCHEMA, "cat.vendas"): {A}})
    assert s[(A, g.APP, APP_1)].nome_na_varredura == "app-exemplo"


def test_o_schema_do_meio_nao_liga_dois_aplicativos():
    # Os dois aplicativos leem o mesmo schema: um não é sugerido ao dono do outro.
    grafo = _grafo(_uso(APP_1, "cat.referencia"), _uso(APP_2, "cat.referencia"))
    assert set(_sugestoes(grafo, {(g.APP, APP_1): {A}})) == {(A, g.SCHEMA, "cat.referencia")}


def test_ca3_grupo_de_mais_de_5_recursos_nao_sugere_os_aplicativos():
    apps = [f"{i:08d}-1111-4111-8111-111111111111" for i in range(6)]
    elos = [e for i in range(6) for e in _recurso(f"func-{i}", "rg-grande", "EXEMPLO")]
    grafo = _grafo(*elos, *(_identidade(f"func-{i}", app) for i, app in enumerate(apps)))
    assert set(_sugestoes(grafo, {(g.GRUPO, "rg-grande"): {A}})) == {(A, g.TAG, "EXEMPLO")}
    # Com cinco, sugere.
    grafo = _grafo(*elos[:10], *(_identidade(f"func-{i}", app) for i, app in enumerate(apps[:5])))
    assert len(_sugestoes(grafo, {(g.GRUPO, "rg-grande"): {A}})) == 6


def test_ca3_nome_de_recurso_em_dois_grupos_nao_liga():
    grafo =_grafo(*_recurso("func-exemplo", "rg-um", "EXEMPLO"),
                   *_recurso("func-exemplo", "rg-dois"),
                   _identidade("func-exemplo", APP_1))
    assert _sugestoes(grafo, {(g.TAG, "exemplo"): {A}}) == {}


def test_ca3_identidade_gerenciada_com_nome_repetido_nao_liga():
    grafo = _grafo(*_recurso("func-exemplo", "rg-exemplo", "EXEMPLO"),
                   _identidade("func-exemplo", APP_1), _identidade("func-exemplo", APP_2))
    s = _sugestoes(grafo, {(g.TAG, "exemplo"): {A}})
    assert not {k for k in s if k[1] == g.APP}


def test_ca3_recurso_de_dois_ativos_nao_liga():
    # A tag é de A e o aplicativo da identidade gerenciada, de B: o recurso não é de um só.
    grafo = _grafo(*_recurso("func-exemplo", "rg-exemplo", "EXEMPLO"),
                   _identidade("func-exemplo", APP_1))
    assert _sugestoes(grafo, {(g.TAG, "exemplo"): {A}, (g.APP, APP_1): {B}}, (A, B)) == {}


def test_ca3_identificador_de_dois_ativos_nao_propaga():
    grafo = _grafo(_uso(APP_1, "cat.s"))
    assert _sugestoes(grafo, {(g.APP, APP_1): {A, B}}, (A, B)) == {}


def test_o_que_ja_e_de_outro_ativo_nao_e_sugerido_nem_atravessado():
    pipeline = "33333333-3333-4333-8333-333333333333"
    grafo = _grafo(_uso(APP_1, "cat.de_b"),
                   (Elo(g.APP, APP_1, g.PIPELINE, pipeline), "databricks"),
                   (Elo(g.PIPELINE, pipeline, g.SCHEMA, "cat.livre"), "databricks"))
    s = _sugestoes(grafo, {(g.APP, APP_1): {A}, (g.SCHEMA, "cat.de_b"): {B}})
    assert set(s) == {(A, g.SCHEMA, "cat.livre")}


def test_so_quem_recebe_ganha_sugestao():
    grafo = _grafo(_uso(APP_1, "cat.s"))
    assert _sugestoes(grafo, {(g.APP, APP_1): {A}}, recebem=()) == {}


def test_a_chave_do_elo_volta_igual():
    elo = Elo(g.RECURSO, "func-exemplo", g.APP, APP_1, nome_do_para="func-exemplo")
    assert Elo.da_chave(elo.chave()) == elo
    assert Elo.da_chave("não é json") is None
    assert Elo.da_chave('["só", "três", "itens"]') is None


# -- os elos que os leitores dão ------------------------------------------------------------------

PESSOA = "fulana.exemplo@empresa-ficticia.com.br"


def _elos(itens) -> set[Elo]:
    return {x for x in itens if isinstance(x, Elo)}


def _recurso_lido(arquivo: str, tag: str = "EXEMPLO") -> dict[str, str]:
    linha = {"name": "func-exemplo", "resourceGroup": "rg-exemplo", "type": "Microsoft.Web/sites",
             "tagAplicacao": tag, "tagDono": PESSOA}
    if arquivo != "az_recursos_todos":
        linha["tags"] = f'{{"aplicacao": "{tag}"}}'
    return linha


def test_o_recurso_liga_ao_grupo_e_a_tag_so_no_arquivo_de_todos():
    todos = LEITORES_DA_AZURE["az_recursos_todos"].ler(_recurso_lido("az_recursos_todos"))
    assert _elos(todos) == {Elo(g.RECURSO, "func-exemplo", g.TAG, "EXEMPLO"),
                            Elo(g.RECURSO, "func-exemplo", g.GRUPO, "rg-exemplo")}
    assert not _elos(LEITORES_DA_AZURE["az_web_apps"].ler(_recurso_lido("az_web_apps")))


def test_so_a_identidade_gerenciada_liga_ao_recurso_e_todo_aplicativo_da_o_nome():
    leitor = LEITORES_DO_ENTRA["entra_service_principals"]
    linha = {"appId": APP_1, "displayName": "func-exemplo", "tipo": "ManagedIdentity",
             "notas": f"dono: {PESSOA}"}
    nome = Elo.do_nome(g.APP, APP_1, "func-exemplo")
    assert _elos(leitor.ler(linha)) == {Elo(g.RECURSO, "func-exemplo", g.APP, APP_1), nome}
    assert _elos(leitor.ler({**linha, "tipo": "Application"})) == {nome}


def test_ca5_o_uso_e_a_linhagem_ligam_so_o_aplicativo_e_o_pipeline_nunca_a_pessoa():
    uso = {"tabela": "cat.vendas.pedidos", "usuario": APP_1.upper(), "acao": "SELECT",
           "qtdAcessos": "3"}
    assert _elos(LeitorDeUso().ler(uso)) == {Elo(g.APP, APP_1, g.SCHEMA, "cat.vendas")}
    assert not _elos(LeitorDeUso().ler({**uso, "usuario": PESSOA}))
    pipeline = "33333333-3333-4333-8333-333333333333"
    linhagem = {"origem": "cat.a.t", "destino": "cat.b.t", "qtdEventos": "2",
                "tipoEntidade": "PIPELINE", "entityId": pipeline, "ultimoUsuario": PESSOA}
    elos = _elos(LeitorDeLinhagem().ler(linhagem))
    assert elos == {Elo(g.PIPELINE, pipeline, g.SCHEMA, "cat.a"),
                    Elo(g.PIPELINE, pipeline, g.SCHEMA, "cat.b")}
    assert PESSOA not in repr(elos)
    com_app = _elos(LeitorDeLinhagem().ler({**linhagem, "tipoEntidade": "JOB", "entityId": "9",
                                            "ultimoUsuario": APP_1}))
    # O job da linhagem não liga (o `entityId` não é o `jobId`); o aplicativo, sim.
    assert com_app == {Elo(g.APP, APP_1, g.SCHEMA, "cat.a"), Elo(g.APP, APP_1, g.SCHEMA, "cat.b")}


def test_o_job_liga_a_tag_de_aplicacao_e_ao_aplicativo_que_o_executa():
    job = {"jobId": "42", "job": "carga", "executaComo": PESSOA, "execucoes90d": "1",
           "tags": '{"Aplicação": "EXEMPLO", "dono": "' + PESSOA + '"}'}
    assert _elos(LeitorDeJobs().ler(job)) == {Elo(g.JOB, "42", g.TAG, "EXEMPLO")}
    assert _elos(LeitorDeJobs().ler({**job, "executaComo": APP_1, "tags": "{}"})) == {
        Elo(g.APP, APP_1, g.JOB, "42")
    }
    assert not _elos(LeitorDeJobs().ler({**job, "tags": f'{{"aplicacao": "{PESSOA}"}}'}))


def test_todo_par_de_tipos_ligados_tem_frase():
    # Toda ligação que um leitor produz, nos dois sentidos, descreve o caminho.
    pares = {(g.RECURSO, g.GRUPO), (g.RECURSO, g.TAG), (g.RECURSO, g.APP), (g.APP, g.SCHEMA),
             (g.APP, g.PIPELINE), (g.APP, g.JOB), (g.PIPELINE, g.SCHEMA), (g.JOB, g.TAG)}
    for de, para in pares:
        for tipo, anterior in ((de, para), (para, de)):
            if tipo != g.RECURSO:
                assert g.frase_da_ligacao(tipo, anterior, "x")


def test_desempenho_os_nos_do_elo_estao_na_forma_em_que_o_grafo_compara():
    assert g.nos_do_elo(Elo(g.RECURSO, " Meu  Recurso ", g.GRUPO, "RG-Dados")) == [
        "azure_grupo_de_recursos:rg-dados", "recurso_azure:meu recurso"
    ]
    # O nome que o elo da ao aplicativo entra, para o recurso conferir os homonimos.
    assert g.nos_do_elo(Elo.do_nome(g.APP, APP_1.upper(), "Meu  Recurso")) == [
        f"entra_app_id:{APP_1}", "nome_de_app:meu recurso"
    ]


def test_desempenho_a_vizinhanca_abre_so_o_no_que_a_propagacao_abre():
    confirmados = {f"entra_app_id:{APP_1}"}
    perto = confirmados | {
        "databricks_schema:cat.alfa", "pipeline_databricks:p1", "recurso_azure:meu recurso",
        "nome_de_app:outro",
    }
    # O schema do meio e o nome de aplicativo nao levam adiante; o confirmado ja foi lido.
    assert g.vizinhos_que_propagam(perto, confirmados) == {
        "pipeline_databricks:p1", "recurso_azure:meu recurso"
    }
    assert g.homonimos_a_conferir(perto) == {"nome_de_app:meu recurso"}
    # A vizinhanca le dois saltos: outro numero de saltos pede outra leitura.
    assert g.SALTOS == 2
