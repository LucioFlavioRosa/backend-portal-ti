"""Cliente OIDC do Microsoft Entra ID — authorization code + PKCE.

O que este módulo faz e o que deliberadamente não faz:

    FAZ    monta a URL de autorização, troca o `code` por tokens, e VALIDA o
           `id_token` contra as chaves públicas do tenant
    NÃO    guarda o `id_token`, nem o `access_token`, nem o refresh

Depois de validado, o `id_token` já cumpriu o papel: dele saem `oid`, e-mail e
nome, e a sessão passa a ser nossa. Guardar o token do provedor seria carregar
um segredo com prazo de validade sem ter o que fazer com ele — este sistema não
chama nenhuma API da Microsoft em nome do usuário.

PKCE protege o `code` no redirecionamento.

VALIDAR ASSINATURA É O PONTO INTEIRO

Um `id_token` sem verificação de assinatura é um JSON que qualquer um escreve.
`jwt.decode` só é chamado com a chave pública correspondente ao `kid` do
cabeçalho, e com `issuer`, `audience` e expiração conferidos.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import re
import secrets
import time
from dataclasses import dataclass

import httpx
import jwt
from jwt import PyJWKClient

#: Quanto tempo a descoberta e as chaves ficam em memória.
#:
#: O Entra ID gira as chaves de assinatura, então cache eterno faz o login
#: quebrar num dia qualquer, sem mudança nenhuma do nosso lado. Uma hora é
#: curto o bastante para acompanhar a rotação e longo o bastante para não
#: transformar cada login numa ida à Microsoft.
VALIDADE_DA_DESCOBERTA = 3600

#: `openid` para receber `id_token`; `profile` e `email` para nome e e-mail.
#: Nada além disso: escopo pedido é escopo que aparece na tela de consentimento,
#: e pedir mais do que se usa é o caminho para alguém negar o consentimento
#: inteiro.
ESCOPOS = "openid profile email"

logger = logging.getLogger(__name__)

#: A nuvem pública da Microsoft.
#:
#: Configurável, e não fixo no código, por dois motivos que se somam:
#:
#:   - nuvem soberana usa outro endereço (`login.microsoftonline.us` no Azure
#:     Government, `login.partner.microsoftonline.cn` na China). Fixo, o
#:     sistema não funcionaria lá — e a descoberta só falharia no deploy.
#:   - sem isso, NÃO HÁ COMO testar o fluxo de login localmente. Um provedor
#:     OIDC falso em contêiner é a única forma de exercitar redirecionamento,
#:     troca de código e validação de assinatura de ponta a ponta; com a URL
#:     fixa, o teste para na fronteira do `httpx`.
AUTORIDADE_PADRAO = "https://login.microsoftonline.com"


#: O tenant pode ser configurado como GUID ou como domínio
#: (`aegea.onmicrosoft.com`). `tid` no token é sempre GUID, então só dá para
#: comparar quando a configuração também é um.
_GUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)


def _parece_guid(valor: str) -> bool:
    return bool(_GUID.match(valor))


class FalhaNoLogin(Exception):
    """Qualquer problema no fluxo OIDC. Vira 401, sem detalhar ao cliente."""


TIPO_DA_ASSERCAO = "urn:ietf:params:oauth:client-assertion-type:jwt-bearer"

#: Os erros em que o Entra recusou QUEM somos, e não o código: com eles vale a outra prova.
ERROS_DE_PROVA_DO_CLIENTE = frozenset({"invalid_client", "unauthorized_client"})


def _codigo_do_erro(resposta) -> tuple[str, str]:  # noqa: ANN001
    """`error` e os `error_codes` da recusa, sem a descrição."""
    try:
        corpo = resposta.json()
    except ValueError:
        return "sem_corpo", "?"
    erro = str(corpo.get("error") or "desconhecido")
    codigos = ",".join(str(c) for c in corpo.get("error_codes") or []) or "?"
    return erro, codigos


@dataclass(frozen=True, slots=True)
class Identidade:
    """O que sobra do `id_token` depois de validado."""

    entra_object_id: str
    email: str
    nome: str
    #: A claim `groups` (o app registra "groups" no token) e se é convidado B2B.
    grupos: tuple[str, ...] = ()
    externo: bool = False
    #: O token não trouxe `groups` porque a pessoa está em grupos demais (overage): com o
    #: perfil pelo grupo, o portal não sabe os grupos e não dá perfil.
    grupos_em_excesso: bool = False


def grupos_em_excesso(claims: dict) -> bool:
    """Diz se o token trocou `groups` por `_claim_names` ou `hasgroups` (overage, sem lista).

    Acima de cerca de 200 grupos, o Entra tira a lista do token. Com `groupMembershipClaims`
    em `ApplicationGroup`, o token só traz os grupos atribuídos ao aplicativo, e não passa disso.
    """
    nomes = claims.get("_claim_names")
    pela_fonte = isinstance(nomes, dict) and "groups" in nomes
    # `hasgroups`: o formato do fluxo implícito, que só avisa que há grupos demais.
    return "groups" not in claims and (pela_fonte or claims.get("hasgroups") in (True, "true"))


def grupos_e_externo(claims: dict) -> tuple[tuple[str, ...], bool]:
    """Convidado B2B: `acct` = 1 (claim opcional) ou `#EXT#` no UPN. Na dúvida, não é
    convidado só se o token disser; quem decide o papel é `provisionar`."""
    grupos = tuple(str(g) for g in (claims.get("groups") or ()))
    upn = str(claims.get("upn") or claims.get("preferred_username") or "")
    externo = claims.get("acct") == 1 or "#ext#" in upn.lower()
    return grupos, externo


@dataclass(frozen=True, slots=True)
class DesafioPkce:
    verificador: str
    desafio: str


def novo_desafio() -> DesafioPkce:
    """Gera o par verificador/desafio do PKCE (método S256)."""
    verificador = secrets.token_urlsafe(64)
    resumo = hashlib.sha256(verificador.encode("ascii")).digest()
    desafio = base64.urlsafe_b64encode(resumo).decode("ascii").rstrip("=")
    return DesafioPkce(verificador=verificador, desafio=desafio)


class ClienteEntraId:
    """Conversa com o tenant. Uma instância por processo, para reaproveitar cache."""

    def __init__(
        self,
        *,
        tenant_id: str,
        client_id: str,
        autoridade: str = AUTORIDADE_PADRAO,
        tempo_limite: float = 10.0,
    ) -> None:
        self.tenant_id = tenant_id
        self.client_id = client_id
        self.autoridade = autoridade.rstrip("/")
        self.tempo_limite = tempo_limite
        #: A asserção que o Entra aceitou da última vez: as próximas trocas vão direto a ela.
        self._prova_que_funcionou: str | None = None
        self._descoberta: dict | None = None
        self._descoberta_em: float = 0.0
        self._chaves: PyJWKClient | None = None

    # -- descoberta ----------------------------------------------------------

    @property
    def url_de_descoberta(self) -> str:
        return (
            f"{self.autoridade}/{self.tenant_id}"
            "/v2.0/.well-known/openid-configuration"
        )

    def _credencial_do_cliente(self) -> dict[str, str]:
        """A asserção da identidade do contêiner: o App Registration confia nela por
        credencial federada, e não existe segredo para vazar ou expirar."""
        from app.seguranca.identidade_azure import token_para_troca

        return {
            "client_assertion_type": TIPO_DA_ASSERCAO,
            "client_assertion": token_para_troca(),
        }

    def descoberta(self) -> dict:
        """Os endpoints do tenant, em cache com prazo."""
        agora = time.monotonic()
        if self._descoberta and agora - self._descoberta_em < VALIDADE_DA_DESCOBERTA:
            return self._descoberta

        try:
            resposta = httpx.get(self.url_de_descoberta, timeout=self.tempo_limite)
            resposta.raise_for_status()
        except httpx.HTTPError as erro:
            raise FalhaNoLogin(f"Descoberta OIDC indisponível: {erro}") from erro

        self._descoberta = resposta.json()
        self._descoberta_em = agora
        self._chaves = None  # chaves novas vêm junto com a descoberta nova
        return self._descoberta

    def _cliente_de_chaves(self) -> PyJWKClient:
        if self._chaves is None:
            self._chaves = PyJWKClient(
                self.descoberta()["jwks_uri"], cache_keys=True, lifespan=VALIDADE_DA_DESCOBERTA
            )
        return self._chaves

    # -- o fluxo -------------------------------------------------------------

    def url_de_autorizacao(
        self, *, redirect_uri: str, estado: str, desafio: str, nonce: str
    ) -> str:
        from urllib.parse import urlencode

        parametros = {
            "client_id": self.client_id,
            "response_type": "code",
            "redirect_uri": redirect_uri,
            "response_mode": "query",
            "scope": ESCOPOS,
            "state": estado,
            "nonce": nonce,
            "code_challenge": desafio,
            "code_challenge_method": "S256",
        }
        return f"{self.descoberta()['authorization_endpoint']}?{urlencode(parametros)}"

    def _provas_do_cliente(self):  # noqa: ANN202
        """As asserções possíveis, a que já funcionou primeiro.

        DUAS, PORQUE A CREDENCIAL FEDERADA DO APP REGISTRATION PODE SER DE DOIS TIPOS, e
        quem a cria é a infra da Aegea. "Managed Identity" confia no token da identidade
        gerenciada; "Kubernetes" confia no token do ServiceAccount, que o AKS projeta no pod.
        Tentar as duas faz o login funcionar com qualquer uma, sem combinar antes.
        """
        from azure.core.exceptions import ClientAuthenticationError

        from app.seguranca.identidade_azure import token_do_service_account

        def da_identidade() -> str | None:
            try:
                return self._credencial_do_cliente()["client_assertion"]
            except ClientAuthenticationError as erro:
                logger.warning("SSO sem o token da identidade gerenciada: %s", erro)
                return None

        provas = {"identidade": da_identidade, "service_account": token_do_service_account}
        ordem = sorted(provas, key=lambda nome: nome != self._prova_que_funcionou)
        for nome in ordem:
            assercao = provas[nome]()
            if assercao:
                yield nome, assercao

    def trocar_codigo(self, *, codigo: str, redirect_uri: str, verificador: str) -> str:
        """Troca o `code` pelo `id_token`. Devolve o token cru, ainda não validado."""
        pedido = {
            "client_id": self.client_id,
            "grant_type": "authorization_code",
            "code": codigo,
            "redirect_uri": redirect_uri,
            "code_verifier": verificador,
            "scope": ESCOPOS,
        }
        recusa = "nenhuma prova de cliente disponível"
        for nome, assercao in self._provas_do_cliente():
            try:
                resposta = httpx.post(
                    self.descoberta()["token_endpoint"],
                    data=pedido
                    | {"client_assertion_type": TIPO_DA_ASSERCAO, "client_assertion": assercao},
                    timeout=self.tempo_limite,
                )
            except httpx.HTTPError as erro:
                raise FalhaNoLogin(f"Endpoint de token indisponível: {erro}") from erro

            if resposta.status_code == 200:
                self._prova_que_funcionou = nome
                token = resposta.json().get("id_token")
                if not token:
                    raise FalhaNoLogin("Resposta de token sem `id_token`.")
                return token

            # Só o código do erro vai para o log: o `error_description` às vezes ecoa o que
            # foi enviado. O código basta para achar a causa (AADSTS700213 = sujeito errado).
            erro, codigos = _codigo_do_erro(resposta)
            recusa = f"{resposta.status_code} {erro} AADSTS{codigos} com a prova '{nome}'"
            # Recusa da PROVA tenta a outra: o código não foi gasto, porque o Entra recusa o
            # cliente antes de olhar o código. Qualquer outra recusa é definitiva.
            if erro not in ERROS_DE_PROVA_DO_CLIENTE:
                break
            logger.warning("Troca de código recusada: %s", recusa)
        raise FalhaNoLogin(f"Troca de código recusada: {recusa}")

    def validar(self, id_token: str, *, nonce: str) -> Identidade:
        """Confere assinatura, emissor, destinatário, prazo e `nonce`."""
        try:
            chave = self._cliente_de_chaves().get_signing_key_from_jwt(id_token)
            claims = jwt.decode(
                id_token,
                chave.key,
                algorithms=["RS256"],
                audience=self.client_id,
                issuer=self.descoberta()["issuer"],
                options={"require": ["exp", "iat", "aud", "iss", "sub"]},
            )
        except Exception as erro:  # noqa: BLE001 — qualquer falha aqui é recusa
            raise FalhaNoLogin(f"id_token inválido: {type(erro).__name__}") from erro

        # O `nonce` amarra este token ao pedido que ESTE navegador fez. Sem
        # conferir, um `id_token` válido capturado de outro login seria aceito.
        #
        # `compare_digest` por consistência com o resto: não vi como explorar o
        # tempo aqui, mas comparar segredo com `!=` é o hábito que se quer não
        # ter em lugar nenhum.
        if not secrets.compare_digest(str(claims.get("nonce") or ""), nonce):
            raise FalhaNoLogin("Nonce divergente.")

        # `tid` é o tenant que emitiu. O `issuer` já é específico do tenant, e
        # `aud` já é conferido — então isto é cinto além do suspensório. Custa
        # uma comparação e fecha a hipótese de um emissor `common`/`organizations`
        # aceitar token de outro diretório.
        if _parece_guid(self.tenant_id) and claims.get("tid") != self.tenant_id:
            raise FalhaNoLogin("Token de outro tenant.")

        # `oid` é o identificador estável da pessoa no diretório. `sub` também é
        # estável, mas muda por aplicação — usá-lo faria a mesma pessoa virar
        # dois usuários se o app for registrado de novo.
        oid = claims.get("oid")
        if not oid:
            raise FalhaNoLogin("Token sem `oid`.")

        email = (
            claims.get("preferred_username")
            or claims.get("email")
            or claims.get("upn")
        )
        if not email:
            raise FalhaNoLogin("Token sem e-mail.")

        grupos, externo = grupos_e_externo(claims)
        return Identidade(
            entra_object_id=str(oid),
            email=str(email),
            nome=str(claims.get("name") or email),
            grupos=grupos,
            externo=externo,
            grupos_em_excesso=grupos_em_excesso(claims),
        )
