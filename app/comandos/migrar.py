"""Aplica as migrations pendentes no banco do ambiente.

Roda com `python -m app.comandos.migrar`. É o mesmo passo que a API faz ao subir nos
ambientes publicados (`MIGRAR_AO_SUBIR`); serve para o Job de migração da esteira, se um
dia a Aegea o ligar, e para aplicar à mão sem subir a API.
"""

from __future__ import annotations

from app.banco.migrar import aplicar_migrations, pasta_das_migrations
from app.banco.sessao import obter_engine
from app.configuracao import obter_configuracao


def main() -> None:
    aplicados = aplicar_migrations(
        obter_engine(), pasta_das_migrations(obter_configuracao().ambiente)
    )
    print(f"{len(aplicados)} migration(s) aplicada(s).")
    for nome in aplicados:
        print(f"  {nome}")


if __name__ == "__main__":
    main()
