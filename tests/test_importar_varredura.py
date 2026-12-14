"""Varreduras na plataforma, V4: o importador do CSV de sugestões (cenários 18 a 20)."""

# ruff: noqa: F401, F811, E501

import csv
import io
from datetime import date

import pytest
from sqlalchemy import func, select

from app.banco.tabelas_ativos import (
    Ativo,
    AtivoEvento,
    AtivoIdentificador,
    AtivoTecnologia,
    Dependencia,
    Resposta,
    SugestaoEmConflito,
    Tecnologia,
    UsoDoAtivo,
)
from app.casos_de_uso.importar_varredura import (
    ArquivoInvalido,
    importar,
    ler_csv,
    relatorio_em_csv,
)
from tests import apoio_de_ativos as apoio
from tests.test_manter_dependencias import (
    _ativo,
    _cache_limpo,
    _responder,
    area,
    cliente,
    csrf,
    sessao,
)
from tests.test_uma_base_so import _da_carga

# Testa o mecanismo com as perguntas que ele usava antes da 0042.
pytestmark = pytest.mark.usefixtures("catalogo_antes_da_0042")

CABECALHO = "ativo;alvo;valor;fonte;coletado_em;evidencia"


def _csv(*linhas: str) -> bytes:
    return ("\n".join([CABECALHO, *linhas]) + "\n").encode("utf-8-sig")


def _rodar(sessao, *linhas, aplicar=True):
    return importar(sessao, ler_csv(_csv(*linhas)), aplicar=aplicar)


def _resultados(relatorio):
    return [(x.resultado, x.motivo) for x in relatorio.linhas]


def _tecnologia(sessao):
    s = apoio.sufixo()
    t = Tecnologia(
        tipo="banco",
        produto=f"Banco {s}",
        versao="1",
        chave_normalizada=f"banco {s}|1",
        fonte_da_data="página do fabricante",
    )
    sessao.add(t)
    sessao.flush()
    return t


def _escritas(sessao):
    """Um retrato do que o importador pode escrever, para provar que nada mudou."""
    return (
        sessao.scalar(select(func.count()).select_from(Resposta)),
        sessao.scalar(select(func.sum(Resposta.versao))),
        sessao.scalar(select(func.count()).select_from(AtivoTecnologia)),
        sessao.scalar(select(func.count()).select_from(Dependencia)),
        sessao.scalar(select(func.count()).select_from(SugestaoEmConflito)),
        sessao.scalar(select(func.count()).select_from(UsoDoAtivo)),
        sessao.scalar(select(func.count()).select_from(AtivoIdentificador)),
        sessao.scalar(select(func.count()).select_from(AtivoEvento)),
    )


def test_cabecalho_errado_recusa_o_arquivo():
    with pytest.raises(ArquivoInvalido, match="cabeçalho"):
        ler_csv("ativo;valor\nx;y\n".encode("utf-8-sig"))


def test_evidencia_com_email_recusa_so_a_linha(cliente, csrf, area, sessao):
    """Cenário 18."""
    a = _da_carga()
    r = _rodar(
        sessao,
        f"{a['codigo']};resposta:s2;Exterior;azure;2026-11-10;dono: fulano@empresa.com.br",
        f"{a['codigo']};hospedagem;azure;azure;2026-11-10;3 web apps em eastus",
    )
    assert _resultados(r) == [("rejeitada", "A evidência traz um e-mail."), ("sugerida", "")]
    assert sessao.get(Resposta, (a["id"], "s2")) is None
    texto = relatorio_em_csv(r).decode("utf-8-sig")
    assert "fulano@empresa.com.br" not in texto, "a evidência recusada não volta no relatório"


def test_o_mesmo_arquivo_duas_vezes_nao_escreve_na_segunda(cliente, csrf, area, sessao):
    """Cenário 19."""
    a = _da_carga()
    b = _ativo(cliente, csrf, area)
    _responder(cliente, csrf, b["id"], "s2", "Brasil")
    t = _tecnologia(sessao)
    linhas = [
        f"{a['codigo']};resposta:s2;Exterior;azure;2026-11-10;região eastus",
        f"{a['codigo']};hospedagem;azure;azure;2026-11-10;",
        f"{a['codigo']};tecnologia;{t.chave_normalizada};databricks;2026-11-04;",
        f'{a["codigo"]};dependencia;{{"tipo":"dados","sentido":"envia","outro":"{b["codigo"]}"}};databricks;2026-11-04;job 12',
        f'{a["codigo"]};uso;{{"pessoas_que_usam":40,"acessos_30d":900,"sem_uso_90d":false}};entra;2026-11-10;',
        f"{a['codigo']};identificador;azure_grupo_de_recursos:rg-teste-prd;azure;2026-11-10;",
        f"{b['codigo']};resposta:s2;Exterior;azure;2026-11-10;",
    ]
    primeira = _rodar(sessao, *linhas)
    assert [x.resultado for x in primeira.linhas] == ["sugerida"] * 6 + ["divergencia_aberta"]
    eventos = sessao.scalars(
        select(AtivoEvento.texto).where(
            AtivoEvento.ativo_id == a["id"], AtivoEvento.tipo == "varredura"
        )
    ).all()
    assert sorted(eventos) == [
        "Varredura Azure de 10/11/2026: 3 sugestões",
        "Varredura Databricks de 04/11/2026: 2 sugestões",
        "Varredura Entra ID de 10/11/2026: 1 sugestão",
    ]

    antes = _escritas(sessao)
    segunda = _rodar(sessao, *linhas)
    assert {x.resultado for x in segunda.linhas} <= {"igual", "ja_descartada", "divergencia_aberta"}
    assert segunda.linhas[-1].resultado == "divergencia_aberta"
    assert _escritas(sessao) == antes, "nenhuma escrita na segunda vez"


def test_identificador_compartilhado_e_rejeitado(cliente, csrf, area, sessao):
    """Cenário 20."""
    a = _ativo(cliente, csrf, area)
    b = _ativo(cliente, csrf, area)
    for x in (a, b):
        sessao.add(
            AtivoIdentificador(
                ativo_id=x["id"],
                tipo="azure_grupo_de_recursos",
                valor="rg-comum",
                valor_normalizado="rg-comum",
            )
        )
    sessao.flush()
    r = _rodar(sessao, "azure_grupo_de_recursos:RG-Comum;hospedagem;azure;azure;2026-11-10;")
    assert _resultados(r) == [
        ("rejeitada", "O identificador aponta para mais de um ativo: informe o código.")
    ]


def test_identificador_de_um_ativo_so_resolve(cliente, csrf, area, sessao):
    # CA-255: a varredura continua sugerindo a s4 pelo caminho de sempre.
    a = _ativo(cliente, csrf, area)
    sessao.add(
        AtivoIdentificador(
            ativo_id=a["id"],
            tipo="entra_app_id",
            valor="7f257308-e006-4eaf-8fc6-f40b40cfb18c",
            valor_normalizado="7f257308-e006-4eaf-8fc6-f40b40cfb18c",
        )
    )
    sessao.flush()
    r = _rodar(
        sessao,
        "entra_app_id:7F257308-E006-4EAF-8FC6-F40B40CFB18C;resposta:s4;SSO pelo Microsoft Entra ID;entra;2026-11-10;",
    )
    assert _resultados(r) == [("sugerida", "")]
    assert sessao.get(Resposta, (a["id"], "s4")).origem == "varredura"


def test_tecnologia_fora_do_catalogo_e_rejeitada(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    r = _rodar(sessao, f"{a['codigo']};tecnologia;nao-existe|9;azure;2026-11-10;")
    [(resultado, motivo)] = _resultados(r)
    assert resultado == "rejeitada" and "cadastre no catálogo primeiro" in motivo


def test_uso_incoerente_e_rejeitado(cliente, csrf, area, sessao):
    """Cenário 14, pelo importador."""
    a = _ativo(cliente, csrf, area)
    r = _rodar(
        sessao, f'{a["codigo"]};uso;{{"acessos_30d":10,"sem_uso_90d":true}};entra;2026-11-10;'
    )
    [(resultado, motivo)] = _resultados(r)
    assert resultado == "rejeitada" and "acessos nos últimos 30 dias" in motivo


def test_linhas_invalidas_dizem_o_motivo(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    r = _rodar(
        sessao,
        f"{a['codigo']};resposta:s2;Marte;azure;2026-11-10;",
        f"{a['codigo']};resposta:s2;Brasil;aws;2026-11-10;",
        f"{a['codigo']};resposta:s2;Brasil;azure;10/11/2026;",
        "NAO-EXISTE;resposta:s2;Brasil;azure;2026-11-10;",
        f"{a['codigo']};hospedagem;nuvem;azure;2026-11-10;",
        f"{a['codigo']};pergunta:s2;Brasil;azure;2026-11-10;",
    )
    assert [x.resultado for x in r.linhas] == ["rejeitada"] * 6
    assert all(x.motivo for x in r.linhas)


def test_simular_nao_grava(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    antes = _escritas(sessao)
    r = _rodar(sessao, f"{a['codigo']};resposta:s2;Exterior;azure;2026-11-10;", aplicar=False)
    assert _resultados(r) == [("sugerida", "")]
    assert _escritas(sessao) == antes
    assert sessao.get(Resposta, (a["id"], "s2")) is None


def test_um_ativo_com_erro_nao_impede_os_outros(cliente, csrf, area, sessao, monkeypatch):
    from app.casos_de_uso import importar_varredura as iv

    a = _ativo(cliente, csrf, area)
    b = _ativo(cliente, csrf, area)
    original = iv._evento

    def quebra(sessao_, ativo, linhas):
        if str(ativo.id) == a["id"]:
            raise RuntimeError("falha simulada")
        return original(sessao_, ativo, linhas)

    monkeypatch.setattr(iv, "_evento", quebra)
    r = _rodar(
        sessao,
        f"{a['codigo']};resposta:s2;Exterior;azure;2026-11-10;",
        f"{b['codigo']};resposta:s2;Exterior;azure;2026-11-10;",
    )
    assert [x.resultado for x in r.linhas] == ["rejeitada", "sugerida"]
    assert sessao.get(Resposta, (a["id"], "s2")) is None
    assert sessao.get(Resposta, (b["id"], "s2")).origem == "varredura"


def test_relatorio_tem_uma_linha_por_entrada(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    r = _rodar(
        sessao,
        f"{a['codigo']};resposta:s2;Exterior;azure;2026-11-10;",
        f"{a['codigo']};resposta:s2;=1+1;azure;2026-11-10;",
    )
    texto = relatorio_em_csv(r).decode("utf-8-sig")
    linhas = list(csv.reader(io.StringIO(texto), delimiter=";"))
    assert linhas[0] == [
        "linha",
        "ativo",
        "alvo",
        "valor",
        "fonte",
        "coletado_em",
        "resultado",
        "motivo",
    ]
    assert len(linhas) == 3
    assert linhas[2][3] == "'=1+1", "fórmula sai como texto"


def test_comando_sem_arquivo_ou_com_cabecalho_errado_sai_com_2(tmp_path, capsys):
    from app.comandos.importar_varredura import main

    assert main(["--arquivo", str(tmp_path / "nao-existe.csv")]) == 2
    ruim = tmp_path / "ruim.csv"
    ruim.write_bytes("ativo;valor\nx;y\n".encode("utf-8-sig"))
    assert main(["--arquivo", str(ruim)]) == 2
    assert "cabeçalho" in capsys.readouterr().err

def test_identificador_criado_pelo_csv_vale_na_mesma_rodada(cliente, csrf, area, sessao):
    """Revisão do V4: a linha que cria o identificador vem antes das que o usam."""
    a = _ativo(cliente, csrf, area)
    guid = "0f8fad5b-d9cb-469f-a165-70867728950e"
    linhas = [
        f'entra_app_id:{guid};uso;{{"pessoas_que_usam":12,"sem_uso_90d":false}};entra;2026-11-10;',
        f"{a['codigo']};identificador;entra_app_id:{guid};entra;2026-11-10;",
    ]
    primeira = _rodar(sessao, *linhas)
    assert [x.resultado for x in primeira.linhas] == ["sugerida", "sugerida"]
    assert sessao.get(UsoDoAtivo, a["id"]).pessoas_que_usam == 12
    antes = _escritas(sessao)
    segunda = _rodar(sessao, *linhas)
    assert [x.resultado for x in segunda.linhas] == ["igual", "igual"]
    assert _escritas(sessao) == antes