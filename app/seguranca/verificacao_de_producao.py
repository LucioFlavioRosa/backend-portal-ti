"""Conferência da configuração ao subir em produção.

Todo controle de segurança deste projeto depende de uma variável de ambiente
estar certa. Variável de ambiente é a parte do sistema que ninguém revisa: não
tem teste, não tem code review, e erra em silêncio — o serviço sobe, responde
200, e a proteção simplesmente não está lá.

Esta é a única parte do código que **recusa subir**. A escolha é deliberada: em
Container App, um contêiner que não inicia aparece em minutos no portal e no
alerta; uma allowlist de CORS com `localhost` dentro não aparece nunca.

A régua entre recusar e avisar:

    RECUSA   a configuração torna um controle inexistente ou inverte seu efeito
    AVISA    a configuração é defensável, mas provavelmente não é o que se quis
"""

from __future__ import annotations

import ipaddress
import os
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

from app.configuracao import AMBIENTES_LOCAIS, SEGREDO_PUBLICADO, Configuracao
from app.observabilidade import obter_logger

logger = obter_logger("configuracao")


def _banco_e_local(url: str) -> bool:
    """Reconhece a connection string padrão do desenvolvimento."""
    return any(marca in url for marca in ("@localhost", "@127.0.0.1", "@db:", "@[::1]"))


#: Modos de `sslmode` que ACEITAM conexão em texto claro.
#:
#: A distinção importa: `prefer` é o padrão do libpq e parece seguro pelo nome —
#: ele tenta TLS e, se o servidor recusar, **continua em claro sem avisar**.
#: `allow` é pior: tenta em claro primeiro. Nos dois casos, quem estiver no
#: caminho da rede só precisa recusar o TLS uma vez.
SSLMODE_INSEGURO = frozenset({"disable", "allow", "prefer"})


def _problema_no_tls(url: str) -> str | None:
    """Por que esta connection string não garante TLS."""
    partes = urlsplit(url)
    parametros = parse_qs(partes.query)
    modo = (parametros.get("sslmode") or [""])[0].strip().lower()

    if not modo:
        return (
            "sem `sslmode`: o libpq usa `prefer`, que tenta TLS e cai para "
            "texto claro sem avisar se o servidor recusar"
        )
    if modo in SSLMODE_INSEGURO:
        return f"`sslmode={modo}` aceita conexão em texto claro"
    return None


class ConfiguracaoInsegura(RuntimeError):
    """A aplicação recusa subir em produção com esta configuração."""


def _problema_na_origem(origem: str) -> str | None:
    """Por que esta origem não deveria estar numa allowlist de produção.

    A origem é ANALISADA, e não procurada por substring. Procurar `"localhost"`
    no texto erraria dos dois lados: deixaria passar `http://[::1]`,
    `http://0.0.0.0` e `http://192.168.1.5`, e recusaria
    `https://localhost.aegea.com.br`, que é um domínio legítimo.

    A regra é sobre duas propriedades:

        1. o esquema precisa ser https — com `allow_credentials=True`, uma
           origem http significa sessão trafegando a partir de página em claro;
        2. o host não pode ser desta máquina nem de rede interna.

    Domínio comum passa sem julgamento: não há como o código saber se
    `https://qualquercoisa.com.br` é legítimo, e fingir que sabe daria falso
    positivo em deploy legítimo.
    """
    partes = urlsplit(origem)

    if partes.scheme != "https":
        return f"{origem!r} não usa https"

    host = (partes.hostname or "").lower()

    if not host:
        return f"{origem!r} não tem host"

    if host == "localhost" or host.endswith(".localhost"):
        return f"{origem!r} aponta para a própria máquina"

    try:
        endereco = ipaddress.ip_address(host)
    except ValueError:
        # Nome de domínio. Nada a objetar daqui.
        return None

    if (
        endereco.is_loopback
        or endereco.is_private
        or endereco.is_link_local
        or endereco.is_unspecified
    ):
        return f"{origem!r} é endereço de rede interna"

    return None


@dataclass(frozen=True, slots=True)
class Achado:
    campo: str
    problema: str
    correcao: str


def _achado_se(condicao: bool, campo: str, problema: str, correcao: str) -> Achado | None:
    """Monta o achado de uma verificação simples (achado, controle inexistente) quando vale.

    Args:
        condicao: verdadeiro quando a configuração tem o defeito.
        campo: a variável de ambiente que o achado aponta.
    Returns:
        O achado, ou None quando a configuração está certa.
    """
    return Achado(campo, problema, correcao) if condicao else None


#: Uma verificação: recebe a configuração e devolve o achado, ou `None` quando
#: está tudo certo. Assinatura única para as catorze — é o que permite listá-las
#: em vez de encadear catorze `if`.
Verificacao = Callable[[Configuracao], Achado | None]


# -- o que torna um controle inexistente --------------------------------------


def _autenticacao_de_mentira(c: Configuracao) -> Achado | None:
    return _achado_se(
        c.auth_mock,
        "AUTH_MOCK",
        "a autenticação de desenvolvimento devolve um usuário fixo: "
        "qualquer pessoa que alcance a URL entra como esse usuário",
        "AUTH_MOCK=false, com o SSO do Entra ID configurado",
    )


def _diretorio_de_mentira(c: Configuracao) -> Achado | None:
    return _achado_se(
        c.diretorio_mock,
        "DIRETORIO_MOCK",
        "a lista do grupo do Entra é inventada: quem administra concederia acesso a "
        "pessoas que não existem",
        "DIRETORIO_MOCK=false, com ENTRA_GRUPO_ID do grupo do portal",
    )


def _perfil_pelo_grupo_sem_grupos(c: Configuracao) -> Achado | None:
    """Barra a subida do perfil pelo grupo com grupo faltando ou repetido entre perfis.

    Dois perfis no mesmo grupo dariam a todos do grupo o maior deles (Comum igual a
    Superusuário).
    """
    if not c.perfis_pelo_entra:
        return None
    grupos = (
        ("ENTRA_GRUPO_SUPERUSUARIO_ID", c.entra_grupo_superusuario_id),
        ("ENTRA_GRUPO_OWNER_ID", c.entra_grupo_owner_id),
        ("ENTRA_GRUPO_COMUM_ID", c.entra_grupo_comum_id),
    )
    faltam = [nome for nome, valor in grupos if not (valor or "").strip()]
    ids = [(valor or "").strip().lower() for _, valor in grupos]
    if faltam:
        motivo = "falta " + ", ".join(faltam) + ": o perfil desse grupo ninguém recebe"
    elif len(set(ids)) < len(ids):
        motivo = "dois perfis estão no mesmo grupo: todos do grupo teriam o maior perfil"
    else:
        return None
    return Achado(
        "PERFIS_PELO_ENTRA",
        "o perfil vem dos grupos do Entra, e " + motivo,
        "três grupos diferentes, um por perfil, ou PERFIS_PELO_ENTRA=false",
    )


def _origem_impropria(c: Configuracao) -> Achado | None:
    problemas = [p for p in (_problema_na_origem(o) for o in c.origens_permitidas) if p]
    if not problemas:
        return None
    return Achado(
        "ORIGENS_PERMITIDAS",
        "origem imprópria na allowlist de produção: "
        + "; ".join(problemas)
        + ". Com `allow_credentials=True`, uma página servida nessa origem "
        "lê a API com a sessão de quem estiver logado",
        "deixar só os domínios https reais do painel",
    )


def _segredo_de_sessao_fraco(c: Configuracao) -> Achado | None:
    if "sessao_secreta" not in c.model_fields_set:
        return Achado(
            "SESSAO_SECRETA",
            "ausente: cada réplica sorteia o seu segredo, e as sessões caem a cada "
            "reinício e a cada troca de réplica",
            "um valor aleatório de pelo menos 32 bytes, guardado como secret do contêiner",
        )
    if c.sessao_secreta == SEGREDO_PUBLICADO:
        return Achado(
            "SESSAO_SECRETA",
            "o segredo padrão está no Git. Quem o conhece assina o cookie de "
            "sessão de QUALQUER pessoa — basta trocar o UUID e assinar de "
            "novo. Não é adivinhar senha: é emitir a sessão",
            "um valor aleatório de pelo menos 32 bytes, guardado como secret do contêiner",
        )
    if len(c.sessao_secreta) < 32:
        return Achado(
            "SESSAO_SECRETA",
            f"tem {len(c.sessao_secreta)} caracteres. Segredo curto "
            "é forçável offline: quem captura um cookie assinado testa "
            "candidatos até a assinatura bater, sem tocar no servidor",
            "pelo menos 32 caracteres aleatórios",
        )
    return None


def _sso_sem_porta(c: Configuracao) -> Achado | None:
    """Sem tenant e client id não há para onde mandar ninguém.

    AVISO, E NÃO RECUSA. Não deixa controle nenhum aberto: sem client id o SSO fica
    desligado (`configuracao.py`) e login e callback respondem 503 com a explicação — nada
    entra. Recusar a subida só impediria publicar o portal enquanto o App Registration
    do cliente não existe, que é o caso da primeira subida na Aegea.
    """
    if c.auth_mock or (c.entra_tenant_id and c.entra_client_id):
        return None
    return Achado(
        "ENTRA_TENANT_ID / ENTRA_CLIENT_ID",
        "SSO ligado sem tenant ou sem client id: ninguém consegue entrar, "
        "e o erro só aparece quando a primeira pessoa tenta",
        "preencher ENTRA_TENANT_ID e ENTRA_CLIENT_ID, do App Registration",
    )


def _sso_sem_identidade(c: Configuracao) -> Achado | None:
    """Sem a identidade do contêiner, a troca do `code` é recusada pelo tenant."""
    if c.auth_mock or c.azure_client_id:
        return None
    return Achado(
        "AZURE_CLIENT_ID",
        "SSO ligado sem identidade gerenciada: a aplicação não prova ao tenant quem é",
        "AZURE_CLIENT_ID da identidade do contêiner, com a credencial federada",
    )


def _segredo_de_cliente_presente(_: Configuracao) -> Achado | None:
    """Este portal não tem client secret. A variável, mesmo vazia, indica deploy errado."""
    if "ENTRA_CLIENT_SECRET" not in os.environ:
        return None
    return Achado(
        "ENTRA_CLIENT_SECRET",
        "presente no ambiente, e este portal usa só credencial federada",
        "remover a variável do ambiente",
    )


def _sem_limite_de_taxa(c: Configuracao) -> Achado | None:
    if c.limite_de_taxa_ligado:
        return None
    return Achado(
        "LIMITE_DE_TAXA_LIGADO",
        "sem limite de taxa, uma única origem consome a capacidade "
        "do serviço inteiro",
        "LIMITE_DE_TAXA_LIGADO=true, ou a borda aplicando o teto",
    )


def _sql_no_log(c: Configuracao) -> Achado | None:
    if not c.banco_echo:
        return None
    return Achado(
        "BANCO_ECHO",
        "o SQLAlchemy passa a registrar cada comando SQL COM OS "
        "PARÂMETROS. O termo pesquisado em `q=` e as respostas das fichas "
        "vão parar no log e na telemetria",
        "BANCO_ECHO=false",
    )


def _banco_sem_tls(c: Configuracao) -> Achado | None:
    tls = _problema_no_tls(c.banco_url)
    if not tls or _banco_e_local(c.banco_url):
        return None
    return Achado(
        "BANCO_URL",
        f"{tls}. O tráfego entre o Container App e o Postgres carrega "
        "as respostas das fichas",
        "acrescentar `?sslmode=require` — ou `verify-full`, que também "
        "confere o certificado do servidor",
    )


def _banco_na_propria_maquina(c: Configuracao) -> Achado | None:
    if not _banco_e_local(c.banco_url):
        return None
    return Achado(
        "BANCO_URL",
        "aponta para a própria máquina em produção. É o valor padrão do "
        "código: esquecer a variável no Container App não dá erro de "
        "configuração, dá erro de conexão na primeira consulta — ou, "
        "pior, conecta num Postgres local se houver um",
        "a connection string do Postgres gerenciado",
    )


def _sem_reposicao(campo: str, por_segundo: float) -> Achado | None:
    if por_segundo > 0:
        return None
    return Achado(
        f"LIMITE_POR_{campo}_POR_SEGUNDO",
        "reposição zero ou negativa: o balde nunca devolve ficha. "
        "Depois da rajada inicial, quem for barrado fica barrado "
        "para sempre — inclusive gente legítima",
        "um valor positivo; ver os padrões em `configuracao.py`",
    )


def _sem_capacidade(campo: str, capacidade: int) -> Achado | None:
    if capacidade > 0:
        return None
    return Achado(
        f"LIMITE_POR_{campo}_CAPACIDADE",
        "capacidade zero ou negativa: nenhuma requisição passa",
        "um valor positivo; ver os padrões em `configuracao.py`",
    )


# QUATRO VERIFICAÇÕES, E NÃO DUAS COM UM LAÇO DENTRO.
#
# Foram duas por uma versão, cada uma percorrendo os dois baldes e devolvendo
# no primeiro inválido — e com isso uma configuração que zerava IP E USUÁRIO
# acusava só o IP. Quem corrigisse o que a mensagem apontou subiria de novo e
# levaria o segundo erro na cara.
#
# São quatro porque são quatro perguntas: cada balde tem reposição e
# capacidade, e cada uma quebra de um jeito. `Achado | None` é o contrato de
# todas as verificações; devolver lista aqui obrigaria as outras dez a fazer o
# mesmo para uniformizar.
def _taxa_por_ip_zerada(c: Configuracao) -> Achado | None:
    return _sem_reposicao("IP", c.limite_por_ip_por_segundo)


def _capacidade_por_ip_zerada(c: Configuracao) -> Achado | None:
    return _sem_capacidade("IP", c.limite_por_ip_capacidade)


def _taxa_por_usuario_zerada(c: Configuracao) -> Achado | None:
    return _sem_reposicao("USUARIO", c.limite_por_usuario_por_segundo)


def _capacidade_por_usuario_zerada(c: Configuracao) -> Achado | None:
    return _sem_capacidade("USUARIO", c.limite_por_usuario_capacidade)


# -- o acoplamento que erra em silêncio ---------------------------------------


def _proxy_nao_declarado(c: Configuracao) -> Achado | None:
    """O achado que motivou o módulo.

    Com Front Door na frente e `PROXIES_CONFIAVEIS=0`, o limitador enxerga o IP
    do Front Door em toda requisição: o mundo inteiro passa a dividir um balde
    só. O serviço não quebra, não loga erro, e começa a devolver 429 para gente
    legítima enquanto o atacante gasta a cota de todos.

    O contrário — `PROXIES_CONFIAVEIS=1` sem proxy nenhum — é pior: passa a
    valer o `X-Forwarded-For` que o cliente escreve, e o limite por IP deixa de
    existir.
    """
    if c.proxies_confiaveis != 0:
        return None
    return Achado(
        "PROXIES_CONFIAVEIS",
        "zero em produção. Se houver Front Door ou Application Gateway "
        "na frente, o limite por IP agrupa TODO o tráfego num balde só",
        "2 atrás do ingress e do nginx do front; 0 só com conexão direta",
    )


# -- o que provavelmente não é o que se quis ----------------------------------


def _sem_hsts(c: Configuracao) -> Achado | None:
    return _achado_se(
        not c.hsts_ligado,
        "HSTS_LIGADO",
        "desligado em produção: o navegador aceita voltar a http",
        "HSTS_LIGADO=true depois de confirmar que o HTTPS responde",
    )


def _docs_marcados_como_publicos(c: Configuracao) -> Achado | None:
    return _achado_se(
        c.docs_publicos,
        "DOCS_PUBLICOS",
        "verdadeiro em produção. As rotas são removidas mesmo assim, "
        "porque `criar_app` também exige ambiente diferente de produção",
        "DOCS_PUBLICOS=false, para a intenção ficar explícita",
    )


def _telemetria_desligada(c: Configuracao) -> Achado | None:
    return _achado_se(
        not c.applicationinsights_connection_string,
        "APPLICATIONINSIGHTS_CONNECTION_STRING",
        "vazia: a telemetria não sai do contêiner, e nenhum alerta de "
        "segurança dispara",
        "a connection string do recurso de Application Insights",
    )


#: AS QUE IMPEDEM A APLICAÇÃO DE SUBIR. Cada uma descreve um controle que, em
#: produção, simplesmente não existiria.
GRAVES: tuple[Verificacao, ...] = (
    _autenticacao_de_mentira,
    _diretorio_de_mentira,
    _perfil_pelo_grupo_sem_grupos,
    _origem_impropria,
    _segredo_de_sessao_fraco,
    _sso_sem_identidade,
    _segredo_de_cliente_presente,
    _sem_limite_de_taxa,
    _sql_no_log,
    _banco_sem_tls,
    _banco_na_propria_maquina,
    _taxa_por_ip_zerada,
    _capacidade_por_ip_zerada,
    _taxa_por_usuario_zerada,
    _capacidade_por_usuario_zerada,
)

#: AS QUE SÓ AVISAM. A aplicação sobe; o log registra.
AVISOS: tuple[Verificacao, ...] = (
    _sso_sem_porta,
    _proxy_nao_declarado,
    _sem_hsts,
    _docs_marcados_como_publicos,
    _telemetria_desligada,
)


def _exigir_local_declarado(configuracao: Configuracao) -> None:
    """Mock só com `AMBIENTE` local escrito: esquecer a variável num deploy não abre a porta.

    Sem `AMBIENTE`, o padrão é `desenvolvimento`, e a conferência seria pulada. Se o mock
    estiver ligado nesse caso, a aplicação recusa subir (revisão do Codex).
    """
    if "ambiente" in configuracao.model_fields_set:
        return
    ligados = [
        nome
        for nome, ligado in (
            ("AUTH_MOCK", configuracao.auth_mock),
            ("DIRETORIO_MOCK", configuracao.diretorio_mock),
        )
        if ligado
    ]
    if ligados:
        raise ConfiguracaoInsegura(
            f"{' e '.join(ligados)} ligado sem AMBIENTE declarado. Em máquina local, "
            "declare AMBIENTE=local (ou desenvolvimento, ou teste); implantado, desligue o mock."
        )


def conferir(configuracao: Configuracao) -> list[Achado]:
    """Devolve os avisos; levanta se algo for grave. Só não age no ambiente local.

    Local é só o que está em `AMBIENTES_LOCAIS`. `hml`, `dev` implantado ou `Producao`
    com maiúscula passam pela conferência: antes, só o texto exato `producao` passava,
    e qualquer outro nome subia com o mock e o segredo padrão sem aviso.

    A LISTA DO QUE SE CONFERE ESTÁ ESCRITA, em `GRAVES` e `AVISOS`: catorze
    `if` em sequência aqui dentro diriam a mesma coisa e só se leriam de cabo a
    rabo. Cada verificação tem nome, motivo e correção no lugar dela.
    """
    if configuracao.ambiente in AMBIENTES_LOCAIS:
        _exigir_local_declarado(configuracao)
        return []

    graves = [a for verificar in GRAVES if (a := verificar(configuracao))]
    avisos = [a for verificar in AVISOS if (a := verificar(configuracao))]

    for achado in avisos:
        logger.warning(
            "Configuração de produção: %s — %s. Correção: %s",
            achado.campo,
            achado.problema,
            achado.correcao,
            extra={"campo": achado.campo, "severidade": "aviso"},
        )

    if graves:
        for achado in graves:
            logger.critical(
                "Configuração insegura: %s — %s",
                achado.campo,
                achado.problema,
                extra={"campo": achado.campo, "severidade": "grave"},
            )
        raise ConfiguracaoInsegura(
            "A aplicação recusa subir em produção:\n"
            + "\n".join(f"  {a.campo}: {a.problema}\n    -> {a.correcao}" for a in graves)
        )

    return avisos
