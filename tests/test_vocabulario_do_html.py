"""O vocabulário do modal de registro igual ao protótipo HTML (Rodada AL, etapa AL-1).

Roda a migration 0043 sobre dados no formato antigo, duas vezes: a segunda não muda nada.
"""

from pathlib import Path

import pytest
from sqlalchemy import select, text

from app.banco.tabelas_ativos import AtivoEvento
from app.banco.tabelas_vocabulario import Funcao, Pergunta, ToleranciaParada
from app.dominio.dependencias import FREQUENCIAS, MEIOS
from app.dominio.divergencias import FatosDaFicha, divergencias
from app.dominio.perguntas import OPCOES_DO_REGISTRO
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao  # noqa: F401
from tests.test_conversoes_do_refinamento import _ativo, _responder, _resposta, conexao  # noqa: F401

_MIGRATION_0043 = (
    Path(__file__).resolve().parents[1]
    / "app/banco/migrations/0043_vocabulario_do_registro_igual_ao_html.sql"
).read_text("utf-8")

#: Os 7 valores de antes, com as horas que tinham (0006_dicionarios.sql).
_TOLERANCIAS_ANTIGAS = {
    "Imediato": 0,
    "Até 1 h": 1,
    "Até 4 h úteis": 4,
    "1 dia útil": 24,
    "2 dias úteis": 48,
    "1 semana": 168,
    "1 mês": 720,
}
#: O par de cada um no HTML, com as horas novas.
_TOLERANCIAS_NOVAS = {
    "Imediato": ("Até 15 minutos", 0),
    "Até 1 h": ("Até 1 hora", 1),
    "Até 4 h úteis": ("Até 4 horas", 4),
    "1 dia útil": ("Até 1 dia", 24),
    "2 dias úteis": ("Até 3 dias", 72),
    "1 semana": ("Até 1 semana", 168),
    "1 mês": ("Mais de 1 semana", 720),
}


def _migrar(c, vezes: int = 2) -> None:
    for _ in range(vezes):
        c.exec_driver_sql(_MIGRATION_0043)


def _recriar_tolerancias_antigas(c) -> None:
    for ordem, (codigo, horas) in enumerate(_TOLERANCIAS_ANTIGAS.items()):
        c.execute(
            text(
                "insert into tolerancia_parada (codigo, rotulo, ordem, horas) "
                "values (:c, :c, :o, :h) on conflict do nothing"
            ),
            {"c": codigo, "o": 10 + ordem, "h": horas},
        )


# -- CA-252: tolerância à parada ----------------------------------------------------------


def test_ca252_o_dicionario_tem_as_7_tolerancias_do_html(sessao):  # noqa: F811
    linhas = sessao.scalars(select(ToleranciaParada).order_by(ToleranciaParada.ordem)).all()
    assert [(t.codigo, t.horas) for t in linhas] == [
        ("Até 15 minutos", 0),
        ("Até 1 hora", 1),
        ("Até 4 horas", 4),
        ("Até 1 dia", 24),
        ("Até 3 dias", 72),
        ("Até 1 semana", 168),
        ("Mais de 1 semana", 720),
    ]


@pytest.mark.parametrize("antigo", list(_TOLERANCIAS_ANTIGAS))
def test_ca252_o_ativo_passa_ao_par_e_a_resolucao_continua_valendo(conexao, antigo):  # noqa: F811
    _recriar_tolerancias_antigas(conexao)
    a = _ativo(conexao)
    conexao.execute(
        text("update ativo set criticidade = 'Alta', tolerancia = :t where id = :a"),
        {"t": antigo, "a": a},
    )
    conexao.execute(
        text(
            "insert into divergencia_resolvida (ativo_id, divergencia_id, assinatura, "
            "justificativa, via) values (:a, 'crit-tol', :s, 'Conferido com a área', "
            "'justificativa')"
        ),
        {"a": a, "s": f"Alta|{antigo}"},
    )

    _migrar(conexao)

    novo, _ = _TOLERANCIAS_NOVAS[antigo]
    tolerancia = conexao.execute(
        text("select tolerancia from ativo where id = :a"), {"a": a}
    ).scalar_one()
    assinaturas = conexao.execute(
        text("select assinatura from divergencia_resolvida where ativo_id = :a"), {"a": a}
    ).scalars().all()
    restantes = conexao.execute(
        text("select count(*) from tolerancia_parada where codigo = :c"), {"c": antigo}
    ).scalar_one()
    assert (tolerancia, assinaturas, restantes) == (novo, [f"Alta|{novo}"], 0)


@pytest.mark.parametrize("antigo", list(_TOLERANCIAS_ANTIGAS))
@pytest.mark.parametrize(("criticidade", "faixa"), [("Alta", 0), ("Média", 1), ("Baixa", 2)])
def test_ca252_criticidade_e_tolerancia_da_o_mesmo_antes_e_depois(antigo, criticidade, faixa):
    novo, horas_novas = _TOLERANCIAS_NOVAS[antigo]

    def _abre(tolerancia: str, horas: int) -> bool:
        fatos = FatosDaFicha(
            criticidade=criticidade,
            faixa_da_criticidade=faixa,
            tolerancia=tolerancia,
            horas_da_tolerancia=horas,
        )
        return any(d.id == "crit-tol" for d in divergencias(fatos))

    assert _abre(antigo, _TOLERANCIAS_ANTIGAS[antigo]) == _abre(novo, horas_novas)


def test_ca252_a_correcao_proposta_usa_os_nomes_novos():
    [d] = divergencias(
        FatosDaFicha(
            criticidade="Alta",
            faixa_da_criticidade=0,
            tolerancia="Até 3 dias",
            horas_da_tolerancia=72,
        )
    )
    assert [o.patch for o in d.opcoes] == [{"criticidade": "Baixa"}, {"tolerancia": "Até 4 horas"}]


# -- CA-253: status no registro -----------------------------------------------------------


@pytest.mark.parametrize("situacao", ["em-uso", "implementacao", "substituicao", "desativado"])
def test_ca253_o_registro_aceita_os_4_status(cliente, sessao, situacao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    r = cliente.post("/api/ativos", json=apoio.corpo_do_registro(situacao=situacao), headers=csrf)
    assert r.status_code == 201, r.text
    assert r.json()["paisagem"]["situacao"] == situacao


def test_ca253_registrar_desativado_grava_o_evento_da_desativacao(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    registrado = apoio.registrar(cliente, csrf, situacao="desativado")
    desativado = apoio.registrar(cliente, csrf)
    versao = cliente.get(f"/api/ativos/{desativado['id']}").json()["versao"]
    r = cliente.post(
        f"/api/ativos/{desativado['id']}/desativacao", json={"versao": versao}, headers=csrf
    )
    assert r.status_code == 200, r.text

    def _evento(ativo_id):
        [e] = sessao.scalars(
            select(AtivoEvento).where(
                AtivoEvento.ativo_id == ativo_id, AtivoEvento.tipo == "desativado"
            )
        ).all()
        return e.texto, e.dados, e.por

    assert _evento(registrado["id"]) == _evento(desativado["id"])


def test_ca253_a_confirmar_nao_entra_pelo_registro(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    r = cliente.post(
        "/api/ativos", json=apoio.corpo_do_registro(situacao="confirmar"), headers=csrf
    )
    assert r.status_code == 422
    assert r.json()["detalhe"] == "Escolha o status entre as opções da lista."


# -- CA-254: funções de negócio -----------------------------------------------------------


def test_ca254_o_mapa_tem_115_funcoes_em_9_blocos(sessao):  # noqa: F811
    funcoes = sessao.scalars(select(Funcao)).all()
    assert (len(funcoes), len({f.bloco_id for f in funcoes})) == (115, 9)
    nomes = {f.id: f.nome for f in funcoes}
    assert [nomes[i] for i in ("P019", "P034", "P045", "P057", "P061", "T001", "T012")] == [
        "Totem",
        "Retenção e fidelização",
        "Simulação hidráulica e validação de projetos",
        "Planejamento da Operação (Água)",
        "Planejamento da Operação (Esgoto)",
        "Ingestão & Armazenamento",
        "Observabilidade",
    ]


@pytest.mark.parametrize("ja_tinha", [(), ("P061",)])
def test_ca254_quem_tinha_planejamento_fica_com_agua_e_esgoto_a_confirmar(
    conexao,  # noqa: F811
    ja_tinha,
):
    a = _ativo(conexao)
    for f in ja_tinha:
        conexao.execute(
            text("insert into ativo_funcao (ativo_id, funcao_id) values (:a, :f)"), {"a": a, "f": f}
        )
    conexao.execute(text("update ativo set funcoes_confirmadas = true where id = :a"), {"a": a})
    conexao.execute(
        text("insert into ativo_funcao (ativo_id, funcao_id) values (:a, 'P057')"), {"a": a}
    )

    _migrar(conexao)

    funcoes = conexao.execute(
        text("select funcao_id from ativo_funcao where ativo_id = :a order by 1"), {"a": a}
    ).scalars().all()
    confirmadas = conexao.execute(
        text("select funcoes_confirmadas from ativo where id = :a"), {"a": a}
    ).scalar_one()
    assert (funcoes, confirmadas) == (["P057", "P061"], False)


# -- CA-255: a s4 fica como está ----------------------------------------------------------


def test_ca255_a_s4_fica_com_as_4_opcoes(sessao):  # noqa: F811
    s4 = sessao.get(Pergunta, "s4")
    assert (s4.opcoes, s4.rotulo_do_complemento) == (
        [
            "SSO pelo Microsoft Entra ID",
            "Active Directory (LDAP / Kerberos)",
            "SSO + contas locais",
            "Senha própria do sistema",
        ],
        None,
    )


def test_ca255_a_resposta_da_s4_fica_intacta(conexao):  # noqa: F811
    a = _ativo(conexao)
    _responder(conexao, a, "s4", "SSO pelo Microsoft Entra ID")
    antes = _resposta(conexao, a, "s4")
    _migrar(conexao)
    assert _resposta(conexao, a, "s4") == antes


# -- CA-256: quem dá suporte --------------------------------------------------------------


def test_ca256_o_registro_oferece_as_5_opcoes_do_html_e_pede_a_empresa(sessao):  # noqa: F811
    o2 = sessao.get(Pergunta, "o2")
    assert OPCOES_DO_REGISTRO["o2"] == (
        "AMS (sustentação terceirizada)",
        "Equipe interna da Aegea",
        "Fornecedor do produto",
        "Misto: interna + terceiros",
        "Fábrica de software contratada",
    )
    assert set(OPCOES_DO_REGISTRO["o2"]) < set(o2.opcoes)
    assert o2.rotulo_do_complemento == "Qual empresa terceira?"


def test_ca256_o_catalogo_devolve_as_opcoes_do_registro(cliente, sessao):  # noqa: F811
    apoio.entra_com_papel(cliente, sessao)
    perguntas = {p["id"]: p for p in cliente.get("/api/perguntas").json()}
    assert perguntas["o2"]["opcoes_do_registro"] == list(OPCOES_DO_REGISTRO["o2"])
    assert perguntas["o2"]["rotulo_do_complemento"] == "Qual empresa terceira?"
    assert perguntas["i10"]["opcoes_do_registro"] is None


def test_ca256_opcao_fora_da_lista_do_registro_e_recusada(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    r = cliente.post(
        "/api/ativos",
        json=apoio.corpo_do_registro(
            respostas_da_ficha=[{"pergunta_id": "o2", "valor": "Área de negócio + TI"}]
        ),
        headers=csrf,
    )
    assert r.status_code == 422
    assert r.json()["detalhe"] == "Escolha quem dá suporte entre as opções do registro."


def test_ca256_a_derivacao_compartilhada_continua_area_de_negocio_e_ti(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    a = apoio.registrar(cliente, csrf, modelo_gestao="compartilhada")
    perguntas = {p["id"]: p for c in a["camadas"] for p in c["perguntas"]}
    assert perguntas["o2"]["resposta"] == "Área de negócio + TI"


# -- CA-257: como integra e frequência ----------------------------------------------------


def test_ca257_as_listas_sao_as_do_html_e_saem_pelos_dicionarios(cliente, sessao):  # noqa: F811
    assert MEIOS == (
        "API / webservice",
        "Arquivo automático (SFTP, pasta, CSV)",
        "Banco a banco (PROC, DB link, JDBC, view)",
        "Middleware ou barramento (CPI, PI, APIM, ESB)",
        "Conector nativo do produto",
        "Agente instalado",
        "Manual",
    )
    assert FREQUENCIAS == (
        "Tempo real", "A cada hora", "Diário", "Semanal", "Mensal", "Sob demanda"
    )
    apoio.entra_com_papel(cliente, sessao)
    d = cliente.get("/api/dicionarios").json()
    assert (d["meios_de_integracao"], d["frequencias"]) == (list(MEIOS), list(FREQUENCIAS))


@pytest.mark.parametrize(
    ("campo", "valor", "frase"),
    [
        ("meio", "Pombo-correio", "Escolha como ele integra entre as opções da lista."),
        ("frequencia", "Quinzenal", "Escolha a frequência entre as opções da lista."),
    ],
)
def test_ca257_valor_fora_da_lista_e_recusado(cliente, sessao, campo, valor, frase):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    r = cliente.post(
        "/api/ativos",
        json=apoio.corpo_do_registro(
            ligacoes=[{"sentido": "envia", "destino_externo": "ERP da matriz", campo: valor}]
        ),
        headers=csrf,
    )
    assert r.status_code == 422
    assert r.json()["detalhe"] == frase


def test_ca257_o_que_a_tela_oferecia_passa_ao_par_e_o_resto_vai_para_a_observacao(
    conexao,  # noqa: F811
):
    a = _ativo(conexao)
    for meio, frequencia, observacao in (
        ("API (REST/SOAP)", "Diária", None),
        ("Fila / mensageria", "A cada hora ou menos", "fila X"),
        ("Pombo-correio", "Quinzenal", "obs"),
    ):
        conexao.execute(
            text(
                "insert into dependencia (origem_id, destino_externo, sentido_externo, tipo, "
                "meio, frequencia, observacao, fonte, declarada_no_ativo) values "
                "(:a, :d, 'envia', 'dados', :m, :f, :o, 'pessoa', :a)"
            ),
            {"a": a, "d": f"Sistema {meio}", "m": meio, "f": frequencia, "o": observacao},
        )

    _migrar(conexao)

    linhas = conexao.execute(
        text(
            "select meio, frequencia, observacao from dependencia "
            "where origem_id = :a order by destino_externo"
        ),
        {"a": a},
    ).all()
    assert [tuple(x) for x in linhas] == [
        ("API / webservice", "Diário", None),
        (
            "Middleware ou barramento (CPI, PI, APIM, ESB)",
            "A cada hora",
            "Como integra (antes): Fila / mensageria · fila X",
        ),
        (None, None, "Frequência: Quinzenal · Como integra: Pombo-correio · obs"),
    ]


def test_ca257_o_put_das_dependencias_tambem_recusa(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    a = apoio.registrar(cliente, csrf)
    r = cliente.put(
        f"/api/ativos/{a['id']}/dependencias",
        json={
            "versao": a["versao"],
            "substituir": "dados",
            "ligacoes": [
                {
                    "tipo": "dados",
                    "origem_id": a["id"],
                    "destino_externo": "ERP da matriz",
                    "sentido_externo": "envia",
                    "meio": "Pombo-correio",
                }
            ],
        },
        headers=csrf,
    )
    assert r.status_code == 422
    assert r.json()["detalhe"] == "Escolha como ele integra entre as opções da lista."
