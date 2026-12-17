"""A base: cada ativo já com o que as telas contam. Início, Mapa e Avaliação leem daqui."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from uuid import UUID

from app.dominio.torre_dos_bps import TorreDosBps

SITUACOES_DA_BASE = frozenset({"em-uso", "implementacao", "substituicao"})
TODAS_AS_TORRES = "todas"
BASE_PADRAO = "ativos"
TODAS_AS_SITUACOES = "todos"
CRITICIDADES_ALTAS = frozenset({"Crítica", "Alta"})
SITUACAO_FINAL = "desativado"
SEM_SUPORTE_PADRAO = frozenset({"sem", "estendido"})
FORA_DO_PADRAO = frozenset({"evitar", "proibido"})


@dataclass(frozen=True)
class TecnologiaNaBase:
    id: UUID
    nome: str
    tipo: str
    situacao: str
    radar: str | None
    radar_fonte: str | None
    com_excecao: bool
    origem: str
    fim_padrao: date | None
    fim_estendido: date | None


@dataclass(frozen=True)
class AtivoNaBase:
    id: UUID
    nome: str
    descricao: str
    tipo: str
    situacao: str
    torre_id: str | None
    torre_nome: str | None
    n2_id: str | None
    n2_nome: str | None
    owner: str | None
    responsavel_tecnico: str | None
    responsavel_negocio: str | None
    cmdb: str | None
    criticidade: str | None
    tolerancia: str | None
    camada: str | None
    natureza: str | None
    natureza_confirmada: bool
    pai_id: UUID | None
    parte_de_id: UUID | None
    subtipo: str | None
    modelo_gestao: str | None
    gestao_confirmada: bool
    profundidade: str | None
    hospedagens: tuple[str, ...]
    hospedagem_confirmada: bool
    funcoes: tuple[str, ...]
    funcoes_confirmadas: bool
    #: Com valor: resposta limpa não entra. O valor é JSON: pode ser lista.
    respostas: Mapping[str, object]
    #: O que a ficha pergunta a este ativo, obrigatório ou não.
    perguntas_aplicaveis: frozenset[str]
    tecnologias: tuple[TecnologiaNaBase, ...]
    #: Ativos que usam este como ferramenta (`a3`).
    usam_como_ferramenta: tuple[UUID, ...]
    na_fila: bool
    motivo_da_fila: str | None
    completude: float
    pendencias: int
    divergencias: tuple[str, ...]
    selo: str
    selo_dias_para_vencer: int | None
    suporte: str
    radar: str | None
    #: Para "Minhas fichas" (refinamento de campos, PR 7): a tela compara a pessoa, não o nome.
    responsavel_tecnico_id: UUID | None = None
    responsavel_negocio_id: UUID | None = None
    #: A pessoa Owner do ativo (`ativo.owner_id`): recorta o painel de pendências do Owner.
    owner_id: UUID | None = None
    #: Onde roda sugerido pela varredura e não confirmado: fora dos indicadores (§15.2).
    hospedagem_da_varredura: bool = False
    #: Sugestões da varredura que esperam confirmação.
    a_confirmar: int = 0
    #: A medição de uso mais recente diz que ele está sem uso há mais de 90 dias (V3).
    sem_uso_90d: bool = False

    @property
    def critico(self) -> bool:
        return self.criticidade in CRITICIDADES_ALTAS

    @property
    def sem_responsavel(self) -> bool:
        return not self.responsavel_tecnico

    @property
    def tecnologias_se_aplicam(self) -> bool:
        return self.suporte != "na"

    def respondeu(self, pergunta: str) -> bool:
        return bool(self.respostas.get(pergunta))


@dataclass(frozen=True)
class Recorte:
    """O mesmo para toda leitura: a torre escolhida numa tela não fica escondida em outra."""

    torre: str = TODAS_AS_TORRES
    situacao: str = BASE_PADRAO

    @property
    def e_o_padrao(self) -> bool:
        return self.torre == TODAS_AS_TORRES and self.situacao == BASE_PADRAO

    def da_torre(self, a: AtivoNaBase) -> bool:
        return self.torre == TODAS_AS_TORRES or a.torre_id == self.torre

    def contem(self, a: AtivoNaBase) -> bool:
        if not self.da_torre(a):
            return False
        if self.situacao == BASE_PADRAO:
            return a.situacao in SITUACOES_DA_BASE
        return self.situacao == TODAS_AS_SITUACOES or a.situacao == self.situacao

    def aplicar(self, base: Iterable[AtivoNaBase]) -> list[AtivoNaBase]:
        return [a for a in base if self.contem(a)]


@dataclass(frozen=True)
class TorreNaBase:
    """Guarda a torre como a fotografia a leu (torre, área, desativada, ordem, BPs).

    Args:
        ativa: False quando a Administração desativou a torre; ela some das telas.
        ordem: posição definida na Administração, a ordem das torres nas telas.
        dos_bps: True na torre marcada como a dos BPs; ativa e sem nenhum BP, ela some da árvore.
    """

    id: str
    nome: str
    ativa: bool
    ordem: int
    dos_bps: bool


def torre_aparece_nas_telas(torre: TorreNaBase) -> bool:
    """Diz se a torre aparece nas visualizações (torre desativada, oculta, Sem torre, BPs).

    Toda torre desativada sai de toda tela, a dos BPs inclusive, e os ativos dela contam em
    "Sem torre" sem mudar o cadastro. Ativa, a torre dos BPs ainda segue a regra própria do
    grupo: sem nenhum BP e sem ativo, ela some da árvore.
    """
    return torre.ativa


@dataclass(frozen=True)
class N2NaBase:
    """Guarda o N2 como a fotografia o leu (N2, subárea, gerência, Owner, ordem).

    Args:
        torre_id: a torre atual do N2; os ativos do N2 vão com ele quando muda de torre.
        owner: o nome do Owner do N2, ou None sem Owner.
        ordem: posição definida na Administração dentro da torre.
    """

    id: str
    torre_id: str
    nome: str
    owner: str | None
    ordem: int


@dataclass(frozen=True)
class LiderNaBase:
    """Guarda um líder em vigor da torre como a fotografia o leu (líder, responsável, gestor).

    Args:
        nome: o nome da pessoa que lidera; sem pessoa, o nome gravado no líder.
    """

    torre_id: str
    nome: str


@dataclass(frozen=True)
class EstruturaDaBase:
    """Guarda a estrutura lida com os ativos (torres, N2, líderes, organograma, impressão).

    Cada tupla vem na ordem da Administração. Duas leituras diferem sempre que muda algo que as
    telas mostram, em qualquer ordem de commit: a estrutura é a impressão de si mesma.
    """

    torres: tuple[TorreNaBase, ...] = ()
    n2s: tuple[N2NaBase, ...] = ()
    #: Só os líderes em vigor.
    lideres: tuple[LiderNaBase, ...] = ()
    #: O nome e o cargo da caixa do topo do organograma, se houver.
    lider_da_ti: tuple[str, str | None] | None = None

    def nomes_das_torres_nas_telas(self) -> dict[str, str]:
        """Diz as torres que aparecem nas telas, do id para o nome (ativa, desativada, visível)."""
        return {t.id: t.nome for t in self.torres if torre_aparece_nas_telas(t)}

    def torre_dos_bps(self) -> TorreDosBps:
        """Diz a torre dos BPs e os N2 dela na fotografia (BP, marca, business partners, itens).

        Returns:
            A marca da fotografia; sem torre marcada, nenhuma torre e nenhum item.
        """
        marcada = next((t.id for t in self.torres if t.dos_bps), None)
        return TorreDosBps(
            torre_id=marcada, itens=frozenset(n.id for n in self.n2s if n.torre_id == marcada)
        )


class BaseDoInventario(list):
    """Lista os ativos da fotografia, com a estrutura lida no mesmo instante (base, foto).

    As telas tiram torre, N2 e líder só daqui: os ativos nunca apontam para uma torre que a
    estrutura da mesma fotografia não tem.
    """

    def __init__(self, ativos: Iterable[AtivoNaBase], estrutura: EstruturaDaBase) -> None:
        super().__init__(ativos)
        self.estrutura = estrutura


def porcentagem(parte: int, total: int) -> int:
    return round(parte / total * 100) if total else 0
