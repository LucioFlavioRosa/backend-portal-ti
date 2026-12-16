"""O arquivo .xlsx da planilha de ativos: gerar o download e ler o que a pessoa sobe."""

from __future__ import annotations

import io
import zipfile
from collections.abc import Sequence

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from app.dominio.erros import RegraViolada
from app.dominio.itens_do_inventario_ia import celula_de_planilha
from app.dominio.planilha_de_ativos import (
    ABA_DAS_INSTRUCOES,
    ABA_DAS_LISTAS,
    ABA_DOS_ATIVOS,
    CANAIS_DE_ACESSO,
    COLUNAS,
    LIMITE_DE_LINHAS,
    NAO_SE_APLICA,
    NAO_SEI,
    SEPARADOR,
    AtivoNaPlanilha,
    Coluna,
    ListasDaPlanilha,
    opcoes_da_pergunta,
    texto_da_celula,
)

#: Tudo o que o .xlsx descompactado pode ocupar: um arquivo pequeno que expande demais é recusado.
TETO_DESCOMPACTADO = 100 * 1024 * 1024
#: O que se lê da aba, contando as linhas e colunas vazias: o resto é ignorado ou recusado, e uma
#: dimensão declarada enorme não faz o arquivo gastar memória nem tempo.
LINHAS_FISICAS = 10 * LIMITE_DE_LINHAS
#: As colunas fixas e folga para as perguntas do registro e para colunas antigas ou a mais.
COLUNAS_FISICAS = 8 * len(COLUNAS)
NAO_E_XLSX = (
    "O arquivo não é uma planilha do Excel (.xlsx). Baixe a planilha do portal, edite no Excel "
    "e salve como “Pasta de Trabalho do Excel (.xlsx)”."
)
SEM_A_ABA = f"A planilha não tem a aba “{ABA_DOS_ATIVOS}”. Baixe a planilha do portal de novo."
LINHAS_DEMAIS = (
    f"A planilha tem mais de {LIMITE_DE_LINHAS} linhas preenchidas (ou linhas vazias demais). "
    f"Suba em partes de até {LIMITE_DE_LINHAS} linhas, cada uma com o cabeçalho."
)

_ESCURO = PatternFill("solid", fgColor="1F3864")
_CINZA = PatternFill("solid", fgColor="7F7F7F")
#: A célula da pergunta que não vale para a natureza do ativo: a subida a ignora.
_NAO_VALE = PatternFill("solid", fgColor="D9D9D9")

#: A aba "Como preencher", uma frase por linha.
INSTRUCOES = (
    "Como preencher a planilha de ativos",
    "",
    "1. Cada linha é um ativo. Mude só as células que precisam mudar e suba o arquivo em "
    "Administração > Importar planilha.",
    "2. Célula vazia mantém o valor que está no portal. Para apagar um valor, use a ficha.",
    f"3. Escreva “{NAO_SEI}” nas colunas Criticidade, Tempo limite de parada, Acesso ou "
    "suporte, Torre, N2 ou BP, Líder da torre, BP de negócio e nos responsáveis, quando "
    "ninguém sabe. O campo fica marcado como “Não sei”.",
    f"4. Escreva “{NAO_SE_APLICA}” no BP de negócio ou no Responsável de negócio quando o "
    "campo não se aplica ao ativo.",
    "5. Não mude as colunas Código, Versão e Nome de um ativo que já existe. A Versão diz "
    "qual era a ficha quando você baixou: se alguém a alterou no portal depois, a linha é "
    "recusada e as outras seguem.",
    "6. Para criar um ativo, deixe o Código e a Versão vazios e preencha Nome e O que faz. "
    "Torre, Owner e o que faltar viram pendência na ficha, e a classificação fica a "
    "confirmar.",
    "7. Owner, Responsável técnico e Responsável de negócio: escreva o e-mail da pessoa, ou o "
    "nome. Quem já tem e-mail no cadastro deve ser citada pelo e-mail. Para cadastrar uma "
    "pessoa nova, escreva “Nome <e-mail>”, ou só o nome. O Owner segue a mesma regra do "
    "responsável técnico: qualquer pessoa do cadastro, ou uma pessoa nova.",
    "8. Os valores válidos de cada coluna estão na aba Listas. N2 e líder valem para a torre "
    "da linha.",
    "9. Antes de aplicar, o portal simula e mostra o que cada linha faria. Nada muda sem a "
    "simulação, e o mesmo arquivo se aplica uma vez só, em até 24 horas.",
    f"10. Cada arquivo tem até {LIMITE_DE_LINHAS} linhas e 10 MB.",
    f"11. Funções de negócio e Onde roda aceitam várias escolhas da aba Listas na mesma "
    f"célula, separadas por “{SEPARADOR}”. A célula escrita troca todas as escolhas do "
    f"ativo. “{NAO_SEI}” vale sozinho.",
    "12. As colunas depois de Onde roda são as perguntas do registro do ativo, com o código "
    "da pergunta entre parênteses. A coluna que a planilha não tem (de uma planilha antiga, "
    "por exemplo) é ignorada, e a simulação avisa. As opções estão na aba Listas, e todas aceitam "
    f"“{NAO_SEI}”. Mês vai como aaaa-mm; número, só os algarismos.",
    "13. A célula cinza é de pergunta que não vale para o tipo do ativo: o que se escrever "
    "nela é ignorado.",
    "14. A pergunta com complemento tem uma segunda coluna, logo depois dela, com o "
    "complemento (por exemplo, a empresa terceira de quem dá suporte). O complemento só "
    "vale com a resposta preenchida, na planilha ou no portal. Na empresa terceira, "
    f"“{NAO_SEI}” marca o campo.",
    "15. Só aparecem as perguntas restritas que o seu perfil lê na ficha. A linha que "
    "preencher uma pergunta restrita a outro perfil é recusada.",
)


def _lista(valores: Sequence[str], *, com: Sequence[str] = ()) -> list[str]:
    return [*com, *dict.fromkeys(valores)]


def _colunas_da_aba_das_listas(
    listas: ListasDaPlanilha, perguntas: Sequence[Coluna]
) -> dict[str, list[str]]:
    """Os valores de cada coluna com lista, como a aba Listas os mostra."""
    todos_n2 = [r for o in listas.n2_por_torre.values() for r in o.rotulos]
    todos_lideres = [r for o in listas.lideres_por_torre.values() for r in o.rotulos]
    fixas = {
        "situacao": _lista(listas.situacoes.rotulos),
        "criticidade": _lista(listas.criticidades.rotulos, com=[NAO_SEI]),
        "tolerancia": _lista(listas.tolerancias.rotulos, com=[NAO_SEI]),
        "acesso": _lista(list(CANAIS_DE_ACESSO), com=[NAO_SEI]),
        "torre": _lista(listas.torres.rotulos, com=[NAO_SEI]),
        "n2": _lista(todos_n2, com=[NAO_SEI]),
        "lider": _lista(todos_lideres, com=[NAO_SEI]),
        "bp": _lista(listas.bps.rotulos, com=[NAO_SEI, NAO_SE_APLICA]),
        "tecnico": [NAO_SEI],
        "negocio": [NAO_SEI, NAO_SE_APLICA],
        "funcoes": _lista(listas.funcoes.rotulos, com=[NAO_SEI]),
        "hospedagens": _lista(listas.hospedagens.rotulos, com=[NAO_SEI]),
    }
    das_perguntas = {
        c.chave: _lista(opcoes_da_pergunta(c.pergunta), com=[NAO_SEI])
        for c in perguntas
        if c.pergunta and not c.complemento and opcoes_da_pergunta(c.pergunta)
    }
    return fixas | das_perguntas


def gerar(
    ativos: Sequence[AtivoNaPlanilha],
    listas: ListasDaPlanilha,
    perguntas: Sequence[Coluna] = (),
) -> bytes:
    """Gera o .xlsx do inventário: aba Ativos, aba Listas (listas suspensas) e Como preencher.

    O texto das células passa por `celula_de_planilha`, para o que parece fórmula não rodar
    quando o arquivo é aberto; a leitura tira essa proteção.

    Args:
        perguntas: as colunas de pergunta da ficha, depois das fixas (as que o papel lê).
    Returns:
        O conteúdo do arquivo.
    """
    colunas = (*COLUNAS, *perguntas)
    pasta = Workbook()
    aba = pasta.active
    aba.title = ABA_DOS_ATIVOS
    _escrever_ativos(aba, ativos, colunas)
    _escrever_listas(pasta.create_sheet(ABA_DAS_LISTAS), aba, listas, colunas)
    instrucoes = pasta.create_sheet(ABA_DAS_INSTRUCOES)
    for i, frase in enumerate(INSTRUCOES, start=1):
        celula = instrucoes.cell(row=i, column=1, value=frase)
        celula.alignment = Alignment(wrap_text=True, vertical="top")
    instrucoes.column_dimensions["A"].width = 120
    instrucoes["A1"].font = Font(bold=True, size=14)
    saida = io.BytesIO()
    pasta.save(saida)
    return saida.getvalue()


def _cabecalho(aba, coluna: int, rotulo: str):  # noqa: ANN001, ANN202
    """Escreve o cabeçalho como texto, mesmo o que começa por `=`: nunca vira fórmula.

    O cabeçalho volta igual na subida (ele identifica a coluna), então não ganha apóstrofo.
    """
    celula = aba.cell(row=1, column=coluna, value=rotulo)
    celula.data_type = "s"
    return celula


def _escrever_ativos(aba, ativos: Sequence[AtivoNaPlanilha], colunas: Sequence[Coluna]) -> None:  # noqa: ANN001
    for j, coluna in enumerate(colunas, start=1):
        cabecalho = _cabecalho(aba, j, coluna.rotulo)
        cabecalho.font = Font(bold=True, color="FFFFFF")
        cabecalho.fill = _ESCURO if coluna.editavel else _CINZA
        letra = get_column_letter(j)
        aba.column_dimensions[letra].width = min(40, max(16, len(coluna.rotulo) + 4))
        if coluna.chave != "versao":
            # Texto: o Excel não vira "00123" em 123 nem um código em data.
            aba.column_dimensions[letra].number_format = "@"
    for i, ativo in enumerate(ativos, start=2):
        for j, coluna in enumerate(colunas, start=1):
            texto = ativo.celula(coluna.chave)
            valor = ativo.versao if coluna.chave == "versao" else celula_de_planilha(texto)
            celula = aba.cell(row=i, column=j, value=valor or None)
            if coluna.chave in ativo.fora_da_natureza:
                celula.fill = _NAO_VALE
    aba.freeze_panes = "D2"
    aba.auto_filter.ref = f"A1:{get_column_letter(len(colunas))}{max(len(ativos), 1) + 1}"


def _escrever_listas(aba, dos_ativos, listas: ListasDaPlanilha, colunas: Sequence[Coluna]) -> None:  # noqa: ANN001
    """Escreve a aba Listas e liga cada coluna da aba Ativos à lista dela."""
    posicao = {c.chave: j for j, c in enumerate(colunas, start=1)}
    por_chave = {c.chave: c for c in colunas}
    perguntas = [c for c in colunas if c.pergunta]
    listas_das_colunas = _colunas_da_aba_das_listas(listas, perguntas)
    for j, (chave, valores) in enumerate(listas_das_colunas.items(), start=1):
        coluna = por_chave[chave]
        titulo = _cabecalho(aba, j, coluna.rotulo)
        titulo.font = Font(bold=True)
        aba.column_dimensions[get_column_letter(j)].width = 28
        for i, valor in enumerate(valores, start=2):
            aba.cell(row=i, column=j, value=celula_de_planilha(valor))
        letra = get_column_letter(j)
        # Aviso, não bloqueio: N2 e líder valem por torre, nome de pessoa se digita, e a
        # célula de várias escolhas junta itens da lista.
        regra = DataValidation(
            type="list",
            formula1=f"={ABA_DAS_LISTAS}!${letra}$2:${letra}${len(valores) + 1}",
            allow_blank=True,
            errorStyle="warning",
            showErrorMessage=not (coluna.pessoa or coluna.multipla),
        )
        na_aba = get_column_letter(posicao[chave])
        regra.add(f"{na_aba}2:{na_aba}{LIMITE_DE_LINHAS + 1}")
        dos_ativos.add_data_validation(regra)


def ler(conteudo: bytes) -> tuple[list[object], list[tuple[int, list[object]]]]:
    """Lê a aba Ativos do arquivo que subiu (cabeçalho e linhas com algum valor, com o número).

    Fórmula vale pelo último valor calculado; sem ele, a célula é vazia.

    Returns:
        O cabeçalho e as linhas não vazias, cada uma com o número dela na planilha.
    Raises:
        RegraViolada: não é .xlsx, expande demais, não tem a aba Ativos ou passa do teto de linhas.
    """
    _conferir_que_e_xlsx(conteudo)
    try:
        pasta = load_workbook(io.BytesIO(conteudo), read_only=True, data_only=True)
        try:
            return _linhas_da_aba(pasta)
        finally:
            pasta.close()
    except RegraViolada:
        raise
    except Exception as erro:  # noqa: BLE001 - XML malformado ou hostil também é "não é xlsx"
        raise RegraViolada(NAO_E_XLSX) from erro


def _linhas_da_aba(pasta: Workbook) -> tuple[list[object], list[tuple[int, list[object]]]]:
    """Lê a aba Ativos dentro dos limites físicos (linhas e colunas), sem depender da dimensão."""
    if ABA_DOS_ATIVOS not in pasta.sheetnames:
        raise RegraViolada(SEM_A_ABA)
    aba = pasta[ABA_DOS_ATIVOS]
    if (aba.max_row or 0) > LINHAS_FISICAS:
        raise RegraViolada(LINHAS_DEMAIS)
    linhas = aba.iter_rows(max_row=LINHAS_FISICAS, max_col=COLUNAS_FISICAS, values_only=True)
    cabecalho = list(next(linhas, ()))
    achadas: list[tuple[int, list[object]]] = []
    for numero, valores in enumerate(linhas, start=2):
        if not any(texto_da_celula(v) for v in valores):
            continue
        if len(achadas) >= LIMITE_DE_LINHAS:
            raise RegraViolada(LINHAS_DEMAIS)
        achadas.append((numero, list(valores)))
    return cabecalho, achadas


def _conferir_que_e_xlsx(conteudo: bytes) -> None:
    if not conteudo.startswith(b"PK\x03\x04"):
        raise RegraViolada(NAO_E_XLSX)
    try:
        with zipfile.ZipFile(io.BytesIO(conteudo)) as zip_:
            partes = zip_.infolist()
            nomes = {p.filename for p in partes}
            if "xl/workbook.xml" not in nomes:
                raise RegraViolada(NAO_E_XLSX)
            if sum(p.file_size for p in partes) > TETO_DESCOMPACTADO:
                raise RegraViolada(
                    "O arquivo é grande demais depois de aberto. Suba só a aba Ativos, sem "
                    "imagens nem formatação extra."
                )
    except zipfile.BadZipFile as erro:
        raise RegraViolada(NAO_E_XLSX) from erro
