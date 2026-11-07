"""§13.5: a cobertura do inventário para o IT Score (`cobertura()` do protótipo, linha a linha)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from app.dominio.inventario import AtivoNaBase, porcentagem

SUPORTE_EM_DIA = frozenset({"suportado", "proximo"})
GERIDOS_FORA_DA_TI = frozenset({"fornecedor", "isolada"})
ORIGEM_DE_EXEMPLO = "exemplo"
TRANSICAO = "Transition and Operate IT Services"
PLANEJAMENTO = "Evaluate, Plan and Design"


@dataclass(frozen=True)
class Indicador:
    label: str
    nivel: str
    nota: str
    ids_ok: tuple[str, ...]
    ids_falta: tuple[str, ...]

    @property
    def n_base(self) -> int:
        return len(self.ids_ok) + len(self.ids_falta)

    @property
    def n_ok(self) -> int:
        return len(self.ids_ok)

    @property
    def n_falta(self) -> int:
        return len(self.ids_falta)

    @property
    def pct(self) -> int:
        return porcentagem(self.n_ok, self.n_base)


@dataclass(frozen=True)
class Atividade:
    en: str
    pt: str
    objetivo: str
    indicadores: tuple[Indicador, ...]

    @property
    def base(self) -> int:
        return sum(i.n_base for i in self.indicadores)

    @property
    def ok(self) -> int:
        return sum(i.n_ok for i in self.indicadores)

    @property
    def pct(self) -> int:
        return porcentagem(self.ok, self.base)


def _linha(
    label: str,
    nivel: str,
    base: Sequence[AtivoNaBase],
    cumpre: Callable[[AtivoNaBase], object],
    nota: str = "",
) -> Indicador:
    ok = tuple(str(a.id) for a in base if cumpre(a))
    falta = tuple(str(a.id) for a in base if not cumpre(a))
    return Indicador(label, nivel, nota, ok, falta)


def _tem_tecnologia_de_verdade(a: AtivoNaBase) -> bool:
    return any(t.origem != ORIGEM_DE_EXEMPLO for t in a.tecnologias)


def _critico_com_suporte(a: AtivoNaBase) -> bool:
    so_de_verdade = all(t.origem != ORIGEM_DE_EXEMPLO for t in a.tecnologias)
    return so_de_verdade and a.suporte in SUPORTE_EM_DIA


def cobertura(base: Sequence[AtivoNaBase], funcoes_com_varios: int) -> tuple[Atividade, ...]:
    # Desvio do protótipo: não se cobra o que a ficha dispensa (módulo, ferramenta isolada).
    com_sla = [
        a for a in base if a.profundidade == "profunda" and "o8" in a.perguntas_aplicaveis
    ]
    em_implantacao = [a for a in base if a.situacao == "implementacao"]
    com_cmdb = [a for a in base if a.modelo_gestao != "isolada"]
    fora_de_saas = [a for a in base if a.tipo == "sistema" and a.tecnologias_se_aplicam]
    criticos = [a for a in fora_de_saas if a.critico]
    fora_da_ti = [a for a in base if a.modelo_gestao in GERIDOS_FORA_DA_TI]
    return (
        Atividade(
            "Ensure Future Service Availability",
            "Garantir a disponibilidade futura dos serviços",
            TRANSICAO,
            (
                _linha(
                    "Responsável técnico e N2 definidos",
                    "N2 · ativos capturados",
                    base,
                    lambda a: a.responsavel_tecnico and a.n2_id,
                ),
                _linha(
                    "Onde roda conhecido (declarado ou proposto)",
                    "N3 · ambiente inventariado",
                    base,
                    lambda a: "confirmar" not in a.hospedagens,
                    "Conta o declarado pelo responsável e a proposta Peers.",
                ),
                _linha(
                    "Código na CMDB informado",
                    "N4 · relações guardadas na CMDB",
                    com_cmdb,
                    lambda a: a.cmdb,
                ),
                _linha(
                    "Dependências registradas (dados e infraestrutura)",
                    "N4 · relações entre ativos",
                    base,
                    lambda a: a.respondeu("d1") and a.respondeu("d2"),
                ),
                _linha(
                    "Impacto de parada registrado",
                    "N4 · mapa de impacto",
                    base,
                    lambda a: a.respondeu("d3"),
                ),
                _linha(
                    "Tecnologias de base informadas (sistemas fora de SaaS)",
                    "N3 · ciclo de vida dos ativos",
                    fora_de_saas,
                    _tem_tecnologia_de_verdade,
                ),
                _linha(
                    "Sistemas críticos com suporte do fabricante",
                    "N3 · ciclo de vida dos ativos",
                    criticos,
                    _critico_com_suporte,
                    "Conta como falta o sistema crítico sem tecnologias informadas: "
                    "não dá para afirmar que tem suporte.",
                ),
            ),
        ),
        Atividade(
            "Provide Service Governance",
            "Governança dos serviços",
            TRANSICAO,
            (
                _linha("N2 definido", "N3 · responsável formal", base, lambda a: a.n2_id),
                _linha(
                    "Natureza do ativo confirmada na entrada",
                    "N3 · classificação dos ativos",
                    base,
                    lambda a: a.natureza and a.natureza_confirmada,
                ),
                _linha(
                    "Modelo de gestão confirmado na Camada 1",
                    "N3 · papéis e responsabilidades",
                    base,
                    lambda a: a.gestao_confirmada,
                ),
                _linha(
                    "Sistemas geridos fora da TI com ponto focal na TI",
                    "N3 · TI paralela sob governança",
                    fora_da_ti,
                    lambda a: a.responsavel_tecnico,
                    "Sem ponto focal, ninguém na TI responde por acessos, contrato e selo "
                    "de qualidade dessas aplicações.",
                ),
                _linha(
                    "Responsável de negócio definido",
                    "N3 · responsável formal",
                    base,
                    lambda a: a.responsavel_negocio,
                ),
                _linha(
                    "Classificação concluída (fora da fila da Peers)",
                    "N3 · padrões e procedimentos",
                    base,
                    lambda a: not a.na_fila,
                ),
                _linha(
                    "Sem divergência aberta entre fontes",
                    "N3 · conformidade",
                    base,
                    lambda a: not a.divergencias,
                ),
                _linha(
                    "Fichas com selo de qualidade aprovado",
                    "N3 · revisões periódicas",
                    base,
                    lambda a: a.selo == "aprovado",
                    "O selo cai sozinho quando algo muda depois da aprovação: o número mede "
                    "fichas confirmadas e ainda válidas.",
                ),
            ),
        ),
        Atividade(
            "Support IT Services",
            "Suporte aos serviços",
            TRANSICAO,
            (
                _linha(
                    "Mudança avaliável: tem código CMDB e impacto registrado",
                    "N4 · avaliar risco e impacto de mudanças",
                    base,
                    lambda a: a.cmdb and a.respondeu("d3"),
                ),
            ),
        ),
        Atividade(
            "Establish Service-Level Expectations",
            "Níveis de serviço",
            PLANEJAMENTO,
            (
                _linha(
                    "Criticidade definida",
                    "N3 · níveis para aplicações-chave",
                    base,
                    lambda a: a.criticidade,
                ),
                _linha(
                    "Tolerância à parada (RTO) definida",
                    "N3 · níveis para aplicações-chave",
                    base,
                    lambda a: a.tolerancia,
                ),
                _linha(
                    "RPO definido",
                    "N4 · expectativas de serviço",
                    base,
                    lambda a: a.respondeu("i11"),
                ),
                _linha(
                    "SLA do fornecedor registrado (fichas profundas)",
                    "N4 · SLA com fornecedores",
                    com_sla,
                    lambda a: a.respondeu("o8"),
                ),
            ),
        ),
        Atividade(
            "Rationalize New Requests",
            "Racionalizar novas demandas",
            PLANEJAMENTO,
            (
                _linha(
                    "Funções do mapa confirmadas pelo responsável",
                    "N3 · comparar com o que já existe",
                    base,
                    lambda a: a.funcoes_confirmadas,
                    f"{funcoes_com_varios} funções têm 2 ou mais sistemas ativos: "
                    "candidatas a racionalização.",
                ),
            ),
        ),
        Atividade(
            "Transition Services",
            "Transição para produção",
            TRANSICAO,
            (
                _linha(
                    "Sistemas em implantação com ficha completa",
                    "N3 · transição com documentação",
                    em_implantacao,
                    lambda a: a.completude >= 1 and not a.divergencias,
                ),
            ),
        ),
    )
