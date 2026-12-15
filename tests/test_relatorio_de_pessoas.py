"""O relatório das pessoas a conferir: sem e-mail ou com vários nomes (FN-2, C.3, CA-337).

Só lê: nada é apagado, separado ou ganha e-mail. O superusuário resolve à mão.
"""

from sqlalchemy import func, select

from app.banco.tabelas_ativos import Ativo
from app.banco.tabelas_organizacao import Pessoa
from app.casos_de_uso.relatorio_de_pessoas import relatorio
from app.comandos import relatorio_de_pessoas as comando
from app.comandos import relatorio_em_csv
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao  # noqa: F401


def test_ca337_lista_sem_email_e_varios_nomes_com_os_ativos_e_os_campos(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    a = apoio.registrar(cliente, csrf)
    s = apoio.sufixo()
    varias = apoio.pessoa(sessao, nome=f"Ana {s} e Bia {s}")
    sem_email = apoio.pessoa(sessao, nome=f"Caio {s}", email=None)
    apoio.pessoa(sessao, nome=f"Duda {s}")
    ativo = sessao.get(Ativo, a["id"])
    ativo.responsavel_tecnico_id = varias.id
    ativo.responsavel_negocio_id = sem_email.id
    sessao.flush()
    pessoas_antes = sessao.scalar(select(func.count()).select_from(Pessoa))

    linhas = [x for x in relatorio(sessao) if s in x.pessoa]

    assert [(x.pessoa, x.ativo, x.campo, x.situacao) for x in linhas] == [
        (f"Ana {s} e Bia {s}", a["nome"], "responsável técnico", "parece mais de uma pessoa"),
        (f"Caio {s}", a["nome"], "responsável de negócio", "sem e-mail"),
    ]
    assert sessao.scalar(select(func.count()).select_from(Pessoa)) == pessoas_antes


def test_ca337_pessoa_sem_ativo_tambem_aparece(sessao):  # noqa: F811
    s = apoio.sufixo()
    apoio.pessoa(sessao, nome=f"Edu {s}; Fabi {s}", email=None)
    [linha] = [x for x in relatorio(sessao) if s in x.pessoa]
    assert (linha.ativo, linha.campo, linha.situacao) == (
        None,
        None,
        "sem e-mail; parece mais de uma pessoa",
    )


def test_ca337_o_comando_so_le(monkeypatch, capsys):
    feito = []

    class _Sessao:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def execute(self, sql):
            feito.append(str(sql))

        def rollback(self):
            feito.append("rollback")

        def commit(self):
            feito.append("commit")

    linha = comando.LinhaDoRelatorio("Ana e Bia", None, "SCAE", "responsável técnico", "x")
    monkeypatch.setattr(relatorio_em_csv, "obter_fabrica_de_sessao", lambda: _Sessao)
    monkeypatch.setattr(comando, "relatorio", lambda _s: [linha])
    comando.main([])
    saida = capsys.readouterr().out.splitlines()
    assert saida[:2] == [
        "pessoa;e-mail;ativo;campo;o que conferir",
        "Ana e Bia;;SCAE;responsável técnico;x",
    ]
    assert saida[-1] == "Pessoas a conferir: 1"
    assert feito == ["set transaction read only", "rollback"]
