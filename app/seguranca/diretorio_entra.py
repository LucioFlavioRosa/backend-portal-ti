"""Os membros do grupo do Entra ID que usa o portal, lidos pela Microsoft Graph.

O login (`oidc.py`) só conhece quem já entrou. Para escolher responsáveis e conceder
acesso antes do primeiro login, o portal lê o grupo com a identidade do contêiner:
credencial federada (`client_assertion`), sem segredo, e a permissão de aplicação
`GroupMember.Read.All` com consentimento de administrador.

Só leitura, e só nome, e-mail e o `oid` (o mesmo `oid` do login: é ele que casa o
usuário criado antes com a pessoa quando ela entrar).
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Protocol

import httpx

GRAPH = "https://graph.microsoft.com/v1.0"
ESCOPO_GRAPH = "https://graph.microsoft.com/.default"
TIPO_DA_ASSERCAO = "urn:ietf:params:oauth:client-assertion-type:jwt-bearer"
#: O grupo muda pouco, e a lista aparece em telas de administração: cinco minutos
#: poupam a Microsoft sem deixar quem acabou de entrar no grupo esperando muito.
VALIDADE_DA_LISTA = 300.0
#: Folga para renovar o token antes de vencer.
FOLGA_DO_TOKEN = 120.0


class DiretorioIndisponivel(Exception):
    """A Graph recusou ou não respondeu. A mensagem vai para o log, não para a tela."""


@dataclass(frozen=True, slots=True)
class Membro:
    oid: str
    nome: str
    email: str


class Diretorio(Protocol):
    def membros(self) -> list[Membro]: ...


class DiretorioEntra:
    """Uma instância por processo: guarda o token e a lista com prazo."""

    def __init__(
        self,
        *,
        tenant_id: str,
        client_id: str,
        grupo_id: str,
        autoridade: str = "https://login.microsoftonline.com",
        graph: str = GRAPH,
        tempo_limite: float = 10.0,
    ) -> None:
        self.tenant_id = tenant_id
        self.client_id = client_id
        self.grupo_id = grupo_id
        self.autoridade = autoridade.rstrip("/")
        self.graph = graph.rstrip("/")
        self.tempo_limite = tempo_limite
        self._token = ""
        self._token_vence_em = 0.0
        self._lista: list[Membro] = []
        self._lista_em = 0.0

    def membros(self) -> list[Membro]:
        agora = time.monotonic()
        if self._lista_em and agora - self._lista_em < VALIDADE_DA_LISTA:
            return self._lista
        self._lista = self._ler_o_grupo()
        self._lista_em = agora
        return self._lista

    def _ler_o_grupo(self) -> list[Membro]:
        # `transitiveMembers`: quem está num subgrupo também é do grupo.
        url: str | None = (
            f"{self.graph}/groups/{self.grupo_id}/transitiveMembers/microsoft.graph.user"
            "?$select=id,displayName,mail,userPrincipalName&$top=999"
        )
        achados: dict[str, Membro] = {}
        while url:
            try:
                resposta = httpx.get(
                    url,
                    headers={"Authorization": f"Bearer {self._token_da_graph()}"},
                    timeout=self.tempo_limite,
                )
            except httpx.HTTPError as erro:
                raise DiretorioIndisponivel(f"Graph não respondeu: {erro}") from erro
            if resposta.status_code != 200:
                raise DiretorioIndisponivel(
                    f"Graph recusou a leitura do grupo: {resposta.status_code}"
                )
            corpo = resposta.json()
            for u in corpo.get("value", []):
                # Sem e-mail não há como ligar à pessoa nem ao login.
                email = (u.get("mail") or u.get("userPrincipalName") or "").strip()
                if u.get("id") and email:
                    achados[u["id"]] = Membro(
                        oid=u["id"], nome=(u.get("displayName") or email).strip(), email=email
                    )
            url = corpo.get("@odata.nextLink")
        return sorted(achados.values(), key=lambda m: (m.nome.lower(), m.email.lower()))

    def _token_da_graph(self) -> str:
        if self._token and time.time() < self._token_vence_em - FOLGA_DO_TOKEN:
            return self._token
        from app.seguranca.identidade_azure import token_para_troca

        try:
            resposta = httpx.post(
                f"{self.autoridade}/{self.tenant_id}/oauth2/v2.0/token",
                data={
                    "client_id": self.client_id,
                    "scope": ESCOPO_GRAPH,
                    "grant_type": "client_credentials",
                    "client_assertion_type": TIPO_DA_ASSERCAO,
                    "client_assertion": token_para_troca(),
                },
                timeout=self.tempo_limite,
            )
        except httpx.HTTPError as erro:
            raise DiretorioIndisponivel(f"Endpoint de token indisponível: {erro}") from erro
        if resposta.status_code != 200:
            raise DiretorioIndisponivel(f"Token da Graph recusado: {resposta.status_code}")
        corpo = resposta.json()
        self._token = corpo["access_token"]
        self._token_vence_em = time.time() + float(corpo.get("expires_in", 3600))
        return self._token


class DiretorioFicticio:
    """`DIRETORIO_MOCK=true`: membros inventados, para o ambiente local. Produção recusa."""

    MEMBROS = tuple(
        Membro(
            oid=f"diretorio-ficticio-{i}",
            nome=f"Pessoa do Grupo {i}",
            email=f"grupo{i}@exemplo.invalid",
        )
        for i in range(1, 9)
    )

    def membros(self) -> list[Membro]:
        return list(self.MEMBROS)
