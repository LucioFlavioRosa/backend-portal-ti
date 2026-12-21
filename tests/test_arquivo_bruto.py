"""Regra pura do arquivo bruto da varredura (1A): cabeçalho, partes e leitura em fluxo."""

import csv
import hashlib
import io

import pytest

from app.dominio import arquivo_bruto as regra
from app.dominio import leitor_de_varredura as leitor
from app.dominio.leitor_de_varredura import Casamento

# -- CA-452: reconhecer pelo cabeçalho --------------------------------------------------------


def _cabecalho(tipo: regra.TipoDeArquivo, separador: str, aspas: bool, bom: bool) -> str:
    colunas = sorted(tipo.colunas)
    celulas = [f'"{c}"' if aspas else c for c in colunas]
    return ("\ufeff" if bom else "") + separador.join(celulas)


@pytest.mark.parametrize("tipo", regra.TIPOS, ids=lambda t: t.tipo)
def test_ca452_cada_tipo_conhecido_se_reconhece_pelo_cabecalho(tipo):
    for separador, aspas, bom in ((";", False, True), (";", True, True), (",", False, False)):
        r = regra.reconhecer(f"{tipo.tipo}.csv", _cabecalho(tipo, separador, aspas, bom))
        assert r.motivo is None
        assert r.tipo == tipo
        assert r.separador == separador
        assert set(r.colunas) == tipo.colunas


def test_ca452_os_tres_formatos_das_plataformas():
    dbx = regra.reconhecer("dbx_jobs.csv", "\ufeffjobId;job;descricao;executaComo;tags;"
                           "execucoes90d;ultimaExecucao;ultimoResultado")
    assert (dbx.tipo.tipo, dbx.tipo.fonte, dbx.tipo.usado) == ("dbx_jobs", "databricks", True)
    azure = regra.reconhecer("az_mensageria.csv", '\ufeff"plataforma";"namespace";"entidade";'
                             '"tipoEntidade";"consumidores";"regrasDeAcesso";"resourceGroup";'
                             '"assinatura"')
    assert (azure.tipo.tipo, azure.tipo.fonte, azure.separador) == ("az_mensageria", "azure", ";")
    illumio = regra.reconhecer("TrafficData 12_10_2026.csv", _cabecalho(
        next(t for t in regra.TIPOS if t.fonte == "illumio"), ",", False, False))
    assert (illumio.tipo.tipo, illumio.separador) == ("illumio_trafego", ",")


def test_ca452_cabecalho_com_colunas_a_mais_ainda_se_reconhece():
    r = regra.reconhecer("x.csv", "\ufeffjobId;job;descricao;executaComo;tags;execucoes90d;"
                         "ultimaExecucao;ultimoResultado;colunaNova")
    assert r.tipo.tipo == "dbx_jobs"


def test_ca452_mesmas_colunas_desempatam_pelo_nome_e_o_de_mais_colunas_vence():
    recursos = next(t for t in regra.TIPOS if t.tipo == "az_recursos_todos")
    cab = _cabecalho(recursos, ";", True, True)
    assert regra.reconhecer("az_recursos_todos.csv", cab).tipo.tipo == "az_recursos_todos"
    sem_tag = regra.reconhecer("C:\\coleta\\az_recursos_sem_tag_de_aplicacao.csv", cab)
    assert (sem_tag.tipo.tipo, sem_tag.tipo.usado) == ("az_recursos_sem_tag_de_aplicacao", False)
    assert regra.reconhecer("outro.csv", cab).tipo.tipo == "az_recursos_todos"
    # As colunas da borda cabem no banco de dados: vale o de mais colunas.
    bancos = next(t for t in regra.TIPOS if t.tipo == "az_bancos_de_dados")
    assert regra.reconhecer("b.csv", _cabecalho(bancos, ";", True, True)).tipo == bancos


def test_ca452_arquivo_sem_uso_e_reconhecido_como_nao_usado():
    r = regra.reconhecer("dbx_colunas.csv", "\ufeffcatalogo;schema;tabela;coluna;posicao;tipo;"
                         "aceitaNulo;comentario")
    assert r.tipo.tipo == "dbx_colunas" and r.tipo.usado is False


@pytest.mark.parametrize("cabecalho", ["", "\ufeff", '{"arquivo": "dbx_jobs.csv"}', "a;b;c",
                                       "nome,valor"])
def test_ca452_cabecalho_desconhecido_e_recusado_com_a_frase(cabecalho):
    r = regra.reconhecer("x.csv", cabecalho)
    assert r.tipo is None and r.motivo == regra.NAO_RECONHECIDO


def test_ca452_illumio_salvo_pelo_excel_e_recusado():
    illumio = next(t for t in regra.TIPOS if t.fonte == "illumio")
    linha = ",".join(sorted(illumio.colunas))
    r = regra.reconhecer("TrafficData.csv", f'"{linha}",,,,,,')
    assert r.tipo is None and r.motivo == regra.REGRAVADO_PELO_EXCEL
    assert "Excel" in r.motivo


def test_os_tipos_sao_unicos_e_de_fontes_conhecidas():
    nomes = [t.tipo for t in regra.TIPOS]
    assert len(nomes) == len(set(nomes))
    assert {t.fonte for t in regra.TIPOS} == set(regra.FONTES)


# -- partes e identidade (CA-449, CA-450) ---------------------------------------------------


def test_ca449_partes_de_8_mib_e_a_ultima_menor():
    assert regra.PARTE == 8 * 1024 * 1024
    assert regra.numero_de_partes(1) == 1
    assert regra.numero_de_partes(regra.PARTE) == 1
    assert regra.numero_de_partes(regra.PARTE + 1) == 2
    assert regra.numero_de_partes(30 * 1024 * 1024) == 4
    assert regra.tamanho_da_parte(30 * 1024 * 1024, 1) == regra.PARTE
    assert regra.tamanho_da_parte(30 * 1024 * 1024, 4) == 6 * 1024 * 1024
    assert regra.numero_de_partes(regra.TAMANHO_MAXIMO) == 256


def test_ca450_identidade_do_arquivo_pelos_hashes_das_partes():
    a, b = regra.hash_da_parte(b"um"), regra.hash_da_parte(b"dois")
    assert regra.hash_do_arquivo([a, b]) == hashlib.sha256((a + b).encode()).hexdigest()
    assert regra.hash_do_arquivo([a, b]) != regra.hash_do_arquivo([b, a])
    assert regra.hash_valido(a)
    assert not regra.hash_valido(a.upper())
    assert not regra.hash_valido("x" * 64)
    assert not regra.hash_valido(None)


# -- CA-451: leitura em fluxo -----------------------------------------------------------------

AMOSTRA = (
    "\ufeffcatalogo;nome;observacao\r\n"
    'ação;"linha com ; separador";simples\r\n'
    'água;"texto com\nquebra e ""aspas""";ç\r\n'
    "\r\n"
    "três;último;€ ok\r\n"
    'quatro;"fim com aspas";"x"'
).encode("utf-8")


def _esperado(conteudo: bytes) -> list[list[str]]:
    texto = conteudo.decode("utf-8-sig")
    return [r for r in csv.reader(io.StringIO(texto, newline=""), delimiter=";") if r]


def _ler(resto: bytes, parte: bytes, *, inicio: bool = True,
         ultima: bool = False) -> tuple[list[list[str]], bytes]:
    p = regra.ler_pedaco(resto, parte, separador=";", inicio=inicio, ultima=ultima)
    return list(p), p.resto


def _em_partes(conteudo: bytes, cortes: list[int]) -> list[list[str]]:
    pedacos = [conteudo[i:j] for i, j in zip([0, *cortes], [*cortes, len(conteudo)], strict=True)]
    resto, lidos = b"", []
    for i, parte in enumerate(pedacos):
        registros, resto = _ler(resto, parte, inicio=not lidos, ultima=i == len(pedacos) - 1)
        lidos += registros
    assert resto == b""
    return lidos


def test_ca451_linha_cortada_em_qualquer_ponto_e_lida_uma_vez_so():
    esperado = _esperado(AMOSTRA)
    assert len(esperado) == 5
    for corte in range(1, len(AMOSTRA)):
        assert _em_partes(AMOSTRA, [corte]) == esperado, f"corte no byte {corte}"


def test_ca451_cortes_duplos_inclusive_no_meio_de_caractere_e_de_aspas():
    esperado = _esperado(AMOSTRA)
    for i in range(1, len(AMOSTRA) - 1, 3):
        for j in range(i + 1, len(AMOSTRA), 5):
            assert _em_partes(AMOSTRA, [i, j]) == esperado, f"cortes {i}, {j}"


def test_ca451_o_resto_guarda_so_a_linha_aberta():
    assert _ler(b"", b'a;b\nc;"d\ne') == ([["a", "b"]], b'c;"d\ne')


def test_ca451_os_registros_saem_um_a_um_sem_lista_da_parte():
    p = regra.ler_pedaco(b"", b"a;b\nc;d\n", separador=";", inicio=True, ultima=True)
    leitura = iter(p)
    assert next(leitura) == ["a", "b"]
    assert next(leitura) == ["c", "d"]


def test_ca451_aspas_sem_fechar_no_fim_do_arquivo_falha():
    with pytest.raises(regra.ArquivoComDefeito, match="aspas"):
        _ler(b"", b'a;b\nc;"d\n', ultima=True)


def test_ca451_nao_utf8_falha_com_a_frase():
    with pytest.raises(regra.ArquivoComDefeito, match="UTF-8"):
        _ler(b"", "a;ção\n".encode("latin-1"))


def test_ca451_caractere_nulo_e_celula_gigante_falham():
    with pytest.raises(regra.ArquivoComDefeito, match="nulo"):
        _ler(b"", b"a;\x00b\n", ultima=True)
    with pytest.raises(regra.ArquivoComDefeito):
        _ler(b"", b"a;" + b"x" * 200_000 + b"\n", ultima=True)


def test_ca451_o_teto_da_celula_e_em_bytes(monkeypatch):
    # Abaixo do limite de caracteres do `csv`, mas acima do teto em bytes ("ç" tem 2).
    monkeypatch.setattr(regra, "CELULA_MAXIMA", 40)
    assert _ler(b"", ("a;" + "ç" * 20 + "\n").encode(), ultima=True)[0]
    with pytest.raises(regra.ArquivoComDefeito, match="célula"):
        _ler(b"", ("a;" + "ç" * 21 + "\n").encode(), ultima=True)


def test_ca451_linha_maior_que_o_teto_falha(monkeypatch):
    monkeypatch.setattr(regra, "LINHA_MAXIMA", 10)
    with pytest.raises(regra.ArquivoComDefeito, match="linha"):
        _ler(b"", b"a;b\n" + b"c" * 11)


@pytest.mark.parametrize("ultima", [False, True])
def test_ca451_linha_inteira_maior_que_o_teto_dentro_da_parte_falha(monkeypatch, ultima):
    # A linha completa também conta, e em bytes: "ç" tem 2 bytes em UTF-8.
    monkeypatch.setattr(regra, "LINHA_MAXIMA", 40)
    assert _ler(b"", ("a;" + "ç" * 18 + "\n").encode(), ultima=ultima)[0]
    with pytest.raises(regra.ArquivoComDefeito, match="linha"):
        _ler(b"", ("a;" + "ç" * 20 + "\nb;c\n").encode(), ultima=ultima)


def test_ca451_cabecalho_lido_tem_de_ser_o_declarado():
    guardadas = regra.colunas_guardadas(["jobId", "extra", "job"], "dbx_jobs")
    regra.conferir_cabecalho(["jobId", " extra ", "job"], guardadas, "dbx_jobs")
    with pytest.raises(regra.ArquivoComDefeito, match="primeira linha"):
        regra.conferir_cabecalho(["job", "extra", "jobId"], guardadas, "dbx_jobs")


def test_ca453_coluna_que_o_tipo_nao_conhece_nao_se_guarda():
    # O nome de uma coluna a mais pode ser qualquer coisa, até um dado pessoal.
    guardadas = regra.colunas_guardadas(["jobId", "fulano@exemplo.com", "job"], "dbx_jobs")
    assert guardadas == ["jobId", "", "job"]


def test_ca452_coluna_lida_repetida_e_recusada():
    jobs = next(t for t in regra.TIPOS if t.tipo == "dbx_jobs")
    colunas = sorted(jobs.colunas)
    r = regra.reconhecer("dbx_jobs.csv", ";".join([*colunas, colunas[0]]))
    assert (r.tipo, r.motivo) == (None, regra.COLUNA_REPETIDA)


# -- o encaixe dos leitores (contrato das etapas 1B a 4) --------------------------------------


def test_a_contagem_do_achado_e_a_da_pior_ponta():
    por_id = Casamento(None, "identificador")
    parecido = Casamento(None, "nome_parecido")
    assert leitor.contagem_do_achado([por_id]) == leitor.CASADAS
    assert leitor.contagem_do_achado([por_id, parecido]) == leitor.POR_NOME_PARECIDO
    assert leitor.contagem_do_achado([por_id, Casamento(None, "compartilhado")]) == (
        leitor.COMPARTILHADAS
    )
    assert leitor.contagem_do_achado([parecido, Casamento(None, "sem_correspondencia")]) == (
        leitor.SEM_CORRESPONDENCIA
    )


def test_ca453_dado_pessoal_nao_vai_para_a_area_do_resultado():
    assert leitor.dados_aceitos({"eventos": 3, "ultimo": "2026-11-04"})
    assert not leitor.dados_aceitos({"quem": "pessoa@empresa.com"})
    assert not leitor.dados_aceitos({"origem": "10.0.0.4"})
    assert not leitor.dados_aceitos({"x": "a" * 201})
    assert not leitor.dados_aceitos({"pessoa@empresa.com": 1})


def test_dados_da_mesma_chave_somam_e_a_data_mais_nova_fica():
    junto = leitor.somar_dados({"eventos": 2, "ultimo": "2026-10-01"},
                               {"eventos": 3, "ultimo": "2026-11-04", "novo": 1})
    assert junto == {"eventos": 5, "ultimo": "2026-11-04", "novo": 1}
    assert leitor.contagens_vazias() == dict.fromkeys(leitor.CONTAGENS, 0)
