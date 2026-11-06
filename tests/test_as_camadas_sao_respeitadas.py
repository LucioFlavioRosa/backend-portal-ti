"""As camadas de `app/` são respeitadas, medido a cada execução. Não precisa de banco."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path

import pytest

from tests.varredura_de_imports import Alvo, imports_de, modulos_de

RAIZ = Path(__file__).resolve().parents[1]
APP = RAIZ / "app"

#: Configuração e log não estão acima nem abaixo de ninguém.
TRANSVERSAIS = {"configuracao", "observabilidade"}

#: Obter token para falar com o Azure é infraestrutura: `banco` e `armazenamento` precisam.
TRANSVERSAL_EXATO = {"app.seguranca.identidade_azure"}

#: De que cada camada pode depender. `comandos` é ponto de entrada; o que o contém é
#: `test_os_comandos_sao_pontos_de_entrada.py`: nenhuma camada importa um comando.
PERMITIDO: dict[str, set[str]] = {
    "dominio": {"dominio"},
    "esquemas": {"esquemas", "dominio"},
    "armazenamento": {"armazenamento", "dominio"},
    "banco": {"banco", "dominio"},
    "seguranca": {"seguranca", "dominio"},
    "casos_de_uso": {
        "casos_de_uso",
        "dominio",
        "banco",
        "armazenamento",
        "esquemas",
        "seguranca",
    },
    "api": {
        "api",
        "casos_de_uso",
        "dominio",
        "banco",
        "armazenamento",
        "esquemas",
        "seguranca",
    },
    "comandos": {
        "comandos",
        "api",
        "casos_de_uso",
        "dominio",
        "banco",
        "armazenamento",
        "esquemas",
        "seguranca",
    },
}

#: Nome privado atravessando arquivo, um por um: a lista é teto, e entrada que deixou
#: de acontecer também falha.
CRUZAMENTOS_CONHECIDOS: set[tuple[str, str, str]] = {
    ("app.api.acesso", "app.api.dependencias", "_exigir_csrf"),
}

MODULOS = modulos_de(RAIZ)


def _imports(caminho: Path) -> list[Alvo]:
    return imports_de(caminho, RAIZ, MODULOS)


def _camada(modulo: str) -> str | None:
    partes = modulo.split(".")
    return partes[1] if len(partes) >= 3 and partes[1] in PERMITIDO else None


def test_a_varredura_reconhece_as_SEIS_formas_de_importar(tmp_path, monkeypatch):
    """Guarda que nunca viu um positivo pode ter parado de casar."""
    pasta = tmp_path / "app" / "banco"
    pasta.mkdir(parents=True)
    alvo = pasta / "falso.py"
    alvo.write_text(
        "import importlib\n"
        "from app.dominio.erros import RegraViolada\n"  # 1: a óbvia
        "from app.banco import sessao\n"  # 2: submódulo em `names`
        "import app.dominio.identidade\n"  # 3: import simples
        "from app import casos_de_uso\n"  # 4: pacote raiz + nome
        "from ..seguranca import oidc\n"  # 5: relativo
        "importlib.import_module('app.api.acesso')\n",  # 6: dinâmico literal
        encoding="utf-8",
    )

    #: O relativo resolve contra a posição do arquivo; `MODULOS` segue sendo o real.
    monkeypatch.setattr(f"{__name__}.RAIZ", tmp_path)
    achados = {a for a, _, _ in _imports(alvo)}

    for esperado in (
        "app.dominio.erros",
        "app.banco",
        "app.banco.sessao",
        "app.dominio.identidade",
        "app.casos_de_uso",
        "app.seguranca",
        "app.seguranca.oidc",
        "app.api.acesso",
    ):
        assert esperado in achados, (esperado, sorted(achados))

    assert "app" not in achados


def test_nenhuma_camada_importa_o_que_nao_pode():
    violacoes = []
    for nome, p in sorted(MODULOS.items()):
        minha = _camada(nome)
        if minha is None:
            continue
        for alvo, linha, _ in _imports(p):
            partes = alvo.split(".")
            if len(partes) < 2:
                continue
            outra = partes[1]
            if outra in TRANSVERSAIS or alvo in TRANSVERSAL_EXATO:
                continue
            if outra not in PERMITIDO[minha]:
                violacoes.append(f"{nome.replace('.', '/')}.py:{linha} ({minha}) -> {alvo}")
    assert not violacoes, "camada importando o que não pode:\n  " + "\n  ".join(violacoes)


def test_o_dominio_nao_conhece_ninguem():
    """Regra pura se testa sem banco nem cliente HTTP."""
    presos = []
    for nome, p in sorted(MODULOS.items()):
        if not nome.startswith("app.dominio."):
            continue
        for alvo, linha, _ in _imports(p):
            if not alvo.startswith("app.dominio"):
                presos.append(f"{nome.replace('.', '/')}.py:{linha} -> {alvo}")
    assert not presos, "o domínio deixou de ser puro:\n  " + "\n  ".join(presos)


def _ciclos() -> set[tuple[str, ...]]:
    """Cada ciclo como o conjunto ordenado dos módulos: `a -> b -> a` e `b -> a -> b` são um."""
    grafo: dict[str, set[str]] = defaultdict(set)
    for nome, p in MODULOS.items():
        for alvo, _, _ in _imports(p):
            if alvo in MODULOS and alvo != nome:
                grafo[nome].add(alvo)

    achados: set[tuple[str, ...]] = set()
    estado: dict[str, int] = {}

    def visitar(no: str, caminho: list[str]) -> None:
        estado[no] = 1
        for vizinho in sorted(grafo[no]):
            if estado.get(vizinho) == 1 and vizinho in caminho:
                achados.add(tuple(sorted(caminho[caminho.index(vizinho) :])))
            elif estado.get(vizinho) is None:
                visitar(vizinho, [*caminho, vizinho])
        estado[no] = 2

    for nome in sorted(MODULOS):
        if estado.get(nome) is None:
            visitar(nome, [nome])
    return achados


def test_nao_ha_ciclo_de_import():
    """Um ciclo quebra no dia em que a ordem de import muda, apontando o arquivo errado."""
    ciclos = sorted(_ciclos())
    assert not ciclos, "ciclo de import:\n  " + "\n  ".join(" <-> ".join(c) for c in ciclos)


def _cruzamentos_privados() -> set[tuple[str, str, str]]:
    achados = set()
    for nome, p in MODULOS.items():
        for alvo, _, nomes in _imports(p):
            if alvo == nome:
                continue
            for n in nomes:
                if n.startswith("_") and not n.startswith("__"):
                    achados.add((nome, alvo, n))
    return achados


def test_nenhum_cruzamento_de_nome_privado_novo():
    """`_nome` significa "não me use de fora"."""
    novos = sorted(_cruzamentos_privados() - CRUZAMENTOS_CONHECIDOS)
    assert not novos, (
        "cruzamento de nome privado que não está na lista de dívida conhecida:\n  "
        + "\n  ".join(f"{a} -> {b} [{c}]" for a, b, c in novos)
        + "\n\nOu promova o nome (tirando o `_` e pondo na camada certa), ou "
        "acrescente a entrada em CRUZAMENTOS_CONHECIDOS dizendo por quê."
    )


@pytest.mark.parametrize(("de", "para", "nome"), sorted(CRUZAMENTOS_CONHECIDOS))
def test_a_divida_conhecida_ainda_e_divida(de, para, nome):
    assert (de, para, nome) in _cruzamentos_privados(), (
        f"{de} já não importa {nome} de {para}. Tire a entrada de "
        "CRUZAMENTOS_CONHECIDOS — a dívida foi paga."
    )
