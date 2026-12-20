"""O que uma coleta da Azure e do Entra ID entrega a cada ativo casado. Sem banco.

Junta, por ativo, o que as linhas casadas trouxeram: recursos (detalhes e onde roda), login,
uso por fonte e as ligações em que ele envia. É o "resultado já casado" que a simulação guarda e
a aplicação grava (decisão Q1): nenhum valor de linha sem correspondência entra aqui.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field, fields
from datetime import date

from app.dominio.leitores.azure import LigacaoDaColeta, LigacaoLida, RecursoLido, completar
from app.dominio.leitores.entra import LoginsLidos, UltimaAtividadeLida
from app.dominio.login import LoginDaColeta

#: As contagens do relatório que esta etapa acrescenta (só números).
CONTAGENS = (
    "ligacoes_sugeridas",
    "ligacoes_sem_as_duas_pontas",
    "ligacoes_no_mesmo_ativo",
    "logins_por_nome_ambiguo",
)


@dataclass(frozen=True)
class UsoDaColeta:
    """O uso em 90 dias que uma fonte mostrou para o ativo (sim ou não) e a contagem dela."""

    com_atividade_90d: bool
    acessos: int | None


@dataclass
class DoAtivo:
    """O que um ativo recebe da coleta."""

    #: Pela chave dos detalhes (grupo, objeto, nome): o mesmo recurso de dois arquivos é um.
    recursos: dict[tuple[str, str, str], RecursoLido] = field(default_factory=dict)
    login: LoginDaColeta = field(default_factory=LoginDaColeta)
    #: destino (ativo que recebe) → a ligação em que este ativo envia.
    envia_para: dict[str, LigacaoDaColeta] = field(default_factory=dict)
    chamadas_30d: int = 0

    def somar_recurso(self, r: RecursoLido) -> None:
        antes = self.recursos.get(r.chave_do_detalhe())
        self.recursos[r.chave_do_detalhe()] = r if antes is None else completar(antes, r)

    def uso(self, fonte: str, coletado_em: date) -> UsoDaColeta | None:
        """O uso da fonte (`entra` pelo login, `azure` pelas chamadas); nulo sem informação.

        A Azure só diz "sim": as chamadas são de 30 dias e não provam 90 sem uso (CA-466).
        """
        if fonte == "entra":
            sim = self.login.com_atividade_90d(coletado_em)
            return None if sim is None else UsoDaColeta(sim, self.login.sucesso)
        if fonte == "azure" and self.chamadas_30d > 0:
            return UsoDaColeta(True, self.chamadas_30d)
        return None


@dataclass
class ColetaAzureEntra:
    """A soma da coleta, por ativo, mais as contagens do relatório desta etapa."""

    ativos: dict[str, DoAtivo] = field(default_factory=dict)
    contagens: Counter = field(default_factory=Counter)

    def _do(self, ativo_id: str) -> DoAtivo:
        return self.ativos.setdefault(str(ativo_id), DoAtivo())

    def recurso(self, ativo_id: str, r: RecursoLido) -> None:
        """Um recurso casado: vai aos detalhes e à sugestão de onde roda do ativo."""
        self._do(ativo_id).somar_recurso(r)

    def logins(self, ativo_id: str, lidos: LoginsLidos) -> None:
        self._do(ativo_id).login.somar_logins(lidos.sucesso, lidos.falha, lidos.periodo_dias)

    def ultima_atividade(self, ativo_id: str, lida: UltimaAtividadeLida) -> None:
        self._do(ativo_id).login.somar_ultimo_login(lida.ultimo_login)

    def ligacao(self, origem_id: str | None, destino_id: str | None, lig: LigacaoLida) -> None:
        """Uma ligação lida, com as pontas já procuradas (nulo: a ponta não casou).

        Só as duas pontas casadas e diferentes viram sugestão; o resto é só contagem (A1). As
        chamadas do App Insights contam como uso nas duas pontas que casaram.
        """
        for ponta in (origem_id, destino_id):
            if ponta is not None and lig.chamadas:
                self._do(ponta).chamadas_30d += lig.chamadas
        if origem_id is None or destino_id is None:
            self.contagens["ligacoes_sem_as_duas_pontas"] += 1
            return
        if str(origem_id) == str(destino_id):
            self.contagens["ligacoes_no_mesmo_ativo"] += 1
            return
        do = self._do(origem_id)
        do.envia_para.setdefault(str(destino_id), LigacaoDaColeta()).somar(lig)

    def contar(self, chave: str) -> None:
        self.contagens[chave] += 1

    def juntar(self, outra: ColetaAzureEntra) -> None:
        """Soma outra parcial da mesma importação (outra parte, outro arquivo)."""
        for ativo_id, dela in outra.ativos.items():
            do = self._do(ativo_id)
            for r in dela.recursos.values():
                do.somar_recurso(r)
            do.login.juntar(dela.login)
            do.chamadas_30d += dela.chamadas_30d
            for destino, lig in dela.envia_para.items():
                do.envia_para.setdefault(destino, LigacaoDaColeta()).juntar(lig)
        self.contagens.update(outra.contagens)

    def ligacoes_sugeridas(self) -> int:
        return sum(len(do.envia_para) for do in self.ativos.values())

    def como_dict(self) -> dict:
        """Em JSON, para a área de resultado da importação (some ao aplicar ou em 24 h)."""
        return {
            "ativos": {
                a: {
                    "recursos": [
                        {f.name: getattr(r, f.name) for f in fields(RecursoLido)}
                        for r in do.recursos.values()
                    ],
                    "login": do.login.como_dict(),
                    "envia_para": {d: lig.como_dict() for d, lig in do.envia_para.items()},
                    "chamadas_30d": do.chamadas_30d,
                }
                for a, do in self.ativos.items()
            },
            "contagens": dict(self.contagens),
        }

    @classmethod
    def de_dict(cls, dados: Mapping) -> ColetaAzureEntra:
        coleta = cls(contagens=Counter(dados.get("contagens", {})))
        for a, do in dados.get("ativos", {}).items():
            coleta.ativos[a] = DoAtivo(
                recursos={
                    x.chave_do_detalhe(): x
                    for x in (RecursoLido(**r) for r in do.get("recursos", []))
                },
                login=LoginDaColeta.de_dict(do.get("login", {})),
                envia_para={
                    d: LigacaoDaColeta.de_dict(lig) for d, lig in do.get("envia_para", {}).items()
                },
                chamadas_30d=do.get("chamadas_30d", 0),
            )
        return coleta
