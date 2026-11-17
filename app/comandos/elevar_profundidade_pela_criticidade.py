"""Eleva para a Intermediária as fichas Básicas de criticidade Alta ou Crítica.

Roda com `python -m app.comandos.elevar_profundidade_pela_criticidade --simular` para só
listar, e sem a opção para aplicar. Cada ficha elevada ganha um registro no histórico.
Rodar de novo não muda nada: quem já subiu não está mais na Básica.
"""

from __future__ import annotations

import argparse

from app.banco.sessao import obter_fabrica_de_sessao
from app.casos_de_uso.elevar_profundidade import elevar_pela_criticidade


def main(argumentos: list[str] | None = None) -> None:
    leitor = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    leitor.add_argument("--simular", action="store_true", help="só lista, sem gravar")
    simular = leitor.parse_args(argumentos).simular
    with obter_fabrica_de_sessao()() as sessao:
        elevados = elevar_pela_criticidade(sessao, simular=simular)
        if not simular:
            sessao.commit()
    for a in elevados:
        print(f"{a.nome}: criticidade {a.criticidade}")  # noqa: T201
    acao = "seriam elevadas" if simular else "elevadas"
    print(f"{len(elevados)} fichas {acao} para a Intermediária.")  # noqa: T201


if __name__ == "__main__":
    main()
