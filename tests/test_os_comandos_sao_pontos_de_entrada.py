"""`app/comandos/` é o que uma pessoa roda, não o que o servidor serve. Não precisa de banco.

Um comando pode importar qualquer camada; nenhuma camada importa um comando. Sem isso, a
pasta vira um segundo lugar onde mora regra de negócio. E todo `python -m app.<algo>`
documentado precisa rodar, porque caminho de módulo em prosa nenhum compilador confere.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.varredura_de_imports import ignorado, imports_de, modulos_de, tem_porta_de_entrada

RAIZ = Path(__file__).resolve().parents[1]
APP = RAIZ / "app"
COMANDOS = APP / "comandos"
MODULOS = modulos_de(RAIZ)

#: Liga sozinho quando a pasta nascer: um `skip` fixo seguiria pulado depois da etapa 3.
EXIGE_O_PACOTE = pytest.mark.skipif(
    not COMANDOS.exists(), reason="app/comandos nasce na etapa 3"
)


def _importa(caminho: Path) -> set[str]:
    return {a.modulo for a in imports_de(caminho, RAIZ, MODULOS)}


def _executaveis() -> set[str]:
    """O que `python -m` roda: um pacote sem `__main__.py` existe, mas falha."""
    saida: set[str] = set()
    for nome, caminho in MODULOS.items():
        if caminho.name != "__init__.py":
            saida.add(nome)
        elif not nome.endswith(".__init__") and (caminho.parent / "__main__.py").exists():
            saida.add(nome)
    return saida


def test_nenhuma_camada_importa_um_comando():
    presos: list[str] = []
    for p in APP.rglob("*.py"):
        if ignorado(p) or COMANDOS in p.parents:
            continue
        de_comando = sorted(m for m in _importa(p) if m.startswith("app.comandos"))
        if de_comando:
            presos.append(f"{p.relative_to(RAIZ)} importa {de_comando}")
    assert not presos, "camada importando comando:\n  " + "\n  ".join(presos)


def test_main_tambem_nao_importa_comando():
    """Um comando subindo com o servidor seria carga rodando no processo que atende pedido."""
    assert not {m for m in _importa(RAIZ / "main.py") if m.startswith("app.comandos")}


@EXIGE_O_PACOTE
def test_todo_arquivo_de_comandos_e_comando_ou_ajudante_so_dos_comandos():
    """Sem `__main__` e importado de fora é código de produção escondido na pasta."""
    fora: list[str] = []
    for p in sorted(COMANDOS.glob("*.py")):
        if p.name == "__init__.py" or tem_porta_de_entrada(p):
            continue
        nome = ".".join(p.relative_to(RAIZ).with_suffix("").parts)
        de_fora = sorted(
            str(q.relative_to(RAIZ))
            for q in APP.rglob("*.py")
            if not ignorado(q) and COMANDOS not in q.parents and nome in _importa(q)
        )
        if de_fora:
            fora.append(f"{p.name} não tem __main__ e é importado de fora: {de_fora}")
    assert not fora, "\n  ".join(fora)


#: Para no primeiro caractere que não é de módulo: o argumento seguinte fica de fora.
INVOCACAO = re.compile(r"\b(?:python3?|py)[ \t]+-m[ \t]+(app[\w.]*)")

TEXTO = {".py", ".md", ".yml", ".yaml", ".toml", ".txt", ".sh", ".cfg", ".ini"}
SEM_EXTENSAO = {"Dockerfile", "Makefile", "Procfile"}

#: Este arquivo fala sobre invocações; sem a exclusão, a varredura o acusaria.
ESTE_ARQUIVO = Path(__file__).name


def _e_placeholder(texto: str, achado: re.Match[str]) -> bool:
    """`python -m app.comandos.<nome>` é prosa. Um ponto solto no fim segue sendo erro."""
    seguinte = texto[achado.end() : achado.end() + 1]
    return achado.group(1).endswith(".") and seguinte == "<"


def _invocacoes() -> list[tuple[str, str]]:
    achadas = []
    for p in sorted(RAIZ.rglob("*")):
        if not p.is_file() or ignorado(p):
            continue
        if p.suffix not in TEXTO and p.name.split(".")[0] not in SEM_EXTENSAO:
            continue
        if p.name == ESTE_ARQUIVO:
            continue
        try:
            texto = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:  # pragma: no cover - nenhum hoje
            continue
        for achado in INVOCACAO.finditer(texto):
            if not _e_placeholder(texto, achado):
                achadas.append((str(p.relative_to(RAIZ)), achado.group(1).rstrip(".")))
    return achadas


@pytest.mark.parametrize(
    ("linha", "esperado"),
    [
        ("python -m app.comandos.semear", "app.comandos.semear"),
        ("python3 -m app.comandos.semear", "app.comandos.semear"),
        ("py -m app.comandos.semear", "app.comandos.semear"),
        ("python  -m  app.comandos.semear", "app.comandos.semear"),
        ("python\t-m\tapp.comandos.semear", "app.comandos.semear"),
        ("exec api python -m app.comandos.semear", "app.comandos.semear"),
        ("python -m app.comandos.carregar --arquivo x", "app.comandos.carregar"),
    ],
)
def test_a_regex_reconhece_as_formas_de_invocar(linha, esperado):
    achado = INVOCACAO.search(linha)
    assert achado is not None, linha
    assert achado.group(1) == esperado


@pytest.mark.parametrize(
    ("fonte", "esperado"),
    [
        ('if __name__ == "__main__":\n    raise SystemExit(0)\n', True),
        ("if __name__ == '__main__':\n    raise SystemExit(0)\n", True),
        ('if "__main__" == __name__:\n    raise SystemExit(0)\n', True),
        ('if __name__ in ("__main__",):\n    raise SystemExit(0)\n', True),
        ('if True:\n    pass\nelif __name__ == "__main__":\n    raise SystemExit(0)\n', True),
        (
            'try:\n    if __name__ == "__main__":\n        raise SystemExit(0)\n'
            "except Exception:\n    pass\n",
            True,
        ),
        ('if __name__ == "__main__" and True:\n    raise SystemExit(0)\n', True),
        ('"""Rode com: if __name__ == "__main__" no fim."""\n', False),
        ('# if __name__ == "__main__":\n', False),
        ("def f():\n    pass\n", False),
        ("if __name__:\n    pass\n", False),
        ('if "__main__" in x:\n    pass\n', False),
    ],
)
def test_a_porta_de_entrada_e_reconhecida_por_ast_e_nao_por_texto(fonte, esperado, tmp_path):
    alvo = tmp_path / "x.py"
    alvo.write_text(fonte, encoding="utf-8")
    assert tem_porta_de_entrada(alvo) is esperado


@EXIGE_O_PACOTE
def test_o_pacote_app_comandos_nao_e_executavel():
    assert "app.comandos" in MODULOS
    assert not (COMANDOS / "__main__.py").exists()
    assert "app.comandos" not in _executaveis()


@pytest.mark.parametrize(
    ("texto", "quantas"),
    [
        ("roda com `python -m app.comandos.<nome>`", 0),
        ("python -m app.comandos.<comando>", 0),
        ("python -m app.comandos.semear", 1),
        ("python -m app.comandos.", 1),
    ],
)
def test_o_placeholder_generico_nao_e_confundido_com_instrucao(texto, quantas):
    achados = [a for a in INVOCACAO.finditer(texto) if not _e_placeholder(texto, a)]
    assert len(achados) == quantas, [a.group(1) for a in achados]


def test_o_projeto_documenta_pelo_menos_um_comando():
    """Se a varredura não achar nada, o teste seguinte passa por vazio."""
    assert _invocacoes(), "nenhum `python -m app...` encontrado"


@EXIGE_O_PACOTE
@pytest.mark.parametrize(("onde", "modulo"), _invocacoes(), ids=lambda v: str(v))
def test_todo_python_m_documentado_aponta_para_modulo_que_roda(onde, modulo):
    assert modulo in _executaveis(), f"{onde} manda rodar `python -m {modulo}`, e isso não roda"
