"""Juntar e separar nomes de sistemas fora do inventário na tela "Ligações sem cadastro"."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.banco.gravar import inserir
from app.banco.tabelas_ativos import MesmoSistema
from app.dominio.erros import Conflito, NaoEncontrado
from app.dominio.fora_do_inventario import JA_EM_GRUPO, conferir_juncao
from app.dominio.identidade import UsuarioAtual
from app.dominio.nome_do_ativo import nome_normalizado
from app.esquemas.fora_do_inventario import JuncaoEntrada, JuncaoSaida

#: Uma junção por vez: a conferência de grupo e de cadeia lê os vínculos antes de gravar.
_TRAVA_DAS_JUNCOES = "mesmo_sistema"
JA_DESFEITA = "Esta junção já foi desfeita."


def vinculos_vigentes(sessao: Session) -> dict[str, MesmoSistema]:
    """Lê as junções vigentes, do nome juntado para o vínculo (grupos, mesmo sistema, ativos).

    Returns:
        Do nome normalizado juntado para a linha de `mesmo_sistema` que o liga ao principal.
    """
    return {
        v.nome: v
        for v in sessao.scalars(select(MesmoSistema).where(MesmoSistema.desfeito_em.is_(None)))
    }


def juntar(sessao: Session, dados: JuncaoEntrada, usuario: UsuarioAtual) -> JuncaoSaida:
    """Junta um nome ao principal: o mesmo sistema na tela (agrupar, unir, mesmo nome).

    Só agrupa na tela: o texto das fichas não muda. Guarda quem decidiu e quando.

    Raises:
        RegraViolada: nome vazio ou igual ao principal.
        Conflito: o nome já está num grupo, ou o principal já foi juntado a outro.
    """
    sessao.execute(select(func.pg_advisory_xact_lock(func.hashtext(_TRAVA_DAS_JUNCOES))))
    nome, principal = nome_normalizado(dados.nome), nome_normalizado(dados.principal)
    vigentes = {n: v.principal for n, v in vinculos_vigentes(sessao).items()}
    conferir_juncao(nome, principal, vigentes)
    vinculo = inserir(
        sessao,
        MesmoSistema(nome=nome, principal=principal, decidido_por=usuario.id),
        ao_colidir=JA_EM_GRUPO,
    )
    sessao.refresh(vinculo)
    return JuncaoSaida(
        id=vinculo.id,
        nome=vinculo.nome,
        principal=vinculo.principal,
        decidido_em=vinculo.decidido_em,
    )


def separar(sessao: Session, id: UUID, usuario: UsuarioAtual) -> None:
    """Desfaz a junção sem apagar a decisão (separar, desagrupar, desfazer).

    Raises:
        NaoEncontrado: a junção não existe.
        Conflito: a junção já foi desfeita.
    """
    vinculo = sessao.get(MesmoSistema, id, with_for_update=True)
    if vinculo is None:
        raise NaoEncontrado("Esta junção não existe mais. Recarregue a página.")
    if vinculo.desfeito_em is not None:
        raise Conflito(JA_DESFEITA)
    vinculo.desfeito_por = usuario.id
    vinculo.desfeito_em = func.now()
    sessao.flush()
