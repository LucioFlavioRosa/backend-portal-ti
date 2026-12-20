"""Aplicar a coleta da Azure e do Entra ID nos ativos casados (varreduras brutas, etapa 3).

Roda só ao aplicar a importação, dentro da trava dela. Tudo o que vira resposta é sugestão a
confirmar (onde roda, ligações); detalhes e login são fotografias da coleta mais nova. Nenhum
ativo é criado e nenhuma resposta de gente é sobrescrita.
"""

from __future__ import annotations

from collections import Counter
from datetime import date
from uuid import UUID

from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import Ativo, LoginDoAtivo
from app.casos_de_uso import sugestoes_da_varredura as sv
from app.casos_de_uso.importar_detalhes_da_varredura import gravar_objetos
from app.dominio.detalhes_da_varredura import ObjetoLido
from app.dominio.detalhes_da_varredura import Resultado as ResultadoDosDetalhes
from app.dominio.detalhes_da_varredura import decidir as decidir_a_coleta
from app.dominio.leitores.azure import FONTE as AZURE
from app.dominio.leitores.azure import LigacaoDaColeta, RecursoLido, evidencia_da_hospedagem
from app.dominio.leitores.coleta_azure_entra import ColetaAzureEntra
from app.dominio.leitores.entra import FONTE as ENTRA
from app.dominio.login import LoginDaColeta
from app.dominio.varredura import Resultado, Sugestao, rotulo_da_fonte

HOSPEDAGEM_DA_AZURE = "azure"
_MUDOU = (Resultado.SUGERIDA, Resultado.SUBSTITUIU)


def _objeto(r: RecursoLido, coletado_em: date) -> ObjetoLido:
    return ObjetoLido(
        ativo="",
        outro=None,
        ligacao=r.ligacao,
        objeto=r.objeto,
        schema_pai=None,
        nome=r.nome,
        ambiente=r.ambiente,
        atualizado_ou_executado_em=None,
        execucoes_90d=None,
        ultimo_resultado=None,
        acessos_90d=None,
        pessoas_90d=None,
        servicos_90d=None,
        detalhe=r.detalhe,
        fonte=AZURE,
        coletado_em=coletado_em,
    )


def aplicar_recursos(
    sessao: Session, a: Ativo, recursos: list[RecursoLido], coletado_em: date
) -> tuple[ResultadoDosDetalhes, Resultado]:
    """Grava os recursos do ativo nos detalhes da Azure e sugere "Nuvem Aegea (Azure)".

    Returns:
        O resultado dos detalhes (gravado, igual, ignorado) e o da sugestão de onde roda.
    """
    if not recursos:
        raise ValueError("Sem recursos para aplicar.")
    detalhes = gravar_objetos(
        sessao, a.id, AZURE, [_objeto(r, coletado_em) for r in recursos]
    )
    hospedagem = sv.sugerir_hospedagem(
        sessao,
        a,
        [HOSPEDAGEM_DA_AZURE],
        Sugestao(
            valor=HOSPEDAGEM_DA_AZURE,
            fonte=AZURE,
            em=coletado_em,
            evidencia=evidencia_da_hospedagem(recursos),
        ),
    )
    return detalhes, hospedagem


def aplicar_ligacao(
    sessao: Session, origem: Ativo, destino_id: UUID, lig: LigacaoDaColeta, coletado_em: date
) -> Resultado:
    """Sugere a ligação de dados origem → destino, a confirmar, com a evidência da coleta.

    A mesma ligação já declarada fica igual; a descartada não volta (regras do V2).
    """
    return sv.sugerir_dependencia(
        sessao,
        origem,
        sv.DependenciaSugerida(tipo="dados", origem_id=origem.id, destino_id=destino_id),
        Sugestao(valor=str(destino_id), fonte=AZURE, em=coletado_em, evidencia=lig.evidencia()),
    )


def _mesmo_login(atual: LoginDoAtivo, novo: LoginDaColeta, coletado_em: date) -> bool:
    return (
        atual.coletado_em,
        atual.periodo_dias,
        atual.sucesso,
        atual.falha,
        atual.ultimo_login,
    ) == (coletado_em, novo.periodo_dias, novo.sucesso, novo.falha, novo.ultimo_login)


def aplicar_login(
    sessao: Session,
    ativo_id: UUID,
    login: LoginDaColeta,
    coletado_em: date,
    importacao_id: UUID | None = None,
) -> ResultadoDosDetalhes:
    """Grava o login do ativo pelo Entra ID (sucesso, falha, último login) da coleta mais nova.

    A coleta mais nova substitui a anterior inteira; a mais antiga é ignorada; a mesma, igual.
    "Pessoas distintas" fica nulo: os arquivos não trazem (decisão Q4).
    """
    if login.vazio():
        return ResultadoDosDetalhes.IGUAL
    atual = sessao.get(LoginDoAtivo, (ativo_id, ENTRA))
    resultado = decidir_a_coleta(
        atual.coletado_em if atual else None,
        coletado_em,
        igual=atual is not None and _mesmo_login(atual, login, coletado_em),
    )
    if resultado is not ResultadoDosDetalhes.GRAVADO:
        return resultado
    if atual is None:
        atual = LoginDoAtivo(ativo_id=ativo_id, fonte=ENTRA)
        sessao.add(atual)
    atual.periodo_dias = login.periodo_dias
    atual.sucesso, atual.falha = login.sucesso, login.falha
    atual.ultimo_login, atual.pessoas_distintas = login.ultimo_login, None
    atual.coletado_em, atual.importacao_id = coletado_em, importacao_id
    sessao.flush()
    return resultado


def aplicar_coleta(
    sessao: Session,
    coleta: ColetaAzureEntra,
    coletado_em: date,
    importacao_id: UUID | None = None,
) -> Counter:
    """Aplica o resultado já casado da coleta, ativo por ativo (recursos, ligações, login).

    Returns:
        Quantos de cada resultado, para o resumo da aplicação (só números).
    """
    total: Counter = Counter()
    for ativo_id, do in coleta.ativos.items():
        a = sessao.get(Ativo, UUID(ativo_id))
        if a is None:
            total["ativo_nao_encontrado"] += 1
            continue
        sugestoes = divergencias = 0
        if do.recursos:
            detalhes, hospedagem = aplicar_recursos(
                sessao, a, list(do.recursos.values()), coletado_em
            )
            total[f"recursos_{detalhes}"] += 1
            total[f"hospedagem_{hospedagem}"] += 1
            sugestoes += hospedagem in _MUDOU
            divergencias += hospedagem is Resultado.DIVERGENCIA
        for destino, lig in sorted(do.envia_para.items()):
            r = aplicar_ligacao(sessao, a, UUID(destino), lig, coletado_em)
            total[f"ligacao_{r}"] += 1
            sugestoes += r in _MUDOU
        if not do.login.vazio():
            r_login = aplicar_login(sessao, a.id, do.login, coletado_em, importacao_id)
            total[f"login_{r_login}"] += 1
        if sugestoes or divergencias:
            sv.registrar_evento_da_rodada(
                sessao, a, rotulo_da_fonte(AZURE), coletado_em, sugestoes, divergencias
            )
    return total
