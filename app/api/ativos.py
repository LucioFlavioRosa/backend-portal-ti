"""O registro e a ficha. A permissão de edição depende do ativo: quem decide é o caso de uso."""

from __future__ import annotations

from typing import Annotated
from urllib.parse import quote
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import StreamingResponse

from app.api.dependencias import UsuarioLogado, exigir_bandeira
from app.armazenamento import blob
from app.banco.sessao import SessaoDoPedido
from app.casos_de_uso import anexar_evidencia, ler_ficha, registrar_ativo, responder_ficha
from app.casos_de_uso import editar_paisagem as edicao
from app.dominio.identidade import UsuarioAtual
from app.esquemas.ativos import (
    AtivoResumo,
    EvidenciaSaida,
    Ficha,
    FuncoesEdicao,
    FunilEntrada,
    FunilSaida,
    HospedagemEdicao,
    IdentificacaoEntrada,
    IdentificacaoSaida,
    ItemDoHistorico,
    PaisagemEdicao,
    ProfundidadeEntrada,
    ProfundidadeSaida,
    RegistroDeAtivo,
    RespostaEdicao,
    VersaoEntrada,
)

rotas = APIRouter(prefix="/api", tags=["ativos"])

QuemLe = Annotated[UsuarioAtual, Depends(exigir_bandeira("le_inventario"))]
QuemRegistra = Annotated[UsuarioAtual, Depends(exigir_bandeira("registra_ativo"))]


@rotas.post("/registro/identificacao")
def checar_identificacao(
    sessao: SessaoDoPedido, _usuario: QuemRegistra, dados: IdentificacaoEntrada
) -> IdentificacaoSaida:
    return registrar_ativo.checar_identificacao(sessao, dados)


@rotas.post("/registro/funil")
def avaliar_funil(
    sessao: SessaoDoPedido, _usuario: QuemRegistra, dados: FunilEntrada
) -> FunilSaida:
    resultado = registrar_ativo.avaliar_funil(
        sessao, dados.respostas_do_registro, dados.antes, dados.ultima
    )
    return FunilSaida.model_validate(resultado)


@rotas.post("/registro/profundidade")
def prever_profundidade(
    sessao: SessaoDoPedido, _usuario: QuemRegistra, dados: ProfundidadeEntrada
) -> ProfundidadeSaida:
    return registrar_ativo.prever_profundidade(sessao, dados.triagem)


@rotas.post("/ativos", status_code=status.HTTP_201_CREATED)
def registrar(sessao: SessaoDoPedido, usuario: QuemRegistra, dados: RegistroDeAtivo) -> Ficha:
    return registrar_ativo.registrar(sessao, dados, usuario)


@rotas.get("/ativos")
def listar(
    sessao: SessaoDoPedido,
    _usuario: QuemLe,
    q: Annotated[str | None, Query(max_length=100)] = None,
) -> list[AtivoResumo]:
    return edicao.listar(sessao, q)


@rotas.get("/ativos/{id}")
def ler(sessao: SessaoDoPedido, usuario: QuemLe, id: UUID) -> Ficha:
    return ler_ficha.ler(sessao, id, usuario)


@rotas.get("/ativos/{id}/historico")
def historico(sessao: SessaoDoPedido, _usuario: QuemLe, id: UUID) -> list[ItemDoHistorico]:
    return ler_ficha.historico(sessao, id)


@rotas.patch("/ativos/{id}/paisagem")
def editar_paisagem(
    sessao: SessaoDoPedido, usuario: UsuarioLogado, id: UUID, dados: PaisagemEdicao
) -> Ficha:
    return edicao.editar_paisagem(sessao, id, dados, usuario)


@rotas.put("/ativos/{id}/funcoes")
def editar_funcoes(
    sessao: SessaoDoPedido, usuario: UsuarioLogado, id: UUID, dados: FuncoesEdicao
) -> Ficha:
    return edicao.editar_funcoes(sessao, id, dados, usuario)


@rotas.put("/ativos/{id}/hospedagem")
def editar_hospedagem(
    sessao: SessaoDoPedido, usuario: UsuarioLogado, id: UUID, dados: HospedagemEdicao
) -> Ficha:
    return edicao.editar_hospedagem(sessao, id, dados, usuario)


@rotas.post("/ativos/{id}/desativacao")
def desativar(
    sessao: SessaoDoPedido, usuario: UsuarioLogado, id: UUID, dados: VersaoEntrada
) -> Ficha:
    return edicao.desativar(sessao, id, dados.versao, usuario)


def _sem_armazenamento(erro: Exception) -> HTTPException:
    return HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(erro))


@rotas.put("/ativos/{id}/respostas/{pergunta_id}")
def responder(
    sessao: SessaoDoPedido,
    usuario: UsuarioLogado,
    id: UUID,
    pergunta_id: str,
    dados: RespostaEdicao,
) -> Ficha:
    return responder_ficha.responder(sessao, id, pergunta_id, dados, usuario)


@rotas.post("/ativos/{id}/evidencias", status_code=status.HTTP_201_CREATED)
def anexar(
    sessao: SessaoDoPedido,
    usuario: UsuarioLogado,
    id: UUID,
    pergunta_id: Annotated[str, Form()],
    arquivo: Annotated[UploadFile, File()],
) -> EvidenciaSaida:
    recebido = anexar_evidencia.ArquivoRecebido(
        nome=arquivo.filename or "",
        tipo=arquivo.content_type or "",
        tamanho=arquivo.size or 0,
        conteudo=arquivo.file,
    )
    try:
        evidencia = anexar_evidencia.anexar(sessao, id, pergunta_id, recebido, usuario)
    except blob.ArmazenamentoDesligado as erro:
        raise _sem_armazenamento(erro) from erro
    return EvidenciaSaida.model_validate(evidencia)


@rotas.get("/ativos/{id}/evidencias/{evidencia_id}")
def baixar(sessao: SessaoDoPedido, _usuario: QuemLe, id: UUID, evidencia_id: UUID) -> Response:
    try:
        evidencia, partes = anexar_evidencia.baixar(sessao, id, evidencia_id)
    except blob.ArmazenamentoDesligado as erro:
        raise _sem_armazenamento(erro) from erro
    return StreamingResponse(
        partes,
        media_type=evidencia.tipo_mime,
        headers={
            "Content-Length": str(evidencia.tamanho),
            # O arquivo veio de uma pessoa: não pode rodar na nossa origem.
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(evidencia.nome)}",
            "X-Content-Type-Options": "nosniff",
        },
    )
