"""Importar a varredura bruta: criar, receber as partes, ler em fluxo, consultar e aplicar.

Os arquivos da coleta sobem como vieram, em partes de 8 MiB. Cada parte é lida na hora (o
arquivo nunca é juntado nem guardado): as linhas vão para o leitor do tipo
(`leitor_de_varredura.LEITORES`), cada ponta é casada com um ativo (`fabricar_casador`) e só o
que casou fica na área do resultado até aplicar ou por 24 h; os elos do grafo da coleta (nomes
de sistema, sem ativo) também ficam, para a aplicação propagar os identificadores confirmados.
O achado que só casa se uma sugestão de identificador for confirmada vai para a guarda
(`GuardaPendente`, `dados_da_sugestao`), para entrar ao confirmar sem um novo envio.
Aplicar é um clique: cada grupo do resultado vai para o seu aplicador (`APLICADORES`).
"""

from __future__ import annotations

import csv
import io
import json
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping
from datetime import UTC, date, datetime
from typing import NamedTuple
from uuid import UUID

from sqlalchemy import TextClause, delete, exists, func, select, text, true
from sqlalchemy.orm import Session, defer

from app.banco.tabelas_ativos import (
    ArquivoDaImportacao,
    DadoDaSugestao,
    ImportacaoDaVarredura,
    ResultadoDaImportacao,
)
from app.casos_de_uso import importar_pela_tela as tela
from app.casos_de_uso.aplicadores_da_varredura import (
    APLICADORES,
    Resultado,
    somar_no_lote,
)
from app.casos_de_uso.aplicar_coleta_databricks import travar_a_plataforma
from app.casos_de_uso.casar_com_ativos import (
    GRUPO_DA_SUGESTAO,
    CasadorDaImportacao,
    donos_confirmados,
    ligacoes_possiveis,
)
from app.casos_de_uso.casar_pela_coleta import (
    GRUPOS_DO_INDICE,
    CasadorPelaColeta,
    nome_no_indice,
)
from app.casos_de_uso.dados_da_sugestao import (
    GRUPOS_QUE_ENTRAM,
    INDICE,
    PENDENTE,
    assinatura_do_dado,
    guardar_ao_aplicar,
    podar_a_guarda,
    podar_dados_guardados,
    vencer_dados_guardados,
)
from app.casos_de_uso.entrar_dados_guardados import (
    LEVADOS_AO_APLICAR,
    entrar_dados_guardados,
    registrar_nos_que_receberam,
)
from app.dominio import arquivo_bruto as regra
from app.dominio import grafo_da_coleta as grafo
from app.dominio import leitor_de_varredura as leitura
from app.dominio.arquivo_bruto import (
    AGUARDANDO,
    FALHOU,
    LIDO,
    NAO_USADO,
    RECEBENDO,
    RECUSADO,
    REPETIDO,
)
from app.dominio.arquivo_da_varredura import VALIDADE_DA_SIMULACAO, nome_limpo
from app.dominio.casamento_da_varredura import chave_em_texto
from app.dominio.erros import Conflito, Falta, NaoAutorizado, NaoEncontrado, RegraViolada
from app.dominio.identidade import UsuarioAtual
from app.dominio.leitor_de_varredura import Achado, Casador, Contagem, Elo, Valor
from app.dominio.leitores import databricks, illumio
from app.dominio.leitores.azure import LEITORES_DA_AZURE
from app.dominio.leitores.entra import LEITORES_DO_ENTRA
from app.esquemas.importacao_bruta import (
    AplicadoAntes,
    ArquivoEntrada,
    ArquivoSaida,
    ImportacaoBrutaEntrada,
    ImportacaoBrutaSaida,
    ParteSaida,
)
from app.esquemas.importacao_da_varredura import ResumoDaRodada, ResumoDoArquivo

#: O tipo da importação bruta no histórico.
BRUTA = "bruta"

NENHUM_PARA_ENVIAR = (
    "Nenhum arquivo desta seleção é lido pelo portal. Escolha a pasta da coleta do Databricks, "
    "da Azure ou do Entra, ou o TrafficData do Illumio."
)
ARQUIVO_MUDOU = (
    "O arquivo mudou durante o envio: as partes não formam o arquivo que a tela leu. Escolha o "
    "arquivo de novo e comece outra importação."
)
PAROU = "O envio parou por mais de 24 horas. Comece outra importação."
OUTRO_FALHOU = "A importação parou porque outro arquivo falhou."
SO_QUEM_CRIOU = "Só quem começou a importação envia as partes dela."


# -- o encaixe dos leitores e do casador -----------------------------------------------------------


#: No resumo da aplicação, o guardado que entrou porque a chave virou identificador confirmado
#: entre a simulação e a aplicação (`entraram`, `nao_entraram`).
DADOS_GUARDADOS = "dados_guardados"
#: Linhas da área do resultado lidas por vez ao aplicar.
LOTE_DA_APLICACAO = 2000
#: Importações paradas fechadas por vez na limpeza.
PARADAS_POR_VEZ = 20

#: tipo → leitor: cada etapa registra os seus aqui; o aplicador dos grupos deles fica em
#: `aplicadores_da_varredura`.
leitura.LEITORES.update({x.tipo: x for x in databricks.LEITORES_DO_DATABRICKS})
leitura.LEITORES.update(LEITORES_DA_AZURE | LEITORES_DO_ENTRA)
leitura.LEITORES[illumio.TIPO] = illumio.LeitorDoIllumio()


class _ChaveDaArea(NamedTuple):
    """O que soma na área do resultado: o mesmo achado para o mesmo ativo (chave do lote)."""

    ativo_id: UUID | None
    grupo: str
    chave: str
    outro_ativo_id: UUID | None
    fonte: str


class _ChaveDaGuarda(NamedTuple):
    """O que soma na guarda: o achado com os identificadores de cada ponta pendente."""

    ativo_id: UUID | None
    grupo: str
    chave: str
    outro_ativo_id: UUID | None
    fonte: str
    chaves_da_ponta: tuple[str, ...]
    chaves_da_outra: tuple[str, ...]


class _ChaveDoIndice(NamedTuple):
    """O recurso ou aplicativo que só casa por sugestão, pelo nome (índice, chave, entrada).

    Os campos de ativo e da outra ponta ficam vazios: a linha tem a forma da guarda.
    """

    grupo: str
    chave: str
    fonte: str
    chaves_da_ponta: tuple[str, ...]
    ativo_id: None = None
    outro_ativo_id: None = None
    chaves_da_outra: tuple[str, ...] = ()


def _papel(k: _ChaveDaGuarda | _ChaveDoIndice) -> str:
    return INDICE if isinstance(k, _ChaveDoIndice) else PENDENTE


def _assinatura(k: _ChaveDaGuarda | _ChaveDoIndice) -> str:
    return assinatura_do_dado(_papel(k), *k)


class _LoteDaImportacao:
    """O lote em memória de uma parte da importação (somar por chave, gravar de uma vez).

    A mesma chave soma os números e fica com o maior texto, no lote e no banco (`_GRAVAR` de
    quem herda, com o `on conflict` de `_somar_contagens`).
    """

    def __init__(self, sessao: Session, importacao_id: UUID) -> None:
        self._sessao = sessao
        self._importacao_id = importacao_id
        self._lote: dict[_ChaveDaArea | _ChaveDaGuarda | _ChaveDoIndice, dict] = {}

    def _juntar(
        self,
        k: _ChaveDaArea | _ChaveDaGuarda | _ChaveDoIndice,
        dados: Mapping[str, Valor],
        coletado_em: date,
    ) -> None:
        somar_no_lote(self._lote, k, dados, coletado_em)

    def _linha(self, k: _ChaveDaArea | _ChaveDaGuarda | _ChaveDoIndice, v: dict) -> dict:
        return {
            "ativo_id": str(k.ativo_id) if k.ativo_id else None,
            "grupo": k.grupo,
            "chave": k.chave,
            "outro_ativo_id": str(k.outro_ativo_id) if k.outro_ativo_id else None,
            "fonte": k.fonte,
            "coletado_em": v["coletado_em"].isoformat(),
            "contagens": v["dados"],
        }

    def _sql_de_gravar(self) -> TextClause:
        raise NotImplementedError

    def gravar(self) -> None:
        """Grava o lote (salvar, persistir), somando com o que outra parte gravou."""
        if not self._lote:
            return
        lote = [self._linha(k, v) for k, v in self._lote.items()]
        self._sessao.execute(
            self._sql_de_gravar(), {"iid": self._importacao_id, "lote": json.dumps(lote)}
        )
        self._lote.clear()


class AreaDoResultado(_LoteDaImportacao):
    """A área do resultado já casado de uma importação (somar por chave, gravar por lote).

    Junta na memória o que uma parte rendeu e grava de uma vez: a mesma chave soma os números
    e fica com o maior texto, no lote e no banco.
    """

    def somar(
        self,
        ativo_id: UUID | None,
        grupo: str,
        chave: str,
        dados: Mapping[str, Valor],
        *,
        fonte: str,
        coletado_em: date,
        outro_ativo_id: UUID | None = None,
    ) -> None:
        """Soma um achado casado na área (resultado, contagem, ligação).

        Args:
            ativo_id: o ativo casado; nulo só no elo do grafo da coleta.
            grupo: quem aplica (chave de `APLICADORES`).
            chave: o que o ativo recebe dentro do grupo.
            dados: números somam; texto fica o maior.
            outro_ativo_id: a outra ponta, numa ligação.
        """
        self._juntar(
            _ChaveDaArea(ativo_id, grupo, chave, outro_ativo_id, fonte), dados, coletado_em
        )

    def _linha(self, k: _ChaveDaArea, v: dict) -> dict:
        # O elo leva os nós que toca: a poda acha a vizinhança dos confirmados pelo índice. O
        # que não se lê como elo fica sem nó nenhum, e o grafo também o ignora.
        nos = None
        if k.grupo == leitura.GRUPO_DO_GRAFO:
            elo = Elo.da_chave(k.chave)
            nos = grafo.nos_do_elo(elo) if elo else []
        return {**super()._linha(k, v), "nos": nos}

    def _sql_de_gravar(self) -> TextClause:
        return _SOMAR


def _somar_contagens(tabela: str) -> str:
    """O SQL do `on conflict` que junta as contagens gravadas e as novas (somar, maior texto).

    Número soma; texto fica o maior. O `coalesce` cobre os dois lados vazios. O `sum` só vê os
    números: o Postgres calcula o agregado mesmo no ramo do texto (data na mesma chave em duas
    partes ou dois arquivos).
    """
    return f"""
      coletado_em = greatest({tabela}.coletado_em, excluded.coletado_em),
      contagens = coalesce((
        select jsonb_object_agg(k, v) from (
          select k, case
            when bool_and(jsonb_typeof(v) = 'number') then to_jsonb(sum(
              case when jsonb_typeof(v) = 'number' then (v #>> '{{}}')::numeric end))
            else to_jsonb(max(v #>> '{{}}')) end as v
          from (select * from jsonb_each({tabela}.contagens)
                union all select * from jsonb_each(excluded.contagens)) as y(k, v)
          group by k
        ) as z
      ), '{{}}'::jsonb)
    """


_SOMAR = text(
    """
    insert into resultado_da_importacao
      (importacao_id, ativo_id, grupo, chave, outro_ativo_id, fonte, coletado_em, contagens, nos)
    select :iid, x.ativo_id, x.grupo, x.chave, x.outro_ativo_id, x.fonte, x.coletado_em,
           x.contagens, x.nos
    from jsonb_to_recordset(cast(:lote as jsonb)) as x(
      ativo_id uuid, grupo text, chave text, outro_ativo_id uuid, fonte text,
      coletado_em date, contagens jsonb, nos text[])
    on conflict on constraint resultado_da_importacao_unico do update set
      -- O elo gravado antes da 0069 ganha os nós quando a mesma chave volta.
      nos = coalesce(resultado_da_importacao.nos, excluded.nos),
    """
    + _somar_contagens("resultado_da_importacao")
)

#: Linhas pendentes guardadas por importação, no máximo (o mesmo teto do índice da coleta).
MAIOR_GUARDA = 200_000
#: O motivo, no relatório, do achado pendente que passou do teto e não ficou guardado.
ALEM_DO_LIMITE = leitura.ignorada("dados de sugestão além do limite").nome


class GuardaPendente(_LoteDaImportacao):
    """A guarda do achado que espera a sugestão de identificador (envio único, ponta pendente).

    Como a área, soma por chave e grava por lote; a ponta pendente vai como a lista dos seus
    identificadores, nunca como ativo. Até `MAIOR_GUARDA` linhas por importação. Ao chegar no
    teto, a guarda apaga o achado que não pode virar sugestão com o que a importação já leu
    (`_podar`); se ainda assim não couber, o achado não fica guardado (volta a precisar de um
    novo envio) e a importação segue. O achado de uma chave já guardada nesta parte sempre soma.

    Args:
        area: a área da mesma parte, de onde vêm o nome parecido e os elos do grafo.
    """

    def __init__(self, sessao: Session, importacao_id: UUID, area: AreaDoResultado) -> None:
        super().__init__(sessao, importacao_id)
        self._area = area
        self._ja_guardadas: int | None = None
        self._gravadas: set[_ChaveDaGuarda] = set()
        # Chaves novas desde a última poda desta parte; nulo enquanto ela não podou.
        self._novas: int | None = None

    def guardar(
        self,
        achado: Achado,
        casamentos: list[leitura.Casamento],
        *,
        fonte: str,
        coletado_em: date,
    ) -> bool:
        """Guarda o achado com a ponta pendente (sugestão, envio único, esperar a decisão).

        Args:
            casamentos: o de cada ponta, na ordem do achado (ponta, outra ponta).
        Returns:
            False quando o teto da importação já foi alcançado e nada foi guardado.
        """
        ponta, *outra = casamentos
        k = _ChaveDaGuarda(
            ativo_id=None if ponta.pendente else ponta.ativo_id,
            grupo=achado.grupo,
            chave=achado.chave,
            outro_ativo_id=None if not outra or outra[0].pendente else outra[0].ativo_id,
            fonte=fonte,
            chaves_da_ponta=ponta.pendente,
            chaves_da_outra=outra[0].pendente if outra else (),
        )
        return self._somar_no_teto(k, achado.dados, coletado_em)

    def indexar(
        self, grupo: str, nome: str, pendente: tuple[str, ...], *, fonte: str, coletado_em: date
    ) -> bool:
        """Guarda o recurso ou aplicativo que só casa por sugestão (indexar, índice, nome).

        Conta no mesmo teto que os achados, mas a poda não o tira: sem ele, um nome de recursos
        distintos pareceria de um só. A ligação, o uso e o login que o citam pelo nome ficam
        pendentes com os identificadores dele.

        Returns:
            False quando o teto da importação já foi alcançado e nada foi guardado.
        """
        return self._somar_no_teto(_ChaveDoIndice(grupo, nome, fonte, pendente), {}, coletado_em)

    def _somar_no_teto(
        self, k: _ChaveDaGuarda | _ChaveDoIndice, dados: Mapping[str, Valor], coletado_em: date
    ) -> bool:
        nova = k not in self._lote and k not in self._gravadas
        if nova and self._cheia():
            return False
        self._juntar(k, dados, coletado_em)
        if nova and self._novas is not None:
            self._novas += 1
        return True

    def _contar(self) -> int:
        return self._sessao.scalar(
            select(func.count()).where(DadoDaSugestao.importacao_id == self._importacao_id)
        ) or 0

    def _cheia(self) -> bool:
        """Diz se a guarda chegou ao teto, depois de podar o que não vira sugestão."""
        if self._ja_guardadas is None:
            self._ja_guardadas = self._contar()
        if self._ja_guardadas + len(self._lote) < MAIOR_GUARDA:
            return False
        if self._novas is None or self._novas >= max(1, MAIOR_GUARDA // 10):
            self._podar()
        return self._ja_guardadas + len(self._lote) >= MAIOR_GUARDA

    def _podar(self) -> None:
        """Apaga da guarda o achado que não pode virar sugestão com o que já foi lido (poda).

        Candidatas são as chaves do nome parecido e as que o grafo da coleta alcança a partir dos
        identificadores confirmados agora. Depois de uma poda, a próxima da parte espera um
        décimo do teto em chaves novas: só elas podem ter virado lixo, e podar a cada linha
        recusada só custaria.
        """
        self._area.gravar()
        self.gravar()
        podar_a_guarda(
            self._sessao, self._importacao_id, _candidatas(self._sessao, self._importacao_id)
        )
        self._ja_guardadas = self._contar()
        self._novas = 0
        # A chave apagada volta a passar pelo teto.
        por_assinatura = {_assinatura(k): k for k in self._gravadas}
        ficaram = self._sessao.scalars(
            _AINDA_GUARDADAS, {"iid": self._importacao_id, "lista": list(por_assinatura)}
        )
        self._gravadas = {por_assinatura[a] for a in ficaram}

    def gravar(self) -> None:
        """Grava o lote (salvar, persistir) e lembra as chaves, que seguem somando no teto."""
        self._gravadas.update(self._lote)
        super().gravar()

    def _linha(self, k: _ChaveDaGuarda | _ChaveDoIndice, v: dict) -> dict:
        linha = super()._linha(k, v)
        linha.update(
            papel=_papel(k),
            chaves_da_ponta=list(k.chaves_da_ponta),
            chaves_da_outra=list(k.chaves_da_outra),
            assinatura=_assinatura(k),
        )
        return linha

    def _sql_de_gravar(self) -> TextClause:
        return _GUARDAR


_AINDA_GUARDADAS = text(
    """
    select assinatura from dado_da_sugestao
    where importacao_id = :iid and assinatura = any(cast(:lista as text[]))
    """
)


def _candidatas(sessao: Session, iid: UUID) -> set[str]:
    """As chaves que a importação pode sugerir com o que já leu (nome parecido, grafo, poda).

    O nome parecido já está na área; o grafo propaga a partir dos identificadores confirmados
    agora, como a aplicação faz. O elo que só chega num arquivo lido depois não conta. Do grafo
    só se lê a vizinhança dos confirmados (`_elos_ao_redor`): a poda roda a cada parte, e o grafo
    inteiro cresce com o arquivo.
    """
    parecidas = {
        chave_em_texto(*r.chave.split(":", 1))
        for r in _resultados(sessao, iid, GRUPO_DA_SUGESTAO)
        if ":" in r.chave
    }
    # Os donos lidos uma vez só: a vizinhança e a propagação veem os mesmos confirmados.
    donos = donos_confirmados(sessao)
    confirmados = {grafo.chave_do_no((d.tipo, d.valor_normalizado)) for d in donos}
    elos: Iterable[Resultado] | None = _elos_ao_redor(sessao, iid, confirmados)
    if elos is None:
        elos = _resultados(sessao, iid, leitura.GRUPO_DO_GRAFO)
    ligadas = {
        chave_em_texto(s.tipo, s.valor) for s in ligacoes_possiveis(sessao, elos, donos)
    }
    return parecidas | ligadas


def _elos_ao_redor(sessao: Session, iid: UUID, confirmados: set[str]) -> list[Resultado] | None:
    """Os elos da área a até dois saltos de um identificador confirmado (vizinhança, poda).

    A propagação só olha, de cada semente, os vizinhos dela e os vizinhos deles, e o recurso
    confere os aplicativos de mesmo nome: o resultado sobre estes elos é o do grafo inteiro. O elo
    a mais (o do aplicativo homônimo) não muda os vizinhos de nenhum nó que a propagação abre.

    Args:
        confirmados: os nós (`chave_do_no`) dos identificadores confirmados.
    Returns:
        Os elos, na ordem da área; nulo quando a importação tem elo sem nós (gravado antes da
        0069), e então só o grafo inteiro dá a resposta certa.
    """
    t = ResultadoDaImportacao
    do_grafo = (t.importacao_id == iid, t.grupo == leitura.GRUPO_DO_GRAFO)
    if sessao.scalar(select(exists().where(*do_grafo, t.nos.is_(None)))):
        return None
    elos: dict[UUID, Resultado] = {}

    def ler(chaves: set[str]) -> set[str]:
        if not chaves:
            return set()
        consulta = select(t.id, *_COLUNAS_DO_RESULTADO, t.nos).where(
            *do_grafo, t.nos.overlap(sorted(chaves))
        )
        nos: set[str] = set()
        for linha in sessao.execute(consulta):
            elos[linha.id] = Resultado(*linha[1:-1])
            nos.update(linha.nos)
        return nos

    perto = ler(confirmados)
    ler(grafo.vizinhos_que_propagam(perto, confirmados))
    ler(grafo.homonimos_a_conferir(perto))
    return [elos[i] for i in sorted(elos)]


_GUARDAR = text(
    """
    insert into dado_da_sugestao
      (importacao_id, papel, ativo_id, outro_ativo_id, chaves_da_ponta, chaves_da_outra, grupo,
       chave, fonte, coletado_em, contagens, assinatura)
    select :iid, x.papel, x.ativo_id, x.outro_ativo_id, x.chaves_da_ponta, x.chaves_da_outra,
           x.grupo, x.chave, x.fonte, x.coletado_em, x.contagens, x.assinatura
    from jsonb_to_recordset(cast(:lote as jsonb)) as x(
      papel text, ativo_id uuid, outro_ativo_id uuid, chaves_da_ponta text[],
      chaves_da_outra text[], grupo text, chave text, fonte text, coletado_em date,
      contagens jsonb, assinatura text)
    on conflict on constraint dado_da_sugestao_unico do update set
    """
    + _somar_contagens("dado_da_sugestao")
)


def fabricar_casador(
    sessao: Session,
    area: AreaDoResultado,
    arquivo: ArquivoDaImportacao,
) -> Casador:
    """Dá o casador de uma parte (casamento com ativo, identificador, nome parecido).

    Primeiro o nome que já casou na mesma importação (recurso da Azure, aplicativo do Entra
    ID), ou que só casa por sugestão, no índice da guarda; depois o identificador técnico e o
    nome parecido, que guarda a sugestão na `area`.
    """
    interno = CasadorDaImportacao(
        sessao, area, fonte=arquivo.fonte, coletado_em=arquivo.coletado_em
    )
    return CasadorPelaColeta(sessao, interno, arquivo.importacao_id)


# -- criar ------------------------------------------------------------------------------------


def _nome(nome: str) -> str:
    # O traço no começo é o único início de fórmula que o `nome_limpo` deixa passar.
    return nome_limpo(nome).lstrip("- ") or "arquivo.csv"


def _aplicados_antes(
    sessao: Session, shas: set[str], exceto: UUID | None = None
) -> dict[str, AplicadoAntes]:
    if not shas:
        return {}
    consulta = (
        select(
            ArquivoDaImportacao.sha256, ArquivoDaImportacao.nome, ImportacaoDaVarredura.aplicada_em
        )
        .join(ImportacaoDaVarredura, ImportacaoDaVarredura.id == ArquivoDaImportacao.importacao_id)
        .where(
            ArquivoDaImportacao.sha256.in_(shas),
            ArquivoDaImportacao.situacao == LIDO,
            ImportacaoDaVarredura.situacao == "aplicada",
            ImportacaoDaVarredura.id != exceto if exceto else true(),
        )
        .order_by(ImportacaoDaVarredura.aplicada_em)
    )
    return {s: AplicadoAntes(nome=n, aplicada_em=em) for s, n, em in sessao.execute(consulta)}


def _classificar(
    i: int, a: ArquivoEntrada, coletado_em: date | None, vistos: dict[str, str]
) -> dict:
    # Diz se o arquivo é enviado: recusado, não usado, repetido no pedido, ou aguardando.
    nome = _nome(a.nome)
    r = regra.reconhecer(a.nome, a.cabecalho)
    linha = dict(
        posicao=i + 1, nome=nome, tamanho=a.tamanho, sha256=a.sha256,
        partes=regra.numero_de_partes(a.tamanho), motivo=r.motivo,
        tipo=r.tipo.tipo if r.tipo else None, fonte=r.tipo.fonte if r.tipo else None,
    )
    if r.tipo is None:
        linha["situacao"] = RECUSADO
    elif not r.tipo.usado:
        linha["situacao"] = NAO_USADO
    elif a.sha256 in vistos:
        linha.update(situacao=REPETIDO, repetido_de=vistos[a.sha256])
    else:
        vistos[a.sha256] = nome
        linha.update(
            situacao=AGUARDANDO, coletado_em=a.coletado_em or coletado_em,
            separador=r.separador, colunas=regra.colunas_guardadas(r.colunas, r.tipo.tipo),
        )
    return linha


def _falta_de_data(campo: str, de: str, data: date | None, hoje: date) -> Falta | None:
    # A data da coleta não se inventa nem fica no futuro.
    if data is None:
        return Falta(campo, f"Diga a data da coleta{de}.")
    if data > hoje:
        return Falta(campo, f"A data da coleta{de} está no futuro.")
    return None


def _faltas_de_data(linhas: list[dict], da_importacao: date | None, hoje: date) -> list[Falta]:
    # A da importação vale para quem não traz a sua; no futuro, recusa mesmo sem uso.
    faltas = [_falta_de_data("coletado_em", "", da_importacao, hoje)] if da_importacao else []
    faltas += [
        _falta_de_data(f"arquivos.{i}.coletado_em", f" de {x['nome']}", x["coletado_em"], hoje)
        for i, x in enumerate(linhas)
        if x["situacao"] == AGUARDANDO
    ]
    return [f for f in faltas if f is not None]


def _nome_da_importacao(nomes: list[str]) -> str:
    # "X e mais N": o sufixo cabe nos 255 caracteres mesmo com o primeiro nome longo.
    if len(nomes) == 1:
        return nomes[0]
    sufixo = f" e mais {len(nomes) - 1}"
    return nomes[0][: 255 - len(sufixo)] + sufixo


def criar(
    sessao: Session, entrada: ImportacaoBrutaEntrada, usuario: UsuarioAtual
) -> ImportacaoBrutaSaida:
    """Cria a importação bruta e diz, de cada arquivo, se é enviado (reconhecer, classificar).

    O arquivo usado precisa de data de coleta (a dele ou a da importação): o portal não a
    inventa. Arquivo igual a outro do mesmo pedido é `repetido` e não se envia.

    Raises:
        RegraViolada: data da coleta faltando ou no futuro; nenhum arquivo a enviar.
    """
    agora = datetime.now(UTC)
    vencer(sessao, agora)
    vistos: dict[str, str] = {}
    linhas = [
        _classificar(i, a, entrada.coletado_em, vistos) for i, a in enumerate(entrada.arquivos)
    ]
    faltas = _faltas_de_data(linhas, entrada.coletado_em, agora.date())
    faltas += _coletas_misturadas(linhas)
    if faltas:
        raise RegraViolada.das_faltas(faltas)
    if not vistos:
        raise RegraViolada(
            NENHUM_PARA_ENVIAR,
            dados={"arquivos": [
                {k: x.get(k) for k in ("nome", "tipo", "fonte", "situacao", "motivo",
                                       "repetido_de")}
                for x in linhas
            ]},
        )

    usados = [x for x in linhas if x["situacao"] == AGUARDANDO]
    registro = ImportacaoDaVarredura(
        tipo=BRUTA,
        nome_do_arquivo=_nome_da_importacao([x["nome"] for x in usados]),
        sha256=regra.hash_do_arquivo([x["sha256"] for x in linhas]),
        tamanho=sum(x["tamanho"] for x in usados),
        linhas=0,
        situacao=RECEBENDO,
        resumo_da_simulacao=_resumo([]).model_dump(mode="json"),
        relatorio_da_simulacao=_relatorio(_resumo([])),
        simulada_por=usuario.id,
        simulada_em=agora,
    )
    sessao.add(registro)
    sessao.flush()
    for x in linhas:
        sessao.add(ArquivoDaImportacao(importacao_id=registro.id, **x))
    sessao.flush()
    return ler(sessao, registro.id)


#: As fontes cujos arquivos se cruzam na importação (ligações pelos recursos, logins pelos
#: aplicativos) e se somam por ativo: todos da mesma coleta, ou a soma juntaria dias diferentes.
_DE_UMA_COLETA = (regra.AZURE, regra.ENTRA)


def _coletas_misturadas(linhas: list[dict]) -> list[Falta]:
    """As faltas dos arquivos da Azure ou do Entra ID com data de coleta diferente da primeira."""
    primeira: dict[str, date] = {}
    faltas: list[Falta] = []
    for x in linhas:
        fonte, quando = x.get("fonte"), x.get("coletado_em")
        if x["situacao"] != AGUARDANDO or fonte not in _DE_UMA_COLETA or quando is None:
            continue
        if primeira.setdefault(fonte, quando) != quando:
            faltas.append(Falta(
                f"arquivos.{x['posicao'] - 1}.coletado_em",
                f"Os arquivos de {fonte} de uma importação são da mesma coleta: {x['nome']} "
                "tem outra data.",
            ))
    return faltas


# -- receber uma parte ------------------------------------------------------------------------


def receber_parte(
    sessao: Session,
    iid: UUID,
    aid: UUID,
    numero: int,
    conteudo: bytes,
    hash_informado: str | None,
    usuario: UsuarioAtual,
) -> ParteSaida:
    """Recebe uma parte de um arquivo e a lê na hora (envio em partes, retomada, fluxo).

    Defeito do conteúdo não é erro HTTP: o arquivo e a importação ficam `falhou`, gravados,
    e a resposta diz o motivo.

    Args:
        numero: o número da parte, de 1 em diante.
        hash_informado: o `X-Parte-Sha256` da tela.
    Raises:
        NaoEncontrado: importação ou arquivo inexistente, ou de outra importação.
        NaoAutorizado: a importação é de outra pessoa.
        RegraViolada, Conflito: os de `arquivo_bruto.conferir_parte`.
    """
    registro = sessao.get(ImportacaoDaVarredura, iid, with_for_update=True)
    if registro is None or registro.tipo != BRUTA:
        raise NaoEncontrado("Importação não encontrada.")
    if registro.simulada_por != usuario.id:
        raise NaoAutorizado(SO_QUEM_CRIOU, sobre_o_pedido=True)
    arquivo = sessao.get(ArquivoDaImportacao, aid, with_for_update=True)
    if arquivo is None or arquivo.importacao_id != registro.id:
        raise NaoEncontrado("Arquivo não encontrado.")
    agora = datetime.now(UTC)
    arquivos = _arquivos(sessao, registro.id)
    if registro.situacao == RECEBENDO and _parada(registro, arquivos, agora):
        _fechar(sessao, registro, arquivos, falha=PAROU)
        return _parte_saida(sessao, registro, arquivo)

    decisao = regra.conferir_parte(
        aceita=registro.situacao == RECEBENDO and arquivo.situacao in regra.RECEBE_PARTE,
        tamanho=arquivo.tamanho,
        recebidas=arquivo.hashes_das_partes,
        numero=numero,
        tamanho_do_corpo=len(conteudo),
        hash_do_corpo=regra.hash_da_parte(conteudo),
        hash_informado=hash_informado,
    )
    if decisao == regra.REPETIDA:
        return _parte_saida(sessao, registro, arquivo)
    _conferir_a_ordem(arquivo, arquivos, numero)

    arquivo.hashes_das_partes = [*arquivo.hashes_das_partes, hash_informado]
    arquivo.atualizado_em = agora
    try:
        _ler_parte(sessao, registro, arquivo, numero, conteudo)
    except regra.ArquivoComDefeito as defeito:
        arquivo.situacao, arquivo.motivo = FALHOU, str(defeito)
        _fechar(sessao, registro, arquivos, falha=OUTRO_FALHOU)
        return _parte_saida(sessao, registro, arquivo)
    if all(a.situacao != AGUARDANDO and a.situacao != RECEBENDO for a in arquivos):
        _fechar(sessao, registro, arquivos)
    return _parte_saida(sessao, registro, arquivo)


def _conferir_a_ordem(
    arquivo: ArquivoDaImportacao, arquivos: list[ArquivoDaImportacao], numero: int
) -> None:
    """O arquivo que casa pelo que outro da importação casou só é lido depois dele.

    As ligações da Azure acham as pontas pelos recursos casados, e os logins do Entra ID pelos
    aplicativos casados (`depois_de` do leitor). Arquivo de que ele depende e que não está na
    importação não segura nada: as pontas só não casam por ele.

    Raises:
        Conflito: um arquivo de que este depende ainda não foi lido inteiro.
    """
    leitor = leitura.LEITORES.get(arquivo.tipo or "")
    antes = getattr(leitor, "depois_de", frozenset())
    for a in arquivos:
        if a.tipo in antes and a.situacao in (AGUARDANDO, RECEBENDO):
            raise Conflito(
                f"Envie antes o arquivo {_nome(a.nome)}: este depende dele.",
                dados={"proxima_parte": numero},
            )


def _ler_parte(
    sessao: Session,
    registro: ImportacaoDaVarredura,
    arquivo: ArquivoDaImportacao,
    numero: int,
    conteudo: bytes,
) -> None:
    ultima = numero == arquivo.partes
    pedaco = regra.ler_pedaco(
        arquivo.resto, conteudo, separador=arquivo.separador,
        inicio=not arquivo.cabecalho_lido, ultima=ultima,
    )
    if ultima and regra.hash_do_arquivo(arquivo.hashes_das_partes) != arquivo.sha256:
        raise regra.ArquivoComDefeito(ARQUIVO_MUDOU)
    registros = iter(pedaco)
    if not arquivo.cabecalho_lido:
        primeiro = next(registros, None)
        if primeiro is not None:
            regra.conferir_cabecalho(primeiro, arquivo.colunas, arquivo.tipo)
            arquivo.cabecalho_lido = True
        elif ultima:
            raise regra.ArquivoComDefeito(regra.CABECALHO_DIFERENTE)

    area = AreaDoResultado(sessao, registro.id)
    guarda = GuardaPendente(sessao, registro.id, area)
    contas = Counter(arquivo.contagens or leitura.contagens_vazias())
    casador = fabricar_casador(sessao, area, arquivo)
    arquivo.linhas += _ler_registros(registros, arquivo, casador, (area, guarda), contas)
    area.gravar()
    guarda.gravar()
    arquivo.contagens = dict(contas)
    arquivo.resto = pedaco.resto
    arquivo.situacao = LIDO if ultima else RECEBENDO


def _ler_registros(
    registros: Iterator[list[str]],
    arquivo: ArquivoDaImportacao,
    casador: Casador,
    destinos: tuple[AreaDoResultado, GuardaPendente],
    contas: Counter[str],
) -> int:
    colunas = arquivo.colunas
    leitor = leitura.LEITORES.get(arquivo.tipo or "")
    lidos = 0
    for registro in registros:
        lidos += 1
        if len(registro) != len(colunas):
            contas[leitura.REJEITADAS] += 1
            continue
        if leitor is None:
            continue
        for item in leitor.ler(dict(zip(colunas, registro, strict=True))):
            if isinstance(item, Contagem):
                contas[item.nome] += item.quantas
            elif isinstance(item, Elo):
                _somar_elo(item, arquivo, destinos[0])
            else:
                _somar_achado(item, arquivo, casador, destinos, contas)
    return lidos


def _somar_elo(elo: Elo, arquivo: ArquivoDaImportacao, area: AreaDoResultado) -> None:
    # O elo não é de ativo nenhum e não entra nas contagens: só a chave conferida é guardada.
    chave = elo.chave()
    if leitura.chave_aceita(chave):
        area.somar(
            None, leitura.GRUPO_DO_GRAFO, chave, {},
            fonte=arquivo.fonte, coletado_em=arquivo.coletado_em,
        )


def _somar_achado(
    achado: Achado,
    arquivo: ArquivoDaImportacao,
    casador: Casador,
    destinos: tuple[AreaDoResultado, GuardaPendente],
    contas: Counter[str],
) -> None:
    """Soma o achado casado na área; o que espera uma sugestão vai para a guarda (envio único)."""
    if not leitura.achado_aceito(achado):
        contas[leitura.REJEITADAS] += 1
        return
    area, guarda = destinos
    pontas = [achado.ponta] + ([achado.outra_ponta] if achado.outra_ponta else [])
    casamentos = [casador.casar(p) for p in pontas]
    conta = leitura.contagem_do_achado(casamentos)
    contas[conta] += 1
    if conta != leitura.CASADAS:
        if leitura.espera_sugestao(casamentos) and not _guardar(
            achado, casamentos, guarda, arquivo
        ):
            contas[ALEM_DO_LIMITE] += 1
        return
    area.somar(
        casamentos[0].ativo_id,
        achado.grupo,
        achado.chave,
        achado.dados,
        fonte=arquivo.fonte,
        coletado_em=arquivo.coletado_em,
        outro_ativo_id=casamentos[1].ativo_id if len(casamentos) > 1 else None,
    )


def _guardar(
    achado: Achado,
    casamentos: list[leitura.Casamento],
    guarda: GuardaPendente,
    arquivo: ArquivoDaImportacao,
) -> bool:
    """Guarda o achado que espera a sugestão (guardar, reter, indexar, esperar a decisão).

    O que entra ao confirmar vai como pendente; o recurso e o aplicativo, como índice.

    O recurso da Azure e o aplicativo do Entra ID não entram no ativo: ficam só como índice,
    para a ligação, o uso e o login que os citam pelo nome. Outros grupos não ficam.

    Returns:
        False quando o achado passou do teto da guarda.
    """
    quando = {"fonte": arquivo.fonte, "coletado_em": arquivo.coletado_em}
    if achado.grupo in GRUPOS_QUE_ENTRAM:
        return guarda.guardar(achado, casamentos, **quando)
    nome = (
        nome_no_indice(achado.grupo, achado.chave, achado.dados.get("nome"))
        if achado.grupo in GRUPOS_DO_INDICE
        else None
    )
    if nome is None:
        return True
    return guarda.indexar(achado.grupo, nome, casamentos[0].pendente, **quando)


# -- fechar, vencer ---------------------------------------------------------------------------


def _arquivos(sessao: Session, iid: UUID) -> list[ArquivoDaImportacao]:
    consulta = (
        select(ArquivoDaImportacao)
        .where(ArquivoDaImportacao.importacao_id == iid)
        .order_by(ArquivoDaImportacao.posicao)
        # O resto (até 1 MiB por arquivo) só se carrega no arquivo que recebe a parte.
        .options(defer(ArquivoDaImportacao.resto))
    )
    return list(sessao.scalars(consulta))


def _parada(
    registro: ImportacaoDaVarredura, arquivos: list[ArquivoDaImportacao], agora: datetime
) -> bool:
    ultima = max([registro.simulada_em, *(a.atualizado_em for a in arquivos)])
    return agora - ultima > VALIDADE_DA_SIMULACAO


def _fechar(
    sessao: Session,
    registro: ImportacaoDaVarredura,
    arquivos: list[ArquivoDaImportacao],
    *,
    falha: str | None = None,
) -> None:
    """Fecha a importação: simulada (todos lidos) ou falhou (um falhou, ou o envio parou)."""
    falhou = falha is not None or any(a.situacao == FALHOU for a in arquivos)
    for a in arquivos:
        a.resto = b""
        if falhou and a.situacao in (AGUARDANDO, RECEBENDO):
            a.situacao, a.motivo = FALHOU, falha or OUTRO_FALHOU
    if falhou:
        sessao.execute(
            delete(ResultadoDaImportacao).where(ResultadoDaImportacao.importacao_id == registro.id)
        )
        sessao.execute(
            delete(DadoDaSugestao).where(DadoDaSugestao.importacao_id == registro.id)
        )
    sessao.flush()
    resumo = _resumo(arquivos, ativos=_ativos_com_resultado(sessao, registro.id))
    registro.situacao = FALHOU if falhou else "simulada"
    registro.linhas = sum(a.linhas for a in arquivos)
    registro.resumo_da_simulacao = resumo.model_dump(mode="json")
    registro.relatorio_da_simulacao = _relatorio(resumo)
    if not falhou:
        # A validade de 24 h conta do fim da leitura, não do começo do envio.
        registro.simulada_em = datetime.now(UTC)
    sessao.flush()


def vencer(sessao: Session, agora: datetime | None = None) -> None:
    """Apaga o resultado guardado vencido e fecha o envio parado (24 h, prazo, limpeza).

    A simulação de mais de 24 h perde o resultado guardado (não se aplica mais); a importação
    sem parte nova há mais de 24 h vira `falhou` e o pedaço de linha guardado se apaga. Os dados
    guardados para uma sugestão vencem em 30 dias. Roda também antes do histórico, para nada
    ficar guardado só porque ninguém voltou à importação.
    """
    agora = agora or datetime.now(UTC)
    limite = agora - VALIDADE_DA_SIMULACAO
    # A trava é a mesma de `aplicar`: a importação que está sendo aplicada fica de fora, e o
    # resultado dela não some entre um lote e outro.
    vencidas = sessao.scalars(
        select(ImportacaoDaVarredura.id)
        .where(
            ImportacaoDaVarredura.tipo == BRUTA,
            ImportacaoDaVarredura.situacao == "simulada",
            ImportacaoDaVarredura.simulada_em < limite,
            exists().where(ResultadoDaImportacao.importacao_id == ImportacaoDaVarredura.id)
            | exists().where(
                DadoDaSugestao.importacao_id == ImportacaoDaVarredura.id,
                DadoDaSugestao.guardado_ate.is_(None),
            ),
        )
        .with_for_update(skip_locked=True)
    ).all()
    if vencidas:
        sessao.execute(
            delete(ResultadoDaImportacao).where(ResultadoDaImportacao.importacao_id.in_(vencidas))
        )
    vencer_dados_guardados(sessao, agora, vencidas)
    # Só a parada de fato (nenhum arquivo com parte nova no prazo) entra no lote: a importação
    # ativa nunca toma o lugar dela.
    recebendo = sessao.scalars(
        select(ImportacaoDaVarredura)
        .where(
            ImportacaoDaVarredura.tipo == BRUTA,
            ImportacaoDaVarredura.situacao == RECEBENDO,
            ImportacaoDaVarredura.simulada_em < limite,
            ~exists().where(
                ArquivoDaImportacao.importacao_id == ImportacaoDaVarredura.id,
                ArquivoDaImportacao.atualizado_em >= limite,
            ),
        )
        .order_by(ImportacaoDaVarredura.simulada_em)
        .limit(PARADAS_POR_VEZ)
        .with_for_update(skip_locked=True)
    ).all()
    for registro in recebendo:
        arquivos = _arquivos(sessao, registro.id)
        if _parada(registro, arquivos, agora):
            _fechar(sessao, registro, arquivos, falha=PAROU)


def _ativos_com_resultado(sessao: Session, iid: UUID) -> int:
    return sessao.scalar(
        select(func.count(func.distinct(ResultadoDaImportacao.ativo_id))).where(
            ResultadoDaImportacao.importacao_id == iid
        )
    ) or 0


# -- resumo e relatório -----------------------------------------------------------------------


def _resumo_do_arquivo(a: ArquivoDaImportacao) -> ResumoDoArquivo:
    contas = dict(a.contagens or {})
    fixas = {k: int(contas.pop(k, 0)) for k in leitura.CONTAGENS}
    outras, por_motivo = leitura.separar_ignoradas(contas)
    return ResumoDoArquivo(
        nome=a.nome, fonte=a.fonte, tipo=a.tipo, situacao=a.situacao, linhas=a.linhas,
        outras=outras, ignoradas=sum(por_motivo.values()), ignoradas_por_motivo=por_motivo,
        com_leitor=(a.tipo or "") in leitura.LEITORES,
        repetido_de=a.repetido_de, motivo=a.motivo, **fixas,
    )


def _resumo(arquivos: list[ArquivoDaImportacao], ativos: int = 0) -> ResumoDaRodada:
    por_arquivo = [_resumo_do_arquivo(a) for a in arquivos]
    totais = {k: sum(getattr(p, k) for p in por_arquivo) for k in leitura.CONTAGENS}
    return ResumoDaRodada(
        por_resultado=totais,
        ativos=ativos,
        linhas_rejeitadas=totais[leitura.REJEITADAS],
        linhas_ignoradas=sum(p.ignoradas for p in por_arquivo),
        itens=[],
        total_de_itens=0,
        por_arquivo=por_arquivo,
    )


#: `ignoradas` logo depois de `rejeitadas` (última de `CONTAGENS`): quem lê o relatório compara
#: as duas lado a lado, e o contrato com a tela fixa essa ordem.
_COLUNAS_DO_RELATORIO = ("nome", "fonte", "tipo", "situacao", "linhas", *leitura.CONTAGENS,
                         "ignoradas", "repetido_de", "motivo")


def _relatorio(resumo: ResumoDaRodada) -> bytes:
    """Uma linha por arquivo, só números e frases do portal: nenhum valor de linha do arquivo.

    O nome passou por `_nome` (sem caminho e sem início de fórmula).
    """
    saida = io.StringIO()
    escritor = csv.writer(saida, delimiter=";", lineterminator="\r\n")
    escritor.writerow(["arquivo", *_COLUNAS_DO_RELATORIO[1:]])
    for p in resumo.por_arquivo:
        escritor.writerow(["" if v is None else v for v in
                           (getattr(p, c) for c in _COLUNAS_DO_RELATORIO)])
    return saida.getvalue().encode("utf-8-sig")


# -- consultar e aplicar ----------------------------------------------------------------------


def _arquivo_saida(a: ArquivoDaImportacao, antes: dict[str, AplicadoAntes]) -> ArquivoSaida:
    recebidas = len(a.hashes_das_partes)
    return ArquivoSaida(
        id=a.id, nome=a.nome, tamanho=a.tamanho, tipo=a.tipo, fonte=a.fonte,
        usado=a.situacao not in regra.NAO_ENVIADO, situacao=a.situacao,
        motivo=a.motivo, repetido_de=a.repetido_de,
        aplicado_antes=antes.get(a.sha256) if a.situacao not in (NAO_USADO, RECUSADO) else None,
        coletado_em=a.coletado_em, partes=a.partes, recebidas=recebidas,
        proxima_parte=regra.proxima_parte(
            a.situacao in regra.RECEBE_PARTE, a.tamanho, recebidas
        ),
        linhas=a.linhas,
    )


def _parte_saida(
    sessao: Session, registro: ImportacaoDaVarredura, arquivo: ArquivoDaImportacao
) -> ParteSaida:
    sessao.flush()
    antes = _aplicados_antes(sessao, {arquivo.sha256}, exceto=registro.id)
    return ParteSaida(
        **_arquivo_saida(arquivo, antes).model_dump(), situacao_da_importacao=registro.situacao
    )


def ler(sessao: Session, iid: UUID) -> ImportacaoBrutaSaida:
    """Lê a importação bruta com o andamento de cada arquivo (consultar, retomar, progresso).

    Raises:
        NaoEncontrado: não existe ou não é bruta.
    """
    registro = sessao.get(ImportacaoDaVarredura, iid)
    if registro is None or registro.tipo != BRUTA:
        raise NaoEncontrado("Importação não encontrada.")
    arquivos = _arquivos(sessao, iid)
    antes = _aplicados_antes(sessao, {a.sha256 for a in arquivos}, exceto=iid)
    return ImportacaoBrutaSaida(
        **tela.ler(sessao, iid).model_dump(),
        arquivos=[_arquivo_saida(a, antes) for a in arquivos],
    )


def consultar(sessao: Session, iid: UUID) -> ImportacaoBrutaSaida:
    """Consulta a importação bruta depois de fechar o que venceu (andamento, retomada)."""
    vencer(sessao, datetime.now(UTC))
    return ler(sessao, iid)


#: As colunas da área na ordem de `Resultado`.
_COLUNAS_DO_RESULTADO = (
    ResultadoDaImportacao.ativo_id,
    ResultadoDaImportacao.chave,
    ResultadoDaImportacao.outro_ativo_id,
    ResultadoDaImportacao.fonte,
    ResultadoDaImportacao.coletado_em,
    ResultadoDaImportacao.contagens,
    ResultadoDaImportacao.importacao_id,
)


def _resultados(sessao: Session, iid: UUID, grupo: str) -> Iterator[Resultado]:
    # Lotes pela chave primária, em colunas (não em objetos do ORM): a memória fica no lote.
    t = ResultadoDaImportacao
    ultimo: UUID | None = None
    while True:
        consulta = (
            select(t.id, *_COLUNAS_DO_RESULTADO)
            .where(t.importacao_id == iid, t.grupo == grupo)
            .order_by(t.id)
            .limit(LOTE_DA_APLICACAO)
        )
        if ultimo is not None:
            consulta = consulta.where(t.id > ultimo)
        lote = sessao.execute(consulta).all()
        for linha in lote:
            yield Resultado(*linha[1:])
        if len(lote) < LOTE_DA_APLICACAO:
            return
        ultimo = lote[-1].id


def aplicar(sessao: Session, iid: UUID, usuario: UsuarioAtual) -> ImportacaoBrutaSaida:
    """Aplica o resultado guardado da simulação, sem reenviar o arquivo (um clique).

    Cada grupo vai inteiro para o seu aplicador, lido em lotes; depois a área se apaga e, dos
    achados que esperavam uma sugestão, fica guardado só o que tem sugestão pendente. O que já
    casa por um identificador confirmado entre a simulação e a aplicação entra na hora, como na
    confirmação, e o resumo conta em `dados_guardados`.

    Raises:
        NaoEncontrado: não existe ou não é bruta.
        Conflito: já aplicada, ainda recebendo, ou falhou.
        RegraViolada: simulação com mais de 24 horas.
    """
    # Antes de qualquer aplicador travar um ativo: quem marca a plataforma trava a fila primeiro.
    travar_a_plataforma(sessao, para_marcar=False)
    registro = tela.abrir_para_aplicar(sessao, iid, None, bruta=True)
    grupos = sessao.scalars(
        select(ResultadoDaImportacao.grupo)
        .where(ResultadoDaImportacao.importacao_id == iid)
        .distinct()
        .order_by(ResultadoDaImportacao.grupo)
    ).all()
    gravado = {
        grupo: dict(APLICADORES[grupo](sessao, _resultados(sessao, iid, grupo), usuario))
        for grupo in grupos
    }
    confirmadas = guardar_ao_aplicar(sessao, iid, datetime.now(UTC))
    if confirmadas:
        entrada = entrar_dados_guardados(sessao, confirmadas, usuario, importacao_id=iid)
        gravado[DADOS_GUARDADOS] = entrada.resumo()
        registrar_nos_que_receberam(
            sessao, entrada, usuario, LEVADOS_AO_APLICAR, importacao_id=str(iid)
        )
    podar_dados_guardados(sessao)
    resumo = ResumoDaRodada.model_validate(registro.resumo_da_simulacao)
    resumo.por_grupo = gravado
    tela.guardar_aplicacao(
        registro, resumo.model_dump(mode="json"), registro.relatorio_da_simulacao, usuario
    )
    sessao.execute(
        delete(ResultadoDaImportacao).where(ResultadoDaImportacao.importacao_id == iid)
    )
    sessao.flush()
    return ler(sessao, iid)
