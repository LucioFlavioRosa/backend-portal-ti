"""Regra de domínio recebe a data: `date.today()` solto tornaria selo e suporte intestáveis."""

import ast
from datetime import UTC, date, datetime
from pathlib import Path

from app.dominio.relogio import RelogioDoSistema, RelogioFixo

DOMINIO = Path(__file__).resolve().parents[1] / "app/dominio"
#: Só o relógio do sistema lê a hora de verdade.
ONDE_PODE = {"relogio.py"}


def test_relogio_fixo_devolve_a_data_combinada():
    assert RelogioFixo(date(2026, 11, 6)).hoje() == date(2026, 11, 6)


def test_relogio_do_sistema_usa_utc():
    assert RelogioDoSistema().hoje() == datetime.now(UTC).date()


def _le_a_hora(arquivo: Path) -> list[str]:
    achados = []
    for no in ast.walk(ast.parse(arquivo.read_text("utf-8"))):
        if (
            isinstance(no, ast.Call)
            and isinstance(no.func, ast.Attribute)
            and no.func.attr in {"today", "now", "utcnow"}
        ):
            achados.append(f"{arquivo.name}:{no.lineno}")
    return achados


def test_nenhuma_regra_le_a_hora_por_conta_propria():
    arquivos = [a for a in DOMINIO.glob("*.py") if a.name not in ONDE_PODE]
    assert arquivos
    assert [achado for a in arquivos for achado in _le_a_hora(a)] == []


def test_a_varredura_enxerga_quem_le_a_hora(tmp_path):
    arquivo = tmp_path / "regra.py"
    arquivo.write_text("from datetime import date\nhoje = date.today()\n", "utf-8")
    assert _le_a_hora(arquivo) == ["regra.py:2"]
