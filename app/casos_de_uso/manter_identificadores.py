"""Adicionar e remover identificadores técnicos (varreduras na plataforma, V1).

Não mexe na `versao` do ativo nem no selo: o identificador é um apontamento, não um fato da
ficha. O histórico registra a ferramenta, nunca o valor.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.banco.gravar import inserir
from app.banco.tabelas_ativos import AtivoEvento, AtivoIdentificador
from app.banco.tabelas_vocabulario import TipoDeIdentificador as TipoNoBanco
from app.casos_de_uso.consultar_identificadores import do_ativo, outros_ativos
from app.casos_de_uso.ler_ficha import alvo_do_autor, buscar_ativo
from app.dominio.erros import Conflito, NaoEncontrado, RegraViolada
from app.dominio.identidade import UsuarioAtual
from app.dominio.identificadores import (
    JA_ESTA_NO_ATIVO,
    TipoDeIdentificador,
    conferir,
    normalizar,
    rotulo_curto,
)
from app.dominio.politica import exigir_edicao_da_ficha
from app.esquemas.identificadores import (
    AvisoDeIdentificador,
    IdentificadorCriado,
    IdentificadorEntrada,
    IdentificadorSaida,
)

TIPO_DO_EVENTO = "identificador"


def _tipo(sessao: Session, codigo: str) -> TipoDeIdentificador:
    t = sessao.get(TipoNoBanco, codigo)
    if t is None:
        raise RegraViolada("Escolha um tipo de identificador da lista.")
    return TipoDeIdentificador(t.codigo, t.rotulo, t.formato, t.exemplo)


def listar(sessao: Session, ativo_id: UUID, autor: UsuarioAtual) -> list[IdentificadorSaida]:
    """Lista os identificadores técnicos do ativo (hostname, IP, código) a quem o altera.

    Raises:
        NaoAutorizado: a pessoa não é superusuário nem owner do ativo.
    """
    exigir_edicao_da_ficha(autor, alvo_do_autor(sessao, buscar_ativo(sessao, ativo_id), autor))
    return do_ativo(sessao, ativo_id)


def adicionar(
    sessao: Session, ativo_id: UUID, dados: IdentificadorEntrada, autor: UsuarioAtual
) -> IdentificadorCriado:
    # Travado: a troca de responsável não passa entre a permissão e a gravação.
    a = buscar_ativo(sessao, ativo_id, trava=True)
    exigir_edicao_da_ficha(autor, alvo_do_autor(sessao, a, autor))
    tipo = _tipo(sessao, dados.tipo)
    valor = conferir(tipo, dados.valor, dados.observacao)
    normalizado = normalizar(valor)
    repetido = sessao.scalar(
        select(AtivoIdentificador.id).where(
            AtivoIdentificador.ativo_id == a.id,
            AtivoIdentificador.tipo == tipo.codigo,
            AtivoIdentificador.valor_normalizado == normalizado,
        )
    )
    if repetido is not None:
        raise Conflito(JA_ESTA_NO_ATIVO)
    novo = AtivoIdentificador(
        ativo_id=a.id,
        tipo=tipo.codigo,
        valor=valor,
        valor_normalizado=normalizado,
        observacao=(dados.observacao or "").strip() or None,
        criado_por=autor.id,
    )
    inserir(sessao, novo, ao_colidir=JA_ESTA_NO_ATIVO)
    sessao.add(
        AtivoEvento(
            ativo_id=a.id,
            tipo=TIPO_DO_EVENTO,
            texto=f"Identificador técnico adicionado ({rotulo_curto(tipo)})",
            por=autor.id,
        )
    )
    sessao.flush()
    sessao.refresh(novo)
    outros = outros_ativos(sessao, a.id, tipo.codigo, normalizado)
    return IdentificadorCriado(
        id=novo.id,
        tipo=novo.tipo,
        rotulo=tipo.rotulo,
        valor=novo.valor,
        observacao=novo.observacao,
        criado_em=novo.criado_em,
        outros_ativos=outros,
        avisos=[AvisoDeIdentificador(ativo_id=o.id, nome=o.nome) for o in outros],
    )


def remover(sessao: Session, ativo_id: UUID, iid: UUID, autor: UsuarioAtual) -> None:
    a = buscar_ativo(sessao, ativo_id, trava=True)
    exigir_edicao_da_ficha(autor, alvo_do_autor(sessao, a, autor))
    item = sessao.get(AtivoIdentificador, iid)
    if item is None or item.ativo_id != a.id:
        raise NaoEncontrado("Registro não encontrado.")
    tipo = _tipo(sessao, item.tipo)
    sessao.delete(item)
    sessao.add(
        AtivoEvento(
            ativo_id=a.id,
            tipo=TIPO_DO_EVENTO,
            texto=f"Identificador técnico removido ({rotulo_curto(tipo)})",
            por=autor.id,
        )
    )
    sessao.flush()
