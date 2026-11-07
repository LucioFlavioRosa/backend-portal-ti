"""Quem pode o quê num ativo (`PERFIS-E-PERMISSOES.md`). Lê bandeiras, nunca o nome do papel."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from app.dominio.erros import NaoAutorizado
from app.dominio.identidade import UsuarioAtual
from app.dominio.selo import RESPONSAVEL_DE_NEGOCIO, papel_do_aprovador


@dataclass(frozen=True)
class AlvoDaEdicao:
    torre_id: str | None = None
    #: Quem está ligado às pessoas responsáveis pelo ativo.
    usuario_tecnico: UUID | None = None
    usuario_de_negocio: UUID | None = None


def pode_editar_ficha(u: UsuarioAtual, alvo: AlvoDaEdicao) -> bool:
    if u.pode("edita_qualquer_ficha"):
        return True
    if u.pode("edita_ficha_da_torre") and u.escopo.alcanca(alvo.torre_id):
        return True
    return u.pode("edita_ficha_propria") and u.id in (alvo.usuario_tecnico, alvo.usuario_de_negocio)


def exigir_edicao_da_ficha(u: UsuarioAtual, alvo: AlvoDaEdicao) -> None:
    if not pode_editar_ficha(u, alvo):
        raise NaoAutorizado(
            "Você só edita fichas de que é responsável ou das torres do seu escopo. "
            "Peça a quem administra o portal."
        )


def pode_resolver_divergencia(u: UsuarioAtual, alvo: AlvoDaEdicao) -> bool:
    return u.pode("resolve_divergencia") and pode_editar_ficha(u, alvo)


def pode_pedir_reclassificacao(u: UsuarioAtual, alvo: AlvoDaEdicao) -> bool:
    return u.pode("registra_ativo") and pode_editar_ficha(u, alvo)


def exigir_pedir_reclassificacao(u: UsuarioAtual, alvo: AlvoDaEdicao) -> None:
    if not pode_pedir_reclassificacao(u, alvo):
        raise NaoAutorizado("Você não pode pedir a reclassificação deste ativo.")


def pode_concluir_classificacao(u: UsuarioAtual, torre_id: str | None) -> bool:
    return u.pode("classifica_fila") and alcanca_o_ativo(u, torre_id)


def pode_decidir_reclassificacao(u: UsuarioAtual, torre_id: str | None) -> bool:
    return u.pode("decide_reclassificacao") and alcanca_o_ativo(u, torre_id)


def pode_definir_responsaveis(u: UsuarioAtual, torre_id: str | None) -> bool:
    if not u.pode("define_responsaveis"):
        return False
    return u.pode("edita_qualquer_ficha") or u.escopo.alcanca(torre_id)


def exigir_definir_responsaveis(u: UsuarioAtual, *torres: str | None) -> None:
    """Vale para a torre de agora e para a de destino: mover exige alcançar as duas."""
    if not u.pode("define_responsaveis"):
        raise NaoAutorizado("Você não pode trocar responsáveis, torre e N2 deste ativo.")
    if u.pode("edita_qualquer_ficha"):
        return
    if not all(u.escopo.alcanca(t) for t in torres):
        raise NaoAutorizado("Esta torre não está no seu escopo.")


def alcanca_o_ativo(u: UsuarioAtual, torre_id: str | None) -> bool:
    return u.pode("edita_qualquer_ficha") or u.escopo.alcanca(torre_id)


def exigir_no_escopo(u: UsuarioAtual, torre_id: str | None) -> None:
    if not alcanca_o_ativo(u, torre_id):
        raise NaoAutorizado("Esta torre não está no seu escopo.")


def pode_aceitar_excecao(u: UsuarioAtual, torre_id: str | None) -> bool:
    return u.pode("aceita_excecao") and alcanca_o_ativo(u, torre_id)


def exigir_aceitar_excecao(u: UsuarioAtual, torre_id: str | None) -> None:
    if not pode_aceitar_excecao(u, torre_id):
        raise NaoAutorizado("Esta torre não está no seu escopo.")


def pode_aprovar_selo(u: UsuarioAtual, alvo: AlvoDaEdicao, gestao: str | None) -> bool:
    """A regra não é bandeira: é ser a pessoa ligada ao aprovador daquele ativo."""
    if u.pode("aprova_selo_de_qualquer_ficha"):
        return True
    # Quem levanta não certifica o próprio levantamento, nem sendo o responsável.
    if not u.pode("certifica_ficha"):
        return False
    fora_da_ti = papel_do_aprovador(gestao) == RESPONSAVEL_DE_NEGOCIO
    return u.id == (alvo.usuario_de_negocio if fora_da_ti else alvo.usuario_tecnico)


def exigir_aprovar_selo(u: UsuarioAtual, alvo: AlvoDaEdicao, gestao: str | None) -> None:
    if not pode_aprovar_selo(u, alvo, gestao):
        raise NaoAutorizado(
            f"Só o {papel_do_aprovador(gestao)} deste ativo aprova o selo. "
            "Peça a ele a conferência da ficha."
        )


def exigir_torre_ao_registrar(u: UsuarioAtual, torre_id: str | None) -> None:
    """Registrar sem torre é permitido: quem define a torre vem depois."""
    if torre_id and not (u.pode("edita_qualquer_ficha") or u.escopo.alcanca(torre_id)):
        raise NaoAutorizado("Esta torre não está no seu escopo.")
