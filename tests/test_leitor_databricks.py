"""Leitores das varreduras brutas do Databricks (etapa 2): regra pura, sem banco.

Arquivos sintéticos com a forma dos reais (o cabeçalho é o mesmo); os valores pessoais são
inventados e servem para provar que nada deles sai dos achados (CA-459). A área do resultado da
importação bruta é imitada aqui como a 1A a faz: casa cada ponta e soma os dados por chave.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from uuid import UUID, uuid4

import pytest

from app.dominio.leitor_de_varredura import (
    GRUPO_DO_GRAFO,
    REJEITADA,
    Achado,
    Contagem,
    Elo,
    somar_dados,
)
from app.dominio.leitores.databricks import (
    EXECUCAO_SEM_APLICATIVO,
    GRUPO_DETALHES,
    GRUPO_LIGACOES,
    LEITORES_DO_DATABRICKS,
    PESSOA,
    SEM_SENTIDO,
    LeitorDeJobs,
    LeitorDeLinhagem,
    LeitorDePipelines,
    LeitorDeTabelas,
    LeitorDeUso,
    Sentido,
    montar_detalhes,
    montar_ligacoes,
    sentido_da_acao,
)

APP = "7f257308-e006-4eaf-8fc6-f40b40cfb18c"
PIPE = "5f0c2a1e-1111-4222-8333-444455556666"
PESSOAS = ("fulana.silva@empresa.com.br", "beltrano@empresa.com.br")
CAMINHO = "abfss://raw@contaprd.dfs.core.windows.net/landing/arquivo.parquet"


def _tabela(nome: str, tipo: str = "MANAGED", atualizado: str = "2026-10-03T10:00:00Z"):
    catalogo, schema, tabela = nome.split(".")
    return {
        "catalogo": catalogo,
        "schema": schema,
        "tabela": tabela,
        "nomeCompleto": nome,
        "tipo": tipo,
        "formato": "DELTA",
        "owner": PESSOAS[0],
        "comentario": "tabela do " + PESSOAS[1],
        "storageLocation": CAMINHO,
        "criadoEm": "2025-01-01T00:00:00Z",
        "criadoPor": PESSOAS[0],
        "atualizadoEm": atualizado,
        "atualizadoPor": PESSOAS[1],
    }


def _uso(tabela: str, usuario: str, acao: str, acessos, ultimo="2026-11-01T08:00:00Z"):
    catalogo, schema, _ = tabela.split(".")
    return {
        "tabela": tabela,
        "catalogo": catalogo,
        "schema": schema,
        "usuario": usuario,
        "acao": acao,
        "qtdAcessos": str(acessos),
        "diasComAcesso": "3",
        "primeiroAcesso": "2026-09-01T08:00:00Z",
        "ultimoAcesso": ultimo,
    }


def _linhagem(origem: str, destino: str, entidade="JOB", ident="101", eventos=5):
    return {
        "origem": origem,
        "origemCatalogo": origem.split(".")[0] if origem else "",
        "origemTipo": "TABLE" if origem else "PATH",
        "origemCaminho": CAMINHO,
        "destino": destino,
        "destinoCatalogo": destino.split(".")[0],
        "destinoTipo": "TABLE",
        "tipoEntidade": entidade,
        "entityId": ident,
        "qtdEventos": str(eventos),
        "qtdUsuarios": "2",
        "ultimoUsuario": PESSOAS[0],
        "ultimoEvento": "2026-11-02T03:00:00Z",
    }


def _job(ident: str, nome: str, executa: str, execucoes=30, resultado="SUCCESS"):
    return {
        "jobId": ident,
        "job": nome,
        "descricao": "falar com " + PESSOAS[1],
        "executaComo": executa,
        "tags": "dono=" + PESSOAS[0],
        "execucoes90d": str(execucoes),
        "ultimaExecucao": "2026-11-03T01:00:00Z",
        "ultimoResultado": resultado,
    }


def _pipeline(ident: str, nome: str, executa: str):
    return {
        "pipelineId": ident,
        "pipeline": nome,
        "tipo": "DLT",
        "criadoPor": PESSOAS[0],
        "executaComo": executa,
        "tags": "",
        "atualizadoEm": "2026-10-30T00:00:00Z",
    }


def _coleta():
    """A coleta sintética: (leitor, linha) na ordem em que chegariam."""
    bronze, silver = "comercial.bronze_scae", "comercial.silver_scae"
    return [
        (LeitorDeTabelas(), _tabela(f"{bronze}.pedidos")),
        (LeitorDeTabelas(), _tabela(f"{bronze}.clientes")),
        (LeitorDeTabelas(), _tabela(f"{silver}.v_pedidos", tipo="VIEW")),
        (LeitorDeTabelas(), _tabela("financeiro.gold.receita", atualizado="2026-11-04")),
        (LeitorDeUso(), _uso(f"{bronze}.pedidos", PESSOAS[0], "SELECT", 10)),
        (LeitorDeUso(), _uso(f"{bronze}.pedidos", PESSOAS[0], "getTable", 3)),
        (LeitorDeUso(), _uso(f"{bronze}.pedidos", PESSOAS[1], "getTable", 4)),
        (LeitorDeUso(), _uso(f"{bronze}.pedidos", APP.upper(), "MERGE", 7)),
        (LeitorDeUso(), _uso(f"{bronze}.clientes", PESSOAS[0], "generateTemporaryCredential", 2)),
        (LeitorDeLinhagem(), _linhagem(f"{bronze}.pedidos", f"{silver}.v_pedidos")),
        (
            LeitorDeLinhagem(),
            _linhagem(f"{silver}.v_pedidos", "financeiro.gold.receita", eventos=12),
        ),
        (LeitorDeLinhagem(), _linhagem("", f"{bronze}.clientes", entidade="PIPELINE", ident=PIPE)),
        (
            LeitorDeLinhagem(),
            _linhagem(f"{bronze}.pedidos", "outro.sem_ativo.t", entidade="NOTEBOOK"),
        ),
        (LeitorDeJobs(), _job("101", "carga silver", APP)),
        (LeitorDeJobs(), _job("202", "job de pessoa", PESSOAS[0], execucoes=0)),
        (LeitorDePipelines(), _pipeline(PIPE, "ingestao clientes", "")),
    ]


@dataclass(frozen=True)
class _Resultado:
    ativo_id: UUID
    chave: str
    outro_ativo_id: UUID | None
    contagens: dict
    coletado_em: date = date(2026, 11, 4)


def _casar(ponta, casados):
    return next(
        (casados[(i.tipo, i.valor)] for i in ponta.identificadores if (i.tipo, i.valor) in casados),
        None,
    )


def _area(coleta, casados: dict[tuple[str, str], UUID]):
    """Imita a 1A: casa as pontas pelo primeiro identificador conhecido e soma por chave."""
    area: dict[tuple, dict] = {}
    contagens: list[str] = []
    for leitor, linha in coleta:
        for x in leitor.ler(linha):
            if isinstance(x, Contagem):
                contagens.append(x.nome)
                continue
            if isinstance(x, Elo):
                # Vai ao grafo da coleta, sem ativo (`test_grafo_da_coleta`).
                assert GRUPO_DO_GRAFO in leitor.grupos
                continue
            assert x.grupo in leitor.grupos
            ativo = _casar(x.ponta, casados)
            outro = _casar(x.outra_ponta, casados) if x.outra_ponta else None
            if ativo is None or (x.outra_ponta and outro is None):
                contagens.append("sem_correspondencia")
                continue
            chave = (x.grupo, ativo, x.chave, outro)
            area[chave] = somar_dados(area.get(chave, {}), x.dados)
    por_grupo: dict[str, list[_Resultado]] = {GRUPO_DETALHES: [], GRUPO_LIGACOES: []}
    for (grupo, ativo, chave, outro), dados in area.items():
        por_grupo[grupo].append(_Resultado(ativo, chave, outro, dados))
    return por_grupo, contagens


# -- sentido -------------------------------------------------------------------------------------


def test_acao_vira_leitura_ou_escrita_pela_lista_fechada():
    """A3: SELECT/READ = leitura; INSERT/UPDATE/MERGE/DELETE/WRITE/CREATE = escrita."""
    assert {sentido_da_acao(a) for a in ("select", "READ")} == {Sentido.LEITURA}
    assert {
        sentido_da_acao(a) for a in ("INSERT", "update", "Merge", "DELETE", "write", "CREATE")
    } == {Sentido.ESCRITA}
    assert sentido_da_acao("getTable") is None
    assert sentido_da_acao("generateTemporaryTableCredential") is None
    assert sentido_da_acao("") is None


def test_sentidos_do_leitor_sao_os_do_banco():
    from app.dominio.detalhes_da_varredura import SENTIDOS

    assert tuple(s.value for s in Sentido) == SENTIDOS


def test_um_leitor_por_arquivo_do_databricks():
    assert {x.tipo for x in LEITORES_DO_DATABRICKS} == {
        "dbx_tabelas",
        "dbx_jobs",
        "dbx_pipelines",
        "dbx_uso_tabelas_90d",
        "dbx_linhagem_tabelas_90d",
    }


# -- privacidade e recusas (CA-459) --------------------------------------------------------------


def test_ca459_nenhum_dado_pessoal_nem_caminho_sai_nos_achados():
    texto = repr([x for leitor, linha in _coleta() for x in leitor.ler(linha)])
    for proibido in (*PESSOAS, "fulana", "beltrano", "abfss", "contaprd", "dono=", "falar com"):
        assert proibido not in texto


def test_ca459_pessoa_e_so_contagem_e_guid_e_aplicativo():
    achados = LeitorDeUso().ler(_uso("c.s.t", PESSOAS[0], "SELECT", 1))
    assert Contagem(PESSOA) in achados
    [tabela] = [x for x in achados if isinstance(x, Achado)]
    assert tabela.dados["pessoas_select"] == 1
    do_app = LeitorDeUso().ler(_uso("c.s.t", APP, "SELECT", 1))
    pontas = [x.ponta.identificadores[0].tipo for x in do_app if isinstance(x, Achado)]
    assert pontas == ["databricks_schema", "entra_app_id"]
    assert LeitorDeJobs().ler(_job("9", "x", PESSOAS[0])) == [Contagem(EXECUCAO_SEM_APLICATIVO)]


def test_linha_invalida_e_recusada():
    assert LeitorDeUso().ler({**_uso("c.s.t", APP, "SELECT", 1), "qtdAcessos": "x"}) == [REJEITADA]
    sem_nome = {**_tabela("c.s.t"), "nomeCompleto": "", "tabela": ""}
    assert LeitorDeTabelas().ler(sem_nome) == [REJEITADA]
    assert LeitorDeLinhagem().ler(_linhagem("", "")) == [REJEITADA]
    assert LeitorDeJobs().ler(_job("nome-do-fulano", "carga", APP)) == [REJEITADA]
    assert LeitorDePipelines().ler(_pipeline("123", "carga", APP)) == [REJEITADA]


def test_acao_desconhecida_conta_sem_sentido():
    achados = LeitorDeUso().ler(_uso("c.s.t", PESSOAS[0], "getTable", 1))
    assert Contagem(SEM_SENTIDO) in achados


def test_schema_fora_do_formato_do_identificador_nao_casa():
    [achado] = LeitorDeTabelas().ler(_tabela("cat-x.sch.t"))
    assert achado.ponta.identificadores == ()


def test_ponta_do_schema_casa_pelo_schema_ou_pelo_catalogo_e_sugere_pelo_nome():
    [achado] = LeitorDeTabelas().ler(_tabela("comercial.bronze_scae.pedidos"))
    assert [(i.tipo, i.valor) for i in achado.ponta.identificadores] == [
        ("databricks_schema", "comercial.bronze_scae"),
        ("databricks_catalogo", "comercial"),
    ]
    assert achado.ponta.nome == "bronze_scae"


# -- a montagem da coleta (CA-459) ---------------------------------------------------------------


@pytest.fixture
def ativos():
    """comercial (pelo catálogo), financeiro (pelo schema) e o aplicativo (pelo appId)."""
    comercial, financeiro, app = uuid4(), uuid4(), uuid4()
    casados = {
        ("databricks_catalogo", "comercial"): comercial,
        ("databricks_schema", "financeiro.gold"): financeiro,
        ("entra_app_id", APP): app,
    }
    return comercial, financeiro, app, casados


def _objetos(coletas, ativo):
    [c] = [x for x in coletas if x.ativo_id == ativo]
    return {(o.objeto, o.nome): o for o in c.objetos}, c


def test_ca459_tabelas_com_sentido_pela_linhagem_e_pela_acao(ativos):
    comercial, _, _, casados = ativos
    area, _ = _area(_coleta(), casados)
    objetos, coleta = _objetos(montar_detalhes(area[GRUPO_DETALHES]), comercial)
    pedidos = objetos[("tabela", "comercial.bronze_scae.pedidos")]
    # SELECT (leitura) + MERGE (escrita) no uso, e origem na linhagem (leitura).
    assert pedidos.sentido is Sentido.LEITURA_E_ESCRITA
    assert pedidos.acessos_90d == 24
    assert (pedidos.pessoas_90d, pedidos.servicos_90d) == (2, 1), "getTable: 2 pessoas distintas"
    assert pedidos.schema_pai == "comercial.bronze_scae"
    assert pedidos.atualizado_ou_executado_em == date(2026, 10, 3)
    clientes = objetos[("tabela", "comercial.bronze_scae.clientes")]
    assert clientes.sentido is Sentido.ESCRITA, "destino da ingestão; ação desconhecida não conta"
    view = objetos[("view", "comercial.silver_scae.v_pedidos")]
    assert view.sentido is Sentido.LEITURA_E_ESCRITA
    schema = objetos[("schema", "comercial.bronze_scae")]
    assert (schema.sentido, schema.acessos_90d) == (Sentido.LEITURA_E_ESCRITA, 26)
    assert coleta.com_atividade and coleta.coberto


def test_ca459_jobs_e_pipelines_com_execucoes_pelo_cruzamento(ativos):
    comercial, _, app, casados = ativos
    area, _ = _area(_coleta(), casados)
    coletas = montar_detalhes(area[GRUPO_DETALHES])
    objetos, _ = _objetos(coletas, comercial)
    job = objetos[("job", "carga silver")]
    assert (job.sentido, job.execucoes_90d, job.ultimo_resultado) == (
        Sentido.LEITURA_E_ESCRITA,
        30,
        "SUCCESS",
    )
    assert job.atualizado_ou_executado_em == date(2026, 11, 3)
    # Pipeline executado por pessoa: chega pela linhagem, sem o nome do outro arquivo.
    assert objetos[("pipeline", f"pipeline {PIPE}")].sentido is Sentido.ESCRITA
    do_app, _ = _objetos(coletas, app)
    assert do_app[("job", "carga silver")].execucoes_90d == 30
    assert do_app[("tabela", "comercial.bronze_scae.pedidos")].sentido is Sentido.ESCRITA
    assert "job de pessoa" not in {o.nome for c in coletas for o in c.objetos}


def test_ca459_nada_pessoal_chega_a_area_nem_aos_objetos(ativos):
    area, _ = _area(_coleta(), ativos[3])
    texto = repr(area) + repr(montar_detalhes(area[GRUPO_DETALHES]))
    for proibido in (*PESSOAS, "fulana", "beltrano", "abfss", "contaprd"):
        assert proibido not in texto


def test_schema_sem_uso_tem_atividade_zero():
    ativo = uuid4()
    area, _ = _area(
        [(LeitorDeTabelas(), _tabela("comercial.parado.t"))],
        {("databricks_schema", "comercial.parado"): ativo},
    )
    [coleta] = montar_detalhes(area[GRUPO_DETALHES])
    assert (coleta.acessos, coleta.com_atividade, coleta.coberto) == (0, False, True)


def test_dois_jobs_com_o_mesmo_nome_no_ativo_ficam_os_dois():
    ativo = uuid4()
    coleta = [(LeitorDeJobs(), _job("1", "carga", APP)), (LeitorDeJobs(), _job("2", "carga", APP))]
    area, _ = _area(coleta, {("entra_app_id", APP): ativo})
    [c] = montar_detalhes(area[GRUPO_DETALHES])
    assert sorted(o.nome for o in c.objetos) == ["carga", "carga (#2)"]


def test_nome_gerado_nao_colide_com_nome_que_ja_existe():
    ativo = uuid4()
    coleta = [
        (LeitorDeJobs(), _job("1", "carga", APP)),
        (LeitorDeJobs(), _job("2", "carga", APP)),
        (LeitorDeJobs(), _job("3", "carga (#2)", APP)),
    ]
    area, _ = _area(coleta, {("entra_app_id", APP): ativo})
    [c] = montar_detalhes(area[GRUPO_DETALHES])
    nomes = [o.nome for o in c.objetos]
    assert len(nomes) == len(set(nomes)) == 3


# -- entrada fora do contrato (revisão defensiva) --------------------------------------------------


def test_acao_fora_da_lista_nao_vira_chave():
    """A ação com texto livre (um e-mail, por exemplo) cai em `outra`, sem o texto."""
    achados = LeitorDeUso().ler(_uso("c.s.t", PESSOAS[0], PESSOAS[1], 1))
    [tabela] = [x for x in achados if isinstance(x, Achado)]
    assert set(tabela.dados) >= {"pessoas_outra"}
    assert "beltrano" not in repr(tabela)


def test_usuario_vazio_conta_o_acesso_e_nenhuma_pessoa():
    achados = LeitorDeUso().ler(_uso("c.s.t", "", "SELECT", 5))
    [tabela] = [x for x in achados if isinstance(x, Achado)]
    assert tabela.dados["acessos"] == 5
    assert not [k for k in tabela.dados if k.startswith(("pessoas_", "servicos_"))]
    assert Contagem(PESSOA) not in achados


@pytest.mark.parametrize("valor", ["9" * 5000, "2147483648", "-1", "1.5", " 1 2 "])
def test_numero_fora_do_contrato_recusa_a_linha(valor):
    linha = {**_uso("c.s.t", APP, "SELECT", 1), "qtdAcessos": valor}
    assert LeitorDeUso().ler(linha) == [REJEITADA]


def test_quantidade_vazia_recusa_uso_e_linhagem():
    assert LeitorDeUso().ler({**_uso("c.s.t", APP, "SELECT", 1), "qtdAcessos": ""}) == [REJEITADA]
    assert LeitorDeLinhagem().ler({**_linhagem("c.s.a", "c.s.b"), "qtdEventos": ""}) == [REJEITADA]


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("2026-11-04T08:00:00Z", "2026-11-04"),
        ("2026-11-04", "2026-11-04"),
        ("2026-11-04 08:00:00.123+00:00", "2026-11-04"),
        ("2026-11-04XYZ", None),
        ("2026-02-30", None),
        ("2026-W45-1", None),
    ],
)
def test_data_so_no_formato_inteiro(texto, esperado):
    [tabela] = LeitorDeTabelas().ler(_tabela("c.s.t", atualizado=texto))
    assert tabela.dados.get("atualizado_em") == esperado


def test_resultado_fora_da_lista_e_entidade_com_nome_ficam_de_fora():
    [job, _elo] = LeitorDeJobs().ler(_job("1", "carga", APP, resultado="FULANA_SILVA"))
    assert "resultado" not in job.dados
    nomeada = LeitorDeLinhagem().ler(_linhagem("c.s.a", "c.s.b", ident="fulana_silva"))
    assert all(not x.chave.startswith("job:") for x in nomeada if isinstance(x, Achado))


@pytest.mark.parametrize(
    "nome",
    [
        r"Carga C:\Users\fulana\a.csv",
        "Carga /Users/fulana",
        "abfss://c/landing",
        "x@y",
        "carga srv-fin-01.corp.local",
        "srv01:443 carga",
        "srv01:9 carga",
        "carga srv.financeiro.dev",
    ],
)
def test_nome_com_caminho_ou_conta_vira_job_com_o_id(nome):
    [job, _elo] = LeitorDeJobs().ler(_job("7", nome, APP))
    assert "nome" not in job.dados and job.dados["listado"] == 1
    area, _ = _area([(LeitorDeJobs(), _job("7", nome, APP))], {("entra_app_id", APP): uuid4()})
    [c] = montar_detalhes(area[GRUPO_DETALHES])
    assert [o.nome for o in c.objetos] == ["job 7"]


def test_acessos_e_eventos_contam_uma_vez_por_ativo():
    """Aplicativo e schema do mesmo ativo não somam o acesso duas vezes; evento não é acesso."""
    ativo = uuid4()
    coleta = [
        (LeitorDeUso(), _uso("comercial.s.t", APP, "SELECT", 10)),
        (LeitorDeLinhagem(), _linhagem("comercial.s.t", "comercial.s.u", eventos=7)),
    ]
    casados = {("databricks_schema", "comercial.s"): ativo, ("entra_app_id", APP): ativo}
    area, _ = _area(coleta, casados)
    [c] = montar_detalhes(area[GRUPO_DETALHES])
    objetos = {(o.objeto, o.nome): o for o in c.objetos}
    assert objetos[("tabela", "comercial.s.t")].acessos_90d == 10
    assert (c.acessos, c.com_atividade) == (10, True)


def test_aplicativo_sem_schema_nao_e_coberto_e_job_leva_o_sentido_da_linhagem(ativos):
    _, _, app, casados = ativos
    area, _ = _area(_coleta(), casados)
    objetos, c = _objetos(montar_detalhes(area[GRUPO_DETALHES]), app)
    assert not c.coberto
    assert objetos[("job", "carga silver")].sentido is Sentido.LEITURA_E_ESCRITA


def test_view_acessada_pelo_aplicativo_continua_view(ativos):
    _, _, app, casados = ativos
    coleta = [
        *_coleta(),
        (LeitorDeUso(), _uso("comercial.silver_scae.v_pedidos", APP, "SELECT", 1)),
    ]
    area, _ = _area(coleta, casados)
    objetos, _ = _objetos(montar_detalhes(area[GRUPO_DETALHES]), app)
    assert ("view", "comercial.silver_scae.v_pedidos") in objetos


# -- ligações entre ativos (CA-460) --------------------------------------------------------------


def test_ca460_linhagem_entre_schemas_de_dois_ativos_vira_uma_ligacao_por_par(ativos):
    comercial, financeiro, _, casados = ativos
    area, contagens = _area(_coleta(), casados)
    [lig] = montar_ligacoes(area[GRUPO_LIGACOES])
    assert (lig.origem_id, lig.destino_id, lig.tabelas, lig.eventos) == (
        comercial,
        financeiro,
        2,
        12,
    )
    assert lig.ultimo == date(2026, 11, 2)
    assert lig.evidencia() == "2 tabelas, 12 eventos em 90 dias"
    assert "sem_correspondencia" in contagens, "bronze → outro.sem_ativo: só contagem (A1)"


def test_ca460_fluxo_dentro_do_mesmo_ativo_nao_e_ligacao(ativos):
    comercial = ativos[0]
    area, _ = _area(_coleta(), {("databricks_catalogo", "comercial"): comercial})
    assert montar_ligacoes(area[GRUPO_LIGACOES]) == []


def test_tabela_do_aplicativo_so_fica_com_o_schema_casado():
    """O nome da tabela não chega à área só porque o aplicativo casou (pode não ser tabela)."""
    app = uuid4()
    area, contagens = _area(
        [(LeitorDeUso(), _uso("srv.interno.local", APP, "SELECT", 1))], {("entra_app_id", APP): app}
    )
    assert area[GRUPO_DETALHES] == []
    assert "sem_correspondencia" in contagens
