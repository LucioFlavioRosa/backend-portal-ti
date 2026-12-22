"""Varreduras brutas: casamento com os ativos, sugestão de identificador e uso por fonte.

CA-456 (casamento), CA-457 (confirmar e descartar a sugestão, com a matriz de permissão) e
CA-458 (uso em 90 dias por fonte, pela ficha). Dados sintéticos: nomes, valores e datas
inventados para o teste; nenhuma linha de varredura real.
"""

# ruff: noqa: F401, F811

from dataclasses import dataclass, field
from datetime import date
from uuid import UUID

import pytest
from sqlalchemy import select

from app.banco.tabelas_acesso import Papel
from app.banco.tabelas_ativos import (
    Ativo,
    AtivoAuditoria,
    AtivoEvento,
    AtivoIdentificador,
    SugestaoDeIdentificador,
    UsoDoAtivo,
    UsoPorFonte,
)
from app.casos_de_uso import casar_com_ativos, medir_uso
from app.casos_de_uso.aplicadores_da_varredura import Resultado as ResultadoGuardado
from app.casos_de_uso.casar_com_ativos import (
    GRUPO_DA_SUGESTAO,
    Casador,
    CasadorDaImportacao,
    aplicar_sugestoes_de_identificador,
    sugerir_identificador,
)
from app.casos_de_uso.confirmar_varredura import SUGESTAO_DE_IDENTIFICADOR_MUDOU
from app.dominio.casamento_da_varredura import (
    Casamento,
    ChaveTecnica,
    NomeDeSistema,
    ResultadoDoCasamento,
)
from app.dominio.erros import RegraViolada
from app.dominio.identificadores import normalizar
from app.dominio.leitor_de_varredura import Identificador, Ponta
from app.dominio.relogio import RelogioDoSistema
from app.dominio.uso import UsoDaFonte
from app.dominio.varredura import Resultado
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao

QUATRO_NOV, NOVE_DEZ = date(2026, 11, 4), date(2026, 12, 9)
#: Data fixa, inventada: o teste não depende do calendário da máquina.
HOJE = date(2026, 12, 20)


@pytest.fixture(autouse=True)
def _relogio_parado(monkeypatch):
    monkeypatch.setattr(RelogioDoSistema, "hoje", lambda _self: HOJE)


def _guid(n: int) -> str:
    return f"00000000-0000-4000-8000-{n:012d}"


def _ativo(cliente, sessao, nome=None):
    """Registrado pelo superusuário, com o nome pedido."""
    csrf = apoio.entra_com_papel(cliente, sessao)
    ajustes = {"nome": nome} if nome else {}
    return apoio.registrar(cliente, csrf, apoio.area(sessao).id, **ajustes)


def _identificador(sessao, ativo_id, tipo, valor):
    sessao.add(
        AtivoIdentificador(
            ativo_id=ativo_id, tipo=tipo, valor=valor, valor_normalizado=normalizar(valor)
        )
    )
    sessao.flush()


def _nome(texto, n=1):
    return NomeDeSistema(texto=texto, sugere=ChaveTecnica("entra_app_id", _guid(n)))


# -- CA-456: casamento com o banco ---------------------------------------------------------


def test_ca456_identificador_igual_casa_na_hora(cliente, sessao):
    a = _ativo(cliente, sessao)
    _identificador(sessao, a["id"], "databricks_schema", "vendas.bronze_q")
    c = Casador.carregar(sessao).casar(
        sessao, [ChaveTecnica("databricks_schema", "VENDAS.Bronze_Q")]
    )
    assert (c.resultado, str(c.ativo_id), c.recebe_dados) == ("casada", a["id"], True)


def test_ca456_identificador_de_dois_ativos_e_compartilhado(cliente, sessao):
    a, b = _ativo(cliente, sessao), _ativo(cliente, sessao)
    catalogo = f"cat_{apoio.sufixo()}"
    _identificador(sessao, a["id"], "databricks_catalogo", catalogo)
    _identificador(sessao, b["id"], "databricks_catalogo", catalogo)
    c = Casador.carregar(sessao).casar(sessao, [ChaveTecnica("databricks_catalogo", catalogo)])
    assert c.resultado is ResultadoDoCasamento.COMPARTILHADO
    assert c.ativo_id is None


def test_ca456_nome_parecido_vai_ao_mais_parecido_e_nao_grava_dado(cliente, sessao):
    s = apoio.sufixo()
    perto = _ativo(cliente, sessao, f"Quokka {s} Faturamento")
    _ativo(cliente, sessao, f"Quokka {s} Faturamento Antigo de Outra Area")
    c = Casador.carregar(sessao).casar(sessao, [], _nome(f"Quokka {s} Faturamentos"))
    assert c.resultado is ResultadoDoCasamento.POR_NOME_PARECIDO
    assert str(c.ativo_id) == perto["id"]
    assert 0 < c.semelhanca <= 1 and not c.recebe_dados


def test_ca456_empate_no_nome_so_conta(cliente, sessao):
    s = apoio.sufixo()
    # Letras fora do hexadecimal do sufixo: as duas ficam igualmente parecidas.
    _ativo(cliente, sessao, f"Quokka {s} X")
    _ativo(cliente, sessao, f"Quokka {s} Y")
    c = Casador.carregar(sessao).casar(sessao, [], _nome(f"Quokka {s}"))
    assert c.resultado is ResultadoDoCasamento.EMPATE


def test_ca456_nome_sem_parecido_e_sem_correspondencia(cliente, sessao):
    c = Casador.carregar(sessao).casar(sessao, [], _nome(f"Xylofonia {apoio.sufixo()} Zzq"))
    assert c.resultado is ResultadoDoCasamento.SEM_CORRESPONDENCIA


def test_ca456_ativo_desativado_nao_recebe_sugestao(cliente, sessao):
    s = apoio.sufixo()
    a = _ativo(cliente, sessao, f"Quokka {s} Contas")
    sessao.get(Ativo, a["id"]).situacao = "desativado"
    sessao.flush()
    c = Casador.carregar(sessao).casar(sessao, [], _nome(f"Quokka {s} Contas"))
    assert c.resultado is ResultadoDoCasamento.SEM_CORRESPONDENCIA


def test_ca456_a_sugestao_que_ja_e_identificador_de_outro_casa_por_ele(cliente, sessao):
    s = apoio.sufixo()
    _ativo(cliente, sessao, f"Quokka {s} Cobranca")
    dono = _ativo(cliente, sessao)
    _identificador(sessao, dono["id"], "entra_app_id", _guid(7))
    c = Casador.carregar(sessao).casar(sessao, [], _nome(f"Quokka {s} Cobranca", 7))
    assert (c.resultado, str(c.ativo_id)) == ("casada", dono["id"])


def test_ca456_formato_errado_na_sugestao_e_recusado(cliente, sessao):
    nome = NomeDeSistema("Portal", ChaveTecnica("entra_app_id", "nao-e-guid"))
    with pytest.raises(RegraViolada, match="formato"):
        Casador.carregar(sessao).casar(sessao, [], nome)


def test_ca456_o_mesmo_nome_consulta_o_banco_uma_vez(cliente, sessao):
    s = apoio.sufixo()
    _ativo(cliente, sessao, f"Quokka {s} Estoque")
    casador = Casador.carregar(sessao)
    consultas = []
    original = sessao.execute

    def contar(*args, **kwargs):
        consultas.append(args[0])
        return original(*args, **kwargs)

    sessao.execute = contar
    try:
        primeira = casador.casar(sessao, [], _nome(f"Quokka {s} Estoque"))
        segunda = casador.casar(sessao, [], _nome(f"Quokka {s} Estoque"))
    finally:
        del sessao.execute
    assert primeira == segunda and len(consultas) == 1


# -- CA-456 e CA-457: a sugestão de identificador ------------------------------------------


def _parecido(cliente, sessao, n=1):
    s = apoio.sufixo()
    a = _ativo(cliente, sessao, f"Quokka {s} Portal")
    c = Casador.carregar(sessao).casar(sessao, [], _nome(f"Quokka {s} Portal", n))
    assert c.resultado is ResultadoDoCasamento.POR_NOME_PARECIDO
    return a, c


def test_ca456_a_sugestao_entra_uma_vez_e_a_coleta_nova_atualiza(cliente, sessao):
    a, c = _parecido(cliente, sessao)
    assert sugerir_identificador(sessao, c, fonte="entra", coletado_em=QUATRO_NOV) is (
        Resultado.SUGERIDA
    )
    assert sugerir_identificador(sessao, c, fonte="entra", coletado_em=QUATRO_NOV) is (
        Resultado.IGUAL
    )
    assert sugerir_identificador(sessao, c, fonte="entra", coletado_em=NOVE_DEZ) is (
        Resultado.SUBSTITUIU
    )
    [s] = sessao.scalars(
        select(SugestaoDeIdentificador).where(SugestaoDeIdentificador.ativo_id == a["id"])
    )
    assert (s.tipo, s.valor, s.coletado_em) == ("entra_app_id", _guid(1), NOVE_DEZ)
    # Nada da linha foi para o ativo: nem identificador, nem uso.
    do_ativo = select(AtivoIdentificador).where(AtivoIdentificador.ativo_id == a["id"])
    assert sessao.scalar(do_ativo) is None
    assert sessao.get(UsoDoAtivo, a["id"]) is None


def test_ca456_so_o_nome_parecido_gera_sugestao(cliente, sessao):
    a = _ativo(cliente, sessao)
    casada = Casamento(ResultadoDoCasamento.CASADA, ativo_id=a["id"])
    with pytest.raises(RegraViolada):
        sugerir_identificador(sessao, casada, fonte="entra", coletado_em=QUATRO_NOV)


def test_ca456_o_que_ja_e_identificador_do_ativo_nao_vira_sugestao(cliente, sessao):
    a, c = _parecido(cliente, sessao)
    _identificador(sessao, a["id"], "entra_app_id", _guid(1).upper())
    assert sugerir_identificador(sessao, c, fonte="entra", coletado_em=QUATRO_NOV) is (
        Resultado.IGUAL
    )


# -- CA-457: confirmar e descartar pela ficha ----------------------------------------------


def _ficha(cliente, id_):
    r = cliente.get(f"/api/ativos/{id_}")
    assert r.status_code == 200, r.text
    return r.json()


def _decidir(cliente, csrf, ficha, ref, acao="confirmacao"):
    corpo = {"versao": ficha["versao"], "itens": [{"alvo": "identificador", "ref": ref}]}
    return cliente.post(f"/api/ativos/{ficha['id']}/varredura/{acao}", json=corpo, headers=csrf)


def _com_sugestao(cliente, sessao):
    a, c = _parecido(cliente, sessao)
    sugerir_identificador(sessao, c, fonte="entra", coletado_em=NOVE_DEZ)
    return a


def _so_importa_varredura(cliente, sessao):
    papel = Papel(
        codigo=f"importa-{apoio.sufixo()}",
        nome="Importa varredura",
        le_inventario=True,
        importa_varredura=True,
    )
    sessao.add(papel)
    sessao.flush()
    return apoio.entra_com_papel(cliente, sessao, papel.codigo)


def test_ca457_a_ficha_mostra_a_sugestao_a_quem_edita(cliente, sessao):
    a = _com_sugestao(cliente, sessao)
    apoio.entra_com_papel(cliente, sessao)
    [s] = _ficha(cliente, a["id"])["sugestoes_de_identificador"]
    assert (s["tipo"], s["rotulo"], s["valor"], s["fonte"], s["coletado_em"]) == (
        "entra_app_id",
        "Entra ID · ID do aplicativo (appId)",
        _guid(1),
        "entra",
        "2026-12-09",
    )
    assert s["nome_na_varredura"] == a["nome"]
    assert s["texto"] == (
        f"A varredura do Entra ID achou o aplicativo “{a['nome']}”, parecido com este ativo. "
        "É ele?"
    )
    assert 0 < s["semelhanca"] <= 1
    # CA-4 (casamento prévio entre fontes): o nome parecido segue igual, com o motivo dito.
    assert s["motivo"] == "nome_parecido"
    apoio.entra(cliente, apoio.owner(sessao, a["id"]))
    assert len(_ficha(cliente, a["id"])["sugestoes_de_identificador"]) == 1


@pytest.mark.parametrize("quem", ["comum", "owner_de_outro_ativo", "importa_varredura"])
def test_ca457_quem_nao_edita_nao_ve_nem_decide(cliente, sessao, quem):
    a = _com_sugestao(cliente, sessao)
    apoio.entra_com_papel(cliente, sessao)
    ficha = _ficha(cliente, a["id"])
    ref = ficha["sugestoes_de_identificador"][0]["id"]
    if quem == "comum":
        csrf = apoio.entra_com_papel(cliente, sessao, "comum")
    elif quem == "importa_varredura":
        csrf = _so_importa_varredura(cliente, sessao)
    else:
        outro = _ativo(cliente, sessao)
        csrf = apoio.entra(cliente, apoio.owner(sessao, outro["id"]))
    assert "sugestoes_de_identificador" not in _ficha(cliente, a["id"])
    for acao in ("confirmacao", "descarte"):
        r = _decidir(cliente, csrf, ficha, ref, acao)
        assert r.status_code == 403, r.text
        assert r.json()["detalhe"].startswith("Só o Owner deste ativo")
    assert sessao.get(SugestaoDeIdentificador, ref) is not None


def test_ca457_sem_sessao_e_401(cliente, sessao):
    a = _com_sugestao(cliente, sessao)
    apoio.entra_com_papel(cliente, sessao)
    ficha = _ficha(cliente, a["id"])
    ref = ficha["sugestoes_de_identificador"][0]["id"]
    cliente.cookies.clear()
    assert _decidir(cliente, {}, ficha, ref).status_code == 401


@pytest.mark.parametrize("quem", ["superusuario", "owner"])
def test_ca457_confirmar_vira_identificador_sem_o_valor_no_historico(cliente, sessao, quem):
    a = _com_sugestao(cliente, sessao)
    if quem == "owner":
        csrf = apoio.entra(cliente, apoio.owner(sessao, a["id"]))
    else:
        csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = _ficha(cliente, a["id"])
    ref = ficha["sugestoes_de_identificador"][0]["id"]
    r = _decidir(cliente, csrf, ficha, ref)
    assert r.status_code == 200, r.text
    depois = r.json()
    assert depois["sugestoes_de_identificador"] == []
    assert [(i["tipo"], i["valor"]) for i in depois["identificadores"]] == [
        ("entra_app_id", _guid(1))
    ]
    assert depois["versao"] == ficha["versao"] + 1
    historico = cliente.get(f"/api/ativos/{a['id']}/historico").json()
    assert "Identificador técnico adicionado (Entra ID)" in [h["texto"] for h in historico]
    assert not any(_guid(1) in str(h) for h in historico)
    eventos = sessao.scalars(select(AtivoEvento).where(AtivoEvento.ativo_id == a["id"])).all()
    assert not any(_guid(1) in (e.texto + str(e.dados)) for e in eventos)
    assert not _valor_na_auditoria(sessao, a["id"], _guid(1))
    # Na próxima importação, a linha daquele nome casa pelo identificador e traz os dados.
    c = Casador.carregar(sessao).casar(sessao, [ChaveTecnica("entra_app_id", _guid(1))])
    assert (c.resultado, str(c.ativo_id)) == ("casada", a["id"])


@pytest.mark.parametrize("quem", ["superusuario", "owner"])
def test_ca457_descartar_nao_volta_na_importacao_seguinte(cliente, sessao, quem):
    a = _com_sugestao(cliente, sessao)
    if quem == "owner":
        csrf = apoio.entra(cliente, apoio.owner(sessao, a["id"]))
    else:
        csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = _ficha(cliente, a["id"])
    ref = ficha["sugestoes_de_identificador"][0]["id"]
    r = _decidir(cliente, csrf, ficha, ref, "descarte")
    assert r.status_code == 200, r.text
    assert r.json()["sugestoes_de_identificador"] == []
    assert "identificadores" in r.json() and r.json()["identificadores"] == []
    historico = cliente.get(f"/api/ativos/{a['id']}/historico").json()
    assert "Sugestão da varredura descartada" in [h["texto"] for h in historico]
    assert not any(_guid(1) in str(h) for h in historico)
    c = Casador.carregar(sessao).casar(sessao, [], _nome(a["nome"]))
    assert sugerir_identificador(sessao, c, fonte="entra", coletado_em=date(2026, 12, 15)) is (
        Resultado.JA_DESCARTADA
    )
    assert _ficha(cliente, a["id"])["sugestoes_de_identificador"] == []
    assert not _valor_na_auditoria(sessao, a["id"], _guid(1))


def _valor_na_auditoria(sessao, ativo_id, valor):
    """Algum registro da auditoria do ativo traz o valor do identificador (antes ou depois)?"""
    linhas = sessao.scalars(select(AtivoAuditoria).where(AtivoAuditoria.ativo_id == ativo_id))
    return any(valor.lower() in str(vars(x)).lower() for x in linhas)


def test_ca457_a_sugestao_trocada_pela_coleta_nova_pede_para_recarregar(cliente, sessao):
    a, c = _parecido(cliente, sessao)
    sugerir_identificador(sessao, c, fonte="entra", coletado_em=QUATRO_NOV)
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = _ficha(cliente, a["id"])
    vista = ficha["sugestoes_de_identificador"][0]["id"]
    sugerir_identificador(sessao, c, fonte="entra", coletado_em=NOVE_DEZ)
    r = _decidir(cliente, csrf, ficha, vista)
    assert r.status_code == 422
    assert r.json()["detalhe"] == SUGESTAO_DE_IDENTIFICADOR_MUDOU
    nova = _ficha(cliente, a["id"])["sugestoes_de_identificador"][0]
    assert nova["id"] != vista and nova["coletado_em"] == "2026-12-09"


def test_ca457_ref_de_outro_ativo_e_422_e_versao_antiga_e_409(cliente, sessao):
    a = _com_sugestao(cliente, sessao)
    b = _ativo(cliente, sessao)
    csrf = apoio.entra_com_papel(cliente, sessao)
    ref = _ficha(cliente, a["id"])["sugestoes_de_identificador"][0]["id"]
    r = _decidir(cliente, csrf, _ficha(cliente, b["id"]), ref)
    assert r.status_code == 422
    assert r.json()["detalhe"] == SUGESTAO_DE_IDENTIFICADOR_MUDOU
    assert _decidir(cliente, csrf, _ficha(cliente, a["id"]), "nao-e-uuid").status_code == 422
    antiga = _ficha(cliente, a["id"]) | {"versao": 0}
    assert _decidir(cliente, csrf, antiga, ref).status_code == 409


def test_ca457_confirmar_todos_nao_inclui_o_identificador(cliente, sessao):
    a = _com_sugestao(cliente, sessao)
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = _ficha(cliente, a["id"])
    r = cliente.post(
        f"/api/ativos/{a['id']}/varredura/confirmacao",
        json={"versao": ficha["versao"], "todos": True},
        headers=csrf,
    )
    assert r.status_code == 422
    assert len(_ficha(cliente, a["id"])["sugestoes_de_identificador"]) == 1


def test_ca457_confirmar_o_que_o_ativo_ja_tem_so_tira_a_sugestao(cliente, sessao):
    a = _com_sugestao(cliente, sessao)
    _identificador(sessao, a["id"], "entra_app_id", _guid(1))
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = _ficha(cliente, a["id"])
    r = _decidir(cliente, csrf, ficha, ficha["sugestoes_de_identificador"][0]["id"])
    assert r.status_code == 200, r.text
    assert len(r.json()["identificadores"]) == 1
    eventos = sessao.scalars(
        select(AtivoEvento).where(
            AtivoEvento.ativo_id == a["id"], AtivoEvento.tipo == "identificador"
        )
    ).all()
    assert eventos == []


# -- CA-458: o uso por fonte, gravado e mostrado na ficha -----------------------------------


def _uso(fonte, ativo, em, acessos=None):
    return UsoDaFonte(fonte=fonte, com_atividade_90d=ativo, acessos=acessos, coletado_em=em)


def _coleta(sessao, ativo_id, u):
    """Grava a coleta no uso por fonte como o leitor grava, com o ativo travado, e recombina.

    Gravar a coleta (conferir, mais nova vence, janela de 30 dias) é do leitor; aqui só a linha,
    para testar a combinação e a ficha.
    """
    sessao.get(Ativo, ativo_id, with_for_update=True)
    linha = sessao.get(UsoPorFonte, (ativo_id, u.fonte))
    if linha is None:
        linha = UsoPorFonte(ativo_id=ativo_id, fonte=u.fonte)
        sessao.add(linha)
    linha.com_atividade_90d, linha.acessos, linha.coletado_em = (
        u.com_atividade_90d,
        u.acessos,
        u.coletado_em,
    )
    sessao.flush()
    medir_uso.recombinar(sessao, ativo_id)


def test_ca458_sem_fonte_que_cubra_e_sem_informacao(cliente, sessao):
    a = _ativo(cliente, sessao)
    assert _ficha(cliente, a["id"])["uso_90d"] == {
        "situacao": "sem_informacao",
        "fontes": [],
        "fontes_que_cobrem": [],
        "fontes_sem_coleta": [],
    }


def test_ca458_todas_as_que_cobrem_sem_atividade_e_nao(cliente, sessao):
    a = _ativo(cliente, sessao)
    _identificador(sessao, a["id"], "databricks_catalogo", f"c_{apoio.sufixo()}")
    _identificador(sessao, a["id"], "entra_app_id", _guid(3))
    _coleta(sessao, a["id"], _uso("databricks", False, QUATRO_NOV, 0))
    uso = _ficha(cliente, a["id"])["uso_90d"]
    assert (uso["situacao"], uso["fontes_sem_coleta"]) == ("sem_informacao", ["entra"])
    assert sessao.get(UsoDoAtivo, a["id"]) is None
    _coleta(sessao, a["id"], _uso("entra", False, NOVE_DEZ))
    ficha = _ficha(cliente, a["id"])
    assert ficha["uso_90d"] == {
        "situacao": "nao",
        "fontes": [
            {
                "fonte": "entra",
                "com_atividade_90d": False,
                "acessos": None,
                "coletado_em": "2026-12-09",
                "cobre": True,
            },
            {
                "fonte": "databricks",
                "com_atividade_90d": False,
                "acessos": 0,
                "coletado_em": "2026-11-04",
                "cobre": True,
            },
        ],
        "fontes_que_cobrem": ["entra", "databricks"],
        "fontes_sem_coleta": [],
    }
    # O "não" vale até a coleta mais velha das que cobrem.
    assert (ficha["uso"]["sem_uso_90d"], ficha["uso"]["origem"], ficha["uso"]["fonte"]) == (
        True,
        "varredura",
        "databricks",
    )
    assert ficha["uso"]["medido_em"] == "2026-11-04"


def test_ca458_qualquer_fonte_com_atividade_e_sim(cliente, sessao):
    a = _ativo(cliente, sessao)
    _identificador(sessao, a["id"], "databricks_catalogo", f"c_{apoio.sufixo()}")
    _identificador(sessao, a["id"], "illumio_rotulo_app", f"APP-{apoio.sufixo()}")
    _coleta(sessao, a["id"], _uso("databricks", False, NOVE_DEZ))
    _coleta(sessao, a["id"], _uso("illumio", True, QUATRO_NOV, 12))
    ficha = _ficha(cliente, a["id"])
    assert ficha["uso_90d"]["situacao"] == "sim"
    assert (ficha["uso"]["sem_uso_90d"], ficha["uso"]["fonte"]) == (False, "illumio")


def test_ca458_declarada_mais_nova_que_a_coleta_nao_muda(cliente, sessao):
    a = _ativo(cliente, sessao)
    csrf = apoio.entra_com_papel(cliente, sessao)
    _identificador(sessao, a["id"], "entra_app_id", _guid(5))
    r = cliente.put(
        f"/api/ativos/{a['id']}/uso",
        json={"versao": 0, "sem_uso_90d": False, "medido_em": NOVE_DEZ.isoformat()},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    _coleta(sessao, a["id"], _uso("entra", False, QUATRO_NOV))
    ficha = _ficha(cliente, a["id"])
    assert ficha["uso_90d"]["situacao"] == "nao"
    assert (ficha["uso"]["origem"], ficha["uso"]["sem_uso_90d"]) == ("declarada", False)


def test_ca458_tirar_o_identificador_recombina_o_uso(cliente, sessao):
    """Sem a plataforma que faltava coletar, as que sobram bastam para o "não"."""
    a = _ativo(cliente, sessao)
    csrf = apoio.entra_com_papel(cliente, sessao)
    _identificador(sessao, a["id"], "entra_app_id", _guid(16))
    _identificador(sessao, a["id"], "databricks_catalogo", f"c_{apoio.sufixo()}")
    _coleta(sessao, a["id"], _uso("entra", False, NOVE_DEZ))
    assert sessao.get(UsoDoAtivo, a["id"]) is None
    catalogo = sessao.scalar(
        select(AtivoIdentificador).where(
            AtivoIdentificador.ativo_id == a["id"], AtivoIdentificador.tipo == "databricks_catalogo"
        )
    )
    r = cliente.delete(f"/api/ativos/{a['id']}/identificadores/{catalogo.id}", headers=csrf)
    assert r.status_code == 204, r.text
    uso = _ficha(cliente, a["id"])["uso"]
    assert (uso["sem_uso_90d"], uso["origem"], uso["fonte"]) == (True, "varredura", "entra")


# -- CA-456: o encaixe no envio em partes (contrato da 1A, B2 e B4) -------------------------


@dataclass
class _Area:
    linhas: list = field(default_factory=list)

    def somar(self, ativo_id, grupo, chave, dados, *, fonte, coletado_em, outro_ativo_id=None):
        self.linhas.append((ativo_id, grupo, chave, dict(dados), fonte, coletado_em))


def test_ca456_o_casador_da_importacao_guarda_o_nome_parecido_na_area(cliente, sessao):
    s = apoio.sufixo()
    a = _ativo(cliente, sessao, f"Quokka {s} Recebiveis")
    dono = _ativo(cliente, sessao)
    _identificador(sessao, dono["id"], "entra_app_id", _guid(8))
    area = _Area()
    casador = CasadorDaImportacao(sessao, area, fonte="entra", coletado_em=NOVE_DEZ)

    casada = casador.casar(Ponta((Identificador("entra_app_id", _guid(8)),), "Qualquer"))
    assert (casada.como, str(casada.ativo_id)) == ("identificador", dono["id"])
    novo_app = Identificador("entra_app_id", _guid(9))
    parecida = casador.casar(Ponta((novo_app,), f"Quokka {s} Recebiveis"))
    assert (parecida.como, str(parecida.ativo_id)) == ("nome_parecido", a["id"])
    # Sem identificador não há o que sugerir; formato errado também não.
    assert casador.casar(Ponta((), f"Quokka {s} Recebiveis")).como == "sem_correspondencia"
    assert casador.casar(Ponta((Identificador("entra_app_id", "x"),), "Quokka")).como == (
        "sem_correspondencia"
    )
    [(ativo_id, grupo, chave, dados, fonte, em)] = area.linhas
    assert (str(ativo_id), grupo, chave, fonte, em) == (
        a["id"],
        GRUPO_DA_SUGESTAO,
        f"entra_app_id:{_guid(9)}",
        "entra",
        NOVE_DEZ,
    )
    assert dados == {"nome": f"Quokka {s} Recebiveis"}
    # Nada foi gravado na simulação.
    assert sessao.scalar(
        select(SugestaoDeIdentificador).where(SugestaoDeIdentificador.ativo_id == a["id"])
    ) is None

    contagem = aplicar_sugestoes_de_identificador(
        sessao,
        [ResultadoGuardado(ativo_id, chave, None, fonte, em, dados)],
        None,
    )
    assert contagem == {"sugerida": 1}
    [s_] = sessao.scalars(
        select(SugestaoDeIdentificador).where(SugestaoDeIdentificador.ativo_id == a["id"])
    )
    assert (s_.valor, s_.nome_na_varredura, s_.coletado_em) == (
        _guid(9),
        f"Quokka {s} Recebiveis",
        NOVE_DEZ,
    )


def test_ca456_nome_com_arroba_nao_entra_na_area(cliente, sessao):
    s = apoio.sufixo()
    _ativo(cliente, sessao, f"quokka.{s}@exemplo.test")
    area = _Area()
    casador = CasadorDaImportacao(sessao, area, fonte="entra", coletado_em=NOVE_DEZ)
    ponta = Ponta((Identificador("entra_app_id", _guid(12)),), f"quokka.{s}@exemplo.test")
    assert casador.casar(ponta).como == "sem_correspondencia"
    assert area.linhas == []


def _guardada(cliente, sessao, n):
    """Uma sugestão guardada na simulação, para a aplicação casar de novo."""
    s = apoio.sufixo()
    a = _ativo(cliente, sessao, f"Quokka {s} Tesouraria")
    area = _Area()
    casador = CasadorDaImportacao(sessao, area, fonte="entra", coletado_em=NOVE_DEZ)
    assert casador.casar(Ponta((Identificador("entra_app_id", _guid(n)),), a["nome"])).como == (
        "nome_parecido"
    )
    [(ativo_id, _grupo, chave, dados, fonte, em)] = area.linhas
    return a, ResultadoGuardado(ativo_id, chave, None, fonte, em, dados)


def test_ca456_a_aplicacao_casa_de_novo_e_conta_a_obsoleta(cliente, sessao):
    a, guardada = _guardada(cliente, sessao, 13)
    sessao.get(Ativo, a["id"]).situacao = "desativado"
    sessao.flush()
    b, foi_para_outro = _guardada(cliente, sessao, 14)
    _identificador(sessao, _ativo(cliente, sessao)["id"], "entra_app_id", _guid(14))
    _c, sem_tipo = _guardada(cliente, sessao, 15)
    sem_tipo = ResultadoGuardado(
        sem_tipo.ativo_id, "sem-tipo", None, "entra", NOVE_DEZ, sem_tipo.contagens
    )
    contagem = aplicar_sugestoes_de_identificador(
        sessao, [guardada, foi_para_outro, sem_tipo], None
    )
    assert contagem == {"obsoleta": 3}
    assert sessao.scalar(
        select(SugestaoDeIdentificador).where(
            SugestaoDeIdentificador.ativo_id.in_([a["id"], b["id"]])
        )
    ) is None


def test_ca456_a_sugestao_trava_o_ativo_antes_de_ler(cliente, sessao, monkeypatch):
    """A confirmação, o descarte e a ficha travam o mesmo ativo: a importação espera por eles."""
    travas = []
    original = casar_com_ativos.buscar_ativo

    def buscar(s, id_, *, trava=False):
        travas.append((str(id_), trava))
        return original(s, id_, trava=trava)

    monkeypatch.setattr(casar_com_ativos, "buscar_ativo", buscar)
    a, c = _parecido(cliente, sessao)
    sugerir_identificador(sessao, c, fonte="entra", coletado_em=NOVE_DEZ)
    assert travas == [(a["id"], True)]


def test_ca458_fonte_mais_velha_com_atividade_corrige_o_nao_que_a_combinacao_gravou(
    cliente, sessao
):
    """A combinação corrige o "não" que ela gravou, mesmo com coleta mais velha de outra fonte."""
    a = _ativo(cliente, sessao)
    _identificador(sessao, a["id"], "databricks_catalogo", f"c_{apoio.sufixo()}")
    _identificador(sessao, a["id"], "entra_app_id", _guid(6))
    _coleta(sessao, a["id"], _uso("databricks", False, NOVE_DEZ))
    _coleta(sessao, a["id"], _uso("entra", False, NOVE_DEZ))
    assert _ficha(cliente, a["id"])["uso"]["sem_uso_90d"] is True
    _coleta(sessao, a["id"], _uso("entra", True, NOVE_DEZ, 3))
    ficha = _ficha(cliente, a["id"])
    assert ficha["uso_90d"]["situacao"] == "sim"
    assert (ficha["uso"]["sem_uso_90d"], ficha["uso"]["fonte"]) == (False, "entra")
    # A combinação também corrige com uma coleta mais velha de outra fonte.
    b = _ativo(cliente, sessao)
    _identificador(sessao, b["id"], "databricks_catalogo", f"c_{apoio.sufixo()}")
    _identificador(sessao, b["id"], "entra_app_id", _guid(10))
    _coleta(sessao, b["id"], _uso("databricks", False, NOVE_DEZ))
    _coleta(sessao, b["id"], _uso("entra", False, NOVE_DEZ))
    _coleta(sessao, b["id"], _uso("illumio", True, QUATRO_NOV, 9))
    ficha = _ficha(cliente, b["id"])
    assert (ficha["uso_90d"]["situacao"], ficha["uso"]["sem_uso_90d"]) == ("sim", False)
    assert ficha["uso"]["medido_em"] == "2026-11-04"


def test_ca458_a_medicao_do_csv_com_contagens_nao_e_corrigida_por_coleta_mais_velha(
    cliente, sessao
):
    """O uso do CSV do conciliador (com acessos) só cede à coleta da mesma data ou mais nova."""
    a = _ativo(cliente, sessao)
    _identificador(sessao, a["id"], "entra_app_id", _guid(11))
    _coleta(sessao, a["id"], _uso("entra", False, NOVE_DEZ))
    do_csv = medir_uso.Medicao(30, 0, True, NOVE_DEZ, "varredura", "entra")
    linha = sessao.get(UsoDoAtivo, a["id"])
    linha.pessoas_que_usam, linha.acessos_30d = do_csv.pessoas_que_usam, do_csv.acessos_30d
    linha.combinada = False  # gravada pelo CSV, como `registrar_da_varredura` faz
    sessao.flush()
    _coleta(sessao, a["id"], _uso("illumio", True, QUATRO_NOV, 2))
    uso = _ficha(cliente, a["id"])["uso"]
    assert (uso["pessoas_que_usam"], uso["medido_em"]) == (30, "2026-12-09")


# -- CA-458: a gravação da coleta da fonte (veio da 1B com o primeiro leitor que a chama) ------


def test_ca458_coleta_mais_nova_substitui_e_a_velha_nao(cliente, sessao):
    a = _ativo(cliente, sessao)
    _identificador(sessao, a["id"], "entra_app_id", _guid(4))
    assert medir_uso.registrar_uso_da_fonte(
        sessao, a["id"], _uso("entra", True, QUATRO_NOV, 5)
    ) is Resultado.SUGERIDA
    assert medir_uso.registrar_uso_da_fonte(
        sessao, a["id"], _uso("entra", False, NOVE_DEZ)
    ) is Resultado.SUBSTITUIU
    assert medir_uso.registrar_uso_da_fonte(
        sessao, a["id"], _uso("entra", True, QUATRO_NOV, 5)
    ) is Resultado.IGUAL
    linha = sessao.get(UsoPorFonte, (a["id"], "entra"))
    assert (linha.com_atividade_90d, linha.coletado_em) == (False, NOVE_DEZ)
    trilha = sessao.scalars(
        select(AtivoAuditoria).where(
            AtivoAuditoria.ativo_id == a["id"], AtivoAuditoria.tabela == "uso_por_fonte"
        )
    ).all()
    assert trilha, "a coleta substituída fica na auditoria"


def test_ca458_fonte_fora_da_lista_e_recusada(cliente, sessao):
    a = _ativo(cliente, sessao)
    with pytest.raises(RegraViolada):
        medir_uso.registrar_uso_da_fonte(sessao, a["id"], _uso("aws", True, QUATRO_NOV))


def test_ca458_janela_de_30_dias_sem_atividade_nao_grava(cliente, sessao):
    """30 dias sem atividade não provam 90: a fonte segue sem coleta e o "não" não sai."""
    a = _ativo(cliente, sessao)
    _identificador(sessao, a["id"], "azure_grupo_de_recursos", f"rg-{apoio.sufixo()}")
    curta = UsoDaFonte("azure", False, 0, NOVE_DEZ, janela_de_30_dias=True)
    assert medir_uso.registrar_uso_da_fonte(sessao, a["id"], curta) is Resultado.IGUAL
    assert sessao.get(UsoPorFonte, (a["id"], "azure")) is None
    uso = _ficha(cliente, a["id"])["uso_90d"]
    assert (uso["situacao"], uso["fontes_sem_coleta"]) == ("sem_informacao", ["azure"])
    ativa = UsoDaFonte("azure", True, 40, NOVE_DEZ, janela_de_30_dias=True)
    assert medir_uso.registrar_uso_da_fonte(sessao, a["id"], ativa) is Resultado.SUGERIDA
    assert _ficha(cliente, a["id"])["uso_90d"]["situacao"] == "sim"
    # A mesma coleta curta de novo não regrava a linha.
    assert medir_uso.registrar_uso_da_fonte(sessao, a["id"], ativa) is Resultado.IGUAL


def test_ca458_o_uso_da_fonte_trava_o_ativo_antes_de_ler(cliente, sessao, monkeypatch):
    """A importação e a ficha gravando o uso do mesmo ativo esperam uma pela outra."""
    travas = []
    original = medir_uso.buscar_ativo

    def buscar(s, id_, *, trava=False):
        travas.append((str(id_), trava))
        return original(s, id_, trava=trava)

    monkeypatch.setattr(medir_uso, "buscar_ativo", buscar)
    a = _ativo(cliente, sessao)
    _identificador(sessao, a["id"], "entra_app_id", _guid(17))
    medir_uso.registrar_uso_da_fonte(sessao, a["id"], _uso("entra", True, NOVE_DEZ, 1))
    assert travas == [(a["id"], True)]
