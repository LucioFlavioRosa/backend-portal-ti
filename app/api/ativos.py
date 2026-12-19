"""O registro e a ficha. A permissão de edição depende do ativo: quem decide é o caso de uso."""

from __future__ import annotations

from collections.abc import Callable, Sequence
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
from pydantic import BaseModel
from pydantic_core import to_json

from app.api.dependencias import QuemRegistra, UsuarioLogado, exigir_bandeira
from app.api.leituras import CacheDoPedido, base_guardada, conferir_situacao, tela
from app.api.parametros import PaginaOpcional
from app.armazenamento import blob
from app.banco.sessao import SessaoDoPedido
from app.casos_de_uso import (
    anexar_evidencia,
    conferir_faltas_do_registro,
    editar_registro,
    ler_ficha,
    ler_telas,
    prever_divergencias_do_registro,
    registrar_ativo,
    registrar_ativo_completo,
    responder_ficha,
)
from app.casos_de_uso import editar_paisagem as edicao
from app.casos_de_uso import registrar_versao_da_documentacao as documentacao
from app.dominio.identidade import UsuarioAtual
from app.dominio.inventario import TODAS_AS_SITUACOES, TODAS_AS_TORRES, AtivoNaBase, Recorte
from app.esquemas.ativos import (
    DesativacaoEntrada,
    DivergenciasDoRegistroEntrada,
    DocumentacaoDoAtivo,
    DocumentacaoLinkEntrada,
    EvidenciaSaida,
    FaltasDoRegistro,
    Ficha,
    FuncoesEdicao,
    FunilEntrada,
    FunilSaida,
    HospedagemEdicao,
    IdentificacaoEntrada,
    IdentificacaoSaida,
    ItemDoHistorico,
    LimitesDoArquivo,
    PaisagemEdicao,
    ProfundidadeEntrada,
    ProfundidadeSaida,
    RegistroDeAtivo,
    RegistroEdicao,
    RespostaEdicao,
)
from app.esquemas.leituras import AtivoDaBase
from app.esquemas.qualidade import DivergenciaSaida

rotas = APIRouter(prefix="/api", tags=["ativos"])

QuemLe = Annotated[UsuarioAtual, Depends(exigir_bandeira("le_inventario"))]


def _publicar_previa_do_registro(
    caminho: str,
    caso_de_uso: Callable[..., object],
    entrada: type[BaseModel],
    saida: object,
    descricao: str | None = None,
) -> None:
    """Publica a rota POST de prévia do registro (checagem, prévia, revisão, modal de registro).

    A rota lê o corpo, chama o caso de uso com a sessão e devolve o que ele devolver; só quem
    registra a chama. O nome do caso de uso vira o nome da rota, e dele saem o operationId e o
    resumo do contrato.

    Args:
        caminho: o trecho depois de `/registro/`.
        caso_de_uso: função `(sessao, dados)` do caso de uso.
        entrada: o modelo do corpo.
        saida: o tipo da resposta, que vira o response_model.
        descricao: a descrição da rota no contrato; sem ela, a rota sai sem descrição.
    """

    def previa(sessao, _usuario, dados):
        return caso_de_uso(sessao, dados)

    # O módulo usa `from __future__ import annotations`: anotação escrita na função aninhada
    # viraria texto que o FastAPI não resolve. Os tipos entram já resolvidos.
    previa.__annotations__ = {
        "sessao": SessaoDoPedido,
        "_usuario": QuemRegistra,
        "dados": entrada,
        "return": saida,
    }
    previa.__name__ = previa.__qualname__ = caso_de_uso.__name__
    previa.__doc__ = descricao
    rotas.add_api_route(f"/registro/{caminho}", previa, methods=["POST"])


_publicar_previa_do_registro(
    "identificacao", registrar_ativo.checar_identificacao, IdentificacaoEntrada, IdentificacaoSaida
)


@rotas.post("/registro/funil")
def avaliar_funil(
    sessao: SessaoDoPedido, _usuario: QuemRegistra, dados: FunilEntrada
) -> FunilSaida:
    resultado = registrar_ativo.avaliar_funil(
        sessao, dados.respostas_do_registro, dados.antes, dados.ultima
    )
    return FunilSaida.model_validate(resultado)


_publicar_previa_do_registro(
    "profundidade", registrar_ativo.prever_profundidade, ProfundidadeEntrada, ProfundidadeSaida
)
_publicar_previa_do_registro(
    "divergencias",
    prever_divergencias_do_registro.prever_divergencias,
    DivergenciasDoRegistroEntrada,
    list[DivergenciaSaida],
    "Mostra na revisão do registro as divergências que a ficha vai abrir (prévia, conflito).",
)


@rotas.post("/registro/faltas")
def conferir_faltas(
    sessao: SessaoDoPedido, usuario: QuemRegistra, dados: RegistroDeAtivo
) -> FaltasDoRegistro:
    """Lista o que falta para enviar o registro, pela regra do envio (Revisão, pré-checagem).

    O corpo é o mesmo de `POST /api/ativos`, e nada é gravado.
    """
    return conferir_faltas_do_registro.conferir_faltas(sessao, dados, usuario)


@rotas.get("/registro/limites")
def limites_do_arquivo(_usuario: QuemRegistra) -> LimitesDoArquivo:
    """Diz ao registro o tamanho máximo do arquivo da documentação (limite, teto, upload)."""
    return LimitesDoArquivo(
        tamanho_maximo_da_evidencia=blob.tamanho_maximo(),
        tamanho_maximo_da_planilha=blob.tamanho_maximo_da_planilha(),
    )


@rotas.post("/ativos", status_code=status.HTTP_201_CREATED)
def registrar(sessao: SessaoDoPedido, usuario: QuemRegistra, dados: RegistroDeAtivo) -> Ficha:
    return registrar_ativo_completo.registrar_completo(sessao, dados, usuario)


@rotas.get("/ativos", response_model=list[AtivoDaBase])
def listar(
    sessao: SessaoDoPedido,
    _usuario: QuemLe,
    cache: CacheDoPedido,
    q: Annotated[str | None, Query(max_length=100)] = None,
    torre: str = TODAS_AS_TORRES,
    situacao: str = TODAS_AS_SITUACOES,
    natureza: str | None = None,
    camada: str | None = None,
    hospedagem: str | None = None,
    pagina: PaginaOpcional = None,
    limite: Annotated[int | None, Query(ge=1, le=1000)] = None,
    plataforma: bool = False,
    a_confirmar: bool = False,
    sem_uso_90d: bool = False,
) -> Response:
    recorte = Recorte(torre=torre, situacao=situacao)

    def montar(base: Sequence[AtivoNaBase]) -> list[AtivoDaBase]:
        return ler_telas.ativos(
            base,
            recorte,
            natureza=natureza,
            camada=camada,
            hospedagem=hospedagem,
            q=q,
            pagina=pagina,
            limite=limite,
            plataforma=plataforma,
            a_confirmar=a_confirmar,
            sem_uso_90d=sem_uso_90d,
        )

    if q:
        # O texto digitado não vira chave: expulsaria as telas.
        conferir_situacao(sessao, situacao)
        return Response(
            content=to_json(montar(base_guardada(sessao, cache))), media_type="application/json"
        )
    chave = (
        "ativos",
        natureza,
        camada,
        hospedagem,
        pagina,
        limite,
        plataforma,
        a_confirmar,
        sem_uso_90d,
    )
    return tela(sessao, cache, recorte, chave, montar)


@rotas.get("/ativos/{id}")
def ler(sessao: SessaoDoPedido, usuario: QuemLe, id: UUID) -> Ficha:
    return ler_ficha.ler(sessao, id, usuario)


@rotas.get("/ativos/{id}/historico")
def historico(sessao: SessaoDoPedido, usuario: QuemLe, id: UUID) -> list[ItemDoHistorico]:
    return ler_ficha.historico(sessao, id, usuario)


def _publicar_edicao_do_registro(
    metodo: str,
    caminho: str,
    caso_de_uso: Callable[..., object],
    saida: object,
    descricao: str,
) -> None:
    """Publica a rota de edição do registro de um ativo (gravar ou pré-checar, modal em edição).

    Quem edita o ativo a chama; o corpo é o `RegistroEdicao`, e o nome do caso de uso vira o
    nome da rota.

    Args:
        metodo: `PUT` para gravar, `POST` para só conferir as faltas.
        caminho: o trecho depois de `/ativos/{id}/registro`.
        caso_de_uso: função `(sessao, id, dados, usuario)`.
        saida: o tipo da resposta, que vira o response_model.
        descricao: a descrição da rota no contrato.
    """

    def edicao_do_registro(sessao, usuario, id, dados):
        return caso_de_uso(sessao, id, dados, usuario)

    edicao_do_registro.__annotations__ = {
        "sessao": SessaoDoPedido,
        "usuario": UsuarioLogado,
        "id": UUID,
        "dados": RegistroEdicao,
        "return": saida,
    }
    edicao_do_registro.__name__ = edicao_do_registro.__qualname__ = caso_de_uso.__name__
    edicao_do_registro.__doc__ = descricao
    rotas.add_api_route(f"/ativos/{{id}}/registro{caminho}", edicao_do_registro, methods=[metodo])


_publicar_edicao_do_registro(
    "PUT",
    "",
    editar_registro.editar_registro,
    Ficha,
    "Grava a edição do registro do ativo numa transação e numa versão (modal em modo edição).\n\n"
    'O nome não entra; o "Não sei" substitui o valor. O que já faltava no registro não recusa: '
    "segue como pendência da ficha. Só a falta que a edição cria volta em 422, com o campo: o "
    "obrigatório respondido que fica sem resposta, ou o que passa a se aplicar pelo que o pedido "
    "muda e veio sem resposta. A régua, a gestão, o produto digital e a triagem enviados "
    "recalculam a classificação, e a `natureza_declarada` diferente da natureza atual também: "
    "sem régua que dê uma natureza, ela vale direto. Com o tipo das respostas diferente do "
    "informado (o do campo, ou o da ficha) e sem `natureza_que_vale`, volta 422 com "
    "`natureza_a_escolher`.",
)
_publicar_edicao_do_registro(
    "POST",
    "/faltas",
    editar_registro.conferir_faltas_da_edicao,
    FaltasDoRegistro,
    "Lista o que falta no registro do ativo depois da edição, sem gravar (Revisão em edição). "
    "O `PUT` só recusa as faltas que a edição cria. `natureza_a_escolher` mostra antes do envio "
    "quando o tipo das respostas difere do informado (o do campo, ou o da ficha).",
)


# Sem uso no front: a ficha edita por `PUT /api/ativos/{id}/registro` (paisagem, funções,
# onde roda, respostas e evidências).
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
    sessao: SessaoDoPedido, usuario: UsuarioLogado, id: UUID, dados: DesativacaoEntrada
) -> Ficha:
    return edicao.desativar(
        sessao,
        id,
        dados.versao,
        usuario,
        motivo=dados.motivo,
        substituido_por=dados.substituido_por,
    )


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
    try:
        evidencia = anexar_evidencia.anexar(sessao, id, pergunta_id, _recebido(arquivo), usuario)
    except blob.ArmazenamentoDesligado as erro:
        raise _sem_armazenamento(erro) from erro
    return EvidenciaSaida.model_validate(evidencia)


def _recebido(arquivo: UploadFile) -> anexar_evidencia.ArquivoRecebido:
    """O arquivo do multipart como o caso de uso o recebe (upload, anexo, arquivo enviado)."""
    return anexar_evidencia.ArquivoRecebido(
        nome=arquivo.filename or "",
        tipo=arquivo.content_type or "",
        tamanho=arquivo.size or 0,
        conteudo=arquivo.file,
    )


@rotas.post("/ativos/{id}/documentacao", status_code=status.HTTP_201_CREATED)
def documentar_por_link(
    sessao: SessaoDoPedido, usuario: UsuarioLogado, id: UUID, dados: DocumentacaoLinkEntrada
) -> DocumentacaoDoAtivo:
    """Cria a versão seguinte da documentação com um link (atualizar documentação, URL, wiki)."""
    return documentacao.registrar_link(sessao, id, dados.url, dados.versao_atual, usuario)


@rotas.post("/ativos/{id}/documentacao/arquivo", status_code=status.HTTP_201_CREATED)
def documentar_por_arquivo(
    sessao: SessaoDoPedido,
    usuario: UsuarioLogado,
    id: UUID,
    versao_atual: Annotated[int, Form(ge=0)],
    arquivo: Annotated[UploadFile, File()],
) -> DocumentacaoDoAtivo:
    """Cria a versão seguinte da documentação do ativo com um arquivo (upload, manual, anexo)."""
    try:
        return documentacao.registrar_arquivo(
            sessao, id, _recebido(arquivo), versao_atual, usuario
        )
    except blob.ArmazenamentoDesligado as erro:
        raise _sem_armazenamento(erro) from erro


@rotas.get("/ativos/{id}/evidencias/{evidencia_id}")
def baixar(sessao: SessaoDoPedido, usuario: QuemLe, id: UUID, evidencia_id: UUID) -> Response:
    try:
        evidencia, partes = anexar_evidencia.baixar(sessao, id, evidencia_id, usuario)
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
