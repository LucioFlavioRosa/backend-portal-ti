"""A planilha de ativos (.xlsx): as colunas, o que cada linha muda e por que uma linha é recusada.

Regra pura, sem banco nem arquivo. Quem lê e escreve o .xlsx e quem grava nas fichas são os
casos de uso; aqui se decide, para cada linha, se ela atualiza, cria, não muda nada ou é
recusada, e com que valores.

Uma célula vazia mantém o valor guardado. "Não sei" marca o campo, nas colunas que aceitam.
O que a planilha não grava (o nome de ativo que já existe) é recusado na linha. As colunas são
as do modal de registro; a coluna que a planilha não tem é ignorada, com aviso.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from typing import Any, NamedTuple

from app.dominio.erros import NaoAutorizado, RegraViolada
from app.dominio.itens_do_inventario_ia import celula_de_planilha
from app.dominio.nome_do_ativo import DESCRICAO_MINIMA, nome_normalizado
from app.dominio.perguntas import (
    OPCOES_DO_REGISTRO,
    PERGUNTAS_DO_REGISTRO,
    ContextoDoAtivo,
    Pergunta,
    natureza_casa,
    pode_ver,
)

#: Teto de linhas de dados por arquivo (sem contar o cabeçalho nem as linhas em branco).
LIMITE_DE_LINHAS = 2000

NAO_SEI = "Não sei"
NAO_SE_APLICA = "Não se aplica"
ABA_DOS_ATIVOS = "Ativos"
ABA_DAS_LISTAS = "Listas"
ABA_DAS_INSTRUCOES = "Como preencher"

ATUALIZA = "atualiza"
CRIA = "cria"
SEM_MUDANCA = "sem_mudanca"
RECUSADA = "recusada"
ACOES = (ATUALIZA, CRIA, SEM_MUDANCA, RECUSADA)

#: Como pedir acesso ou suporte: o rótulo da célula e o código que a ficha grava.
CANAIS_DE_ACESSO = {"ServiceNow": "servicenow", "Outro canal": "outros"}
#: O que separa as escolhas numa célula de várias escolhas (funções de negócio, onde roda).
SEPARADOR = ";"
#: As colunas de texto que vão para a ficha com o mesmo nome de campo.
TEXTOS_DA_FICHA = frozenset(
    {
        "descricao",
        "cmdb_codigo",
        "familia",
        "fornecedor",
        "acesso_outro_canal",
        "acesso_suporte_url",
        "tecnologias_texto",
    }
)
#: As colunas de lista que vão direto a um campo da ficha, com o nome da lista em ListasDaPlanilha.
LISTAS_DA_FICHA = dict(
    situacao="situacoes", criticidade="criticidades", tolerancia="tolerancias", torre="torres",
    bp="bps", funcoes="funcoes", hospedagens="hospedagens",
)  # fmt: skip
#: O campo da ficha da coluna de lista, quando não tem o nome da coluna.
CAMPO_DA_LISTA = {"torre": "torre_id", "bp": "bp_n2_id"}

VERSAO_VELHA = (
    "Alterado no portal depois do download. Baixe a planilha de novo e refaça a mudança "
    "desta linha."
)
SEM_VERSAO = (
    "A Versão desta linha está vazia ou não é um número. Use a planilha baixada do portal, "
    "sem mexer na Versão."
)
NOME_NAO_MUDA = "O nome não muda pela planilha: ele identifica o ativo. Devolva o nome original."
CODIGO_NAO_ENCONTRADO = "O código não existe no portal. Confira se a linha é de outra planilha."
CODIGO_REPETIDO = "O código aparece em mais de uma linha da planilha. Deixe uma só."
SO_COM_CODIGO = "A Versão só vale em linha com Código. Apague a Versão para criar o ativo."
PESSOA_SEM_CADASTRO = (
    "{coluna}: o e-mail “{texto}” não está no cadastro de pessoas. Escreva "
    "“Nome <e-mail>” para cadastrar a pessoa, ou use o e-mail de quem já está."
)
NAO_ACEITA_NAO_SEI = "{coluna}: este campo não aceita “Não sei”."
NAO_ACEITA_NAO_SE_APLICA = "{coluna}: este campo não aceita “Não se aplica”."
PERGUNTA_ANTES_DO_COMPLEMENTO = (
    "O complemento da pergunta {pergunta} precisa da resposta: preencha antes a coluna da "
    "pergunta {pergunta}."
)


class PessoaDaPlanilha(NamedTuple):
    """Uma pessoa como a planilha a mostra: o e-mail quando tem, senão o nome."""

    nome: str
    email: str | None = None

    @property
    def rotulo(self) -> str:
        return self.email or self.nome


@dataclass(frozen=True)
class Coluna:
    """Uma coluna da aba Ativos (cabeçalho, se a pessoa edita, qual "Não sei" ela aceita)."""

    chave: str
    rotulo: str
    editavel: bool = True
    #: Texto livre: a diferença de caixa conta. Nas listas, a comparação ignora caixa e acento.
    texto_livre: bool = False
    #: O código do "Não sei" (`dominio.nao_sei`) que a coluna aceita; nulo se não aceita.
    nao_sei: str | None = None
    #: Aceita "Não se aplica" (BP de negócio e responsável de negócio).
    nao_se_aplica: bool = False
    pessoa: bool = False
    #: Várias escolhas da lista numa célula, separadas por `SEPARADOR` (a ordem não conta).
    multipla: bool = False
    #: A pergunta da ficha (camadas 2 a 5) que a coluna responde.
    pergunta: Pergunta | None = None
    #: A coluna é o complemento da pergunta ("Qual empresa terceira?"), não a resposta.
    complemento: bool = False


COLUNAS = (
    Coluna("codigo", "Código (não editar)", editavel=False),
    Coluna("versao", "Versão (não editar)", editavel=False),
    Coluna("nome", "Nome", editavel=False, texto_livre=True),
    Coluna("descricao", "O que faz", texto_livre=True),
    Coluna("situacao", "Situação"),
    Coluna("criticidade", "Criticidade", nao_sei="criticidade"),
    Coluna("tolerancia", "Tempo limite de parada", nao_sei="tolerancia"),
    Coluna("cmdb_codigo", "Código na CMDB", texto_livre=True),
    Coluna("acesso", "Acesso ou suporte", nao_sei="acesso_canal"),
    Coluna("torre", "Torre", nao_sei="torre"),
    Coluna("n2", "N2 ou BP", nao_sei="n2"),
    Coluna("lider", "Líder da torre", nao_sei="lider_da_torre"),
    Coluna("bp", "BP de negócio", nao_sei="bp", nao_se_aplica=True),
    Coluna("owner", "Owner", pessoa=True),
    Coluna("tecnico", "Responsável técnico", nao_sei="responsavel_tecnico", pessoa=True),
    Coluna(
        "negocio",
        "Responsável de negócio",
        nao_sei="responsavel_negocio",
        nao_se_aplica=True,
        pessoa=True,
    ),
    Coluna("familia", "Família", texto_livre=True, nao_sei="familia"),
    Coluna("fornecedor", "Fornecedor", texto_livre=True, nao_sei="fornecedor"),
    Coluna("acesso_outro_canal", "Outro canal de acesso", texto_livre=True),
    Coluna("acesso_suporte_url", "Link de acesso ou suporte", texto_livre=True),
    Coluna("tecnologias_texto", "Tecnologias", texto_livre=True),
    Coluna("funcoes", "Funções de negócio", nao_sei="funcoes", multipla=True),
    Coluna("hospedagens", "Onde roda", nao_sei="onde_roda", multipla=True),
)
POR_CHAVE = {c.chave: c for c in COLUNAS}
ROTULOS = {c.chave: c.rotulo for c in COLUNAS}
#: O que se pode mudar em ativo que já existe, na ordem da planilha.
EDITAVEIS = tuple(c.chave for c in COLUNAS if c.editavel)

#: As perguntas cujo complemento vira coluna: só a empresa terceira da o2, como no modal.
PERGUNTAS_COM_COMPLEMENTO = frozenset({"o2"})
#: O "Não sei" do complemento de cada pergunta que o aceita (a empresa terceira da o2).
NAO_SEI_DO_COMPLEMENTO = {"o2": "empresa_terceira"}
#: As colunas fixas que saíram da planilha: só elas têm o nome citado no aviso.
COLUNAS_QUE_SAIRAM = ("Camada (não editar)",)
#: Sem o nome da coluna: o texto da pergunta restrita não aparece para quem não a lê.
COLUNA_QUE_O_PAPEL_NAO_GRAVA = (
    "Esta planilha tem uma coluna que o seu perfil não grava. Baixe a planilha de novo e "
    "refaça a mudança desta linha."
)
SEM_ESCOLHA = "{coluna}: nenhuma escolha na célula. Escreva as escolhas separadas por “;”."
PERGUNTAS_IGNORADAS = (
    "Ignoradas, pois o tipo do ativo ainda não está classificado: {colunas}. Responda pela "
    "ficha depois da classificação."
)
COLUNAS_IGNORADAS = (
    "Ignoradas, pois não são colunas da planilha atual: {colunas}. Baixe a planilha de novo "
    "para ter só as colunas que o portal grava."
)
#: Quando uma coluna ignorada não é coluna fixa que saiu: nenhum cabeçalho é citado.
COLUNAS_IGNORADAS_SEM_NOME = (
    "Colunas que não fazem parte da planilha foram ignoradas. Baixe a planilha de novo para "
    "ter só as colunas que o portal grava."
)


def chave_da_pergunta(pid: str, *, complemento: bool = False) -> str:
    """Dá a chave da coluna da pergunta ou do complemento dela (identificador, código, nome)."""
    return f"{'complemento' if complemento else 'pergunta'}_{pid}"


def opcoes_da_pergunta(p: Pergunta) -> tuple[str, ...]:
    """Dá as opções que a pergunta aceita na planilha (escolhas, alternativas, valores válidos).

    Returns:
        As opções, ou vazio na pergunta de texto, mês ou número.
    """
    return OPCOES_DO_REGISTRO.get(p.id, p.opcoes or ())


def colunas_das_perguntas(catalogo: Iterable[Pergunta]) -> tuple[Coluna, ...]:
    """Monta uma coluna por pergunta do modal de registro (perguntas, questionário, cabeçalho).

    As perguntas são as de `PERGUNTAS_DO_REGISTRO`, na ordem dela; do catálogo vêm só o texto,
    as opções e o tipo. A pergunta ativa fora do modal não vira coluna. Fora ficam também a
    retirada e a de dependências (a d1, das Integrações). A pergunta com complemento ganha uma
    segunda coluna, logo depois, se estiver em `PERGUNTAS_COM_COMPLEMENTO`; a i10 é só a
    resposta, sem o link, mesmo que o catálogo dê complemento a ela. A restrita entra:
    quem chama decide, pelo papel, se a mostra.

    Returns:
        As colunas, com a chave `pergunta_<id>` e, no complemento, `complemento_<id>`.
    """
    por_id = {p.id: p for p in catalogo}
    colunas: list[Coluna] = []
    for pid in PERGUNTAS_DO_REGISTRO:
        p = por_id.get(pid)
        if p is None or p.destino == "retirada" or p.tipo_resposta == "dependencias":
            continue
        colunas.append(
            Coluna(
                chave_da_pergunta(p.id),
                f"{p.texto} ({p.id})",
                texto_livre=not opcoes_da_pergunta(p),
                pergunta=p,
            )
        )
        if p.rotulo_do_complemento and p.id in PERGUNTAS_COM_COMPLEMENTO:
            colunas.append(
                Coluna(
                    chave_da_pergunta(p.id, complemento=True),
                    f"{p.rotulo_do_complemento} ({p.id})",
                    texto_livre=True,
                    nao_sei=NAO_SEI_DO_COMPLEMENTO.get(p.id),
                    pergunta=p,
                    complemento=True,
                )
            )
    return tuple(colunas)


def colunas_que_o_papel_le(
    perguntas: Iterable[Coluna], papel: str | None
) -> tuple[tuple[Coluna, ...], tuple[Coluna, ...]]:
    """Separa as perguntas que o papel lê das restritas (permissão, perfil, visibilidade, acesso).

    A regra é a da ficha (`pode_ver`): a restrita só vale para os papéis de `restrita_a`.

    Args:
        papel: o código do papel de quem baixa ou sobe; nulo é quem não tem papel.
    Returns:
        As colunas que o papel lê, e as que não lê.
    """
    lidas, restritas = [], []
    for c in perguntas:
        (lidas if c.pergunta and pode_ver(c.pergunta, papel) else restritas).append(c)
    return tuple(lidas), tuple(restritas)


def fora_da_natureza(perguntas: Iterable[Coluna], ctx: ContextoDoAtivo) -> frozenset[str]:
    """Dá as perguntas que não valem para a natureza do ativo (cinza, ignoradas, não se aplica).

    A regra é a da ficha (`natureza_casa`, `so_para_naturezas`); o ativo sem natureza só
    responde as perguntas que valem para todas.
    """
    return frozenset(
        c.chave for c in perguntas if c.pergunta and not natureza_casa(c.pergunta, ctx)
    )


def conferir_colunas_restritas(celulas: Mapping[str, str], restritas: Iterable[Coluna]) -> None:
    """Recusa a linha que preenche coluna de pergunta restrita a outro papel (restrita, acesso).

    Raises:
        NaoAutorizado: a célula de uma pergunta que o papel de quem sobe não lê nem grava.
    """
    if any(celulas.get(c.chave) for c in restritas):
        raise NaoAutorizado(COLUNA_QUE_O_PAPEL_NAO_GRAVA)


#: A classificação de ativo criado pela planilha: a pessoa nunca a respondeu, e o ativo vai
#: para a fila de classificação ("a confirmar"), com o modelo de gestão a definir.
CLASSIFICACAO_A_CONFIRMAR: dict[str, Any] = {
    "respostas_do_registro": {"campo": "ns"},
    "modelo_gestao": "ns",
    "triagem": ["nao_sei", "nao_sei", "nao_sei", "nao_sei"],
    "produto": {},
}
#: O que a linha nova precisa trazer; o resto (torre, Owner e os demais) vira pendência da ficha.
OBRIGATORIAS_NA_LINHA_NOVA = ("nome", "descricao")


# -- ler o arquivo ----------------------------------------------------------------------------


def texto_da_celula(valor: object) -> str:
    """Dá o texto de uma célula lida do .xlsx, sem espaço nas pontas (célula, valor, leitura).

    Número inteiro não ganha ".0"; data vira AAAA-MM-DD; vazio e nulo viram "". O apóstrofo
    que o download põe antes de texto que parece fórmula sai.
    """
    if valor is None:
        return ""
    if isinstance(valor, bool):
        return "Sim" if valor else "Não"
    if isinstance(valor, float) and valor.is_integer():
        return str(int(valor))
    if isinstance(valor, datetime):
        return valor.date().isoformat() if valor.time() == datetime.min.time() else str(valor)
    if isinstance(valor, date):
        return valor.isoformat()
    return sem_protecao_de_formula(str(valor).strip())


def sem_protecao_de_formula(texto: str) -> str:
    """Tira o apóstrofo que `celula_de_planilha` põe antes de texto que parece fórmula."""
    resto = texto[1:]
    if texto.startswith("'") and (
        resto.startswith(("\t", "\r")) or resto.lstrip().startswith(("=", "+", "-", "@", "|"))
    ):
        return resto
    return texto


def indices_do_cabecalho(
    cabecalho: Sequence[object], opcionais: Iterable[Coluna] = ()
) -> dict[str, int]:
    """Acha a posição de cada coluna pelo cabeçalho (ordem livre, caixa e acento não contam).

    Coluna a mais é ignorada. Faltar uma fixa, ou o cabeçalho ter sido renomeado, é recusado.

    Args:
        opcionais: as colunas de pergunta; a que falta não muda nada (depende do papel).
    Returns:
        A chave da coluna e o índice dela no cabeçalho.
    Raises:
        RegraViolada: coluna que falta ou cabeçalho repetido, dizendo qual.
    """
    lidos: dict[str, int] = {}
    for i, valor in enumerate(cabecalho):
        chave = nome_normalizado(texto_da_celula(valor))
        if not chave:
            continue
        if chave in lidos:
            raise RegraViolada(
                f"O cabeçalho “{texto_da_celula(valor)}” aparece duas vezes. "
                "Baixe a planilha do portal de novo."
            )
        lidos[chave] = i
    faltam = [c.rotulo for c in COLUNAS if nome_normalizado(c.rotulo) not in lidos]
    if faltam:
        raise RegraViolada(
            "O cabeçalho da aba Ativos mudou ou está incompleto. Falta: "
            + ", ".join(faltam)
            + ". Baixe a planilha do portal de novo e não mude os cabeçalhos."
        )
    presentes = [c for c in opcionais if nome_normalizado(c.rotulo) in lidos]
    return {c.chave: lidos[nome_normalizado(c.rotulo)] for c in (*COLUNAS, *presentes)}


def colunas_ignoradas(cabecalho: Sequence[object], indices: Mapping[str, int]) -> dict[str, int]:
    """Acha as colunas do arquivo que a planilha não usa (ignoradas, desconhecidas, sobrando).

    São a Camada e as perguntas fora do modal de uma planilha antiga, ou uma coluna a mais.

    Args:
        indices: as colunas que a planilha usa (`indices_do_cabecalho`).
    Returns:
        O cabeçalho de cada coluna ignorada e o índice dela; a de cabeçalho vazio não entra.
    """
    usadas = set(indices.values())
    return {
        texto_da_celula(valor): i
        for i, valor in enumerate(cabecalho)
        if i not in usadas and texto_da_celula(valor)
    }


def aviso_das_colunas_ignoradas(celulas: Mapping[str, str]) -> str | None:
    """Avisa as colunas ignoradas que a linha preencheu (aviso, alerta, descartadas, não gravadas).

    Só a coluna fixa que saiu (`COLUNAS_QUE_SAIRAM`) tem o nome citado. Se a linha preencheu
    outra (pergunta, restrita ou não, ou coluna desconhecida), o aviso não cita nenhuma: o
    texto e o código de uma pergunta restrita não vazam.

    Args:
        celulas: o texto de cada coluna ignorada da linha, pelo cabeçalho (`colunas_ignoradas`).
    Returns:
        O aviso com os nomes, o aviso sem nome, ou nulo se a linha não preencheu nenhuma.
    """
    preenchidas = [cabecalho for cabecalho, texto in celulas.items() if texto]
    if not preenchidas:
        return None
    conhecidas = {nome_normalizado(c) for c in COLUNAS_QUE_SAIRAM}
    if any(nome_normalizado(c) not in conhecidas for c in preenchidas):
        return COLUNAS_IGNORADAS_SEM_NOME
    return COLUNAS_IGNORADAS.format(colunas="; ".join(preenchidas))


def celulas_da_linha(indices: Mapping[str, int], valores: Sequence[object]) -> dict[str, str]:
    """Monta as células de uma linha por coluna (texto, uma chave por coluna da planilha)."""
    return {
        chave: texto_da_celula(valores[i]) if i < len(valores) else ""
        for chave, i in indices.items()
    }


def versao_da_celula(texto: str) -> int:
    """Lê a Versão da linha (número inteiro, a que o download trouxe).

    Raises:
        RegraViolada: vazia ou que não é número.
    """
    try:
        return int(texto)
    except ValueError as erro:
        raise RegraViolada(SEM_VERSAO) from erro


def pessoa_da_celula(texto: str) -> PessoaDaPlanilha:
    """Separa o nome e o e-mail de uma célula de pessoa ("Nome <e-mail>", e-mail ou nome).

    Returns:
        O nome (vazio se a célula é só o e-mail) e o e-mail (nulo se a célula é só o nome).
    """
    texto = texto.strip()
    if texto.endswith(">") and "<" in texto:
        nome, _, email = texto.rpartition("<")
        return PessoaDaPlanilha(nome.strip(), email.rstrip(">").strip() or None)
    if "@" in texto:
        return PessoaDaPlanilha("", texto)
    return PessoaDaPlanilha(texto, None)


def _mesmo_texto(a: str, b: str) -> bool:
    return " ".join(a.split()) == " ".join(b.split())


def _mesma_opcao(a: str, b: str) -> bool:
    return nome_normalizado(a) == nome_normalizado(b)


def escolhas_da_celula(texto: str) -> list[str]:
    """Separa as escolhas de uma célula de várias escolhas (lista, ponto e vírgula, partes)."""
    return [parte.strip() for parte in texto.split(SEPARADOR) if parte.strip()]


def celula_das_escolhas(rotulos: Iterable[str]) -> str:
    """Junta as escolhas numa célula, separadas por "; " (funções de negócio, onde roda)."""
    return f"{SEPARADOR} ".join(rotulos)


def _mesmas_escolhas(a: str, b: str) -> bool:
    def normalizadas(texto: str) -> set[str]:
        return {nome_normalizado(x) for x in escolhas_da_celula(texto)}

    return normalizadas(a) == normalizadas(b)


# -- o ativo como a planilha o mostra ---------------------------------------------------------


@dataclass(frozen=True)
class AtivoNaPlanilha:
    """O ativo que está no portal, com os rótulos que a planilha mostra (linha, exportar).

    É dele que sai a linha do download e é contra ele que se compara a linha que sobe.
    `textos` e `pessoas` guardam as colunas de texto e de pessoa pela chave; `marcas` são os
    códigos do "Não sei" gravados no ativo. `perguntas` são as colunas de pergunta da ficha
    desta planilha, e `fora_da_natureza` as que não valem para o ativo.
    """

    codigo: str
    versao: int
    nome: str
    textos: Mapping[str, str] = field(default_factory=dict)
    pessoas: Mapping[str, PessoaDaPlanilha | None] = field(default_factory=dict)
    bp_nao_se_aplica: bool = False
    negocio_nao_se_aplica: bool = False
    marcas: frozenset[str] = field(default_factory=frozenset)
    perguntas: tuple[Coluna, ...] = ()
    fora_da_natureza: frozenset[str] = field(default_factory=frozenset)

    @classmethod
    def de(
        cls,
        *,
        codigo: str,
        versao: int,
        nome: str,
        bp_nao_se_aplica: bool = False,
        negocio_nao_se_aplica: bool = False,
        marcas: frozenset[str] = frozenset(),
        perguntas: Sequence[Coluna] = (),
        respostas: Mapping[str, str] | None = None,
        fora_da_natureza: frozenset[str] = frozenset(),
        **colunas: str | PessoaDaPlanilha | None,
    ) -> AtivoNaPlanilha:
        """Monta o ativo a partir de uma chave por coluna (texto ou pessoa), sem repetir a lista.

        Args:
            perguntas: as colunas de pergunta da ficha que a planilha tem.
            respostas: o texto de cada coluna de pergunta, pela chave; a que falta fica vazia.
            fora_da_natureza: as chaves das perguntas que não valem para o ativo.
            colunas: as chaves de `COLUNAS`; a que falta fica vazia.
        Raises:
            TypeError: chave que não é de nenhuma coluna.
        """
        desconhecidas = set(colunas) - POR_CHAVE.keys()
        if desconhecidas:
            raise TypeError(f"Coluna que não existe: {sorted(desconhecidas)}")
        pessoas = {c.chave: colunas.get(c.chave) for c in COLUNAS if c.pessoa}
        textos = {k: v or "" for k, v in colunas.items() if k not in pessoas}
        textos |= dict(respostas or {})
        return cls(
            codigo,
            versao,
            nome,
            textos,
            pessoas,
            bp_nao_se_aplica,
            negocio_nao_se_aplica,
            marcas,
            tuple(perguntas),
            fora_da_natureza,
        )

    def coluna(self, chave: str) -> Coluna:
        """Dá a coluna da chave, fixa ou de pergunta (cabeçalho, campo, definição da coluna)."""
        return POR_CHAVE.get(chave) or next(c for c in self.perguntas if c.chave == chave)

    def _pessoa(self, chave: str) -> PessoaDaPlanilha | None:
        return self.pessoas.get(chave)

    def celula(self, chave: str) -> str:
        """O que a célula da coluna tem no download (marca "Não sei", "Não se aplica" ou valor)."""
        coluna = self.coluna(chave)
        if chave in self.fora_da_natureza:
            return ""
        if coluna.nao_sei and coluna.nao_sei in self.marcas:
            return NAO_SEI
        if chave == "bp" and self.bp_nao_se_aplica:
            return NAO_SE_APLICA
        if chave == "negocio" and self.negocio_nao_se_aplica:
            return NAO_SE_APLICA
        if coluna.pessoa:
            pessoa = self._pessoa(chave)
            return pessoa.rotulo if pessoa else ""
        return str(getattr(self, chave, None) or self.textos.get(chave, ""))

    def celulas(self) -> dict[str, str]:
        """A linha do download: uma célula por coluna."""
        return {c.chave: self.celula(c.chave) for c in (*COLUNAS, *self.perguntas)}

    def editaveis(self) -> tuple[str, ...]:
        """Dá as chaves que a linha pode mudar (editáveis, alteráveis, graváveis)."""
        perguntas = (c.chave for c in self.perguntas if c.chave not in self.fora_da_natureza)
        return (*EDITAVEIS, *perguntas)

    def tem_o_valor(self, chave: str, texto: str) -> bool:
        """Diz se a célula que subiu é o que o ativo já tem (então a linha não muda a coluna).

        Pessoa vale pelo e-mail ou pelo nome, o que a pessoa escrever; texto livre, pela
        caixa; as listas, sem caixa nem acento.
        """
        coluna = self.coluna(chave)
        atual = self.celula(chave)
        if _mesmo_texto(atual, texto):
            return True
        if _mesma_opcao(texto, NAO_SEI) and coluna.nao_sei:
            return coluna.nao_sei in self.marcas
        if _mesma_opcao(texto, NAO_SE_APLICA) and coluna.nao_se_aplica:
            return self.celula(chave) == NAO_SE_APLICA
        if coluna.pessoa:
            return self._mesma_pessoa(chave, texto)
        if coluna.multipla:
            return bool(escolhas_da_celula(texto)) and _mesmas_escolhas(atual, texto)
        return _mesmo_texto(atual, texto) if coluna.texto_livre else _mesma_opcao(atual, texto)

    def _mesma_pessoa(self, chave: str, texto: str) -> bool:
        atual = self._pessoa(chave)
        if atual is None or self.celula(chave) in (NAO_SEI, NAO_SE_APLICA):
            return False
        citada = pessoa_da_celula(texto)
        if citada.email and atual.email:
            return citada.email.lower() == atual.email.lower()
        if citada.email:
            return False
        return _mesma_opcao(citada.nome, atual.nome)


def colunas_mudadas(atual: AtivoNaPlanilha, celulas: Mapping[str, str]) -> list[str]:
    """Lista as colunas editáveis que a linha muda (a célula vazia mantém o valor).

    A pergunta que não vale para a natureza do ativo é ignorada, preenchida ou não.

    Returns:
        As chaves na ordem da planilha, só das células preenchidas que diferem do ativo.
    """
    return [
        chave
        for chave in atual.editaveis()
        if celulas.get(chave) and not atual.tem_o_valor(chave, celulas[chave])
    ]


def conferir_so_leitura(atual: AtivoNaPlanilha, celulas: Mapping[str, str]) -> None:
    """Recusa a linha que mexe no nome de ativo que já existe (só leitura, renomear, bloqueio).

    Raises:
        RegraViolada: nome preenchido com outro valor.
    """
    nome = celulas.get("nome", "")
    if nome and not _mesmo_texto(nome, atual.nome):
        raise RegraViolada(NOME_NAO_MUDA, campo="nome")


def conferir_versao(atual: int, celulas: Mapping[str, str]) -> None:
    """Recusa a linha de uma versão que não é a do portal (alterado depois do download).

    Raises:
        RegraViolada: Versão vazia, que não é número, ou diferente da versão do ativo.
    """
    if versao_da_celula(celulas.get("versao", "")) != atual:
        raise RegraViolada(VERSAO_VELHA, campo="versao")


def codigos_repetidos(codigos: Iterable[str]) -> set[str]:
    """Os códigos que aparecem em mais de uma linha (a segunda linha seria a mesma ficha)."""
    vistos: set[str] = set()
    repetidos: set[str] = set()
    for codigo in codigos:
        if codigo in vistos:
            repetidos.add(codigo)
        vistos.add(codigo)
    return repetidos


# -- as listas e o que cada célula vira -------------------------------------------------------


@dataclass(frozen=True)
class Opcoes:
    """Os valores que uma coluna aceita, pelo rótulo que a planilha mostra (lista, aba Listas)."""

    coluna: str
    #: Rótulo sem caixa nem acento → códigos (mais de um, se o rótulo se repete).
    por_nome: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    #: Os rótulos como a aba Listas os mostra, na ordem em que vieram.
    rotulos: tuple[str, ...] = ()

    @classmethod
    def de(cls, coluna: str, pares: Iterable[tuple[str, str]]) -> Opcoes:
        """Monta as opções de pares (rótulo, código)."""
        por_nome: dict[str, list[str]] = {}
        rotulos: list[str] = []
        for rotulo, codigo in pares:
            por_nome.setdefault(nome_normalizado(rotulo), []).append(codigo)
            rotulos.append(rotulo)
        return cls(coluna, {n: tuple(c) for n, c in por_nome.items()}, tuple(rotulos))

    def achar(self, texto: str) -> str:
        """Dá o código do rótulo escrito na célula.

        Raises:
            RegraViolada: o rótulo não está na lista, ou se repete nela.
        """
        achados = self.por_nome.get(nome_normalizado(texto), ())
        if not achados:
            raise RegraViolada(
                f"{self.coluna}: “{texto}” não está na lista. Escolha um valor da aba Listas.",
                campo=self.coluna,
            )
        if len(achados) > 1:
            raise RegraViolada(
                f"{self.coluna}: “{texto}” aparece mais de uma vez na lista. "
                "Escolha pela ficha, que mostra a diferença.",
                campo=self.coluna,
            )
        return achados[0]

    def achar_varias(self, texto: str) -> list[str]:
        """Dá os códigos das escolhas da célula, sem repetir (várias escolhas, `SEPARADOR`).

        Raises:
            RegraViolada: nenhuma escolha na célula, ou uma delas não está na lista ou se repete.
        """
        partes = escolhas_da_celula(texto)
        if not partes:
            raise RegraViolada(SEM_ESCOLHA.format(coluna=self.coluna), campo=self.coluna)
        return list(dict.fromkeys(self.achar(parte) for parte in partes))


@dataclass(frozen=True)
class ListasDaPlanilha:
    """Os valores válidos de cada coluna, lidos do portal (situação, torres, N2, pessoas)."""

    situacoes: Opcoes
    criticidades: Opcoes
    tolerancias: Opcoes
    torres: Opcoes
    #: Torre → N2 (na torre dos BPs, os BPs).
    n2_por_torre: Mapping[str, Opcoes]
    #: Torre → líderes em vigor.
    lideres_por_torre: Mapping[str, Opcoes]
    #: Os BPs de negócio: os itens da torre dos BPs.
    bps: Opcoes
    #: E-mail em minúsculas → id da pessoa cadastrada.
    pessoas_por_email: Mapping[str, str]
    #: As funções de negócio (caixas do Mapa de Capabilities), pelo nome.
    funcoes: Opcoes = field(default_factory=lambda: Opcoes(ROTULOS["funcoes"]))
    #: Onde roda, sem o "Sem resposta" (`confirmar`), que não se escolhe.
    hospedagens: Opcoes = field(default_factory=lambda: Opcoes(ROTULOS["hospedagens"]))


@dataclass(frozen=True)
class Gravacao:
    """O que uma linha grava: os campos da ficha, as marcas "Não sei" e o que ganha valor."""

    #: Campos de `RegistroEdicao` e de `RegistroDeAtivo` (ids, textos, pessoas por nome).
    campos: dict[str, Any] = field(default_factory=dict)
    #: Os códigos do "Não sei" que a linha marca.
    marcas: frozenset[str] = frozenset()
    #: Os códigos do "Não sei" que a linha responde com valor (a marca antiga sai).
    respondidos: frozenset[str] = frozenset()


#: O prefixo dos campos da ficha de cada coluna de pessoa (`<prefixo>_id`, `<prefixo>_informado`).
CAMPO_DA_PESSOA = {
    "owner": "owner",
    "tecnico": "responsavel_tecnico",
    "negocio": "responsavel_negocio",
}


def _pessoa_do_responsavel(
    coluna: Coluna, texto: str, listas: ListasDaPlanilha, campos: dict[str, Any]
) -> None:
    """Põe a pessoa do Owner ou de um responsável pelo e-mail, ou pelo nome (regra do técnico).

    O e-mail de quem já está no cadastro vira o id. Nome e e-mail de quem não está, ou só o
    nome, vão como pessoa informada: a ficha acha a pessoa ou a cadastra.
    """
    base = CAMPO_DA_PESSOA[coluna.chave]
    citada = pessoa_da_celula(texto)
    if citada.email and not citada.nome:
        achada = listas.pessoas_por_email.get(citada.email.lower())
        if achada is None:
            raise RegraViolada(
                PESSOA_SEM_CADASTRO.format(coluna=coluna.rotulo, texto=texto), campo=coluna.chave
            )
        campos[f"{base}_id"] = achada
    else:
        campos[f"{base}_informado"] = {"nome": citada.nome, "email": citada.email}


def gravacao_da_linha(
    chaves: Iterable[str],
    celulas: Mapping[str, str],
    listas: ListasDaPlanilha,
    *,
    torre_atual: str | None,
    perguntas: Sequence[Coluna] = (),
    atual: AtivoNaPlanilha | None = None,
) -> Gravacao:
    """Traduz as células que mudam nos campos da ficha, conferindo cada valor nas listas.

    Args:
        chaves: as colunas que a linha muda (`colunas_mudadas`), ou as preenchidas, na linha nova.
        torre_atual: a torre do ativo hoje; N2 e líder são os dessa torre, a menos que a
            linha mude a torre.
        perguntas: as colunas de pergunta da ficha da planilha.
        atual: o ativo que já existe; a resposta e o complemento que a linha não muda vêm
            dele. Nulo na linha nova.
    Returns:
        Os campos (as respostas da ficha em `respostas_da_ficha`), as marcas "Não sei" e os
        códigos respondidos com valor.
    Raises:
        RegraViolada: valor fora da lista, ambíguo, "Não sei" ou "Não se aplica" onde não vale.
    """
    chaves = list(chaves)
    campos: dict[str, Any] = {}
    marcas: set[str] = set()
    respondidos: set[str] = set()
    torre_depois = _torre_depois(chaves, celulas, listas, torre_atual)
    mudadas = [c for c in perguntas if c.chave in chaves]
    _respostas_da_ficha(mudadas, celulas, atual, campos, marcas, respondidos)
    for chave in chaves:
        coluna = POR_CHAVE.get(chave)
        if coluna is None:
            continue
        texto = celulas[chave]
        if _mesma_opcao(texto, NAO_SEI):
            if not coluna.nao_sei:
                raise RegraViolada(NAO_ACEITA_NAO_SEI.format(coluna=coluna.rotulo), campo=chave)
            marcas.add(coluna.nao_sei)
            continue
        if _mesma_opcao(texto, NAO_SE_APLICA):
            if not coluna.nao_se_aplica:
                raise RegraViolada(
                    NAO_ACEITA_NAO_SE_APLICA.format(coluna=coluna.rotulo), campo=chave
                )
            campos["bp_nao_se_aplica" if chave == "bp" else "responsavel_negocio_nao_se_aplica"] = (
                True
            )
            if coluna.nao_sei:
                respondidos.add(coluna.nao_sei)
            continue
        _traduzir(chave, coluna, texto, listas, torre_depois, campos)
        if coluna.nao_sei:
            respondidos.add(coluna.nao_sei)
    return Gravacao(campos, frozenset(marcas), frozenset(respondidos))


def _torre_depois(
    chaves: Sequence[str], celulas: Mapping[str, str], listas: ListasDaPlanilha, atual: str | None
) -> str | None:
    """A torre com que a linha deixa o ativo: a da célula, nenhuma com "Não sei", ou a atual."""
    if "torre" not in chaves:
        return atual
    if _mesma_opcao(celulas["torre"], NAO_SEI):
        return None
    return listas.torres.achar(celulas["torre"])


def _respostas_da_ficha(
    mudadas: Sequence[Coluna],
    celulas: Mapping[str, str],
    atual: AtivoNaPlanilha | None,
    campos: dict[str, Any],
    marcas: set[str],
    respondidos: set[str],
) -> None:
    """Põe em `campos` uma resposta da ficha por pergunta que a linha muda (resposta, complemento).

    A parte que a linha não muda (a resposta ou o complemento) vai como está no ativo: a ficha
    grava as duas juntas.
    """
    por_pergunta: dict[str, dict[bool, Coluna]] = {}
    for c in mudadas:
        if c.pergunta:
            por_pergunta.setdefault(c.pergunta.id, {})[c.complemento] = c
    respostas = []
    for pid, colunas in por_pergunta.items():
        resposta = _resposta(
            pid, colunas.get(False), colunas.get(True), celulas, atual, marcas, respondidos
        )
        if resposta:
            respostas.append(resposta)
    if respostas:
        campos["respostas_da_ficha"] = respostas


def _resposta(
    pid: str,
    da_resposta: Coluna | None,
    do_complemento: Coluna | None,
    celulas: Mapping[str, str],
    atual: AtivoNaPlanilha | None,
    marcas: set[str],
    respondidos: set[str],
) -> dict[str, Any] | None:
    """Dá a resposta da pergunta com o complemento; nula se só marca complemento sem resposta."""
    gravado = atual.textos if atual else {}
    complemento = gravado.get(chave_da_pergunta(pid, complemento=True)) or None
    if do_complemento:
        complemento = _complemento(
            do_complemento, celulas[do_complemento.chave], marcas, respondidos
        )
        if complemento is None and da_resposta is None and not gravado.get(chave_da_pergunta(pid)):
            return None
    if da_resposta:
        valor, nao_sei = _valor_da_pergunta(da_resposta, celulas[da_resposta.chave])
    else:
        texto = gravado.get(chave_da_pergunta(pid), "")
        nao_sei = texto == NAO_SEI
        valor = None if nao_sei else texto or None
        if valor is None and not nao_sei:
            raise RegraViolada(
                PERGUNTA_ANTES_DO_COMPLEMENTO.format(pergunta=pid),
                campo=chave_da_pergunta(pid, complemento=True),
            )
    return {"pergunta_id": pid, "valor": valor, "nao_sei": nao_sei, "complemento": complemento}


def _complemento(coluna: Coluna, texto: str, marcas: set[str], respondidos: set[str]) -> str | None:
    """Dá o texto do complemento da célula; "Não sei" marca o campo dele e dá nulo.

    Raises:
        RegraViolada: "Não sei" num complemento que não tem a marca.
    """
    if not _mesma_opcao(texto, NAO_SEI):
        if coluna.nao_sei:
            respondidos.add(coluna.nao_sei)
        return texto
    if not coluna.nao_sei:
        raise RegraViolada(NAO_ACEITA_NAO_SEI.format(coluna=coluna.rotulo), campo=coluna.chave)
    marcas.add(coluna.nao_sei)
    return None


def _valor_da_pergunta(coluna: Coluna, texto: str) -> tuple[str | None, bool]:
    """O valor da resposta e se é "Não sei"; a opção vale sem caixa nem acento.

    Raises:
        RegraViolada: opção que não está na lista da pergunta.
    """
    if _mesma_opcao(texto, NAO_SEI):
        return None, True
    opcoes = opcoes_da_pergunta(coluna.pergunta) if coluna.pergunta else ()
    if opcoes:
        return Opcoes.de(coluna.rotulo, ((o, o) for o in opcoes)).achar(texto), False
    return texto, False


def _traduzir(
    chave: str,
    coluna: Coluna,
    texto: str,
    listas: ListasDaPlanilha,
    torre: str | None,
    campos: dict[str, Any],
) -> None:
    """Põe em `campos` o valor de uma célula, conferido na lista da coluna."""
    if chave in TEXTOS_DA_FICHA:
        campos[chave] = texto
    elif chave in LISTAS_DA_FICHA:
        opcoes: Opcoes = getattr(listas, LISTAS_DA_FICHA[chave])
        achado = opcoes.achar_varias(texto) if coluna.multipla else opcoes.achar(texto)
        campos[CAMPO_DA_LISTA.get(chave, chave)] = achado
    elif chave == "acesso":
        campos["acesso_canal"] = _canal(texto)
    elif chave in ("n2", "lider"):
        if torre is None:
            raise RegraViolada(
                f"{coluna.rotulo}: escolha a torre antes, na coluna Torre.", campo=chave
            )
        por_torre = listas.n2_por_torre if chave == "n2" else listas.lideres_por_torre
        achado = por_torre.get(torre, Opcoes(coluna.rotulo)).achar(texto)
        campos["n2_id" if chave == "n2" else "lider_da_torre_id"] = achado
    elif coluna.pessoa:
        _pessoa_do_responsavel(coluna, texto, listas, campos)


def _canal(texto: str) -> str:
    achados = [codigo for rotulo, codigo in CANAIS_DE_ACESSO.items() if _mesma_opcao(rotulo, texto)]
    if not achados:
        raise RegraViolada(
            "Acesso ou suporte: “" + texto + "” não está na lista. Escolha um valor da aba Listas.",
            campo="acesso",
        )
    return achados[0]


def faltas_da_linha_nova(celulas: Mapping[str, str]) -> list[str]:
    """Lista o que a linha nova precisa e não trouxe (nome, o que faz), como o modal pede.

    O resto do registro, torre e Owner inclusive, vira pendência da ficha. A descrição entra
    porque o banco não aceita ativo sem ela, e "Não sei" não vale como resposta.
    """
    return [
        POR_CHAVE[c].rotulo
        for c in OBRIGATORIAS_NA_LINHA_NOVA
        if not celulas.get(c) or _mesma_opcao(celulas[c], NAO_SEI)
    ]


def conferir_linha_nova(celulas: Mapping[str, str]) -> None:
    """Recusa a linha sem Código a que falta o mínimo para criar o ativo.

    Raises:
        RegraViolada: falta nome ou descrição, ou a descrição é curta demais.
    """
    if celulas.get("versao"):
        raise RegraViolada(SO_COM_CODIGO, campo="versao")
    faltas = faltas_da_linha_nova(celulas)
    if faltas:
        raise RegraViolada(
            "Linha nova sem " + ", ".join(faltas) + ". Para criar um ativo, preencha Nome e "
            "O que faz; o resto fica como pendência na ficha, e a classificação, a confirmar.",
            campo="nome",
        )
    if len(celulas["descricao"].strip()) < DESCRICAO_MINIMA:
        raise RegraViolada(
            f"O que faz: descreva com ao menos {DESCRICAO_MINIMA} caracteres.", campo="descricao"
        )


def corpo_do_ativo_novo(nome: str, gravacao: Gravacao) -> dict[str, Any]:
    """Monta o corpo do registro do ativo novo: o que a linha trouxe e a classificação a confirmar.

    A situação que a linha não traz fica sem resposta, e o que ela marca "Não sei" vai em
    `campos_nao_sei`. O fornecedor vai nas respostas do registro, como o modal o manda.
    """
    campos = dict(gravacao.campos)
    respostas = dict(CLASSIFICACAO_A_CONFIRMAR["respostas_do_registro"])
    if "fornecedor" in campos:
        respostas["fornecedor"] = campos.pop("fornecedor")
    return {
        **CLASSIFICACAO_A_CONFIRMAR,
        **campos,
        "respostas_do_registro": respostas,
        "nome": nome,
        "situacao": gravacao.campos.get("situacao"),
        "campos_nao_sei": sorted(gravacao.marcas),
    }


# -- o resultado de cada linha ----------------------------------------------------------------


@dataclass(frozen=True)
class ItemDaPlanilha:
    """O que a simulação ou a aplicação diz de uma linha (atualiza, cria, não muda, recusada)."""

    linha: int
    codigo: str | None
    nome: str
    acao: str
    #: Os rótulos das colunas que a linha muda.
    campos: tuple[str, ...] = ()
    motivo: str | None = None
    #: O que a linha trouxe e não gravou, sem recusá-la (as perguntas ignoradas da linha nova e
    #: as colunas que não são da planilha atual).
    aviso: str | None = None

    def com_aviso(self, aviso: str | None) -> ItemDaPlanilha:
        """Dá o item com mais um aviso, depois do que já tem (juntar, somar, acrescentar)."""
        if not aviso:
            return self
        return replace(self, aviso=f"{self.aviso} {aviso}" if self.aviso else aviso)

    def como_dicionario(self) -> dict[str, Any]:
        """O item no formato do contrato (JSON da API e do histórico)."""
        return {
            "linha": self.linha,
            "codigo": self.codigo,
            "nome": self.nome,
            "acao": self.acao,
            "campos": list(self.campos),
            "motivo": self.motivo,
            "aviso": self.aviso,
        }


def aviso_das_perguntas_ignoradas(
    celulas: Mapping[str, str], perguntas: Iterable[Coluna], fora: frozenset[str]
) -> str | None:
    """Avisa as perguntas da linha nova que valem só para um tipo (ignoradas, descartadas).

    Returns:
        O aviso com os cabeçalhos das colunas preenchidas e ignoradas, ou nulo se não há.
    """
    ignoradas = [c.rotulo for c in perguntas if c.chave in fora and celulas.get(c.chave)]
    return PERGUNTAS_IGNORADAS.format(colunas="; ".join(ignoradas)) if ignoradas else None


def rotulos_das_colunas(chaves: Iterable[str], perguntas: Sequence[Coluna] = ()) -> tuple[str, ...]:
    """Dá os cabeçalhos das colunas, na ordem da planilha (campos, rótulos).

    Args:
        perguntas: as colunas de pergunta da ficha da planilha, depois das fixas.
    """
    pedidas = set(chaves)
    return tuple(c.rotulo for c in (*COLUNAS, *perguntas) if c.chave in pedidas)


def resumo_dos_itens(itens: Iterable[ItemDaPlanilha]) -> dict[str, int]:
    """Conta as linhas por ação, com as quatro ações sempre presentes (resumo, contagem)."""
    contagem = dict.fromkeys(ACOES, 0)
    for item in itens:
        contagem[item.acao] += 1
    return contagem


def relatorio_em_csv(itens: Iterable[ItemDaPlanilha]) -> bytes:
    """Escreve o relatório da simulação ou da aplicação em CSV (relatório, motivos, linhas).

    Separado por ponto e vírgula, UTF-8 com BOM para o Excel. Todo texto que veio da planilha
    passa por `celula_de_planilha`, para não virar fórmula quando o relatório for aberto.
    """
    saida = io.StringIO()
    escritor = csv.writer(saida, delimiter=";", lineterminator="\r\n")
    escritor.writerow(["linha", "codigo", "nome", "acao", "campos", "motivo", "aviso"])
    for i in itens:
        escritor.writerow(
            [
                i.linha,
                celula_de_planilha(i.codigo),
                celula_de_planilha(i.nome),
                i.acao,
                celula_de_planilha(", ".join(i.campos)),
                celula_de_planilha(i.motivo),
                celula_de_planilha(i.aviso),
            ]
        )
    return b"\xef\xbb\xbf" + saida.getvalue().encode("utf-8")
