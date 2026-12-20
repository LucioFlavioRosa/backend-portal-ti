"""Login do ativo pelo Entra ID: contagens da coleta, sem pessoa. Sem banco.

Só contagens (logins com sucesso e com falha no período) e a data do último login. "Pessoas
distintas" não vem nos arquivos de hoje: fica nulo, e a ficha mostra "sem informação".
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date

FONTES = ("entra",)
#: Até aqui, o último login mostra uso; depois, mostra que não houve uso (CA-466).
DIAS_DO_USO = 90


def _soma(a: int | None, b: int | None) -> int | None:
    return None if a is None and b is None else (a or 0) + (b or 0)


@dataclass
class LoginDaColeta:
    """O login de um ativo numa coleta (sucesso, falha, período, último login).

    Um ativo com mais de um aplicativo soma as contagens e fica com o último login mais recente.
    """

    periodo_dias: int | None = None
    sucesso: int | None = None
    falha: int | None = None
    ultimo_login: date | None = None

    def somar_logins(self, sucesso: int, falha: int, periodo_dias: int) -> None:
        self.sucesso = _soma(self.sucesso, sucesso)
        self.falha = _soma(self.falha, falha)
        self.periodo_dias = max(self.periodo_dias or 0, periodo_dias)

    def somar_ultimo_login(self, quando: date | None) -> None:
        if quando is not None and (self.ultimo_login is None or quando > self.ultimo_login):
            self.ultimo_login = quando

    def juntar(self, outro: LoginDaColeta) -> None:
        """Soma outra parcial do mesmo ativo (outro arquivo, outra parte, outro `appId`)."""
        if outro.sucesso is not None or outro.falha is not None:
            self.somar_logins(outro.sucesso or 0, outro.falha or 0, outro.periodo_dias or 0)
        self.somar_ultimo_login(outro.ultimo_login)

    def com_atividade_90d(self, coletado_em: date) -> bool | None:
        """O uso em 90 dias que o login mostra (sim, não ou sem informação).

        Login com sucesso no período diz "sim". O "não" só sai do último login, mais de 90 dias
        antes da coleta: as contagens de 30 dias nunca dizem "não" (30 dias não provam 90).

        Returns:
            True com uso, False sem uso há mais de 90 dias, None sem como saber.
        """
        if self.sucesso:
            return True
        if self.ultimo_login is None:
            return None
        return (coletado_em - self.ultimo_login).days <= DIAS_DO_USO

    def vazio(self) -> bool:
        return self.sucesso is None and self.falha is None and self.ultimo_login is None

    def como_dict(self) -> dict:
        return {
            "periodo_dias": self.periodo_dias,
            "sucesso": self.sucesso,
            "falha": self.falha,
            "ultimo_login": self.ultimo_login.isoformat() if self.ultimo_login else None,
        }

    @classmethod
    def de_dict(cls, dados: Mapping) -> LoginDaColeta:
        quando = dados.get("ultimo_login")
        return cls(
            periodo_dias=dados.get("periodo_dias"),
            sucesso=dados.get("sucesso"),
            falha=dados.get("falha"),
            ultimo_login=date.fromisoformat(quando) if quando else None,
        )
