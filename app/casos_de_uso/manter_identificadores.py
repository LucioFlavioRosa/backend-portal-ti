"""Adicionar e remover identificadores técnicos (varreduras na plataforma, V1).

Não mexe na `versao` do ativo nem no selo: o identificador é um apontamento, não um fato da
ficha. O histórico registra a ferramenta, nunca o valor.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from app.banco.gravar import inserir
from app.banco.tabelas_ativos import AtivoEvento, AtivoIdentificador
from app.casos_de_uso.aplicar_coleta_databricks import ligar_a_plataforma
from app.casos_de_uso.consultar_identificadores import (
    do_ativo,
    ja_tem,
    outros_ativos,
    tipos_do_dominio,
)
from app.casos_de_uso.fila_da_plataforma import TIPO_DA_PLATAFORMA, travar_a_plataforma
from app.casos_de_uso.ler_ficha import alvo_do_autor, buscar_ativo, travar_para_editar
from app.casos_de_uso.medir_uso import recombinar
from app.dominio.erros import Conflito, NaoAutorizado, NaoEncontrado, RegraViolada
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
#: Quem marca e desmarca a plataforma da varredura: a mesma bandeira do mapa global.
BANDEIRA_DA_PLATAFORMA = "mantem_identificadores"


def _tipo(sessao: Session, codigo: str) -> TipoDeIdentificador:
    t = tipos_do_dominio(sessao).get(codigo)
    if t is None:
        raise RegraViolada("Escolha um tipo de identificador da lista.")
    return t


def gravar_identificador(
    sessao: Session,
    ativo_id: UUID,
    tipo: TipoDeIdentificador,
    valor: str,
    autor_id: UUID,
    observacao: str | None = None,
) -> AtivoIdentificador:
    """Grava o identificador técnico no ativo e o evento com a ferramenta, nunca com o valor.

    Args:
        valor: já conferido pelo formato do tipo.
    Raises:
        Conflito: o ativo já tem este identificador.
    """
    novo = AtivoIdentificador(
        ativo_id=ativo_id,
        tipo=tipo.codigo,
        valor=valor,
        valor_normalizado=normalizar(valor),
        observacao=observacao,
        criado_por=autor_id,
    )
    inserir(sessao, novo, ao_colidir=JA_ESTA_NO_ATIVO)
    sessao.add(
        AtivoEvento(
            ativo_id=ativo_id,
            tipo=TIPO_DO_EVENTO,
            texto=f"Identificador técnico adicionado ({rotulo_curto(tipo)})",
            por=autor_id,
        )
    )
    sessao.flush()
    # A plataforma do tipo passa a cobrir o ativo: o uso em 90 dias pode mudar.
    recombinar(sessao, ativo_id)
    return novo


def listar(sessao: Session, ativo_id: UUID, autor: UsuarioAtual) -> list[IdentificadorSaida]:
    """Lista os identificadores técnicos do ativo (hostname, IP, código) a quem o altera.

    Raises:
        NaoAutorizado: a pessoa não é superusuário nem owner do ativo.
    """
    exigir_edicao_da_ficha(autor, alvo_do_autor(sessao, buscar_ativo(sessao, ativo_id), autor))
    return do_ativo(sessao, ativo_id)


def _exigir_quem_marca_a_plataforma(autor: UsuarioAtual) -> None:
    """Barra quem não mantém os identificadores de marcar a plataforma da varredura.

    A marca liga os detalhes e sugere ligações em todos os ativos com detalhes do Databricks:
    não é uma decisão só da ficha, então o Owner do ativo não a põe nem tira.
    """
    if not autor.pode(BANDEIRA_DA_PLATAFORMA):
        raise NaoAutorizado(
            "Só quem mantém os identificadores técnicos marca a plataforma da varredura."
        )


def adicionar(
    sessao: Session, ativo_id: UUID, dados: IdentificadorEntrada, autor: UsuarioAtual
) -> IdentificadorCriado:
    plataforma = dados.tipo == TIPO_DA_PLATAFORMA
    if plataforma:
        _exigir_quem_marca_a_plataforma(autor)
        # Antes da trava do ativo: a marca mexe em outros ativos, e a fila vem primeiro.
        travar_a_plataforma(sessao, para_marcar=True)
    # Travado: a troca de responsável não passa entre a permissão e a gravação.
    a = travar_para_editar(sessao, ativo_id, autor)
    tipo = _tipo(sessao, dados.tipo)
    valor = conferir(tipo, dados.valor, dados.observacao)
    normalizado = normalizar(valor)
    if ja_tem(sessao, a.id, tipo.codigo, normalizado):
        raise Conflito(JA_ESTA_NO_ATIVO)
    novo = gravar_identificador(
        sessao, a.id, tipo, valor, autor.id, (dados.observacao or "").strip() or None
    )
    sessao.flush()
    sessao.refresh(novo)
    if plataforma:
        # Os detalhes que entraram antes da marca passam a ter a outra ponta, sem nova importação.
        ligar_a_plataforma(sessao)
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
    a = travar_para_editar(sessao, ativo_id, autor)
    item = sessao.get(AtivoIdentificador, iid)
    if item is None or item.ativo_id != a.id:
        raise NaoEncontrado("Registro não encontrado.")
    tipo = _tipo(sessao, item.tipo)
    if tipo.codigo == TIPO_DA_PLATAFORMA:
        _exigir_quem_marca_a_plataforma(autor)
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
    recombinar(sessao, a.id)
