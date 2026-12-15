"""Entrada e saída do sistema, e a administração de quem entra.

TRÊS ROTAS PÚBLICAS por necessidade — quem ainda não entrou não tem sessão para
provar nada:

    GET  /api/auth/login      começa o fluxo, redireciona ao Entra ID
    GET  /api/auth/callback   recebe o `code`, valida, cria a sessão
    POST /api/auth/logout     apaga a sessão

`GET /api/eu` exige sessão, e é a peça que fecha o CSRF: o token vive no cookie
`httpOnly`, que nenhum script lê, e chega ao front pelo CORPO desta resposta. Um
site de outra origem consegue disparar a requisição, mas não consegue LER a
resposta: o CORS impede. Sem ler, não há token; sem token, o `POST` forjado é
recusado.

AS DEMAIS SÃO A ADMINISTRAÇÃO DE ACESSOS — listar quem existe, os papéis
disponíveis, conceder, mudar situação e ler a trilha de um acesso. O guarda delas
é `administrar_acessos.exigir_administrador` chamado NO CORPO, e não uma
dependência do router: três rotas aqui são públicas, então um guarda no router
teria de ser desligado nelas — e guarda que se desliga é guarda que se esquece de
religar.
"""

from __future__ import annotations

import secrets
from datetime import date, datetime
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Request,
    Response,
    status,
)
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.api.dependencias import UsuarioLogado
from app.banco.sessao import SessaoDoPedido
from app.banco.tabelas_organizacao import Pessoa
from app.casos_de_uso import (
    administrar_acessos,
    atribuir_ativos_ao_owner,
    encerrar_sessoes,
    registrar_acesso,
    registrar_ativo,
    sugerir_owners,
)
from app.casos_de_uso.provisionar_usuario import provisionar
from app.configuracao import Configuracao, obter_configuracao
from app.dominio.erros import NaoAutorizado
from app.dominio.identidade import BANDEIRAS, Perfil, UsuarioAtual
from app.dominio.perfil_pelo_grupo import perfil_do_token
from app.esquemas.owners import AtivosDoOwnerEntrada, SugestaoDeOwner
from app.observabilidade import obter_logger
from app.seguranca import sessao_assinada
from app.seguranca.cache_de_autorizacao import esquecer_em_todos
from app.seguranca.limite_de_taxa import (
    ip_do_cliente,
)
from app.seguranca.oidc import (
    ClienteEntraId,
    FalhaNoLogin,
    Identidade,
    novo_desafio,
)

logger = obter_logger("acesso")

rotas = APIRouter(prefix="/api", tags=["acesso"])

#: Vem da plataforma para carregar o `scope="function"` junto — ver
#: `app/banco/sessao.py`. Redeclarar aqui perderia isso em silêncio.
Sessao = SessaoDoPedido
Config = Annotated[Configuracao, Depends(obter_configuracao)]

#: Cookie de curta duração que atravessa o redirecionamento ao Entra ID.
#:
#: Guarda `state`, `nonce`, o verificador PKCE e para onde voltar. Vai no
#: navegador, e não em memória do servidor, porque memória de servidor não
#: sobrevive a duas instâncias atrás de um balanceador — o usuário começaria o
#: login numa e voltaria na outra.
COOKIE_DO_PEDIDO = "painel_pedido"
VALIDADE_DO_PEDIDO = 600  # dez minutos: tempo de digitar senha e fazer MFA

#: O `?erro=` leva só um destes códigos, e o front mantém a frase de cada um. Frase na
#: URL deixaria um link forjado mostrar qualquer texto como se fosse do portal.
PEDIDO_EXPIRADO = "pedido_expirado"
PROVEDOR_RECUSOU = "provedor_recusou"
PEDIDO_INVALIDO = "pedido_invalido"
LOGIN_NAO_CONCLUIDO = "login_nao_concluido"
EMAIL_EM_CONFLITO = "email_em_conflito"
SSO_INDISPONIVEL = "sso_indisponivel"
#: Com `PERFIS_PELO_ENTRA`: o token não trouxe nenhum dos três grupos (ou trouxe grupos demais).
SEM_GRUPO_DO_PORTAL = "sem_grupo_do_portal"
CODIGO_DA_NEGATIVA = {
    registrar_acesso.NEGADO_INATIVO: "conta_desativada",
    registrar_acesso.NEGADO_SEM_PAPEL: "acesso_nao_liberado",
    registrar_acesso.NEGADO_VENCIDO: "acesso_expirado",
}
CODIGOS_DE_RECUSA = frozenset(
    {
        PEDIDO_EXPIRADO,
        PROVEDOR_RECUSOU,
        PEDIDO_INVALIDO,
        LOGIN_NAO_CONCLUIDO,
        EMAIL_EM_CONFLITO,
        SSO_INDISPONIVEL,
        SEM_GRUPO_DO_PORTAL,
        *CODIGO_DA_NEGATIVA.values(),
    }
)


class _RecusaDoLogin(Exception):
    def __init__(self, codigo: str) -> None:
        super().__init__(codigo)
        self.codigo = codigo

#: Um cliente por combinação de credenciais, e não um global só.
#:
_clientes: dict[tuple[str, str, str], ClienteEntraId] = {}


def cliente_entra(configuracao: Configuracao) -> ClienteEntraId:
    """Uma instância por credencial, para reaproveitar o cache de chaves."""
    if not (configuracao.entra_tenant_id and configuracao.entra_client_id):
        raise NaoAutorizado("SSO do Entra ID não configurado.")

    chave = (
        configuracao.entra_tenant_id,
        configuracao.entra_client_id,
        configuracao.entra_autoridade,
    )
    if chave not in _clientes:
        _clientes[chave] = ClienteEntraId(
            tenant_id=chave[0],
            client_id=chave[1],
            autoridade=chave[2],
        )
    return _clientes[chave]


def destino_seguro(pedido: str | None, configuracao: Configuracao) -> str:
    """Para onde mandar o navegador depois do login.

    Recusa qualquer coisa que não seja um caminho relativo desta aplicação.
    Sem isto, `/api/auth/login?redirect=https://sitedoatacante` transformaria o
    domínio do painel em trampolim: o link parece da Aegea, a pessoa faz o
    login de verdade, e é despejada em outro lugar — e o atacante ainda ganha o
    referrer.
    """
    if not pedido:
        return configuracao.url_do_front

    partes = urlsplit(pedido)
    #: `//outro.site` é caminho relativo de protocolo: o navegador o trata como
    #: absoluto, e checar só `startswith("/")` deixaria passar.
    if partes.scheme or partes.netloc or pedido.startswith("//"):
        logger.warning("Redirecionamento externo recusado", extra={"destino": pedido})
        return configuracao.url_do_front

    return configuracao.url_do_front.rstrip("/") + "/" + pedido.lstrip("/")


# -- entrada -------------------------------------------------------------------


@rotas.get("/auth/login")
def login(
    requisicao: Request,
    configuracao: Config,
    redirect: Annotated[str | None, Query()] = None,
) -> RedirectResponse:
    """Começa o fluxo. Redireciona para a tela da Microsoft."""
    if not configuracao.sso_ligado:
        # É navegação de topo: um erro em JSON apareceria cru no navegador.
        return RedirectResponse(f"/?erro={SSO_INDISPONIVEL}", status_code=status.HTTP_303_SEE_OTHER)

    desafio = novo_desafio()
    estado = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)

    destino = cliente_entra(configuracao).url_de_autorizacao(
        redirect_uri=configuracao.entra_redirect_uri,
        estado=estado,
        desafio=desafio.desafio,
        nonce=nonce,
    )

    resposta = RedirectResponse(destino, status_code=status.HTTP_307_TEMPORARY_REDIRECT)
    _gravar_cookie(
        resposta,
        configuracao,
        nome=COOKIE_DO_PEDIDO,
        valor=sessao_assinada.assinar(
            sessao_assinada.Sessao(
                # O pedido não tem usuário ainda; o campo carrega o `state`.
                usuario_id=_uuid_falso(),
                expira_em=_agora() + VALIDADE_DO_PEDIDO,
                # `redirect` é o ÚLTIMO campo e vem da query string do usuário.
                # `split("|", 3)` na leitura para de dividir depois do terceiro
                # separador, então um `|` no redirect fica dentro dele em vez de
                # embaralhar os anteriores. Os três primeiros são `token_urlsafe`,
                # que nunca contém `|`.
                csrf=f"{estado}|{nonce}|{desafio.verificador}|{redirect or ''}",
                tipo=sessao_assinada.TIPO_PEDIDO,
            ),
            configuracao.sessao_secreta,
        ),
        duracao=VALIDADE_DO_PEDIDO,
        # `Lax` e não `Strict`: o retorno do Entra ID é uma navegação de topo
        # vinda de outro site, e `Strict` faria o navegador NÃO mandar o cookie
        # justamente na volta — o login falharia sempre.
        samesite="lax",
    )
    return resposta


@rotas.get("/auth/callback")
def callback(
    requisicao: Request,
    sessao: Sessao,
    configuracao: Config,
    code: Annotated[str | None, Query()] = None,
    state: Annotated[str | None, Query()] = None,
    error: Annotated[str | None, Query()] = None,
) -> RedirectResponse:
    """Recebe o `code`, valida tudo e cria a sessão."""
    if not configuracao.sso_ligado:
        # 503, e não 404: a rota existe e vai voltar. Ninguém deveria chegar aqui com o SSO
        # desligado, então não há tela a mostrar.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="O acesso pelo SSO da Microsoft ainda não está liberado.",
        )

    # O motivo técnico de cada recusa fica só no log: o código não conta qual
    # conferência falhou.
    ip = ip_do_cliente(requisicao, proxies_confiaveis=configuracao.proxies_confiaveis)

    # O NAVEGADOR CHEGA AQUI POR NAVEGAÇÃO DE TOPO, vindo do Entra ID — não é
    # uma chamada escondida do front. Uma recusa que só levantasse a exceção
    # devolveria o JSON cru como PÁGINA, no lugar do site: foi exatamente o que
    # alguém viu ao tentar entrar sem papel liberado. Por isso todo o corpo
    # mora num só `try`, e a recusa vira um REDIRECT de volta ao front com o
    # código, que a tela de acesso traduz.
    try:
        try:
            pedido = sessao_assinada.ler(
                requisicao.cookies.get(COOKIE_DO_PEDIDO),
                configuracao.sessao_secreta,
                tipo=sessao_assinada.TIPO_PEDIDO,
            )
        except sessao_assinada.SessaoInvalida as erro:
            # Este caminho não registrava. Cookie de pedido ausente, vencido,
            # adulterado ou de outro tipo é justamente o que uma rajada de
            # callbacks forjados produz — e é o sinal que a trilha existe para
            # mostrar.
            registrar_acesso.registrar_e_confirmar(
                sessao, resultado=registrar_acesso.NEGADO_NO_PROVEDOR, ip=ip
            )
            raise _RecusaDoLogin(PEDIDO_EXPIRADO) from erro

        estado, nonce, verificador, redirect = pedido.csrf.split("|", 3)

        if error:
            registrar_acesso.registrar_e_confirmar(
                sessao, resultado=registrar_acesso.NEGADO_NO_PROVEDOR, ip=ip
            )
            raise _RecusaDoLogin(PROVEDOR_RECUSOU)

        if not code or not state or not secrets.compare_digest(state, estado):
            # `state` divergente é a assinatura de um CSRF no próprio login:
            # alguém tentando fazer a vítima entrar na conta do atacante.
            registrar_acesso.registrar_e_confirmar(
                sessao, resultado=registrar_acesso.NEGADO_NO_PROVEDOR, ip=ip
            )
            raise _RecusaDoLogin(PEDIDO_INVALIDO)

        try:
            cliente = cliente_entra(configuracao)
            id_token = cliente.trocar_codigo(
                codigo=code,
                redirect_uri=configuracao.entra_redirect_uri,
                verificador=verificador,
            )
            identidade = cliente.validar(id_token, nonce=nonce)
        except (FalhaNoLogin, NaoAutorizado) as erro:
            # O motivo vai para o log, não para a tela: ele descreve o que
            # falhou na validação, e isso ajuda quem está tentando forjar um
            # token.
            logger.warning("Login recusado: %s", erro, extra={"ip": ip})
            registrar_acesso.registrar_e_confirmar(
                sessao, resultado=registrar_acesso.NEGADO_NO_PROVEDOR, ip=ip
            )
            raise _RecusaDoLogin(LOGIN_NAO_CONCLUIDO) from erro

        try:
            usuario = provisionar(
                sessao,
                entra_object_id=identidade.entra_object_id,
                email=identidade.email,
                nome=identidade.nome,
                # Comum para quem é do grupo do portal e não é de fora.
                membro_do_grupo=bool(
                    configuracao.entra_grupo_id
                    and configuracao.entra_grupo_id in identidade.grupos
                ),
                externo=identidade.externo,
                superusuario_inicial_email=configuracao.superusuario_inicial_email,
                pelo_grupo=configuracao.perfis_pelo_entra,
                perfil_do_grupo=_perfil_do_token(identidade, configuracao),
            )
        except NaoAutorizado as erro:
            raise _RecusaDoLogin(EMAIL_EM_CONFLITO) from erro

        # Confirma o provisionamento ANTES de decidir. A pessoa existe no
        # diretório e acabou de ser criada aqui; se a recusa desfizesse isso,
        # quem administra acessos não teria a quem conceder — teria de esperar
        # a pessoa tentar de novo, e a tentativa seria negada de novo.
        _confirmar_o_provisionamento(sessao, usuario.id, configuracao)

        negativa = _motivo_da_recusa(usuario)
        if negativa:
            registrar_acesso.registrar_e_confirmar(
                sessao,
                resultado=negativa,
                usuario_id=usuario.id,
                email_tentado=identidade.email,
                ip=ip,
            )
            # A pessoa é quem diz ser; só não tem acesso liberado. O código pode
            # ser específico: não revela nada que ela já não saiba sobre si.
            raise _RecusaDoLogin(_codigo_da_negativa(negativa, configuracao))
    except _RecusaDoLogin as recusa:
        destino = configuracao.url_do_front.rstrip("/") + "/?erro=" + recusa.codigo
        recusada = RedirectResponse(destino, status_code=status.HTTP_303_SEE_OTHER)
        # O COOKIE DE PEDIDO MORRE AQUI TAMBÉM, e não só no sucesso.
        #
        # Ele vale dez minutos e carrega `estado|nonce|verificador`. Depois de
        # uma recusa não serve para mais nada, e deixá-lo vivo permitiria
        # reapresentar o mesmo pedido ao callback por todo o prazo. Nenhuma
        # dessas tentativas concede sessão — a recusa não grava cookie de
        # sessão, e há teste disso —, mas a assimetria com o sucesso, que
        # apaga, não tem razão de ser.
        recusada.delete_cookie(COOKIE_DO_PEDIDO, path="/")
        return recusada

    registrar_acesso.registrar(
        sessao,
        resultado=registrar_acesso.CONCEDIDO,
        usuario_id=usuario.id,
        email_tentado=identidade.email,
        ip=ip,
    )

    resposta = RedirectResponse(
        destino_seguro(redirect or None, configuracao),
        status_code=status.HTTP_303_SEE_OTHER,
    )
    _gravar_cookie(
        resposta,
        configuracao,
        nome=sessao_assinada.NOME_DO_COOKIE,
        valor=sessao_assinada.assinar(
            sessao_assinada.nova_sessao(usuario.id), configuracao.sessao_secreta
        ),
        duracao=sessao_assinada.DURACAO_PADRAO,
    )
    resposta.delete_cookie(COOKIE_DO_PEDIDO, path="/")
    return resposta


@rotas.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(requisicao: Request, sessao: Sessao, configuracao: Config) -> Response:
    """Apaga a sessão, no navegador e no servidor.

    No servidor, todo cookie desta pessoa emitido até agora deixa de valer
    (`encerrar_sessoes`): antes, uma cópia do cookie continuava valendo até expirar.

    Não desloga do Entra ID de propósito: a pessoa costuma usar a mesma conta em
    outros sistemas da casa, e derrubar todos eles ao sair daqui seria uma
    surpresa desagradável.

    Confere o token anti-CSRF quando há sessão, e responde 204 quando não há.
    Sair é idempotente: quem já está fora não precisa de erro para descobrir
    isso. Mas um `logout` forjado por outro site é chateação real — a pessoa é
    derrubada no meio do trabalho sem entender por quê.
    """
    from app.api.dependencias import _exigir_csrf

    try:
        atual = sessao_assinada.ler(
            requisicao.cookies.get(sessao_assinada.NOME_DO_COOKIE),
            configuracao.sessao_secreta,
        )
    except sessao_assinada.SessaoInvalida:
        atual = None

    if atual is not None and not configuracao.auth_mock:
        _exigir_csrf(requisicao, atual)
        encerrar_sessoes.encerrar(sessao, atual.usuario_id)

    resposta = Response(status_code=status.HTTP_204_NO_CONTENT)
    resposta.delete_cookie(
        sessao_assinada.NOME_DO_COOKIE,
        path="/",
        secure=configuracao.producao,
        httponly=True,
        samesite="lax",
    )
    return resposta


# -- quem sou eu ---------------------------------------------------------------


class PapelSaida(BaseModel):
    codigo: str
    nome: str


class EscopoSaida(BaseModel):
    irrestrito: bool
    torres: list[str]


class EuSaida(BaseModel):
    id: str
    nome: str
    email: str
    papel: PapelSaida | None
    bandeiras: dict[str, bool]
    escopo: EscopoSaida
    externo: bool
    acesso_expira_em: str | None
    #: O front devolve em `X-CSRF-Token` a cada escrita. Vazio no `AUTH_MOCK`.
    csrf: str
    #: A pessoa ligada a este usuário. A tabela `pessoa` entra na etapa 1.
    pessoa_id: str | None = None
    #: O perfil vem do grupo do Entra (`PERFIS_PELO_ENTRA`): a tela de Acessos só o mostra.
    perfis_pelo_entra: bool = False


@rotas.get("/eu")
def eu(
    requisicao: Request,
    sessao: Sessao,
    configuracao: Config,
    usuario: UsuarioLogado,
) -> EuSaida:
    """Quem está logado, o que pode, e o token anti-CSRF."""
    try:
        atual = sessao_assinada.ler(
            requisicao.cookies.get(sessao_assinada.NOME_DO_COOKIE),
            configuracao.sessao_secreta,
        )
        token = atual.csrf
    except sessao_assinada.SessaoInvalida:
        # Modo mock: não há cookie, e não há CSRF a proteger porque não há
        # sessão de verdade. String vazia é honesto; um token inventado daria a
        # impressão de proteção que não existe.
        token = ""

    return EuSaida(
        id=str(usuario.id),
        nome=usuario.nome,
        email=usuario.email,
        papel=(
            PapelSaida(codigo=usuario.papel.codigo, nome=usuario.papel.nome)
            if usuario.papel
            else None
        ),
        bandeiras={
            **{bandeira: usuario.pode(bandeira) for bandeira in BANDEIRAS},
            "registra_ativo": registrar_ativo.pode_registrar(usuario),
        },
        escopo=EscopoSaida(
            irrestrito=usuario.escopo.irrestrito, torres=sorted(usuario.escopo.torres)
        ),
        externo=usuario.externo,
        acesso_expira_em=(
            usuario.acesso_expira_em.isoformat() if usuario.acesso_expira_em else None
        ),
        csrf=token,
        pessoa_id=_pessoa_ligada(sessao, usuario),
        perfis_pelo_entra=configuracao.perfis_pelo_entra,
    )


# -- apoio ---------------------------------------------------------------------


def _pessoa_ligada(sessao: Session, usuario: UsuarioAtual) -> str | None:
    """Fora de `UsuarioAtual`, que fica em cache: quem liga a pessoa não pode esperar a janela."""
    pessoa_id = sessao.scalar(select(Pessoa.id).where(Pessoa.usuario_id == usuario.id))
    return str(pessoa_id) if pessoa_id else None


def _confirmar_o_provisionamento(
    sessao: Sessao, usuario_id: UUID, configuracao: Configuracao
) -> None:
    """Confirma a conta e o perfil do login e esquece o cache de autorização da conta.

    Com o perfil pelo grupo, o cache esquecido antes do commit pode ter sido reabastecido com o
    perfil antigo por uma requisição em andamento.
    """
    sessao.commit()
    if configuracao.perfis_pelo_entra:
        esquecer_em_todos(usuario_id)


def _codigo_da_negativa(negativa: str, configuracao: Configuracao) -> str:
    """O código de recusa que a tela traduz (conta sem perfil, desativada, vencida, sem grupo)."""
    if configuracao.perfis_pelo_entra and negativa == registrar_acesso.NEGADO_SEM_PAPEL:
        return SEM_GRUPO_DO_PORTAL
    return CODIGO_DA_NEGATIVA[negativa]


def _perfil_do_token(identidade: Identidade, configuracao: Configuracao) -> Perfil | None:
    """O perfil dos grupos do token (nenhum com o modo desligado ou sem a lista de grupos)."""
    if not configuracao.perfis_pelo_entra or identidade.grupos_em_excesso:
        return None
    return perfil_do_token(identidade.grupos, configuracao.grupos_dos_perfis)


def _motivo_da_recusa(usuario: UsuarioAtual) -> str | None:
    """Por que esta pessoa não entra — ou `None` se entra.

    As DUAS portas passam por aqui, e é o que faz a política ser uma só.

    `ativo` vem primeiro de propósito: é a condição mais fundamental das três.
    Uma conta desativada com papel e prazo em dia não deve ser recusada por
    "sem papel" — a trilha diria a coisa errada sobre por que a pessoa não
    entrou, e é a trilha que alguém vai ler depois de um incidente.

    """
    if not usuario.ativo:
        return registrar_acesso.NEGADO_INATIVO
    if usuario.sem_autorizacao:
        return registrar_acesso.NEGADO_SEM_PAPEL
    if usuario.acesso_vencido():
        return registrar_acesso.NEGADO_VENCIDO
    return None


def _gravar_cookie(
    resposta: Response,
    configuracao: Configuracao,
    *,
    nome: str,
    valor: str,
    duracao: int,
    # `Literal`, e não `str`: o Starlette aceita exatamente estes três valores.
    # Com `str`, um `"Lax"` capitalizado ou um erro de digitação viraria um
    # atributo de cookie inválido — e o navegador simplesmente ignora atributo
    # que não entende, sem erro nenhum. O modo de falha seria uma sessão sem a
    # proteção que se acreditava ter.
    samesite: Literal["lax", "strict", "none"] = "lax",
) -> None:
    resposta.set_cookie(
        nome,
        valor,
        max_age=duracao,
        path="/",
        # `httpOnly` é o que impede um XSS de ler a sessão. Sem ele, todo o
        # resto do plano depende de nunca haver um XSS.
        httponly=True,
        # `Secure` só em produção: em desenvolvimento não há TLS, e o navegador
        # descartaria o cookie silenciosamente — o login pareceria funcionar e
        # nada ficaria logado.
        secure=configuracao.producao,
        samesite=samesite,
    )


def _agora() -> int:
    import time

    return int(time.time())


def _uuid_falso():
    """O cookie de pedido reaproveita a estrutura da sessão e não tem usuário."""
    from uuid import UUID

    return UUID(int=0)


# -- administração de acessos --------------------------------------------------
#
# A escrita não acontece na aplicação: acontece na função `conceder_acesso` do
# banco (migration 0006). `painel_app` não tem `grant` nas colunas de
# autorização — só para executar a função, que valida e deixa rastro.


class AcessoSaida(BaseModel):
    id: str
    nome: str
    email: str
    ativo: bool
    papel: str | None
    acesso_irrestrito: bool
    externo: bool
    expira_em: str | None
    torres: list[str]
    concedido_por: str | None
    concedido_em: str | None
    #: Falso com `PERFIS_PELO_ENTRA`: o `PUT` que muda o perfil é 409.
    pode_editar_perfil: bool = True


class ConcessaoEntrada(BaseModel):
    #: Nulo revoga: a pessoa continua existindo e passa a não alcançar nada.
    papel: str | None = None
    acesso_irrestrito: bool = False
    externo: bool = False
    expira_em: date | None = None
    torres: list[str] = []
    #: O `concedido_em` que a tela recebeu. Obrigatório: nulo afirma "vi sem concessão",
    #: e omitir sobrescreveria a concessão alheia sem ninguém ter decidido isso.
    versao_vista: datetime | None


class PapelDisponivel(BaseModel):
    """Um papel concedível. Sai da tabela: papel novo aparece na tela sem deploy."""

    codigo: str
    nome: str
    bandeiras: dict[str, bool]


@rotas.get("/acessos")
def listar_acessos(
    sessao: Sessao, usuario: UsuarioLogado, configuracao: Config
) -> list[AcessoSaida]:
    """Quem existe e o que cada um alcança."""
    return [
        AcessoSaida(
            id=str(linha.id),
            nome=linha.nome,
            email=linha.email,
            ativo=linha.ativo,
            papel=linha.papel,
            acesso_irrestrito=linha.acesso_irrestrito,
            externo=linha.externo,
            expira_em=linha.expira_em.isoformat() if linha.expira_em else None,
            torres=list(linha.torres),
            concedido_por=linha.concedido_por,
            concedido_em=linha.concedido_em,
            pode_editar_perfil=not configuracao.perfis_pelo_entra,
        )
        for linha in administrar_acessos.listar(sessao, solicitante=usuario)
    ]


@rotas.get("/acessos/papeis")
def listar_papeis(sessao: Sessao, usuario: UsuarioLogado) -> list[PapelDisponivel]:
    """Os papéis que podem ser concedidos.

    Sai da tabela, e não de uma lista no código: acrescentar um papel passa a
    ser uma linha no banco, e a tela o mostra sem deploy.
    """
    administrar_acessos.exigir_administrador(usuario)
    from app.banco.tabelas_acesso import (
        Papel as PapelRegistro,
    )

    papeis = sessao.scalars(
        select(PapelRegistro).where(PapelRegistro.ativo).order_by(PapelRegistro.id)
    ).all()
    return [
        PapelDisponivel(
            codigo=p.codigo,
            nome=p.nome,
            bandeiras={bandeira: getattr(p, bandeira) for bandeira in BANDEIRAS},
        )
        for p in papeis
    ]


@rotas.put("/acessos/{id}", status_code=status.HTTP_204_NO_CONTENT)
def conceder(
    sessao: Sessao,
    usuario: UsuarioLogado,
    id: UUID,
    entrada: ConcessaoEntrada,
    configuracao: Config,
) -> Response:
    """Substitui o acesso da pessoa pelo que foi pedido.

    `PUT` e não `PATCH`: a concessão é o estado completo do que alguém alcança.
    Aplicar diferença abriria a porta para "acrescentei uma frente e esqueci que
    ele já tinha acesso irrestrito" — e o erro só apareceria depois.
    """
    administrar_acessos.conceder(
        sessao,
        alvo=id,
        concessao=administrar_acessos.Concessao(
            papel=entrada.papel,
            acesso_irrestrito=entrada.acesso_irrestrito,
            externo=entrada.externo,
            expira_em=entrada.expira_em,
            torres=tuple(entrada.torres),
            versao_vista=entrada.versao_vista,
        ),
        solicitante=usuario,
        perfil_pelo_grupo=configuracao.perfis_pelo_entra,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@rotas.get("/acessos/sugestoes-de-owner")
def sugestoes_de_owner(sessao: Sessao, usuario: UsuarioLogado) -> list[SugestaoDeOwner]:
    """Lista quem pode virar Owner, com os ativos de cada um (transição, sugestão)."""
    return sugerir_owners.sugerir_owners(sessao, usuario)


@rotas.put("/acessos/{id}/ativos-do-owner", status_code=status.HTTP_204_NO_CONTENT)
def ativos_do_owner(
    sessao: Sessao, usuario: UsuarioLogado, id: UUID, entrada: AtivosDoOwnerEntrada
) -> None:
    """Torna a conta Owner dos ativos marcados (tornar Owner destes ativos, owner_id)."""
    atribuir_ativos_ao_owner.atribuir_ativos_ao_owner(
        sessao, usuario_id=id, ativo_ids=entrada.ativo_ids, solicitante=usuario
    )


class SituacaoEntrada(BaseModel):
    """Ligar ou desligar. Um campo só, e de propósito.

    Não é `PUT` como a concessão: aquela é o estado completo do que alguém
    alcança, e aplicar diferença abriria a porta para esquecer um campo. Esta é
    uma chave — o corpo inteiro é a chave.
    """

    ativo: bool


@rotas.patch("/acessos/{id}/situacao", status_code=status.HTTP_204_NO_CONTENT)
def definir_situacao(
    sessao: Sessao, usuario: UsuarioLogado, id: UUID, entrada: SituacaoEntrada
) -> Response:
    """Desativa ou reativa uma conta — a remoção do produto.

    `PATCH` e não `DELETE`: ninguém é apagado. Ver `definir_situacao` no caso
    de uso para o porquê — dez chaves estrangeiras e a autoria dos registros.
    """
    administrar_acessos.definir_situacao(
        sessao, alvo=id, ativa=entrada.ativo, solicitante=usuario
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


class TrilhaDeAcesso(BaseModel):
    ocorrido_em: str
    campo: str
    valor_anterior: str | None
    valor_novo: str | None
    concedido_por: str | None
    origem: str | None


@rotas.get("/acessos/{id}/historico")
def historico(sessao: Sessao, usuario: UsuarioLogado, id: UUID) -> list[TrilhaDeAcesso]:
    """O que já foi concedido a esta pessoa, e por quem.

    Existe para responder a pergunta que motivou a tabela: depois de um
    incidente, quem liberou este acesso? `origem` nula é impossível — o gatilho
    sempre grava `session_user`; `concedido_por` nulo significa alteração fora
    da aplicação.
    """
    administrar_acessos.exigir_administrador(usuario)

    linhas = sessao.execute(
        text(
            "select a.ocorrido_em, a.campo, a.valor_anterior, a.valor_novo, "
            "       a.origem, u.nome as autor "
            "  from usuario_auditoria a "
            "  left join usuario u on u.id = a.concedido_por "
            " where a.usuario_id = :id "
            " order by a.ocorrido_em desc limit 200"
        ),
        {"id": id},
    ).all()

    return [
        TrilhaDeAcesso(
            ocorrido_em=linha.ocorrido_em.isoformat(),
            campo=linha.campo,
            valor_anterior=linha.valor_anterior,
            valor_novo=linha.valor_novo,
            concedido_por=linha.autor,
            origem=linha.origem,
        )
        for linha in linhas
    ]
