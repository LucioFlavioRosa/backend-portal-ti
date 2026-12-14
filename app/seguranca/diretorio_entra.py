"""Os membros do grupo do Entra ID que usa o portal, lidos pela Microsoft Graph.

O login (`oidc.py`) só conhece quem já entrou. Para escolher responsáveis e conceder
acesso antes do primeiro login, o portal lê o grupo com a identidade do contêiner:
credencial federada (`client_assertion`), sem segredo, e a permissão de aplicação
`GroupMember.Read.All` com consentimento de administrador.

Só leitura, e só nome, e-mail e o `oid` (o mesmo `oid` do login: é ele que casa o
usuário criado antes com a pessoa quando ela entrar).
"""

from __future__ import annotations

import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from typing import Protocol
from urllib.parse import quote

import httpx

GRAPH = "https://graph.microsoft.com/v1.0"
ESCOPO_GRAPH = "https://graph.microsoft.com/.default"
TIPO_DA_ASSERCAO = "urn:ietf:params:oauth:client-assertion-type:jwt-bearer"
#: O grupo muda pouco, e a lista aparece em telas de administração: cinco minutos
#: poupam a Microsoft sem deixar quem acabou de entrar no grupo esperando muito.
#: Cada réplica guarda a sua: entre elas a lista pode divergir por até esse prazo.
VALIDADE_DA_LISTA = 300.0
#: Folga para renovar o token antes de vencer.
FOLGA_DO_TOKEN = 120.0
#: 999 por página: cem páginas são quase cem mil pessoas. Passar disso é defeito.
MAXIMO_DE_PAGINAS = 100


class DiretorioIndisponivel(Exception):
    """A Graph recusou, não respondeu ou respondeu o que não se entende.

    A mensagem vai para o log, não para a tela.
    """


@dataclass(frozen=True, slots=True)
class Membro:
    oid: str
    nome: str
    email: str


class Diretorio(Protocol):
    def membros(self) -> list[Membro]: ...


class LeitorDeGrupos(Protocol):
    """O que a etapa GRP pergunta ao Entra sobre uma pessoa (grupos, convidado, Graph)."""

    def grupos_de(self, oid: str, candidatos: Sequence[str]) -> tuple[str, ...]: ...

    def convidado(self, oid: str) -> bool: ...


class DiretorioEntra:
    """Uma instância por processo: guarda o token e a lista com prazo.

    Sem `grupo_id`, serve só para ler os grupos de uma pessoa (perfil pelo grupo).
    """

    def __init__(
        self,
        *,
        tenant_id: str,
        client_id: str,
        grupo_id: str | None = None,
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
        # As rotas rodam em threads: quando a lista vence, quem chega junto espera a
        # primeira leitura em vez de cada um ler o grupo inteiro de novo.
        self._trava = threading.Lock()

    def membros(self) -> list[Membro]:
        with self._trava:
            agora = time.monotonic()
            if self._lista_em and agora - self._lista_em < VALIDADE_DA_LISTA:
                return self._lista
            self._lista = self._ler_o_grupo()
            self._lista_em = time.monotonic()
            return self._lista

    def grupos_de(self, oid: str, candidatos: Sequence[str]) -> tuple[str, ...]:
        """Diz em quais dos grupos a pessoa está (checkMemberGroups, membro, perfil pelo grupo).

        Pergunta só pelos `candidatos`, e conta subgrupo (transitivo). Sem cache: quem chama
        relê no prazo do cache de autorização.

        Args:
            oid: o `oid` da pessoa no Entra.
            candidatos: os ids dos grupos dos perfis.
        Returns:
            Os candidatos de que a pessoa é membro, na ordem dos candidatos.
        Raises:
            DiretorioIndisponivel: a Graph recusou, não respondeu ou respondeu fora do formato.
        """
        if not candidatos:
            return ()
        valor = self._ler_json(
            f"{self.graph}/users/{quote(oid, safe='')}/checkMemberGroups",
            "dos grupos da pessoa",
            corpo={"groupIds": list(candidatos)},
        ).get("value")
        if not isinstance(valor, list) or not all(isinstance(g, str) for g in valor):
            raise DiretorioIndisponivel("Resposta da Graph sem a lista de grupos.")
        return tuple(g for g in candidatos if g in set(valor))

    def convidado(self, oid: str) -> bool:
        """Diz se a pessoa é convidada (B2B, externo, `userType` Guest ou `#EXT#` no UPN).

        Raises:
            DiretorioIndisponivel: a Graph recusou, não respondeu ou respondeu fora do formato.
        """
        corpo = self._ler_json(
            f"{self.graph}/users/{quote(oid, safe='')}?$select=userType,userPrincipalName",
            "do usuário",
        )
        tipo, upn = corpo.get("userType"), corpo.get("userPrincipalName")
        if not isinstance(tipo, str | None) or not isinstance(upn, str | None):
            raise DiretorioIndisponivel("Usuário da Graph com campo em formato inesperado.")
        return tipo == "Guest" or "#ext#" in (upn or "").lower()

    def _ler_o_grupo(self) -> list[Membro]:
        if not self.grupo_id:
            raise DiretorioIndisponivel("Grupo do portal não configurado.")
        # `transitiveMembers`: quem está num subgrupo também é do grupo.
        url: str | None = (
            f"{self.graph}/groups/{self.grupo_id}/transitiveMembers/microsoft.graph.user"
            "?$select=id,displayName,mail,userPrincipalName&$top=999"
        )
        achados: dict[str, Membro] = {}
        visitadas: set[str] = set()
        while url:
            # O token só vai para a Graph: um `nextLink` de outro endereço o levaria embora.
            if not url.startswith(f"{self.graph}/") or url in visitadas:
                raise DiretorioIndisponivel(f"Próxima página inesperada da Graph: {url[:80]}")
            if len(visitadas) >= MAXIMO_DE_PAGINAS:
                raise DiretorioIndisponivel("Grupo com páginas demais na Graph.")
            visitadas.add(url)
            corpo = self._pagina(url)
            for u in corpo["value"]:
                membro = _membro(u)
                if membro:
                    achados[membro.oid] = membro
            url = corpo.get("@odata.nextLink")
            if url is not None and not isinstance(url, str):
                raise DiretorioIndisponivel("Próxima página da Graph sem endereço.")
        return sorted(achados.values(), key=lambda m: (m.nome.lower(), m.email.lower()))

    def _ler_json(self, url: str, do_que: str, corpo: dict | None = None) -> dict:
        """Chama a Graph com o token e devolve o corpo da resposta (leitura, consulta, Graph).

        Args:
            corpo: com ele, `POST` em JSON (ações como `checkMemberGroups`); sem, `GET`.
        """
        cabecalhos = {"Authorization": f"Bearer {self._token_da_graph()}"}
        try:
            if corpo is None:
                resposta = httpx.get(url, headers=cabecalhos, timeout=self.tempo_limite)
            else:
                resposta = httpx.post(
                    url, json=corpo, headers=cabecalhos, timeout=self.tempo_limite
                )
        except httpx.HTTPError as erro:
            raise DiretorioIndisponivel(f"Graph não respondeu: {erro}") from erro
        if resposta.status_code != 200:
            raise DiretorioIndisponivel(f"Graph recusou a leitura {do_que}: {resposta.status_code}")
        return _json(resposta)

    def _pagina(self, url: str) -> dict:
        corpo = self._ler_json(url, "do grupo")
        if not isinstance(corpo.get("value"), list):
            raise DiretorioIndisponivel("Resposta da Graph sem a lista de membros.")
        return corpo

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
        corpo = _json(resposta)
        token = corpo.get("access_token")
        try:
            validade = float(corpo.get("expires_in", 3600))
        except (TypeError, ValueError) as erro:
            raise DiretorioIndisponivel("Token da Graph com validade ilegível.") from erro
        if not isinstance(token, str) or not token:
            raise DiretorioIndisponivel("Resposta de token sem `access_token`.")
        self._token = token
        self._token_vence_em = time.time() + validade
        return self._token


def _json(resposta) -> dict:  # noqa: ANN001
    try:
        corpo = resposta.json()
    except ValueError as erro:
        raise DiretorioIndisponivel("Resposta da Microsoft que não é JSON.") from erro
    if not isinstance(corpo, dict):
        raise DiretorioIndisponivel("Resposta da Microsoft em formato inesperado.")
    return corpo


def _membro(u: object) -> Membro | None:
    """Sem e-mail não há como ligar à pessoa nem ao login: fica de fora."""
    if not isinstance(u, dict):
        raise DiretorioIndisponivel("Membro da Graph em formato inesperado.")
    oid, nome = u.get("id"), u.get("displayName")
    email = u.get("mail") or u.get("userPrincipalName")
    for valor in (oid, nome, email):
        if valor is not None and not isinstance(valor, str):
            raise DiretorioIndisponivel("Membro da Graph com campo em formato inesperado.")
    email = (email or "").strip()
    if not oid or not email:
        return None
    return Membro(oid=oid, nome=(nome or email).strip(), email=email)


@lru_cache(maxsize=4)
def leitor_de_grupos(tenant: str, cliente: str, autoridade: str) -> DiretorioEntra:
    """Devolve o cliente da Graph que lê os grupos de uma pessoa, um por processo (token, cache)."""
    return DiretorioEntra(tenant_id=tenant, client_id=cliente, autoridade=autoridade)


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
