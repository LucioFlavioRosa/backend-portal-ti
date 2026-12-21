"""Login do ativo pelo Entra ID: contagens da coleta, sem pessoa. Sem banco.

Só contagens (logins com sucesso e com falha no período) e a data do último login. "Pessoas
distintas" não vem nos arquivos do Entra ID: fica nulo, e a ficha mostra "sem informação".
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

#: Até aqui, o último login mostra uso; depois, mostra que não houve uso (CA-466).
DIAS_DO_USO = 90


@dataclass
class LoginDaColeta:
    """O login de um ativo numa coleta (sucesso, falha, período, último login).

    Um ativo com mais de um aplicativo soma as contagens e fica com o último login mais recente
    (a área do resultado junta assim).
    """

    periodo_dias: int | None = None
    sucesso: int | None = None
    falha: int | None = None
    ultimo_login: date | None = None

    def com_atividade_90d(self, coletado_em: date) -> bool | None:
        """O uso em 90 dias que o login mostra (sim, não ou sem informação).

        Login com sucesso num período de até 90 dias diz "sim". O "não" só sai do último login,
        mais de 90 dias antes da coleta: as contagens de 30 dias nunca dizem "não" (30 dias não
        provam 90). Último login depois da data da coleta não diz nada.

        Returns:
            True com uso, False sem uso há mais de 90 dias, None sem como saber.
        """
        if self.sucesso and (self.periodo_dias or 0) <= DIAS_DO_USO:
            return True
        if self.ultimo_login is None or self.ultimo_login > coletado_em:
            return None
        return (coletado_em - self.ultimo_login).days <= DIAS_DO_USO

    def vazio(self) -> bool:
        """Nada a gravar (sem sucesso, falha nem último login)."""
        return self.sucesso is None and self.falha is None and self.ultimo_login is None
