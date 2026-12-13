"""§8: onde duas fontes da ficha se contradizem. Calculado a cada leitura, nunca gravado."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date

from app.dominio.uso import Medicao, recente_para_divergir
from app.dominio.varredura import (
    ConflitoDaVarredura,
    assinatura,
    normalizar,
    rotulo_da_fonte,
    texto_da_divergencia,
)

MINIMO_DA_JUSTIFICATIVA = 10

PERGUNTAS_DA_TRIAGEM = (
    "Ele sustenta um processo crítico do negócio?",
    "Ele guarda ou usa dados pessoais ou sensíveis?",
    "Ele fica acessível pela internet ou é operado por uma empresa terceira?",
    "Ele troca informações com 5 ou mais sistemas?",
)
SISTEMAS_PARA_MUITAS_TROCAS = 5

_CRITICIDADE_DA_FAIXA = ("Alta", "Média", "Baixa")
_TOLERANCIA_DA_FAIXA = ("Até 4 horas", "Até 1 dia", "Até 3 dias")
_O_QUE_A_FAIXA_DIZ = (
    "parada séria em até 4 h",
    "contorno por até 1 dia útil",
    "mais de 1 dia útil sem impacto relevante",
)

_O2_DE_TERCEIRO = frozenset(
    {"AMS (sustentação terceirizada)", "Fornecedor do produto", "Misto: interna + terceiros"}
)
_O2_QUE_DIVERGE = {
    "ti": frozenset({"A própria área de negócio"}),
    "fornecedor": frozenset({"Equipe interna da Aegea", "AMS (sustentação terceirizada)"}),
    "isolada": _O2_DE_TERCEIRO,
}
_O2_SUGERIDO = {
    "ti": "Equipe interna da Aegea",
    "compartilhada": "Área de negócio + TI",
    "fornecedor": "Fornecedor do produto",
    "isolada": "A própria área de negócio",
}
_GESTAO_QUE_O2_INDICA = {
    "Equipe interna da Aegea": "ti",
    "AMS (sustentação terceirizada)": "ti",
    "Misto: interna + terceiros": "ti",
    "Fornecedor do produto": "fornecedor",
    "Área de negócio + TI": "compartilhada",
    "A própria área de negócio": "isolada",
}


@dataclass(frozen=True)
class OpcaoDeCorrecao:
    id: str
    #: `triagem` e `reclassificacao` mudam a classificação: aplicam como uma reclassificação.
    tipo: str
    rotulo: str
    patch: Mapping[str, object]


@dataclass(frozen=True)
class Divergencia:
    id: str
    camada: int
    titulo: str
    descricao: str
    fontes: tuple[str, ...]
    assinatura: str
    opcoes: tuple[OpcaoDeCorrecao, ...]


@dataclass(frozen=True)
class FatosDaFicha:
    triagem: Sequence[str] = ()
    criticidade: str | None = None
    faixa_da_criticidade: int | None = None
    criticidade_origem: str | None = None
    tolerancia: str | None = None
    horas_da_tolerancia: int | None = None
    tolerancia_origem: str | None = None
    gestao: str | None = None
    gestao_confirmada: bool = False
    rotulos_de_gestao: Mapping[str, str] = field(default_factory=dict)
    hospedagens: Sequence[str] = ()
    hospedagem_confirmada: bool = False
    #: Respostas das perguntas `s1` (dados pessoais), `s3` (acesso) e `o2` (quem sustenta).
    s1: str | None = None
    s3: str | None = None
    o2: str | None = None
    sistemas_que_trocam_dados: int = 0
    #: As sugestões da varredura que não gravaram porque a ficha diz outra coisa (§15.2).
    varredura: Sequence[ConflitoDaVarredura] = ()
    #: Uso medido (V3) contra a situação do ativo; `hoje` decide se a medição é recente.
    situacao: str | None = None
    rotulos_de_situacao: Mapping[str, str] = field(default_factory=dict)
    uso: Medicao | None = None
    hoje: date | None = None


@dataclass(frozen=True)
class _Evidencia:
    valor: str
    texto: str
    fonte: str
    campo: str


def _fonte_da_criticidade(f: FatosDaFicha) -> str:
    # A proposta que sai da triagem (PR 3 do refinamento de campos) não tem quem a declarou.
    if f.criticidade_origem == "derivada":
        return "Triagem (proposta)"
    return f.criticidade_origem or "Ficha"


def _faixa_da_tolerancia(horas: int | None) -> int | None:
    if horas is None:
        return None
    if horas <= 4:
        return 0
    return 1 if horas <= 24 else 2


def _evidencia_de_processo_critico(f: FatosDaFicha) -> _Evidencia | None:
    fonte = _fonte_da_criticidade(f)
    if f.criticidade in ("Crítica", "Alta"):
        texto = f"a criticidade registrada é {f.criticidade}"
        return _Evidencia("sim", texto, fonte, "criticidade")
    if _faixa_da_tolerancia(f.horas_da_tolerancia) == 0:
        return _Evidencia(
            "sim",
            f"a tolerância à parada é {f.tolerancia}",
            f.tolerancia_origem or "Ficha",
            "tolerância",
        )
    if f.criticidade == "Baixa":
        return _Evidencia("nao", "a criticidade registrada é Baixa", fonte, "criticidade")
    return None


def _evidencia_de_dado_pessoal(f: FatosDaFicha) -> _Evidencia | None:
    # Igualdade exata: "Não sei" também começa com "Não" e não é evidência.
    if f.s1 and f.s1.startswith("Sim"):
        return _Evidencia("sim", f"a ficha registra dado pessoal ({f.s1})", "Ficha", "dado pessoal")
    if f.s1 == "Não":
        return _Evidencia(
            "nao", "a ficha registra que não guarda dado pessoal", "Ficha", "dado pessoal"
        )
    return None


def _evidencia_de_exposicao(f: FatosDaFicha) -> _Evidencia | None:
    if f.s3 and "internet" in f.s3.lower():
        return _Evidencia("sim", "o acesso é pela internet", "Ficha", "exposição")
    if f.gestao == "fornecedor" and f.gestao_confirmada:
        return _Evidencia(
            "sim", "o modelo de gestão é gerida com fornecedor", "Camada 1", "modelo de gestão"
        )
    if "saas" in f.hospedagens and f.hospedagem_confirmada:
        return _Evidencia("sim", "roda como SaaS do fornecedor", "Camada 1", "hospedagem")
    if f.o2 in _O2_DE_TERCEIRO:
        return _Evidencia("sim", "é sustentado por terceiro", "Ficha", "sustentação")
    return None


def _evidencia_de_integracoes(f: FatosDaFicha) -> _Evidencia | None:
    n = f.sistemas_que_trocam_dados
    if n < SISTEMAS_PARA_MUITAS_TROCAS:
        return None
    return _Evidencia("sim", f"{n} sistemas trocam dados com ele", "Dependências", "integrações")


def _da_triagem(f: FatosDaFicha) -> list[Divergencia]:
    evidencias = (
        _evidencia_de_processo_critico(f),
        _evidencia_de_dado_pessoal(f),
        _evidencia_de_exposicao(f),
        _evidencia_de_integracoes(f),
    )
    achadas = []
    for i, (resposta, e) in enumerate(zip(f.triagem, evidencias, strict=False)):
        if e is None or resposta == "nao_sei" or resposta == e.valor:
            continue
        disse = "Sim" if resposta == "sim" else "Não"
        outra = "Sim" if e.valor == "sim" else "Não"
        opcoes = [
            OpcaoDeCorrecao(
                "triagem",
                "triagem",
                # A triagem muda pela reclassificação: o rótulo diz que reclassifica.
                f"Reclassificar (pergunta {i + 1} = {outra})",
                {"pergunta": i, "valor": e.valor},
            )
        ]
        if i == 0 and e.campo == "criticidade":
            nova = "Média" if e.valor == "sim" else "Alta"
            opcoes.append(
                OpcaoDeCorrecao(
                    "criticidade",
                    "campo",
                    f"Corrigir criticidade para {nova}",
                    {"criticidade": nova},
                )
            )
        achadas.append(
            Divergencia(
                id=f"tri{i}",
                camada=-1,
                titulo=f"Triagem, pergunta {i + 1} × {e.campo}",
                descricao=(
                    f"A pergunta “{PERGUNTAS_DA_TRIAGEM[i]}” está como {disse}, mas {e.texto}."
                ),
                fontes=("Triagem", e.fonte),
                assinatura=f"{i}|{resposta}|{e.texto}",
                opcoes=tuple(opcoes),
            )
        )
    return achadas


def _criticidade_e_tolerancia(f: FatosDaFicha) -> Divergencia | None:
    faixa_c, faixa_t = f.faixa_da_criticidade, _faixa_da_tolerancia(f.horas_da_tolerancia)
    if faixa_c is None or faixa_t is None or faixa_c == faixa_t:
        return None
    if faixa_c == 1 and faixa_t == 2:
        return None
    return Divergencia(
        id="crit-tol",
        camada=0,
        titulo="Criticidade × tolerância à parada",
        descricao=(
            f"Criticidade {f.criticidade} significa {_O_QUE_A_FAIXA_DIZ[faixa_c]}, "
            f"mas a tolerância à parada é {f.tolerancia}."
        ),
        fontes=(_fonte_da_criticidade(f), f.tolerancia_origem or "Ficha"),
        assinatura=f"{f.criticidade}|{f.tolerancia}",
        opcoes=(
            OpcaoDeCorrecao(
                "criticidade",
                "campo",
                f"Ajustar criticidade para {_CRITICIDADE_DA_FAIXA[faixa_t]}",
                {"criticidade": _CRITICIDADE_DA_FAIXA[faixa_t]},
            ),
            OpcaoDeCorrecao(
                "tolerancia",
                "campo",
                f"Ajustar tolerância para {_TOLERANCIA_DA_FAIXA[faixa_c]}",
                {"tolerancia": _TOLERANCIA_DA_FAIXA[faixa_c]},
            ),
        ),
    )


def _gestao_e_quem_sustenta(f: FatosDaFicha) -> Divergencia | None:
    if not f.gestao or not f.gestao_confirmada or not f.o2:
        return None
    if f.o2 not in _O2_QUE_DIVERGE.get(f.gestao, ()):
        return None
    rotulo = f.rotulos_de_gestao.get(f.gestao, f.gestao)
    indicada = _GESTAO_QUE_O2_INDICA[f.o2]
    sugerido = _O2_SUGERIDO[f.gestao]
    return Divergencia(
        id="gest-o2",
        camada=2,
        titulo="Modelo de gestão × quem sustenta",
        descricao=f"O modelo de gestão é {rotulo}, mas quem dá suporte no dia a dia é {f.o2}.",
        fontes=("Camada 1", "Ficha"),
        assinatura=f"{f.gestao}|{f.o2}",
        opcoes=(
            OpcaoDeCorrecao(
                "o2",
                "resposta",
                f"Mudar quem sustenta para “{sugerido}”",
                {"pergunta_id": "o2", "valor": sugerido},
            ),
            OpcaoDeCorrecao(
                "gestao",
                "reclassificacao",
                f"Mudar o modelo para “{f.rotulos_de_gestao.get(indicada, indicada)}”",
                {"modelo_gestao": indicada},
            ),
        ),
    )


def _da_varredura(c: ConflitoDaVarredura) -> Divergencia | None:
    """"Manter a ficha" é a resolução com justificativa (§8.5); a opção aqui é usar a sugestão."""
    if not c.na_ficha.strip() or normalizar(c.na_ficha) == normalizar(c.valor):
        return None
    if c.alvo == "hospedagem":
        sufixo, tipo = "hospedagem", "campo"
        patch: Mapping[str, object] = {"hospedagens": c.valor.split("|")}
    else:
        sufixo, tipo = c.alvo.removeprefix("resposta:"), "resposta"
        patch = {"pergunta_id": sufixo, "valor": c.valor}
    return Divergencia(
        id=f"varredura-{sufixo}",
        camada=c.camada,
        titulo=f"Varredura × ficha: {c.assunto}",
        descricao=texto_da_divergencia(c.fonte, c.em, c.valor, c.na_ficha),
        fontes=(f"Varredura {rotulo_da_fonte(c.fonte)}", "Ficha"),
        assinatura=assinatura(c.alvo, c.fonte, c.valor),
        opcoes=(OpcaoDeCorrecao("varredura", tipo, "Usar o valor da varredura", patch),),
    )


def _uso_e_situacao(f: FatosDaFicha) -> Divergencia | None:
    """Só medição recente (até 120 dias). As correções respeitam a P23 e a desativação (P61)."""
    m = f.uso
    if m is None or f.hoje is None or not recente_para_divergir(m.medido_em, f.hoje):
        return None
    rotulo = f.rotulos_de_situacao.get(f.situacao or "", f.situacao)
    if f.situacao == "em-uso" and m.sem_uso_90d:
        descricao = (
            f"A medição de {m.medido_em:%d/%m/%Y} indica que ele está sem uso há mais de 90 dias, "
            f"mas a situação é {rotulo}."
        )
        # Descontinuar é pela desativação, com motivo e substituto: não é opção daqui.
        em_transicao = _rotulo_de(f, "substituicao", "Em transição / descontinuação")
        opcoes = (
            OpcaoDeCorrecao(
                "substituicao",
                "campo",
                f"Mudar a situação para “{em_transicao}”",
                {"situacao": "substituicao"},
            ),
        )
    elif f.situacao == "desativado" and (m.acessos_30d or 0) > 0:
        descricao = (
            f"Ele está como {rotulo}, mas teve {m.acessos_30d} acessos nos últimos 30 dias."
        )
        opcoes = ()  # P23: o descontinuado não volta; resta manter com justificativa (P61).
    else:
        return None
    return Divergencia(
        id="uso-situacao",
        camada=3,
        titulo="Uso medido × situação",
        descricao=descricao,
        fontes=("Uso medido", "Camada 1"),
        assinatura=f"{f.situacao}|{m.medido_em.isoformat()}|{m.sem_uso_90d}|{m.acessos_30d}",
        opcoes=opcoes,
    )


def _rotulo_de(f: FatosDaFicha, codigo: str, padrao: str) -> str:
    return f.rotulos_de_situacao.get(codigo, padrao)


def divergencias(f: FatosDaFicha) -> list[Divergencia]:
    """`tol-q2` (§8.4) depende da carga e está suspensa enquanto ela não existir."""
    achadas = _da_triagem(f)
    for extra in (
        _criticidade_e_tolerancia(f),
        _gestao_e_quem_sustenta(f),
        _uso_e_situacao(f),
        *(_da_varredura(c) for c in f.varredura),
    ):
        if extra:
            achadas.append(extra)
    return achadas


def abertas(
    lista: Sequence[Divergencia], resolvidas: Collection[tuple[str, str]]
) -> list[Divergencia]:
    """A resolução vale para a assinatura: se os dados mudam, a divergência reabre."""
    return [d for d in lista if (d.id, d.assinatura) not in resolvidas]
