"""O texto do histórico quando os dados guardados da varredura entram no ativo. Sem banco.

Só a fonte e quantas linhas de cada grupo: nenhum nome de tabela, de host ou de pessoa.
"""

from __future__ import annotations

from collections.abc import Mapping

from app.dominio.leitores import azure, databricks, entra, illumio
from app.dominio.varredura import rotulo_da_fonte

_LIGACAO = ("ligação", "ligações")
_USO = ("registro de uso", "registros de uso")
#: O nome de gente de cada grupo que entra com a confirmação (singular, plural).
_NOME_DO_GRUPO = {
    databricks.GRUPO_DETALHES: ("detalhe", "detalhes"),
    databricks.GRUPO_LIGACOES: _LIGACAO,
    azure.GRUPO_LIGACAO: _LIGACAO,
    illumio.GRUPO_LIGACAO: _LIGACAO,
    azure.GRUPO_USO: _USO,
    illumio.GRUPO_USO: _USO,
    entra.GRUPO_LOGIN: ("registro de login", "registros de login"),
}


def texto_das_contagens(por_fonte: Mapping[str, Mapping[str, int]]) -> str:
    """Resume, por fonte, quantos dados de cada grupo entraram (contagens, histórico, rastro).

    O mesmo nome de gente em dois grupos da fonte soma numa parte só.

    Args:
        por_fonte: fonte da varredura → grupo do aplicador → linhas que entraram.
    Returns:
        Por exemplo "Databricks: 2 detalhes, 1 ligação; Illumio: 3 registros de uso"; vazio
        quando nada entrou.
    """
    partes = []
    for fonte in sorted(por_fonte):
        somas: dict[tuple[str, str], int] = {}
        for grupo, n in sorted(por_fonte[fonte].items()):
            if n:
                nome = _NOME_DO_GRUPO.get(grupo, (grupo, grupo))
                somas[nome] = somas.get(nome, 0) + n
        if somas:
            itens = (f"{n} {um if n == 1 else varios}" for (um, varios), n in somas.items())
            partes.append(f"{rotulo_da_fonte(fonte)}: {', '.join(itens)}")
    return "; ".join(partes)
