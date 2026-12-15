"""As migrations da Aegea andam juntas das outras e só pedem o que a identidade dela tem.

O `pg-papeis.sql` da Aegea dá à identidade do back CONNECT na base e USAGE+CREATE no schema
`public`. Nada além: ela não cria papel, não cria extensão (o servidor só aceita as liberadas
em `azure.extensions`, e nenhuma está) e não transfere posse. Uma migration que precise disso
quebra a subida do pod em DEV, HML e PRD.

`app/banco/migrations_aegea/` tem os mesmos nomes de `app/banco/migrations/`. Da 0001 à 0035
são as versões que a Aegea já aplicou (migration aplicada não se edita); da 0036 em diante são
a versão dos demais ambientes sem `grant`, `revoke` nem posse de função.

Conferido sem banco: é o texto das migrations que não pode pedir o que a identidade não tem.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

BANCO = Path(__file__).resolve().parents[1] / "app/banco"
PEERS = BANCO / "migrations"
AEGEA = BANCO / "migrations_aegea"

PROIBIDOS = {
    "create extension": re.compile(r"\bcreate\s+extension\b", re.I),
    "create role": re.compile(r"\bcreate\s+(role|user|group)\b", re.I),
    "grant de papel": re.compile(r"\bgrant\s+\w+\s+to\s+\w+\s+with\s+(admin|set)\b", re.I),
    "transferência de posse": re.compile(r"\bowner\s+to\b", re.I),
    "citext": re.compile(r"\bcitext\b", re.I),
    "trigrama": re.compile(r"\bgi[nst]+_trgm_ops\b", re.I),
    "papel antigo": re.compile(r"\bpainel_(app|auditoria|concessao)\b", re.I),
}


def _sem_comentarios(sql: str) -> str:
    return "\n".join(linha.split("--", 1)[0] for linha in sql.splitlines())


def test_as_duas_pastas_tem_as_mesmas_migrations():
    """Migration nova nasce nas duas, ou a Aegea sobe com o banco atrás do código."""
    so_na_peers = {a.name for a in PEERS.glob("*.sql")} - {a.name for a in AEGEA.glob("*.sql")}
    so_na_aegea = {a.name for a in AEGEA.glob("*.sql")} - {a.name for a in PEERS.glob("*.sql")}

    assert not so_na_peers, f"falta em migrations_aegea/: {sorted(so_na_peers)}"
    assert not so_na_aegea, f"sobra em migrations_aegea/: {sorted(so_na_aegea)}"


@pytest.mark.parametrize("arquivo", sorted(AEGEA.glob("*.sql")), ids=lambda p: p.name)
def test_a_migration_so_usa_o_que_a_identidade_tem(arquivo):
    sql = _sem_comentarios(arquivo.read_text(encoding="utf-8"))

    achados = [nome for nome, padrao in PROIBIDOS.items() if padrao.search(sql)]

    assert not achados, f"{arquivo.name} pede o que a identidade da Aegea não tem: {achados}"


@pytest.mark.parametrize("arquivo", sorted(AEGEA.glob("*.sql")), ids=lambda p: p.name)
def test_nenhuma_migration_e_so_comentario(arquivo):
    """Arquivo só com comentário é consulta vazia: o aplicador recusa e a subida para."""
    assert _sem_comentarios(arquivo.read_text(encoding="utf-8")).strip()


def test_o_dominio_do_banco_nao_muda_de_uma_pasta_para_a_outra():
    """Da 0036 em diante a versão da Aegea só tira `grant`, `revoke` e posse de função.

    O que sobra de `create table` e `alter table add column` tem de ser igual: um campo que
    existisse só de um lado quebraria o ORM no outro.
    """
    criar = re.compile(
        r"\b(create\s+table\s+(?:if\s+not\s+exists\s+)?\w+"
        r"|add\s+column\s+(?:if\s+not\s+exists\s+)?\w+)",
        re.I,
    )

    def estrutura(pasta: Path, nome: str) -> list[str]:
        sql = _sem_comentarios((pasta / nome).read_text(encoding="utf-8"))
        return [re.sub(r"\s+", " ", m.group(1).lower()) for m in criar.finditer(sql)]

    divergentes = [
        a.name
        for a in sorted(AEGEA.glob("*.sql"))
        if int(a.name[:4]) >= 36 and estrutura(PEERS, a.name) != estrutura(AEGEA, a.name)
    ]

    assert not divergentes, divergentes
