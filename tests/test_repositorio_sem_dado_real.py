"""O repositório é público: nenhum dado real da Aegea entra nele."""

import json
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
REFERENCIAS = RAIZ / "docs/handoff/referencias"
PROIBIDOS = (
    "docs/handoff/prototipo",
    "docs/handoff/referencias/organizacao-n2.json",
    "docs/handoff/referencias/qa-do-prototipo.js",
)


def test_os_arquivos_com_dado_real_ficam_fora():
    assert [p for p in PROIBIDOS if (RAIZ / p).exists()] == []
    assert list(REFERENCIAS.glob("carga-*.json")) == []


def test_as_referencias_necessarias_estao_presentes():
    for nome in (
        "perguntas.json",
        "vocabularios.json",
        "mapa-de-capabilities.json",
        "regras-do-prototipo.js",
    ):
        assert (REFERENCIAS / nome).is_file(), nome


def test_vocabularios_nao_descrevem_o_ambiente_real():
    vocabularios = json.loads((REFERENCIAS / "vocabularios.json").read_text(encoding="utf-8"))
    assert "INFRA_CAT" not in vocabularios
    assert "BASE_SERVICES" not in vocabularios
