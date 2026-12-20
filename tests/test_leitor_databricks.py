"""Leitores das varreduras brutas do Databricks (etapa 2): regra pura, sem banco.

Arquivos sintéticos com a forma dos reais (o cabeçalho é o mesmo); os valores pessoais são
inventados e servem para provar que nada deles sai da leitura (CA-459).
"""

from __future__ import annotations

import csv
import io
from datetime import date
from uuid import uuid4

import pytest

from app.dominio.erros import RegraViolada
from app.dominio.leitores.databricks import (
    COLUNAS,
    Arquivo,
    ColetaDatabricks,
    LeituraDatabricks,
    bits_da_acao,
    chave_do_aplicativo,
    chave_do_schema,
    coletado_em_da_pasta,
    contar_linhas_casadas,
    ligacoes_entre_ativos,
    por_ativo,
    reconhecer,
    sentido_dos_bits,
)

APP = "7f257308-e006-4eaf-8fc6-f40b40cfb18c"
PESSOAS = ("fulana.silva@empresa.com.br", "beltrano@empresa.com.br")
CAMINHO = "abfss://raw@contaprd.dfs.core.windows.net/landing/arquivo.parquet"


def _csv(arquivo: Arquivo, *linhas: dict[str, str]) -> str:
    saida = io.StringIO()
    escritor = csv.DictWriter(saida, fieldnames=COLUNAS[arquivo], delimiter=";")
    escritor.writeheader()
    for linha in linhas:
        escritor.writerow(linha)
    return "\ufeff" + saida.getvalue()


def _ler(coleta: ColetaDatabricks, texto: str) -> list[str]:
    """Como a leitura em fluxo faz: cabeçalho reconhece o arquivo, cada linha vai para `ler`."""
    leitor = csv.DictReader(io.StringIO(texto.lstrip("\ufeff")), delimiter=";")
    arquivo = reconhecer(leitor.fieldnames or [])
    assert arquivo is not None
    recusas = []
    for campos in leitor:
        try:
            coleta.ler(arquivo, campos)
        except RegraViolada as erro:
            recusas.append(str(erro))
    return recusas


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


def _uso(tabela: str, usuario: str, acao: str, acessos: int, ultimo="2026-11-01T08:00:00Z"):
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


def _coleta_sintetica() -> tuple[ColetaDatabricks, list[str]]:
    coleta = ColetaDatabricks()
    recusas: list[str] = []
    recusas += _ler(
        coleta,
        _csv(
            Arquivo.TABELAS,
            _tabela("comercial.bronze_scae.pedidos"),
            _tabela("comercial.bronze_scae.clientes"),
            _tabela("comercial.silver_scae.v_pedidos", tipo="VIEW"),
            _tabela("financeiro.gold.receita", atualizado="2026-11-04T00:00:00Z"),
        ),
    )
    recusas += _ler(
        coleta,
        _csv(
            Arquivo.USO,
            _uso("comercial.bronze_scae.pedidos", PESSOAS[0], "SELECT", 10),
            _uso("comercial.bronze_scae.pedidos", PESSOAS[1], "getTable", 4),
            _uso("comercial.bronze_scae.pedidos", APP.upper(), "MERGE", 7),
            _uso(
                "comercial.bronze_scae.clientes", PESSOAS[0], "generateTemporaryTableCredential", 2
            ),
        ),
    )
    recusas += _ler(
        coleta,
        _csv(
            Arquivo.LINHAGEM,
            _linhagem("comercial.bronze_scae.pedidos", "comercial.silver_scae.v_pedidos"),
            _linhagem("comercial.silver_scae.v_pedidos", "financeiro.gold.receita", eventos=12),
            _linhagem("", "comercial.bronze_scae.clientes", entidade="PIPELINE", ident="p-1"),
            _linhagem("comercial.bronze_scae.pedidos", "outro.sem_ativo.t", entidade="NOTEBOOK"),
        ),
    )
    recusas += _ler(
        coleta,
        _csv(
            Arquivo.JOBS,
            _job("101", "carga silver", APP),
            _job("202", "job sem linhagem", PESSOAS[0], execucoes=0),
        ),
    )
    recusas += _ler(coleta, _csv(Arquivo.PIPELINES, _pipeline("p-1", "ingestao clientes", "")))
    return coleta, recusas


def _grupo(leitura: LeituraDatabricks, gid: str):
    return next(g for g in leitura.grupos if g.id == gid)


def _objetos(leitura, gid):
    return {(o.objeto, o.nome): o for o in _grupo(leitura, gid).objetos}


# -- reconhecer e data ---------------------------------------------------------------------------


@pytest.mark.parametrize("arquivo", list(Arquivo))
def test_reconhece_cada_arquivo_pelo_cabecalho_com_bom(arquivo):
    cabecalho = ["\ufeff" + COLUNAS[arquivo][0], *COLUNAS[arquivo][1:]]
    assert reconhecer(cabecalho) is arquivo
    assert reconhecer(list(reversed(COLUNAS[arquivo]))) is arquivo, "a ordem não importa"


def test_cabecalho_de_arquivo_nao_usado_ou_incompleto_nao_e_reconhecido():
    assert reconhecer(["catalogo", "schema", "tabela", "coluna", "posicao", "tipo"]) is None
    assert reconhecer(list(COLUNAS[Arquivo.USO])[:-1]) is None
    assert reconhecer([*COLUNAS[Arquivo.USO], "usuario"]) is None


def test_data_da_coleta_vem_do_nome_da_pasta():
    assert coletado_em_da_pasta("varredura_databricks_20261104-1701/dbx_jobs.csv") == date(
        2026, 11, 4
    )
    assert coletado_em_da_pasta("20261104-1701") == date(2026, 11, 4)
    assert coletado_em_da_pasta("dbx_jobs.csv") is None
    assert coletado_em_da_pasta("varredura_20261340-1701") is None


# -- sentido -------------------------------------------------------------------------------------


def test_acao_vira_leitura_ou_escrita_pela_lista_fechada():
    """A3: SELECT/READ = leitura; INSERT/UPDATE/MERGE/DELETE/WRITE/CREATE = escrita."""
    assert [sentido_dos_bits(bits_da_acao(a)) for a in ("select", "READ")] == ["leitura"] * 2
    assert {
        sentido_dos_bits(bits_da_acao(a))
        for a in ("INSERT", "update", "Merge", "DELETE", "write", "CREATE")
    } == {"escrita"}
    assert bits_da_acao("getTable") == 0
    assert bits_da_acao("") == 0
    assert sentido_dos_bits(3) == "leitura_e_escrita"
    assert sentido_dos_bits(0) is None


# -- a coleta lida (CA-459) ----------------------------------------------------------------------


def test_ca459_tabelas_com_sentido_pela_linhagem_e_pela_acao():
    coleta, recusas = _coleta_sintetica()
    assert recusas == []
    leitura = coleta.fechar()
    bronze = _objetos(leitura, chave_do_schema("comercial.bronze_scae"))
    pedidos = bronze[("tabela", "comercial.bronze_scae.pedidos")]
    # SELECT (leitura) + MERGE (escrita) no uso + origem na linhagem (leitura).
    assert pedidos.sentido == "leitura_e_escrita"
    assert (pedidos.acessos_90d, pedidos.pessoas_90d, pedidos.servicos_90d) == (21, 2, 1)
    assert pedidos.schema_pai == "comercial.bronze_scae"
    clientes = bronze[("tabela", "comercial.bronze_scae.clientes")]
    assert clientes.sentido == "escrita", "destino de ingestão; a ação desconhecida não dá sentido"
    silver = _objetos(leitura, chave_do_schema("comercial.silver_scae"))
    assert silver[("view", "comercial.silver_scae.v_pedidos")].sentido == "leitura_e_escrita"
    assert bronze[("schema", "comercial.bronze_scae")].sentido == "leitura_e_escrita"


def test_ca459_jobs_e_pipelines_entram_pelos_schemas_que_a_linhagem_toca():
    leitura = _coleta_sintetica()[0].fechar()
    bronze = _objetos(leitura, chave_do_schema("comercial.bronze_scae"))
    silver = _objetos(leitura, chave_do_schema("comercial.silver_scae"))
    job_bronze = bronze[("job", "carga silver")]
    assert (job_bronze.sentido, job_bronze.execucoes_90d, job_bronze.ultimo_resultado) == (
        "leitura",
        30,
        "SUCCESS",
    )
    assert job_bronze.atualizado_ou_executado_em == date(2026, 11, 3)
    assert silver[("job", "carga silver")].sentido == "leitura_e_escrita"
    assert bronze[("pipeline", "ingestao clientes")].sentido == "escrita"
    todos = {o.nome for g in leitura.grupos for o in g.objetos}
    assert "job sem linhagem" not in todos, "job de pessoa sem linhagem não tem a quem ir"


def test_ca459_guid_e_aplicativo_e_pessoa_e_so_contagem():
    leitura = _coleta_sintetica()[0].fechar()
    app = _grupo(leitura, chave_do_aplicativo(APP))
    assert app.chaves == (("entra_app_id", APP),)
    assert app.nome is None
    nomes = {(o.objeto, o.nome): o for o in app.objetos}
    assert nomes[("tabela", "comercial.bronze_scae.pedidos")].sentido == "escrita"
    assert nomes[("job", "carga silver")].execucoes_90d == 30
    assert not any(g.id.startswith("aplicativo:") and "@" in g.id for g in leitura.grupos)


def test_ca459_nenhum_dado_pessoal_nem_caminho_sai_da_leitura():
    leitura = _coleta_sintetica()[0].fechar()
    texto = repr(leitura)
    for proibido in (*PESSOAS, "fulana", "beltrano", "abfss", "contaprd", "dono="):
        assert proibido not in texto


def test_chaves_do_schema_para_o_casamento():
    leitura = _coleta_sintetica()[0].fechar()
    g = _grupo(leitura, chave_do_schema("comercial.bronze_scae"))
    assert g.chaves == (
        ("databricks_schema", "comercial.bronze_scae"),
        ("databricks_catalogo", "comercial"),
    )
    assert g.nome == "bronze_scae"
    assert g.atividade > 0
    assert leitura.catalogos_varridos == {"comercial", "financeiro"}


def test_schema_sem_uso_tem_atividade_zero():
    coleta = ColetaDatabricks()
    _ler(coleta, _csv(Arquivo.TABELAS, _tabela("comercial.parado.t")))
    [g] = coleta.fechar().grupos
    assert g.atividade == 0


def test_linha_com_email_no_nome_ou_numero_invalido_e_recusada_e_a_leitura_segue():
    coleta = ColetaDatabricks()
    recusas = _ler(
        coleta,
        _csv(
            Arquivo.JOBS,
            _job("1", "job do fulano@empresa.com.br", APP),
            _job("2", "job bom", APP, execucoes=3),
        ),
    )
    recusas += _ler(
        coleta, _csv(Arquivo.USO, {**_uso("a.b.c", PESSOAS[0], "SELECT", 1), "qtdAcessos": "x"})
    )
    assert recusas == [
        "O texto traz um e-mail.",
        "`qtdAcessos` não é um inteiro maior ou igual a zero.",
    ]
    leitura = coleta.fechar()
    assert leitura.por_arquivo[Arquivo.JOBS].rejeitadas == 1
    assert leitura.por_arquivo[Arquivo.USO].rejeitadas == 1
    assert "fulano" not in repr(leitura)


def test_uso_com_acao_desconhecida_conta_sem_sentido():
    leitura = _coleta_sintetica()[0].fechar()
    assert leitura.por_arquivo[Arquivo.USO].sem_sentido == 2


# -- por ativo e ligações (CA-459, CA-460) -------------------------------------------------------


def test_por_ativo_junta_os_grupos_casados_sem_repetir_objeto():
    leitura = _coleta_sintetica()[0].fechar()
    a = uuid4()
    casados = {
        chave_do_schema("comercial.bronze_scae"): a,
        chave_do_schema("comercial.silver_scae"): a,
        chave_do_aplicativo(APP): a,
    }
    [dados] = por_ativo(leitura, casados)
    assert dados.ativo_id == a
    chaves = [(o.objeto, o.nome) for o in dados.objetos]
    assert len(chaves) == len(set(chaves))
    jobs = [o for o in dados.objetos if o.objeto == "job"]
    assert len(jobs) == 1 and jobs[0].sentido == "leitura_e_escrita"
    pedidos = next(o for o in dados.objetos if o.nome == "comercial.bronze_scae.pedidos")
    assert pedidos.acessos_90d == 21 and pedidos.sentido == "leitura_e_escrita"


def test_dois_jobs_com_o_mesmo_nome_no_ativo_ficam_os_dois():
    coleta = ColetaDatabricks()
    _ler(coleta, _csv(Arquivo.TABELAS, _tabela("c.s.t")))
    _ler(
        coleta,
        _csv(
            Arquivo.LINHAGEM, _linhagem("", "c.s.t", ident="1"), _linhagem("", "c.s.t", ident="2")
        ),
    )
    _ler(coleta, _csv(Arquivo.JOBS, _job("1", "carga", APP), _job("2", "carga", APP)))
    [dados] = por_ativo(coleta.fechar(), {chave_do_schema("c.s"): uuid4()})
    assert sorted(o.nome for o in dados.objetos if o.objeto == "job") == ["carga", "carga (#2)"]


def test_grupo_nao_casado_nao_entrega_nada():
    leitura = _coleta_sintetica()[0].fechar()
    assert por_ativo(leitura, {}) == []


def test_ca460_linhagem_entre_schemas_de_dois_ativos_vira_uma_ligacao_por_par():
    leitura = _coleta_sintetica()[0].fechar()
    comercial, financeiro = uuid4(), uuid4()
    casados = {
        chave_do_schema("comercial.bronze_scae"): comercial,
        chave_do_schema("comercial.silver_scae"): comercial,
        chave_do_schema("financeiro.gold"): financeiro,
    }
    r = ligacoes_entre_ativos(leitura, casados)
    [lig] = r.ligacoes
    assert (lig.origem_id, lig.destino_id, lig.tabelas, lig.eventos) == (
        comercial,
        financeiro,
        2,
        12,
    )
    assert lig.evidencia() == "2 tabelas, 12 eventos em 90 dias (linhagem do Databricks)"
    assert r.com_ponta_sem_ativo == 1, "bronze → outro.sem_ativo: só contagem (A1)"


def test_contagem_das_linhas_casadas_pelos_grupos():
    leitura = _coleta_sintetica()[0].fechar()
    resultado = {
        chave_do_schema("comercial.bronze_scae"): "casada",
        chave_do_schema("financeiro.gold"): "por_nome_parecido",
    }
    uso = contar_linhas_casadas(leitura.por_arquivo[Arquivo.USO], resultado)
    assert uso == {
        "linhas": 4,
        "casadas": 4,
        "por_nome_parecido": 0,
        "sem_correspondencia": 0,
        "rejeitadas": 0,
        "sem_sentido": 2,
    }
    tabelas = contar_linhas_casadas(leitura.por_arquivo[Arquivo.TABELAS], resultado)
    assert (tabelas["casadas"], tabelas["por_nome_parecido"], tabelas["sem_correspondencia"]) == (
        2,
        1,
        1,
    )
    jobs = contar_linhas_casadas(leitura.por_arquivo[Arquivo.JOBS], resultado)
    assert (jobs["linhas"], jobs["casadas"], jobs["sem_correspondencia"]) == (2, 1, 1)


def test_sentidos_do_leitor_sao_os_do_banco():
    from app.dominio.detalhes_da_varredura import SENTIDOS
    from app.dominio.leitores.databricks import Sentido

    assert tuple(s.value for s in Sentido) == SENTIDOS
