"""O grafo da coleta e a propagação do identificador confirmado (casamento prévio entre fontes).

Regra pura, sem banco. Os elos que os leitores acham na coleta (recurso da Azure e o seu grupo
e tag, a identidade gerenciada do recurso, o aplicativo e os schemas que ele usa, o pipeline e
o job) formam um grafo de chaves exatas. A partir de cada identificador que um ativo já tem
confirmado, o grafo diz, até dois saltos, os outros identificadores que as fontes ligam a ele:
cada um vira uma sugestão a confirmar, nunca um identificador gravado.

O que não propaga: a chave que liga mais de `LARGURA` schemas ou ativos; o identificador de
mais de um ativo; o nome de recurso com mais de um grupo, tag ou aplicativo (nome repetido ou
identidade gerenciada repetida, ou com o nome de outro aplicativo) ou cujos vizinhos são de
ativos diferentes; o schema no meio do caminho. A semente que alcança mais de `LARGURA` nós de
um tipo, com dono ou não, não sugere nenhum dele. O que já é de algum ativo não é sugerido nem
atravessado.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from uuid import UUID

from app.dominio.identificadores import normalizar
from app.dominio.leitor_de_varredura import Elo
from app.dominio.leitores.campos_da_linha import nome_comparavel

#: Os tipos de identificador técnico que o grafo liga e sugere.
TAG = "azure_tag_aplicacao"
GRUPO = "azure_grupo_de_recursos"
APP = "entra_app_id"
SCHEMA = "databricks_schema"
SUGERIVEIS = frozenset({TAG, GRUPO, APP, SCHEMA})
#: O catálogo do schema: não é ligado, mas o schema de um catálogo de outro ativo não se sugere.
CATALOGO = "databricks_catalogo"
#: Os nós que só existem na coleta: ligam identificadores, nunca são sugeridos.
RECURSO = "recurso_azure"
JOB = "job_databricks"
PIPELINE = "pipeline_databricks"
#: Quantos schemas ou ativos uma chave liga, no máximo, para propagar.
LARGURA = 5
#: Saltos a partir do identificador confirmado.
SALTOS = 2

#: Um nó: o tipo e o valor normalizado.
No = tuple[str, str]

_DESCRICAO = {
    RECURSO: "recurso “{}” da Azure",
    APP: "aplicativo “{}” do Entra ID",
    SCHEMA: "schema “{}” do Databricks",
    PIPELINE: "pipeline “{}” do Databricks",
    JOB: "job “{}” do Databricks",
    TAG: "tag de aplicação “{}”",
}
#: (o nó descrito, o nó de onde ele veio) → a relação, antes da descrição do de onde veio.
_RELACAO = {
    (APP, RECURSO): "identidade gerenciada do",
    (GRUPO, RECURSO): "grupo do",
    (TAG, RECURSO): "tag do",
    (SCHEMA, APP): "usado pelo",
    (APP, SCHEMA): "que usa o",
    (SCHEMA, PIPELINE): "lido ou escrito pelo",
    (PIPELINE, SCHEMA): "que lê ou escreve o",
    (PIPELINE, APP): "executado pelo",
    (JOB, APP): "executado pelo",
    (APP, PIPELINE): "que executa o",
    (APP, JOB): "que executa o",
    (TAG, JOB): "tag do",
    (JOB, TAG): "com a",
}


def frase_da_ligacao(tipo: str, anterior: str, rotulo_do_anterior: str) -> str:
    """Diz como um nó se liga ao anterior no caminho ("usado pelo aplicativo “Y” do Entra ID").

    Args:
        tipo: o tipo do nó descrito; `anterior`, o do nó de onde o caminho veio.
        rotulo_do_anterior: o nome de sistema (ou id) do nó anterior.
    """
    return f"{_RELACAO[(tipo, anterior)]} {_DESCRICAO[anterior].format(rotulo_do_anterior)}"


def no_do_valor(tipo: str, valor: str) -> No:
    """Dá o nó de uma chave: recurso pelo nome comparável, o resto sem caixa (normalizar, nó)."""
    return (tipo, nome_comparavel(valor) if tipo == RECURSO else normalizar(valor))


def _nome_do_app(tipo: str, nome: str | None) -> str | None:
    """O nome em que o aplicativo é homônimo de um recurso (`_propaga`); nulo se não é app."""
    return nome_comparavel(nome) if tipo == APP and nome else None


# -- a vizinhança dos confirmados (a poda da guarda lê só ela) --------------------------------

#: Separa o tipo do valor na chave em texto (técnica ou nó); o tipo nunca o contém. O SQL dos
#: dados guardados usa o mesmo.
SEPARADOR_DA_CHAVE = ":"
#: O tipo, nos nós de um elo, do nome que ele dá a um aplicativo: o recurso confere os homônimos.
NOME_DE_APP = "nome_de_app"


def chave_do_no(no: No) -> str:
    """O nó em texto, `tipo:valor` (vizinhança, índice)."""
    return f"{no[0]}{SEPARADOR_DA_CHAVE}{no[1]}"


def _tipo_da_chave(chave: str) -> str:
    return chave.split(SEPARADOR_DA_CHAVE, 1)[0]


def nos_do_elo(elo: Elo) -> list[str]:
    """As chaves dos nós que o elo toca e do nome de aplicativo que ele dá (vizinhança, índice).

    Na forma em que o grafo compara (`no_do_valor`): quem procura os elos ao redor de um nó os
    acha por ela.
    """
    nos = {
        chave_do_no(no_do_valor(elo.tipo_de, elo.valor_de)),
        chave_do_no(no_do_valor(elo.tipo_para, elo.valor_para)),
    }
    nome = _nome_do_app(elo.tipo_para, elo.nome_do_para)
    if nome is not None:
        nos.add(chave_do_no((NOME_DE_APP, nome)))
    return sorted(nos)


def vizinhos_que_propagam(perto: set[str], confirmados: set[str]) -> set[str]:
    """Os nós ao lado das sementes cujos elos a propagação também lê (segundo salto).

    `perto` são os nós dos elos que tocam um confirmado. O schema do meio não leva adiante
    (`_da_semente`), e o nome de aplicativo não é nó. Vale para `SALTOS` = 2: com mais saltos,
    a vizinhança lida precisa de outra volta.
    """
    return {
        n for n in perto - confirmados if _tipo_da_chave(n) not in (SCHEMA, NOME_DE_APP)
    }


def homonimos_a_conferir(perto: set[str]) -> set[str]:
    """Os nomes de aplicativo que o recurso ao lado de uma semente confere em toda a área."""
    prefixo = f"{RECURSO}{SEPARADOR_DA_CHAVE}"
    return {
        chave_do_no((NOME_DE_APP, n.removeprefix(prefixo)))
        for n in perto
        if n.startswith(prefixo)
    }


@dataclass(frozen=True)
class LigacaoSugerida:
    """Um identificador que a coleta liga a um já confirmado do ativo (sugestão, caminho, elo).

    Args:
        valor: como veio no arquivo; vira o identificador ao confirmar.
        nome_na_varredura: o nome de sistema do nó (o do aplicativo, quando a coleta o traz).
        ligacao: o caminho em palavras, até o que já é do ativo.
        fonte: a varredura que mostrou o último elo; `coletado_em`, a data dela.
    """

    ativo_id: UUID
    tipo: str
    valor: str
    nome_na_varredura: str
    ligacao: str
    fonte: str
    coletado_em: date


class GrafoDaColeta:
    """Os elos de uma importação (grafo, arestas, ligações entre fontes), sem ativo."""

    def __init__(self) -> None:
        self._vizinhos: dict[No, dict[No, tuple[str, date]]] = defaultdict(dict)
        self._valor: dict[No, str] = {}
        self._rotulo: dict[No, str] = {}
        self._apps_do_nome: dict[str, set[No]] = defaultdict(set)

    def ligar(self, elo: Elo, fonte: str, coletado_em: date) -> None:
        """Acrescenta o elo, nos dois sentidos (ligar, aresta); o mesmo elo fica com a mais nova.

        O elo de um nó a ele mesmo só dá o nome do nó (`Elo.do_nome`).

        Args:
            fonte: a plataforma do arquivo que trouxe o elo; `coletado_em`, a data da coleta.
        """
        de = self._guardar(elo.tipo_de, elo.valor_de, None)
        para = self._guardar(elo.tipo_para, elo.valor_para, elo.nome_do_para)
        if de == para:
            return
        for x, y in ((de, para), (para, de)):
            antes = self._vizinhos[x].get(y)
            if antes is None or antes[1] < coletado_em:
                self._vizinhos[x][y] = (fonte, coletado_em)

    def _guardar(self, tipo: str, valor: str, nome: str | None) -> No:
        no = no_do_valor(tipo, valor)
        self._valor.setdefault(no, valor.strip())
        if nome:
            self._rotulo.setdefault(no, nome.strip())
        do_app = _nome_do_app(tipo, nome)
        if do_app is not None:
            self._apps_do_nome[do_app].add(no)
        return no

    def nos_sugeriveis(self) -> set[No]:
        """Os nós que são identificador técnico (os que podem ter dono entre os ativos)."""
        return {no for no in self._vizinhos if no[0] in SUGERIVEIS}

    def _rotulo_de(self, no: No) -> str:
        return self._rotulo.get(no) or self._valor[no]

    def _propaga(self, no: No, donos: Mapping[No, frozenset[UUID]]) -> bool:
        """Diz se o nó leva adiante (largura, ambiguidade): ver o docstring do módulo."""
        vizinhos = self._vizinhos.get(no, {})
        if len(donos.get(no, ())) > 1:
            return False
        if sum(v[0] == SCHEMA for v in vizinhos) > LARGURA:
            return False
        dos_vizinhos: set[UUID] = set().union(*(donos.get(v, ()) for v in vizinhos))
        if len(dos_vizinhos) > LARGURA:
            return False
        if no[0] == RECURSO:
            repetido = any(n > 1 for n in Counter(v[0] for v in vizinhos).values())
            homonimos = len(self._apps_do_nome.get(no[1], ())) > 1
            return not (repetido or homonimos) and len(dos_vizinhos) <= 1
        return True

    def _sugestao(self, ativo_id: UUID, caminho: tuple[No, ...]) -> LigacaoSugerida:
        """A sugestão do primeiro nó do caminho (sugerido, anterior, semente)."""
        sugerido, anterior = caminho[0], caminho[1]
        partes = [frase_da_ligacao(sugerido[0], anterior[0], self._rotulo_de(anterior))]
        # O recurso ao lado da semente já é do ativo; outro nó do meio diz de onde veio.
        if len(caminho) > 2 and anterior[0] != RECURSO:
            semente = caminho[2]
            partes.append(frase_da_ligacao(anterior[0], semente[0], self._rotulo_de(semente)))
        fonte, coletado_em = self._vizinhos[anterior][sugerido]
        return LigacaoSugerida(
            ativo_id=ativo_id,
            tipo=sugerido[0],
            valor=self._valor[sugerido],
            nome_na_varredura=self._rotulo_de(sugerido),
            ligacao=", ".join(partes),
            fonte=fonte,
            coletado_em=coletado_em,
        )

    def _da_semente(
        self, semente: No, donos: Mapping[No, frozenset[UUID]]
    ) -> dict[No, tuple[No, ...]]:
        """Caminha da semente até `SALTOS` (alcançar, percorrer): o caminho de cada sugerível.

        O tipo que a semente alcança mais de `LARGURA` vezes, contando o que já tem dono, não
        entra.
        """
        caminho: dict[No, tuple[No, ...]] = {semente: (semente,)}
        fronteira = [semente]
        for _ in range(SALTOS):
            proxima: list[No] = []
            for no in fronteira:
                if (no != semente and no[0] == SCHEMA) or not self._propaga(no, donos):
                    continue
                for vizinho in sorted(self._vizinhos.get(no, {})):
                    if vizinho in caminho:
                        continue
                    caminho[vizinho] = (vizinho, *caminho[no])
                    if not donos.get(vizinho):
                        proxima.append(vizinho)
            fronteira = proxima
        alcance = Counter(no[0] for no in caminho if no != semente)
        return {
            no: c
            for no, c in caminho.items()
            if no[0] in SUGERIVEIS and not donos.get(no) and alcance[no[0]] <= LARGURA
        }

    def sugestoes_do_ativo(
        self, ativo_id: UUID, sementes: Iterable[No], donos: Mapping[No, frozenset[UUID]]
    ) -> list[LigacaoSugerida]:
        """Sugere a um ativo o que as fontes ligam aos confirmados dele (propagar, sementes).

        Cada semente caminha sozinha; o nó alcançado por mais de uma fica com o caminho mais
        curto. O schema do meio do caminho não leva adiante: o schema que dois aplicativos
        leem não liga um ao outro.
        """
        melhor: dict[No, tuple[No, ...]] = {}
        for semente in sorted(sementes):
            for no, c in self._da_semente(semente, donos).items():
                if no not in melhor or len(c) < len(melhor[no]):
                    melhor[no] = c
        return [self._sugestao(ativo_id, melhor[no]) for no in sorted(melhor)]

def propagar(
    grafo: GrafoDaColeta, donos: Mapping[No, frozenset[UUID]], recebem: Iterable[UUID]
) -> list[LigacaoSugerida]:
    """Sugere os identificadores que as fontes ligam (propagar, casamento prévio, ligação).

    Args:
        donos: nó → os ativos que o têm como identificador confirmado (todos, ativos ou não).
        recebem: os ativos que podem receber sugestão (o desativado não recebe).
    Returns:
        Uma por (ativo, nó), pelo caminho mais curto; na ordem dos ativos e dos nós.
    """
    sementes: dict[UUID, set[No]] = defaultdict(set)
    for no, ativos in donos.items():
        for ativo_id in ativos:
            sementes[ativo_id].add(no)
    saida: list[LigacaoSugerida] = []
    for ativo_id in sorted(set(recebem) & sementes.keys(), key=str):
        saida += grafo.sugestoes_do_ativo(ativo_id, sementes[ativo_id], donos)
    return saida
