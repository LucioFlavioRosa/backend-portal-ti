"""Torres, N2, áreas e pessoas: quem lê o inventário vê, quem administra dicionários mantém."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.dependencias import exigir_alguma_bandeira, exigir_bandeira
from app.banco.sessao import SessaoDoPedido
from app.casos_de_uso import manter_organizacao
from app.casos_de_uso import sugerir_pessoas as sugerir_pessoas_caso
from app.dominio.identidade import UsuarioAtual
from app.esquemas.organizacao import (
    AreaEdicao,
    AreaNova,
    AreaSaida,
    BusinessPartnerNovo,
    LiderEdicao,
    LiderSaida,
    Movimento,
    N2Edicao,
    N2Novo,
    N2Saida,
    OrganizacaoSaida,
    PessoaEdicao,
    PessoaNova,
    PessoaSaida,
    SugestaoDePessoa,
    TorreEdicao,
    TorreNova,
    TorreSaida,
)

rotas = APIRouter(prefix="/api", tags=["organização"])

QuemLe = Annotated[UsuarioAtual, Depends(exigir_bandeira("le_inventario"))]
QuemMantem = Annotated[UsuarioAtual, Depends(exigir_bandeira("administra_dicionarios"))]
#: Quem preenche algum campo de pessoa: a estrutura, os responsáveis ou as respostas da ficha.
QUEM_PREENCHE_PESSOA = (
    "administra_dicionarios",
    "define_responsaveis",
    "edita_ficha_propria",
    "edita_ficha_da_torre",
    "edita_qualquer_ficha",
)
QuemPreenchePessoa = Annotated[
    UsuarioAtual,
    Depends(exigir_alguma_bandeira(*QUEM_PREENCHE_PESSOA, para="preencher pessoas")),
]


@rotas.get("/organizacao")
def consultar(sessao: SessaoDoPedido, _usuario: QuemLe) -> OrganizacaoSaida:
    return manter_organizacao.consultar(sessao)


@rotas.get("/pessoas")
def buscar_pessoas(
    sessao: SessaoDoPedido,
    _usuario: QuemLe,
    q: Annotated[str | None, Query(max_length=100)] = None,
) -> list[PessoaSaida]:
    """Até 50 pessoas, pelas palavras do nome ou do e-mail."""
    return manter_organizacao.buscar_pessoas(sessao, q)


@rotas.get("/organizacao/sugestoes-de-pessoa")
def sugerir_pessoas(
    sessao: SessaoDoPedido,
    _usuario: QuemPreenchePessoa,
    q: Annotated[str | None, Query(max_length=100)] = None,
) -> list[SugestaoDePessoa]:
    """Para quem preenche pessoa: lista contas com acesso, que a leitura não vê."""
    return sugerir_pessoas_caso.sugerir(sessao, q)


@rotas.post("/organizacao/torres", status_code=status.HTTP_201_CREATED)
def cadastrar_torre(sessao: SessaoDoPedido, usuario: QuemMantem, dados: TorreNova) -> TorreSaida:
    return manter_organizacao.cadastrar_torre(sessao, dados, usuario)


@rotas.put("/organizacao/torres/{id}")
def editar_torre(
    sessao: SessaoDoPedido, _usuario: QuemMantem, id: str, dados: TorreEdicao
) -> TorreSaida:
    return manter_organizacao.editar_torre(sessao, id, dados)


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


@rotas.post("/organizacao/business-partners", status_code=status.HTTP_201_CREATED)
def cadastrar_business_partner(
    sessao: SessaoDoPedido, usuario: QuemMantem, dados: BusinessPartnerNovo
) -> N2Saida:
    return manter_organizacao.cadastrar_business_partner(sessao, dados, usuario)


@rotas.put("/organizacao/lider")
def definir_lider(sessao: SessaoDoPedido, usuario: QuemMantem, dados: LiderEdicao) -> LiderSaida:
    return manter_organizacao.definir_lider(sessao, dados, usuario)


@rotas.post("/organizacao/areas", status_code=status.HTTP_201_CREATED)
def cadastrar_area(sessao: SessaoDoPedido, usuario: QuemMantem, dados: AreaNova) -> AreaSaida:
    return manter_organizacao.cadastrar_area(sessao, dados, usuario)


@rotas.put("/organizacao/areas/{id}")
def editar_area(
    sessao: SessaoDoPedido, _usuario: QuemMantem, id: UUID, dados: AreaEdicao
) -> AreaSaida:
    return manter_organizacao.editar_area(sessao, id, dados)


@rotas.post("/organizacao/pessoas", status_code=status.HTTP_201_CREATED)
def cadastrar_pessoa(sessao: SessaoDoPedido, usuario: QuemMantem, dados: PessoaNova) -> PessoaSaida:
    return manter_organizacao.cadastrar_pessoa(sessao, dados, usuario)


@rotas.put("/organizacao/pessoas/{id}")
def editar_pessoa(
    sessao: SessaoDoPedido, _usuario: QuemMantem, id: UUID, dados: PessoaEdicao
) -> PessoaSaida:
    return manter_organizacao.editar_pessoa(sessao, id, dados)
