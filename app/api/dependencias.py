"""Quem está pedindo: a dependência de todo endpoint protegido.

`auth_mock` devolve um usuário pelo mesmo caminho do SSO. A conferência de subida
recusa produção com ele ligado. Autenticar e autorizar são passos distintos: o Entra
ID responde o primeiro; `papel`, `usuario_escopo` e o prazo, o segundo.
"""

from __future__ import annotations

import secrets
from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.banco.autoria import marcar_autor_na_sessao
from app.banco.sessao import SessaoDoPedido
from app.casos_de_uso import aplicar_perfil_do_grupo, registrar_ativo
from app.casos_de_uso.provisionar_usuario import carregar, provisionar
from app.configuracao import Configuracao, obter_configuracao
from app.dominio.erros import NaoAutorizado, SessaoAusente
from app.dominio.identidade import Perfil, UsuarioAtual
from app.seguranca import sessao_assinada
from app.seguranca.cache_de_autorizacao import CacheDeAutorizacao, cache_para
from app.seguranca.diretorio_entra import VALIDADE_DA_LISTA, LeitorDeGrupos, leitor_de_grupos
from app.seguranca.limite_de_taxa import (
    ExcessoDeRequisicoes,
    RegistroDeBaldes,
    custo_da_requisicao,
)


def oid_do_mock(perfil: str) -> str:
    """Um `oid` por papel: `papel_inicial` só age na criação do usuário."""
    return f"mock-{perfil}"


#: Só os outros métodos exigem token anti-CSRF. O navegador dispara `OPTIONS` sozinho.
METODOS_SEGUROS = frozenset({"GET", "HEAD", "OPTIONS"})

CABECALHO_CSRF = "X-CSRF-Token"


def _exigir_csrf(requisicao: Request, sessao_atual: sessao_assinada.Sessao) -> None:
    """Dupla submissão: o token está no cookie `httpOnly` e precisa vir no cabeçalho.

    O front lê o token no corpo de `/api/eu`, o que outra origem não consegue. Protege
    também contra outro subdomínio, que para o `SameSite` é o mesmo site.
    """
    if requisicao.method in METODOS_SEGUROS:
        return

    enviado = requisicao.headers.get(CABECALHO_CSRF, "")
    if not enviado or not secrets.compare_digest(enviado, sessao_atual.csrf):
        raise NaoAutorizado(
            "Token de verificação ausente ou inválido. Recarregue a página.",
            sobre_o_pedido=True,
        )


def obter_leitor_de_grupos(
    configuracao: Annotated[Configuracao, Depends(obter_configuracao)],
) -> LeitorDeGrupos | None:
    """Devolve a Graph que lê os grupos de uma pessoa, só com o perfil pelo grupo ligado.

    Com `PERFIS_PELO_ENTRA` desligado, nada: nenhuma chamada à Graph. Só monta o cliente;
    quem chama a Graph é a releitura, quando precisa.
    """
    c = configuracao
    if not (c.perfis_pelo_entra and c.entra_tenant_id and c.entra_client_id):
        return None
    return leitor_de_grupos(c.entra_tenant_id, c.entra_client_id, c.entra_autoridade)


LeitorDoPedido = Annotated[LeitorDeGrupos | None, Depends(obter_leitor_de_grupos)]


def _usuario_provisionado(
    requisicao: Request,
    sessao: SessaoDoPedido,
    configuracao: Annotated[Configuracao, Depends(obter_configuracao)],
    leitor: LeitorDoPedido,
) -> UsuarioAtual:
    """Só identidade. A autorização vem depois, e o limite antes dela."""
    if not configuracao.auth_mock:
        return _da_sessao(requisicao, sessao, configuracao, leitor)

    perfil = configuracao.auth_mock_perfil
    usuario = provisionar(
        sessao,
        entra_object_id=oid_do_mock(perfil),
        # `usuario.email` é único, e cada papel do mock é uma linha.
        email=f"{perfil}@exemplo.invalid",
        nome=configuracao.auth_mock_nome,
        papel_inicial=Perfil(perfil),
    )
    # Aqui nasce a identidade: é o autor que os gatilhos de auditoria leem.
    marcar_autor_na_sessao(sessao, usuario.id)
    return usuario


def _da_sessao(
    requisicao: Request,
    sessao: Session,
    configuracao: Configuracao,
    leitor: LeitorDeGrupos | None,
) -> UsuarioAtual:
    """Cookie assinado e usuário do cache ou do banco. O cookie nunca carrega papel.

    Com o perfil pelo grupo ligado, o cache vencido também relê os grupos na Graph.
    """
    try:
        atual = sessao_assinada.ler(
            requisicao.cookies.get(sessao_assinada.NOME_DO_COOKIE),
            configuracao.sessao_secreta,
        )
    except sessao_assinada.SessaoInvalida as erro:
        # A mesma resposta para ausente, adulterado e vencido.
        raise SessaoAusente() from erro

    _exigir_csrf(requisicao, atual)

    cache = cache_de_autorizacao(configuracao)
    usuario = cache.obter(atual.usuario_id)

    if usuario is None:
        modo = aplicar_perfil_do_grupo.grupos_dos_perfis(configuracao)
        vale_no_maximo_ate = None
        if modo is not None:
            # A Graph antes do banco: o pedido a ela não segura conexão.
            membros = aplicar_perfil_do_grupo.ler_membros(leitor, modo)
            aplicar_perfil_do_grupo.reler(sessao, atual.usuario_id, modo, membros)
            # Antes de `carregar` escrever na linha, e confirmada já: solta o cadeado dos
            # administradores e a linha no ato, e a troca vale mesmo que este pedido seja
            # recusado logo adiante por falta de perfil (o rollback a desfaria).
            sessao.commit()
            if membros is not None:
                # A entrada não vive mais que a lista de que veio: quem sai do grupo perde
                # o perfil em até `VALIDADE_DA_LISTA` desde a saída, somadas as duas idades.
                vale_no_maximo_ate = membros.lido_em + VALIDADE_DA_LISTA
        # O marcador vem antes da leitura: se alguém revogar agora, `guardar` recusa.
        marcador = cache.marcador()
        usuario = carregar(sessao, atual.usuario_id)
        if usuario is None:
            # Cookie válido de quem foi desativado. A ausência não vai para o cache,
            # para uma reativação valer no ato.
            raise SessaoAusente()
        cache.guardar(usuario, marcador, vale_no_maximo_ate)

    if usuario.sessao_encerrada(atual.emitida_em_ms):
        # A pessoa saiu depois de este cookie ser emitido: cópia dele não vale mais.
        raise SessaoAusente()

    marcar_autor_na_sessao(sessao, usuario.id)
    return usuario


def obter_usuario_atual(
    requisicao: Request,
    usuario: Annotated[UsuarioAtual, Depends(_usuario_provisionado)],
    configuracao: Annotated[Configuracao, Depends(obter_configuracao)],
) -> UsuarioAtual:
    """Identidade, limite, autorização. Quem ainda não tem papel também gasta ficha."""
    _consumir_limite(requisicao, usuario, configuracao)
    autorizado = _exigir_autorizacao_valida(usuario)

    # O tratador de erros decide a mensagem por quem pediu e só tem a requisição.
    requisicao.state.usuario = autorizado
    return autorizado


def _exigir_autorizacao_valida(usuario: UsuarioAtual) -> UsuarioAtual:
    """Autenticado não é autorizado. As frases falam do estado de quem pede."""
    # `ativo` primeiro: quem foi removido não é "quem ainda não recebeu papel".
    if not usuario.ativo:
        raise NaoAutorizado(
            "Sua conta foi desativada. Fale com quem administra o portal.",
            sobre_o_pedido=True,
        )

    if usuario.sem_autorizacao:
        raise NaoAutorizado(
            "Seu acesso ainda não foi liberado. Peça a quem administra o portal.",
            sobre_o_pedido=True,
        )

    if usuario.acesso_vencido():
        raise NaoAutorizado(
            f"Seu acesso expirou em {usuario.acesso_expira_em:%d/%m/%Y}. "
            "Peça a renovação a quem administra o portal.",
            sobre_o_pedido=True,
        )

    return usuario


UsuarioLogado = Annotated[UsuarioAtual, Depends(obter_usuario_atual)]


def exigir_bandeira(bandeira: str) -> Callable[[UsuarioAtual], UsuarioAtual]:
    """Dependência que barra quem não tem a bandeira do papel."""

    def _exigir(usuario: UsuarioLogado) -> UsuarioAtual:
        if not usuario.pode(bandeira):
            raise NaoAutorizado(
                f"Seu perfil não tem a permissão {bandeira}. Fale com quem administra o portal."
            )
        return usuario

    return _exigir


def exigir_alguma_bandeira(*bandeiras: str, para: str) -> Callable[[UsuarioAtual], UsuarioAtual]:
    """Barra quem não tem nenhuma das bandeiras. `para` diz, na frase, o que ficou de fora."""

    def _exigir(usuario: UsuarioLogado) -> UsuarioAtual:
        if not any(usuario.pode(b) for b in bandeiras):
            raise NaoAutorizado(
                f"Seu perfil não tem permissão para {para}. Fale com quem administra o portal."
            )
        return usuario

    return _exigir


#: Os baldes por pessoa, por combinação de teto: vivem no processo, e uma escrita no
#: banco por requisição seria o próprio problema.
_registros: dict[tuple[float, float], RegistroDeBaldes] = {}


def cache_de_autorizacao(configuracao: Configuracao) -> CacheDeAutorizacao:
    return cache_para(configuracao.autorizacao_cache_segundos)


def _registro_por_usuario(configuracao: Configuracao) -> RegistroDeBaldes:
    chave = (
        configuracao.limite_por_usuario_capacidade,
        configuracao.limite_por_usuario_por_segundo,
    )
    if chave not in _registros:
        _registros[chave] = RegistroDeBaldes(capacidade=chave[0], por_segundo=chave[1])
    return _registros[chave]


def _consumir_limite(
    requisicao: Request, usuario: UsuarioAtual, configuracao: Configuracao
) -> None:
    """O limite por pessoa. Middleware não saberia quem pede; o por IP cobre o que vem antes."""
    if not configuracao.limite_de_taxa_ligado:
        return

    espera = _registro_por_usuario(configuracao).consumir(
        str(usuario.id), custo_da_requisicao(requisicao)
    )
    if espera is not None:
        raise ExcessoDeRequisicoes(espera)


def exigir_perfil_que_registra(usuario: UsuarioLogado) -> UsuarioAtual:
    """Deixa passar o superusuário e o perfil Owner (registrar, escolher pessoas, Owner).

    Para o que só serve a quem altera ativos: registrar um novo, escolher pessoas, a lista
    de Owners e os tipos de identificador. O comum leva 403.

    Raises:
        NaoAutorizado: não tem o perfil Owner nem é superusuário.
    """
    registrar_ativo.exigir_pode_registrar(usuario)
    return usuario


QuemRegistra = Annotated[UsuarioAtual, Depends(exigir_perfil_que_registra)]
