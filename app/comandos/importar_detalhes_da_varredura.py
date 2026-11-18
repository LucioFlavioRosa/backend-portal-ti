"""Importa o CSV de detalhes da varredura (D1), separado do importador de sugestões (V4).

    python -m app.comandos.importar_detalhes_da_varredura --arquivo detalhes.csv
    python -m app.comandos.importar_detalhes_da_varredura --arquivo detalhes.csv --aplicar

Sem `--aplicar`, simula. Roda com a identidade do contêiner, sem segredo. O relatório sai sempre
em `relatorio_<arquivo>.csv`, ao lado do arquivo lido.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

from app.banco.sessao import obter_fabrica_de_sessao
from app.casos_de_uso.importar_detalhes_da_varredura import (
    ArquivoInvalido,
    importar,
    ler_csv,
    relatorio_do_arquivo_recusado,
    relatorio_em_csv,
)


def main(argumentos: list[str] | None = None) -> int:
    leitor = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    leitor.add_argument("--arquivo", required=True, type=Path, help="CSV `;` em UTF-8 com BOM")
    leitor.add_argument("--aplicar", action="store_true", help="grava; sem ela, só simula")
    args = leitor.parse_args(argumentos)
    destino = args.arquivo.with_name(f"relatorio_{args.arquivo.stem}.csv")
    try:
        linhas = ler_csv(args.arquivo.read_bytes())
    except (ArquivoInvalido, UnicodeDecodeError) as erro:
        # Arquivo legível mas recusado: o relatório diz por quê, como nas outras rodadas.
        destino.write_bytes(relatorio_do_arquivo_recusado(str(erro)))
        print(f"Arquivo recusado: {erro} Relatório em {destino}.", file=sys.stderr)  # noqa: T201
        return 2
    except OSError as erro:
        print(f"Não deu para ler {args.arquivo}: {erro}", file=sys.stderr)  # noqa: T201
        return 2
    with obter_fabrica_de_sessao()() as sessao:
        # Aplicando, o commit vem depois de cada ativo; simulando, nada foi escrito.
        relatorio = importar(sessao, linhas, aplicar=args.aplicar, confirmar=sessao.commit)
        sessao.rollback()
    destino.write_bytes(relatorio_em_csv(relatorio))
    acao = "aplicado" if args.aplicar else "simulado (nada gravado)"
    por_ativo = Counter(str(a.resultado) for a in relatorio.ativos)
    resumo = ", ".join(f"{n} {r}" for r, n in sorted(por_ativo.items())) or "nenhum ativo"
    print(  # noqa: T201
        f"{len(linhas)} linhas, {acao}: {resumo}; {len(relatorio.rejeitadas)} linhas rejeitadas. "
        f"Relatório em {destino}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
