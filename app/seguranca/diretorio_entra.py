"""Os membros do grupo do Entra ID que usa o portal, lidos pela Microsoft Graph.

O login (`oidc.py`) só conhece quem já entrou. Para escolher responsáveis e conceder
acesso antes do primeiro login, o portal lê o grupo com a identidade do contêiner:
credencial federada (`client_assertion`), sem segredo, e a permissão de aplicação
`GroupMember.Read.All` com consentimento de administrador.

Só leitura, e só nome, e-mail e o `oid` (o mesmo `oid` do login: é ele que casa o
usuário criado antes com a pessoa quando ela entrar).
"""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Mapping, Sequence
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
#: Uma falha da Graph fica guardada por este tempo: com ela fora, as threads não se
#: empilham esperando o tempo limite de cada pedido.
VALIDADE_DA_FALHA = 30.0
#: O `id` de um membro: GUID do Entra (ou o id de teste), sem espaço.
_ID_VALIDO = re.compile(r"[0-9A-Za-z-]{1,64}")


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


@dataclass(frozen=True, slots=True)
class MembrosDosGrupos:
    """Os membros dos grupos dos perfis e quando a lista mais antiga foi lida (Graph, cache).

    `lido_em` é do relógio monotônico do processo: a decisão tirada desta lista não vale
    além de `lido_em + VALIDADE_DA_LISTA`.
    """

    grupos: Mapping[str, frozenset[str]]
    lido_em: float

    def de(self, oid: str) -> tuple[str, ...]:
        """Os grupos de que a conta é membro, na ordem dos candidatos (membro, grupo)."""
        procurado = oid.strip().lower()
        return tuple(g for g, membros in self.grupos.items() if procurado in membros)


class LeitorDeGrupos(Protocol):
    """O que o perfil pelo grupo pergunta ao Entra (membros dos grupos, Graph)."""

    def membros_dos_grupos(self, candidatos: Sequence[str]) -> MembrosDosGrupos: ...

    def grupos_de(self, oid: str, candidatos: Sequence[str]) -> tuple[str, ...]: ...


@dataclass(frozen=True, slots=True)
class _ListaGuardada:
    lido_em: float
    #: Nulo: a leitura falhou, e a falha vale até `vale_ate`.
    membros: frozenset[str] | None
    vale_ate: float


def _id_do_membro(usuario: dict) -> str:
    valor = usuario.get("id")
    if not isinstance(valor, str) or not _ID_VALIDO.fullmatch(valor):
        raise DiretorioIndisponivel("Membro da Graph sem id válido.")
    return valor.lower()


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
        self._membros_por_grupo: dict[str, _ListaGuardada] = {}
        self._travas_por_grupo: dict[str, threading.Lock] = {}
        # As rotas rodam em threads: quando a lista vence, quem chega junto espera a
        # primeira leitura em vez de cada um ler o grupo inteiro de novo.
        self._trava = threading.Lock()
        self._trava_do_token = threading.Lock()

    def membros(self) -> list[Membro]:
        with self._trava:
            agora = time.monotonic()
            if self._lista_em and agora - self._lista_em < VALIDADE_DA_LISTA:
                return self._lista
            self._lista = self._ler_o_grupo()
            self._lista_em = time.monotonic()
            return self._lista

    def grupos_de(self, oid: str, candidatos: Sequence[str]) -> tuple[str, ...]:
        """Diz em quais dos grupos a conta está (membros do grupo, perfil pelo grupo, Graph).

        Lê os membros de cada candidato, com subgrupos, e guarda a lista de cada grupo por
        `VALIDADE_DA_LISTA`: uma leitura por grupo na janela, nunca uma por pedido. Quem foi
        apagado do Entra não está em grupo nenhum. Ids comparados sem diferença de caixa.

        Args:
            oid: o `oid` da conta no Entra.
            candidatos: os ids dos grupos dos perfis.
        Returns:
            Os candidatos de que a conta é membro, em minúsculas, na ordem dos candidatos.
        Raises:
            DiretorioIndisponivel: a Graph recusou, não respondeu ou respondeu fora do formato.
        """
        return self.membros_dos_grupos(candidatos).de(oid)

    def membros_dos_grupos(self, candidatos: Sequence[str]) -> MembrosDosGrupos:
        """Lê os membros dos grupos dos perfis, guardados por grupo (Graph, cache, 5 minutos).

        Cada grupo tem a sua trava: a leitura de um não espera a de outro, e quem pede o
        mesmo grupo junto espera a mesma leitura. Membro sem `id` válido ou página que falha
        tornam o grupo indisponível inteiro, e a falha fica guardada por `VALIDADE_DA_FALHA`.

        Args:
            candidatos: os ids dos grupos dos perfis, em qualquer caixa.
        Raises:
            DiretorioIndisponivel: a Graph recusou, não respondeu ou respondeu fora do formato.
        """
        grupos = dict.fromkeys(g.strip().lower() for g in candidatos if g and g.strip())
        lidos = {g: self._membros_do_grupo(g) for g in grupos}
        return MembrosDosGrupos(
            grupos={g: lista.membros or frozenset() for g, lista in lidos.items()},
            lido_em=min((lista.lido_em for lista in lidos.values()), default=time.monotonic()),
        )

    def _membros_do_grupo(self, grupo: str) -> _ListaGuardada:
        """A lista guardada do grupo, ou a leitura nova na Graph quando ela venceu."""
        with self._trava:
            trava_do_grupo = self._travas_por_grupo.setdefault(grupo, threading.Lock())
        with trava_do_grupo:
            agora = time.monotonic()
            guardada = self._membros_por_grupo.get(grupo)
            if guardada is None or guardada.vale_ate <= agora:
                guardada = self._ler_membros(grupo, agora)
                self._membros_por_grupo[grupo] = guardada
        if guardada.membros is None:
            raise DiretorioIndisponivel(f"Grupo {grupo} indisponível na Graph há pouco.")
        return guardada

    def _ler_membros(self, grupo: str, agora: float) -> _ListaGuardada:
        # `agora` é de antes do pedido: a lista vale desde quando ainda podia estar velha.
        try:
            membros = frozenset(_id_do_membro(u) for u in self._transitivos(grupo, "id"))
        except DiretorioIndisponivel:
            return _ListaGuardada(agora, None, agora + VALIDADE_DA_FALHA)
        return _ListaGuardada(agora, membros, agora + VALIDADE_DA_LISTA)

    def _ler_o_grupo(self) -> list[Membro]:
        if not self.grupo_id:
            raise DiretorioIndisponivel("Grupo do portal não configurado.")
        achados: dict[str, Membro] = {}
        for u in self._transitivos(self.grupo_id, "id,displayName,mail,userPrincipalName"):
            membro = _membro(u)
            if membro:
                achados[membro.oid] = membro
        return sorted(achados.values(), key=lambda m: (m.nome.lower(), m.email.lower()))

    def _transitivos(self, grupo: str, campos: str) -> list[dict]:
        """Lê os usuários do grupo, com os de subgrupos, página a página (membros, Graph).

        Raises:
            DiretorioIndisponivel: recusa, página fora da Graph ou formato inesperado.
        """
        # `transitiveMembers`: quem está num subgrupo também é do grupo.
        url: str | None = (
            f"{self.graph}/groups/{quote(grupo, safe='')}/transitiveMembers/microsoft.graph.user"
            f"?$select={campos}&$top=999"
        )
        usuarios: list[dict] = []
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
                if not isinstance(u, dict):
                    raise DiretorioIndisponivel("Membro da Graph em formato inesperado.")
                usuarios.append(u)
            url = corpo.get("@odata.nextLink")
            if url is not None and not isinstance(url, str):
                raise DiretorioIndisponivel("Próxima página da Graph sem endereço.")
        return usuarios

    def _pagina(self, url: str) -> dict:
        cabecalhos = {"Authorization": f"Bearer {self._token_da_graph()}"}
        try:
            resposta = httpx.get(url, headers=cabecalhos, timeout=self.tempo_limite)
        except httpx.HTTPError as erro:
            raise DiretorioIndisponivel(f"Graph não respondeu: {erro}") from erro
        if resposta.status_code != 200:
            raise DiretorioIndisponivel(f"Graph recusou a leitura do grupo: {resposta.status_code}")
        corpo = _json(resposta)
        if not isinstance(corpo.get("value"), list):
            raise DiretorioIndisponivel("Resposta da Graph sem a lista de membros.")
        return corpo

    def _token_da_graph(self) -> str:
        # Grupos diferentes leem em paralelo: um só renova o token.
        with self._trava_do_token:
            return self._token_valido()

    def _token_valido(self) -> str:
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


def _membro(u: dict) -> Membro | None:
    """Sem e-mail não há como ligar à pessoa nem ao login: fica de fora."""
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
