"""Relatório da troca dos papéis antigos pelos perfis superusuário, comum e owner.

Só lê: roda numa transação somente leitura, antes ou depois da migration 0039. Lista cada
pessoa com o papel antigo, o perfil proposto e de quantos ativos é owner, e conta os
ativos em uso sem responsável com conta ligada.

    python -m app.comandos.relatorio_de_perfis
"""

from __future__ import annotations

import argparse

from sqlalchemy import text

from app.banco.sessao import obter_fabrica_de_sessao
from app.casos_de_uso.relatorio_de_perfis import relatorio, resumo_dos_responsaveis
from app.configuracao import obter_configuracao


def main(argumentos: list[str] | None = None) -> None:
    argparse.ArgumentParser(description=__doc__.splitlines()[0]).parse_args(argumentos)
    with obter_fabrica_de_sessao()() as sessao:
        sessao.execute(text("set transaction read only"))
        linhas = relatorio(sessao, obter_configuracao().superusuario_inicial_email)
        resumo = resumo_dos_responsaveis(sessao)
        sessao.rollback()
    print("nome;email;conta ativa;papel antigo;perfil proposto;owner de;observação")  # noqa: T201
    for x in linhas:
        print(  # noqa: T201
            f"{x.nome};{x.email};{'sim' if x.ativa else 'não'};{x.papel_antigo or '-'};"
            f"{x.perfil_proposto or 'sem acesso'};{x.owner_de};{x.observacao}"
        )
    print()  # noqa: T201
    print(f"Ativos em uso: {resumo.ativos}")  # noqa: T201
    print(f"Sem responsável com conta ligada: {resumo.sem_owner}")  # noqa: T201
    print(f"  sem responsável nenhum: {resumo.sem_responsavel}")  # noqa: T201
    print(f"  com responsável, nenhum com conta: {resumo.so_sem_conta}")  # noqa: T201


if __name__ == "__main__":
    main()
