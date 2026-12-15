"""Torres, N2, áreas e pessoas: quem lê o inventário vê, quem administra dicionários mantém."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response, status

from app.api.dependencias import QuemRegistra, exigir_bandeira
from app.api.parametros import Busca
from app.banco.sessao import SessaoDoPedido
from app.casos_de_uso import listar_owners as listar_owners_caso
from app.casos_de_uso import manter_organizacao, torre_dos_bps
from app.casos_de_uso import sugerir_pessoas as sugerir_pessoas_caso
from app.dominio.identidade import UsuarioAtual
from app.esquemas.organizacao import (
    BusinessPartnerNovo,
    LiderDaTorreEdicao,
    LiderDaTorreNovo,
    LiderDaTorreSaida,
    LiderEdicao,
    LiderSaida,
    LiderUnicoDaTorre,
    Movimento,
    N2Edicao,
    N2Novo,
    N2Saida,
    OrganizacaoSaida,
    OwnerDisponivel,
    PessoaEdicao,
    PessoaNova,
    PessoaSaida,
    SugestaoDePessoa,
    TorreEdicao,
    TorreNova,
    TorreSaida,
    TrocaDaTorreDosBps,
)

rotas = APIRouter(prefix="/api", tags=["organização"])

QuemLe = Annotated[UsuarioAtual, Depends(exigir_bandeira("le_inventario"))]
QuemMantem = Annotated[UsuarioAtual, Depends(exigir_bandeira("administra_dicionarios"))]
#: Quem preenche algum campo de pessoa: a estrutura, os responsáveis ou as respostas da ficha.


@rotas.get("/organizacao")
def consultar(sessao: SessaoDoPedido, _usuario: QuemLe) -> OrganizacaoSaida:
    return manter_organizacao.consultar(sessao)


@rotas.get("/pessoas")
def buscar_pessoas(
    sessao: SessaoDoPedido,
    usuario: QuemLe,
    q: Busca = None,
) -> list[PessoaSaida]:
    """Até 50 pessoas, pelas palavras do nome ou do e-mail."""
    return manter_organizacao.buscar_pessoas(sessao, q, usuario)


@rotas.get("/pessoas/owners")
def listar_owners(sessao: SessaoDoPedido, _usuario: QuemRegistra) -> list[OwnerDisponivel]:
    """Lista quem pode ser o Owner de um ativo (owners, perfil Owner, escolher o dono)."""
    return listar_owners_caso.listar_owners(sessao)


@rotas.get("/organizacao/sugestoes-de-pessoa")
def sugerir_pessoas(
    sessao: SessaoDoPedido,
    _usuario: QuemRegistra,
    q: Busca = None,
) -> list[SugestaoDePessoa]:
    """Para quem escolhe responsáveis: lista contas com acesso, que o comum não vê."""
    return sugerir_pessoas_caso.sugerir(sessao, q)


@rotas.post("/organizacao/torres", status_code=status.HTTP_201_CREATED)
def cadastrar_torre(sessao: SessaoDoPedido, usuario: QuemMantem, dados: TorreNova) -> TorreSaida:
    return manter_organizacao.cadastrar_torre(sessao, dados, usuario)


@rotas.put("/organizacao/torres/{id}")
def editar_torre(
    sessao: SessaoDoPedido, _usuario: QuemMantem, id: str, dados: TorreEdicao
) -> TorreSaida:
    return manter_organizacao.editar_torre(sessao, id, dados)


@rotas.get("/organizacao/torres/{id}/troca-da-torre-dos-bps")
def previa_da_troca_da_torre_dos_bps(
    sessao: SessaoDoPedido, _usuario: QuemMantem, id: str
) -> TrocaDaTorreDosBps:
    """Diz quantos ativos ficam sem o BP de negócio e qual torre tem a marca hoje (prévia).

    Não grava nada; torre que não existe é 404.
    """
    return torre_dos_bps.previa_da_troca(sessao, id)


@rotas.put("/organizacao/torres/{id}/lider")
def definir_lider_unico_da_torre(
    sessao: SessaoDoPedido, usuario: QuemMantem, id: str, dados: LiderUnicoDaTorre
) -> TorreSaida:
    """Define o líder único da torre entre as pessoas, ou o tira com `pessoa_id` nulo.

    Versão da torre desatualizada, ou tirar o líder de algum ativo, é 409; pessoa fora do
    cadastro é 422.
    """
    return manter_organizacao.definir_lider_unico_da_torre(sessao, id, dados, usuario)


@rotas.post("/organizacao/n2", status_code=status.HTTP_201_CREATED)
def cadastrar_n2(sessao: SessaoDoPedido, usuario: QuemMantem, dados: N2Novo) -> N2Saida:
    return manter_organizacao.cadastrar_n2(sessao, dados, usuario)


@rotas.put("/organizacao/n2/{id}")
def editar_n2(sessao: SessaoDoPedido, _usuario: QuemMantem, id: str, dados: N2Edicao) -> N2Saida:
    return manter_organizacao.editar_n2(sessao, id, dados)


@rotas.post("/organizacao/torres/{id}/mover")
def mover_torre(
    sessao: SessaoDoPedido, _usuario: QuemMantem, id: str, movimento: Movimento
) -> OrganizacaoSaida:
    return manter_organizacao.mover_torre(sessao, id, movimento)


@rotas.delete("/organizacao/torres/{id}", status_code=status.HTTP_204_NO_CONTENT)
def remover_torre(sessao: SessaoDoPedido, _usuario: QuemMantem, id: str) -> Response:
    manter_organizacao.remover_torre(sessao, id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@rotas.post("/organizacao/n2/{id}/mover")
def mover_n2(
    sessao: SessaoDoPedido, _usuario: QuemMantem, id: str, movimento: Movimento
) -> OrganizacaoSaida:
    return manter_organizacao.mover_n2(sessao, id, movimento)


@rotas.delete("/organizacao/n2/{id}", status_code=status.HTTP_204_NO_CONTENT)
def remover_n2(sessao: SessaoDoPedido, _usuario: QuemMantem, id: str) -> Response:
    manter_organizacao.remover_n2(sessao, id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@rotas.post("/organizacao/lideres", status_code=status.HTTP_201_CREATED)
def cadastrar_lider_da_torre(
    sessao: SessaoDoPedido, usuario: QuemMantem, dados: LiderDaTorreNovo
) -> LiderDaTorreSaida:
    """Cadastra um líder na torre (novo líder, gestor); nome repetido na torre é 409."""
    return manter_organizacao.cadastrar_lider_da_torre(sessao, dados, usuario)


@rotas.put("/organizacao/lideres/{id}")
def editar_lider_da_torre(
    sessao: SessaoDoPedido, _usuario: QuemMantem, id: UUID, dados: LiderDaTorreEdicao
) -> LiderDaTorreSaida:
    """Renomeia o líder da torre (editar, corrigir); versão desatualizada é 409."""
    return manter_organizacao.editar_lider_da_torre(sessao, id, dados)


@rotas.post("/organizacao/lideres/{id}/mover")
def mover_lider_da_torre(
    sessao: SessaoDoPedido, _usuario: QuemMantem, id: UUID, movimento: Movimento
) -> OrganizacaoSaida:
    """Troca o líder de lugar com o vizinho na torre (ordenar, mover, reordenar)."""
    return manter_organizacao.mover_lider_da_torre(sessao, id, movimento)


@rotas.delete("/organizacao/lideres/{id}", status_code=status.HTTP_204_NO_CONTENT)
def remover_lider_da_torre(sessao: SessaoDoPedido, _usuario: QuemMantem, id: UUID) -> Response:
    """Retira o líder da torre (apagar, excluir); líder de algum ativo é 409."""
    manter_organizacao.remover_lider_da_torre(sessao, id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@rotas.post("/organizacao/business-partners", status_code=status.HTTP_201_CREATED)
def cadastrar_business_partner(
    sessao: SessaoDoPedido, usuario: QuemMantem, dados: BusinessPartnerNovo
) -> N2Saida:
    """Cadastra um BP na torre marcada como dos BPs; sem torre marcada é 409."""
    return manter_organizacao.cadastrar_business_partner(sessao, dados, usuario)


@rotas.put("/organizacao/lider")
def definir_lider(sessao: SessaoDoPedido, usuario: QuemMantem, dados: LiderEdicao) -> LiderSaida:
    return manter_organizacao.definir_lider(sessao, dados, usuario)


@rotas.post("/organizacao/pessoas", status_code=status.HTTP_201_CREATED)
def cadastrar_pessoa(sessao: SessaoDoPedido, usuario: QuemMantem, dados: PessoaNova) -> PessoaSaida:
    return manter_organizacao.cadastrar_pessoa(sessao, dados, usuario)


@rotas.put("/organizacao/pessoas/{id}")
def editar_pessoa(
    sessao: SessaoDoPedido, _usuario: QuemMantem, id: UUID, dados: PessoaEdicao
) -> PessoaSaida:
    return manter_organizacao.editar_pessoa(sessao, id, dados)
