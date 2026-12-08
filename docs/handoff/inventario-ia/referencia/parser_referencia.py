#!/usr/bin/env python3
"""Parser de referência dos arquivos que alimentam o Inventário de Agentes de IA.

Só usa a biblioteca padrão. Serve como especificação executável das regras de leitura descritas em
docs/03-arquivos-de-entrada.md: detecção do tipo pelo cabeçalho, conversão de datas e números,
normalização de identificadores e avisos de qualidade. As chaves de cada linha devolvida são os
nomes das colunas das tabelas em banco/schema.sql.

Uso:
    python parser_referencia.py <arquivo> [--tipo TIPO] [--jsonl saida.jsonl]

Foi validado contra os exports reais de 24/11/2026 (ver referencia/valores-de-conferencia.json).
A implementação final deve seguir a linguagem e os padrões do backend do portal; este arquivo é a
referência de comportamento, não um módulo a ser copiado sem adaptação.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

GUID_NULO = "00000000-0000-0000-0000-000000000000"
MESES_PT = {
    "jan": 1,
    "fev": 2,
    "mar": 3,
    "abr": 4,
    "mai": 5,
    "jun": 6,
    "jul": 7,
    "ago": 8,
    "set": 9,
    "out": 10,
    "nov": 11,
    "dez": 12,
}


@dataclass
class Resultado:
    tipo: str
    linhas: list[dict] = field(default_factory=list)
    rejeitadas: list[dict] = field(default_factory=list)  # {"linha": n, "motivo": "..."}
    avisos: list[dict] = field(
        default_factory=list
    )  # {"codigo": "...", "mensagem": "...", "linhas": n}
    periodo_inicio: str | None = None
    periodo_fim: str | None = None


# --------------------------------------------------------------------------- conversões
def texto(v):
    v = (v or "").strip()
    return v or None


def guid(v):
    v = (v or "").strip().lower()
    return None if not v or v == GUID_NULO else v


def minusculo(v):
    v = (v or "").strip().lower()
    return v or None


def sim(v):
    return (v or "").strip().lower() in ("yes", "true", "sim")


def inteiro(v):
    v = (v or "").strip()
    return int(v) if v else None


def inteiro_ptbr(v):
    """'2.587' -> 2587 (ponto é separador de milhar nos relatórios em português)."""
    v = (v or "").strip().replace(".", "")
    return int(v) if v else None


def decimal(v):
    """Ponto é separador decimal nos relatórios de consumo e no inventário ('3006.12')."""
    v = (v or "").strip().rstrip("%")
    return float(v) if v else None


def lista(v, sep=";"):
    return [p.strip() for p in (v or "").split(sep) if p.strip()]


def data_hora_utc(v):
    """'2026-11-23 16:27:23Z' -> '2026-11-23T16:27:23+00:00'."""
    v = (v or "").strip()
    if not v:
        return None
    return dt.datetime.strptime(v, "%Y-%m-%d %H:%M:%SZ").replace(tzinfo=dt.UTC).isoformat()


def data_de_data_hora_utc(v):
    v = data_hora_utc(v)
    return v[:10] if v else None


def data_pt_extenso(v):
    """'24 de nov. de 2026' -> '2026-11-24'."""
    m = re.fullmatch(r"(\d{1,2}) de ([a-zç]{3})\.? de (\d{4})", (v or "").strip().lower())
    if not m or m.group(2) not in MESES_PT:
        raise ValueError(f"data em formato inesperado: {v!r}")
    return dt.date(int(m.group(3)), MESES_PT[m.group(2)], int(m.group(1))).isoformat()


def data_us(v):
    """'5/29/2026 12:00:00 AM' -> '2026-05-29'."""
    return dt.datetime.strptime((v or "").strip(), "%m/%d/%Y %I:%M:%S %p").date().isoformat()


def ler_csv(conteudo: bytes):
    """UTF-8 com BOM, vírgula como separador, campos entre aspas podem ter quebras de linha."""
    leitor = csv.reader(io.StringIO(conteudo.decode("utf-8-sig"), newline=""))
    cabecalho = [c.strip() for c in next(leitor)]
    for n, valores in enumerate(leitor, start=2):
        if not any(v.strip() for v in valores):
            continue
        yield n, dict(zip(cabecalho, valores, strict=False)), len(valores) != len(cabecalho)


def cabecalho_de(conteudo: bytes):
    return [
        c.strip()
        for c in next(
            csv.reader(
                io.StringIO(conteudo[:20000].decode("utf-8-sig", errors="replace"), newline="")
            )
        )
    ]


# --------------------------------------------------------------------------- tipos de arquivo
# Para cada tipo: colunas que precisam existir no cabeçalho (assinatura). A detecção usa só o
# cabeçalho, porque os nomes de arquivo mudam a cada exportação (' 2', '(1)', data e hora).
ASSINATURAS = {
    "inventario_agentes": ["Title ID", "Bot Id", "Publisher Type", "Platform", "Creator UPN"],
    "declarativos_usuarios_agentes": [
        "ID do Agente",
        "Nome do agente",
        "Tipo de criador",
        "Nome de usuário",
        "Respostas enviadas aos usuários",
    ],
    "declarativos_agentes": [
        "ID do Agente",
        "Nome do agente",
        "Tipo de criador",
        "Usuários ativos (licenciados)",
        "Respostas enviadas aos usuários",
    ],
    "declarativos_usuarios": [
        "Nome de usuário",
        "Nome de exibição",
        "Número de agentes usados",
        "Respostas de agente recebidas",
    ],
    "usuarios_ativos": [
        "User Principal Name",
        "Total Agents Used",
        "Total Sessions",
        "Last Activity Date",
    ],
    "consumo_ambiente": [
        "BillingPlan Id",
        "Environment Id",
        "Capacity Type",
        "Prepaid Consumed Quantity",
        "Usage Date",
    ],
    "consumo_agente": [
        "Agent Name",
        "Agent Id",
        "Product",
        "AI Feature/Billable Feature",
        "Billed credit",
        "Non-billed credit",
    ],
    "consumo_usuario": [
        "User Id",
        "User Email",
        "Agent Id",
        "Billable credit used",
        "Credits used",
        "M365 Copilot Licensed",
    ],
}


def detectar_tipo(conteudo: bytes, nome_arquivo: str = "") -> str | None:
    if nome_arquivo.lower().endswith((".html", ".htm")) or conteudo[
        :200
    ].lstrip().lower().startswith(b"<!doctype html"):
        return "classificacao_base360" if b'id="mainData"' in conteudo else None
    try:
        cab = set(cabecalho_de(conteudo))
    except Exception:
        return None
    for tipo, colunas in ASSINATURAS.items():
        if all(c in cab for c in colunas):
            return tipo
    return None


# --------------------------------------------------------------------------- parsers
def _fechar(res: Resultado, datas):
    datas = sorted(d for d in datas if d)
    if datas:
        res.periodo_inicio, res.periodo_fim = datas[0][:10], datas[-1][:10]
    return res


def _com_tratamento(res, n, fn):
    try:
        res.linhas.append(fn())
    except Exception as e:  # linha rejeitada não derruba o arquivo
        res.rejeitadas.append({"linha": n, "motivo": str(e)})


INVENTARIO_SEM_USO = [
    "Can read OneDrive files",
    "OneDrive files",
    "OneDrive sites",
    "Can read Sharepoint sites and files",
    "Sharepoint files",
    "Sharepoint sites",
    "Graph connector details",
    "Suggested Prompts",
    "Tags",
]


def ler_inventario_agentes(conteudo: bytes) -> Resultado:
    res = Resultado("inventario_agentes")
    vistos = set()
    for n, r, torto in ler_csv(conteudo):

        def linha(r=r, n=n):
            title_id = texto(r["Title ID"])
            if not title_id:
                raise ValueError("Title ID vazio")
            if title_id in vistos:
                raise ValueError(f"Title ID repetido: {title_id}")
            vistos.add(title_id)
            acoes = texto(r.get("Custom action list"))
            return {
                "title_id": title_id,
                "nome": texto(r["Name"]),
                "status": texto(r["Status"]),  # Available | Draft | Not activated
                "canais": lista(r.get("Channel")),
                "criado_em": data_hora_utc(r["Date created"]),
                "modificado_em": data_hora_utc(r["Last Modified"]),
                "publisher": texto(r.get("Publisher")),
                "publisher_type": texto(
                    r["Publisher Type"]
                ),  # Shared | FirstParty | ThirdParty | LOB
                "versao": texto(r.get("Version")),
                "owner_upn": minusculo(r.get("Owner")),
                "descricao": texto(r.get("Description")),
                "plataforma": texto(r.get("Platform")),  # vazio para agentes de catálogo
                "creator_id": guid(r.get("Creator Id")),
                "creator_upn": minusculo(r.get("Creator UPN")),
                "environment_id": minusculo(r.get("Environment Id")),
                "bot_id": guid(r.get("Bot Id")),
                "foundry_resource_id": texto(r.get("Foundry resource Id")),
                "tem_custom_actions": sim(r.get("Custom actions")),
                "custom_actions": json.loads(acoes) if acoes else [],
                "entra_agent_id": guid(r.get("Entra agent ID")),
                "sensibilidade": texto(r.get("Sensitivity")),
                "le_sharepoint_onedrive": sim(r.get("Can read OneDrive and Sharepoint items")),
                "itens_sharepoint_onedrive": lista(r.get("OneDrive and Sharepoint items")),
                "pode_graph_connector": sim(r.get("Can extend to Graph connector")),
                "gera_imagens": sim(r.get("Can generate images using user prompt")),
                "usa_code_interpreter": sim(r.get("Can use code interpreter")),
                "tem_arquivos": sim(r.get("Contains uploaded files")),
                "arquivos_carregados": lista(r.get("Uploaded files")),
                "instrucoes": texto(r.get("Instructions")),
                "grupos_compartilhados": inteiro(r.get("Groups shared")),
                "usuarios_compartilhados": inteiro(r.get("Users shared")),
                "deployment": texto(r.get("Deployment")),
                "run_time": decimal(r.get("Run Time")),
                "riscos": inteiro(r.get("Risks")),
                "usuarios_ativos": inteiro(r.get("Active Users")),
                "total_sessoes": inteiro(r.get("Total sessions")),
                "taxa_excecao_pct": decimal(r.get("Exception rate")),
                "ultimo_uso": data_de_data_hora_utc(r.get("Last used")),
                "colunas_extras": {c: r[c] for c in INVENTARIO_SEM_USO if (r.get(c) or "").strip()},
                "linha_origem": n,
            }

        if torto:
            res.rejeitadas.append(
                {"linha": n, "motivo": "número de colunas diferente do cabeçalho"}
            )
            continue
        _com_tratamento(res, n, linha)
    if res.linhas and not any(linha["sensibilidade"] for linha in res.linhas):
        res.avisos.append(
            {
                "codigo": "sensibilidade_vazia",
                "mensagem": "Nenhum agente traz rótulo de sensibilidade.",
                "linhas": len(res.linhas),
            }
        )
    return _fechar(res, [linha["criado_em"] for linha in res.linhas])


def ler_declarativos_agentes(conteudo: bytes) -> Resultado:
    res = Resultado("declarativos_agentes")
    for n, r, _ in ler_csv(conteudo):
        _com_tratamento(
            res,
            n,
            lambda r=r: {
                "agent_id": texto(r["ID do Agente"]),
                "nome": texto(r["Nome do agente"]),
                "tipo_criador": texto(r["Tipo de criador"]),
                "usuarios_ativos_licenciados": inteiro_ptbr(r["Usuários ativos (licenciados)"])
                or 0,
                "usuarios_ativos_nao_licenciados": inteiro_ptbr(
                    r["Usuários ativos (não licenciados)"]
                )
                or 0,
                "respostas": inteiro_ptbr(r["Respostas enviadas aos usuários"]) or 0,
                "ultima_atividade": data_pt_extenso(r["Data da última atividade (UTC)"]),
            },
        )
    return _fechar(res, [linha["ultima_atividade"] for linha in res.linhas])


def ler_declarativos_usuarios(conteudo: bytes) -> Resultado:
    res = Resultado("declarativos_usuarios")
    for n, r, _ in ler_csv(conteudo):
        _com_tratamento(
            res,
            n,
            lambda r=r: {
                "upn": minusculo(r["Nome de usuário"]),
                "nome_exibicao": texto(r["Nome de exibição"]),
                "agentes_usados": inteiro_ptbr(r["Número de agentes usados"]) or 0,
                "respostas": inteiro_ptbr(r["Respostas de agente recebidas"]) or 0,
                "ultima_atividade": data_pt_extenso(r["Data da última atividade (UTC)"]),
            },
        )
    return _fechar(res, [linha["ultima_atividade"] for linha in res.linhas])


def ler_declarativos_usuarios_agentes(conteudo: bytes) -> Resultado:
    res = Resultado("declarativos_usuarios_agentes")
    for n, r, _ in ler_csv(conteudo):
        _com_tratamento(
            res,
            n,
            lambda r=r: {
                "agent_id": texto(r["ID do Agente"]),
                "nome_agente": texto(r["Nome do agente"]),
                "tipo_criador": texto(r["Tipo de criador"]),
                "upn": minusculo(r["Nome de usuário"]),
                "respostas": inteiro_ptbr(r["Respostas enviadas aos usuários"]) or 0,
                "ultima_atividade": data_pt_extenso(r["Data da última atividade (UTC)"]),
            },
        )
    return _fechar(res, [linha["ultima_atividade"] for linha in res.linhas])


def ler_usuarios_ativos(conteudo: bytes) -> Resultado:
    """A data vem em dois formatos no mesmo arquivo:
    'dd/MM/yyyy HH:mm:ss' e, quando o dia é <= 12, 'yyyy-dd-MM' (dia e mês trocados, sem hora).
    Regra: lê primeiro as linhas do formato completo para conhecer a janela do arquivo; cada linha
    curta é lida como yyyy-dd-MM e, se cair fora da janela (com 31 dias de folga), como yyyy-MM-dd.
    Se nenhuma leitura cair na janela, a linha é rejeitada."""
    res = Resultado("usuarios_ativos")
    brutas = list(ler_csv(conteudo))
    completas = []
    for _, r, _ in brutas:
        try:
            completas.append(
                dt.datetime.strptime(r["Last Activity Date"].strip(), "%d/%m/%Y %H:%M:%S")
            )
        except ValueError:
            pass
    folga = dt.timedelta(days=31)
    ini = (min(completas) - folga) if completas else None
    fim = (max(completas) + folga) if completas else None
    corrigidas = 0
    for n, r, _ in brutas:

        def linha(r=r):
            nonlocal corrigidas
            bruto, corrigida = r["Last Activity Date"].strip(), False
            try:
                quando = dt.datetime.strptime(bruto, "%d/%m/%Y %H:%M:%S")
            except ValueError:
                m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", bruto)
                if not m:
                    raise ValueError(f"data em formato inesperado: {bruto!r}") from None
                ano, a, b = map(int, m.groups())
                candidatas = []
                for dia, mes in ((a, b), (b, a)):  # primeiro yyyy-dd-MM, depois yyyy-MM-dd
                    try:
                        candidatas.append(dt.datetime(ano, mes, dia))
                    except ValueError:
                        pass
                na_janela = [c for c in candidatas if ini is None or ini <= c <= fim]
                if not na_janela:
                    raise ValueError(f"data fora da janela do arquivo: {bruto!r}") from None
                quando, corrigida = na_janela[0], True
                corrigidas += 1
            return {
                "upn": minusculo(r["User Principal Name"]),
                "agentes_usados": inteiro(r["Total Agents Used"]) or 0,
                "sessoes": inteiro(r["Total Sessions"]) or 0,
                "ultima_atividade": quando.isoformat(),  # horário local do export, sem fuso
                "data_corrigida": corrigida,
            }

        _com_tratamento(res, n, linha)
    if corrigidas:
        res.avisos.append(
            {
                "codigo": "data_dia_mes_trocados",
                "mensagem": (
                    "Linhas com a última atividade no formato AAAA-DD-MM foram convertidas."
                ),
                "linhas": corrigidas,
            }
        )
    return _fechar(res, [linha["ultima_atividade"] for linha in res.linhas])


def ler_consumo_ambiente(conteudo: bytes) -> Resultado:
    res = Resultado("consumo_ambiente")
    for n, r, _ in ler_csv(conteudo):
        _com_tratamento(
            res,
            n,
            lambda r=r: {
                "billing_plan_id": guid(r["BillingPlan Id"]),
                "billing_plan_nome": texto(r["BillingPlan Name"]),
                "environment_id": minusculo(r["Environment Id"]),
                "environment_nome": texto(r["Environment Name"]),
                "tipo_capacidade": texto(r["Capacity Type"]),
                "quantidade_contratada": decimal(r["Entitled Quantity"]) or 0.0,
                "consumo_pre_pago": decimal(r["Prepaid Consumed Quantity"]) or 0.0,
                "consumo_payg": decimal(r["Pay as you go Consumed Quantity"]) or 0.0,
                "data_uso": data_us(r["Usage Date"]),
            },
        )
    return _fechar(res, [linha["data_uso"] for linha in res.linhas])


def ler_consumo_agente(conteudo: bytes) -> Resultado:
    res = Resultado("consumo_agente")
    for n, r, _ in ler_csv(conteudo):
        _com_tratamento(
            res,
            n,
            lambda r=r, n=n: {
                "linha_origem": n,
                "agent_nome": texto(r["Agent Name"]),
                "agent_id": minusculo(r["Agent Id"]),
                "produto": texto(r["Product"]),  # Copilot Studio | Power Automate
                "recurso": texto(r["AI Feature/Billable Feature"]),
                "creditos_faturados": decimal(r["Billed credit"]) or 0.0,
                "creditos_nao_faturados": decimal(r["Non-billed credit"]) or 0.0,
                "canal": texto(r["Channel"]),
                "fontes_conhecimento": texto(r["Knowledge Sources"]),
                "ferramenta": texto(r["Tool Used"]),
                "modelo_llm": texto(r["LLM Model"]),
                "cenario": texto(r["Scenario Name"]),
                "environment_id": minusculo(r["Environment Id"]),
                "environment_nome": texto(r["Environment Name"]),
            },
        )
    return res


def ler_consumo_usuario(conteudo: bytes) -> Resultado:
    res = Resultado("consumo_usuario")
    sem_usuario = 0
    for n, r, _ in ler_csv(conteudo):

        def linha(r=r, n=n):
            nonlocal sem_usuario
            uid = guid(r["User Id"])
            sem_usuario += uid is None
            return {
                "linha_origem": n,
                "user_id": uid,  # GUID nulo vira NULL: consumo sem usuário atribuído
                "user_email": minusculo(r["User Email"]),
                "agent_id": minusculo(r["Agent Id"]),
                "agent_nome": texto(r["Agent Name"]),
                "creditos_faturaveis": decimal(r["Billable credit used"]) or 0.0,
                "creditos_usados": decimal(r["Credits used"]) or 0.0,
                "licenca_m365_copilot": sim(r["M365 Copilot Licensed"]),
            }

        _com_tratamento(res, n, linha)
    if sem_usuario:
        res.avisos.append(
            {
                "codigo": "consumo_sem_usuario",
                "mensagem": "Linhas de consumo sem usuário atribuído.",
                "linhas": sem_usuario,
            }
        )
    return res


def ler_classificacao_base360(conteudo: bytes) -> Resultado:
    """O painel Base360 é um HTML com dois blocos JSON embutidos.

    mainData traz os confirmados e cutData os recortados.
    """
    res = Resultado("classificacao_base360")
    html = conteudo.decode("utf-8", errors="replace")
    for bloco in ("mainData", "cutData"):
        m = re.search(rf'<script id="{bloco}" type="application/json">(.*?)</script>', html, re.S)
        if not m:
            raise ValueError(f"bloco {bloco} não encontrado no HTML")
        for n, r in enumerate(json.loads(m.group(1)), start=1):
            chave = r.get("Agent_ID_Canonico")
            if not chave:
                res.rejeitadas.append({"linha": n, "motivo": f"{bloco}: sem Agent_ID_Canonico"})
                continue
            res.linhas.append(
                {
                    "agent_id_canonico": chave,
                    "title_id": texto(r.get("Title_ID")),
                    "agent_id_consumo": minusculo(r.get("Agent_ID_Consumo")),
                    "nome": texto(r.get("Nome")),
                    "grupo_criterio_c": texto(
                        r.get("Grupo_Criterio_C")
                    ),  # Universo AEGEA confirmado | Agentes recortados
                    "motivo_recorte": texto(r.get("Motivo_Recorte")),
                    "camada_tecnologica": texto(r.get("Camada_Tecnologica")),
                    "categoria": texto(r.get("Categoria_Matriz")),
                    "categoria_secundaria": texto(r.get("Categoria_Secundaria")),
                    "eixo_valor": texto(r.get("Eixo_Valor")),
                    "confianca_categoria": texto(r.get("Confianca_Categoria")),
                    "confianca_eixo": texto(r.get("Confianca_Eixo")),
                    "justificativa": texto(r.get("Justificativa_Classificacao")),
                }
            )
    return res


PARSERS = {
    "inventario_agentes": ler_inventario_agentes,
    "declarativos_agentes": ler_declarativos_agentes,
    "declarativos_usuarios": ler_declarativos_usuarios,
    "declarativos_usuarios_agentes": ler_declarativos_usuarios_agentes,
    "usuarios_ativos": ler_usuarios_ativos,
    "consumo_ambiente": ler_consumo_ambiente,
    "consumo_agente": ler_consumo_agente,
    "consumo_usuario": ler_consumo_usuario,
    "classificacao_base360": ler_classificacao_base360,
}


def ler(conteudo: bytes, nome_arquivo: str = "", tipo: str | None = None) -> Resultado:
    tipo = tipo or detectar_tipo(conteudo, nome_arquivo)
    if tipo not in PARSERS:
        raise ValueError("tipo de arquivo não reconhecido pelo cabeçalho")
    return PARSERS[tipo](conteudo)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("arquivo")
    ap.add_argument("--tipo", choices=sorted(PARSERS))
    ap.add_argument("--jsonl", help="grava as linhas lidas, uma por linha, em JSON")
    a = ap.parse_args()
    caminho = Path(a.arquivo)
    res = ler(caminho.read_bytes(), caminho.name, a.tipo)
    if a.jsonl:
        with open(a.jsonl, "w", encoding="utf-8") as f:
            for linha in res.linhas:
                f.write(json.dumps(linha, ensure_ascii=False) + "\n")
    print(
        json.dumps(
            {
                "arquivo": caminho.name,
                "tipo": res.tipo,
                "linhas": len(res.linhas),
                "rejeitadas": len(res.rejeitadas),
                "avisos": res.avisos,
                "periodo": [res.periodo_inicio, res.periodo_fim],
                "exemplos_rejeitadas": res.rejeitadas[:3],
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    sys.exit(main())
