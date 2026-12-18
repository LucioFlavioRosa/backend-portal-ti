"""Juntar e separar nomes de sistemas fora do inventário na tela "Ligações sem cadastro"."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.banco.gravar import inserir
from app.banco.tabelas_ativos import MesmoSistema
from app.casos_de_uso.listar_fora_do_inventario import (
    citacoes_declaradas,
    juncoes_vigentes,
    nomes_registrados,
    principal_de,
)
from app.dominio.erros import Conflito, NaoEncontrado
from app.dominio.fora_do_inventario import JA_EM_GRUPO, conferir_juncao
from app.dominio.identidade import UsuarioAtual
from app.dominio.nome_do_ativo import nome_normalizado
from app.esquemas.fora_do_inventario import JuncaoEntrada, JuncaoSaida

#: Uma mudança de junção por vez: a conferência de grupo e de cadeia lê as vigentes antes.
_TRAVA_DAS_JUNCOES = "mesmo_sistema"
JA_DESFEITA = "Esta junção já foi desfeita. Recarregue a página."


def juntar(sessao: Session, dados: JuncaoEntrada, usuario: UsuarioAtual) -> JuncaoSaida:
    """Junta um nome ao principal: o mesmo sistema na tela (agrupar, unir, mesmo nome).

    Só agrupa na tela: o texto das fichas não muda. Guarda quem decidiu e quando.

    Raises:
        RegraViolada: nome vazio, igual ao principal, que nenhuma ligação declarada cita ou
            que já é de um ativo.
        Conflito: o nome já está num grupo, ou o principal já foi juntado a outro.
    """
    _travar(sessao)
    nome, principal = nome_normalizado(dados.nome), nome_normalizado(dados.principal)
    citados = {nome_normalizado(c.nome) for c in citacoes_declaradas(sessao)}
    # O nome que já é de um ativo saiu da lista: juntá-lo criaria uma junção invisível.
    citados -= nomes_registrados(sessao, {nome, principal})
    conferir_juncao(nome, principal, principal_de(juncoes_vigentes(sessao)), citados=citados)
    juncao = inserir(
        sessao,
        MesmoSistema(nome=nome, principal=principal, decidido_por=usuario.id),
        ao_colidir=JA_EM_GRUPO,
    )
    sessao.refresh(juncao)
    return JuncaoSaida.model_validate(juncao, from_attributes=True)


def separar(sessao: Session, id: UUID, usuario: UsuarioAtual) -> None:
    """Desfaz a junção sem apagar a decisão (separar, desagrupar, desfazer).

    Raises:
        NaoEncontrado: a junção não existe.
        Conflito: a junção já foi desfeita.
    """
    _travar(sessao)
    juncao = sessao.get(MesmoSistema, id)
    if juncao is None:
        raise NaoEncontrado("Esta junção não existe mais. Recarregue a página.")
    if juncao.desfeito_em is not None:
        raise Conflito(JA_DESFEITA)
    juncao.desfeito_por = usuario.id
    juncao.desfeito_em = func.now()
    sessao.flush()


def _travar(sessao: Session) -> None:
    sessao.execute(select(func.pg_advisory_xact_lock(func.hashtext(_TRAVA_DAS_JUNCOES))))
