"""O grupo do Entra ID: escolher responsáveis (organização) e conceder acesso antes do login.

A lista vem da Graph a cada consulta (com cache de cinco minutos no cliente). As rotas de
acesso conferem `administra_acessos` no corpo, como as demais de `/api/acessos`.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.dependencias import UsuarioLogado, exigir_bandeira
from app.banco.sessao import SessaoDoPedido
from app.casos_de_uso import administrar_acessos, diretorio
from app.configuracao import Configuracao, obter_configuracao
from app.dominio.identidade import UsuarioAtual
from app.esquemas.diretorio import (
    AcessoDoDiretorio,
    MembroSaida,
    PessoasCadastradas,
    PessoasDoDiretorio,
    UsuarioPreparado,
)
from app.seguranca.diretorio_entra import Diretorio, DiretorioEntra, DiretorioFicticio

rotas = APIRouter(prefix="/api", tags=["diretório"])

QuemMantem = Annotated[UsuarioAtual, Depends(exigir_bandeira("administra_dicionarios"))]
Busca = Annotated[str | None, Query(max_length=100)]


@lru_cache(maxsize=4)
def _do_entra(tenant: str, cliente: str, grupo: str, autoridade: str) -> DiretorioEntra:
    """Um cliente por processo: ele guarda o token e a lista com prazo."""
    return DiretorioEntra(
        tenant_id=tenant, client_id=cliente, grupo_id=grupo, autoridade=autoridade
    )


def obter_diretorio(
    configuracao: Annotated[Configuracao, Depends(obter_configuracao)],
) -> Diretorio | None:
    """Nulo quando o grupo não está configurado: as rotas respondem 503 com a frase."""
    if configuracao.diretorio_mock:
        return DiretorioFicticio()
    c = configuracao
    if not (c.entra_grupo_id and c.entra_tenant_id and c.entra_client_id):
        return None
    return _do_entra(c.entra_tenant_id, c.entra_client_id, c.entra_grupo_id, c.entra_autoridade)


DiretorioDoPedido = Annotated[Diretorio | None, Depends(obter_diretorio)]


def _saida(m: diretorio.MembroNoPortal) -> MembroSaida:
    return MembroSaida(**m.__dict__)


@rotas.get("/diretorio/membros")
def membros(
    sessao: SessaoDoPedido, _usuario: QuemMantem, grupo: DiretorioDoPedido, q: Busca = None
) -> list[MembroSaida]:
    """Os membros do grupo, com o que cada um já é no portal."""
    return [_saida(m) for m in diretorio.membros(sessao, grupo, q)]


@rotas.post("/organizacao/pessoas/do-diretorio", status_code=status.HTTP_201_CREATED)
def cadastrar_pessoas(
    sessao: SessaoDoPedido, usuario: QuemMantem, grupo: DiretorioDoPedido, dados: PessoasDoDiretorio
) -> PessoasCadastradas:
    novas, ja_havia = diretorio.cadastrar_pessoas(sessao, grupo, dados.oids, usuario)
    return PessoasCadastradas(novas=novas, ja_havia=ja_havia)


@rotas.get("/acessos/diretorio")
def membros_sem_acesso(
    sessao: SessaoDoPedido, usuario: UsuarioLogado, grupo: DiretorioDoPedido, q: Busca = None
) -> list[MembroSaida]:
    """Quem é do grupo e ainda não entra no portal."""
    administrar_acessos.exigir_administrador(usuario)
    return [_saida(m) for m in diretorio.membros(sessao, grupo, q) if not m.tem_acesso]


@rotas.post("/acessos/do-diretorio", status_code=status.HTTP_201_CREATED)
def preparar_acesso(
    sessao: SessaoDoPedido,
    usuario: UsuarioLogado,
    grupo: DiretorioDoPedido,
    dados: AcessoDoDiretorio,
) -> UsuarioPreparado:
    """Cria o usuário de quem ainda não entrou; a concessão segue em `PUT /api/acessos/{id}`."""
    administrar_acessos.exigir_administrador(usuario)
    return UsuarioPreparado(usuario_id=diretorio.preparar_acesso(sessao, grupo, dados.oid))
