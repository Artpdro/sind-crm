"""Exportações (somente leitura): lista de empresas em Excel/PDF (mesmos filtros da tela) e resumo individual em PDF.
Liberadas ao Usuário Comum e ao Administrador (permissão `exportar`); nada aqui grava dado de negócio (só o registro de auditoria)."""
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy import Connection, text

from app.db import get_db
from app.modules.asaas import service as asvc
from app.modules.asaas import situacao as fin
from app.modules.audit import service as audit
from app.modules.companies import service as csvc
from app.modules.companies.filters import Filtros, filtros_query
from app.modules.asaas import debitos as deb
from app.modules.exportacao import dados, debitos_arquivos, pdf_lista, pdf_resumo, xlsx
from app.modules.relatorios.router import _agora, _criterios_empresas
from app.modules.anexos.router import anexos_das_interacoes
from app.security import permissions, ratelimit

router = APIRouter(prefix="/api/exportar", tags=["exportar"])
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MAX_PDF_LISTA = 3000  # ~60 páginas; acima disso use o Excel


def _stamp() -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=3)).strftime("%Y%m%d-%H%M")


def _resp(conteudo: bytes, tipo: str, nome: str) -> Response:
    return Response(conteudo, media_type=tipo, headers={"Content-Disposition": f'attachment; filename="{nome}"', "Cache-Control": "no-store",
                                                        "X-Content-Type-Options": "nosniff"})


def _criterios(db: Connection, sid: int, f: Filtros) -> list[tuple[str, str]]:
    c = _criterios_empresas(db, sid, f)
    if f.asaas:
        c.append(("Cobranças habilitadas", "Sim" if f.asaas == "sim" else "Não"))
    return c


def _limite(db: Connection, ctx, bucket: str):
    if not ratelimit.allow(db, bucket, str(ctx.user_id), 30, 3600):
        raise HTTPException(status_code=429, detail="Muitas exportações em pouco tempo. Aguarde alguns minutos.")


def _filtros_usados(f: Filtros) -> list[str]:
    return sorted(k for k, v in vars(f).items() if v not in (None, "", [], "todos", False))


@router.get("/empresas.xlsx")
def lista_xlsx(request: Request, f: Filtros = Depends(filtros_query), ctx=Depends(permissions.ctx_exportar), db: Connection = Depends(get_db)):
    _limite(db, ctx, "exp_xlsx")
    itens, total = dados.empresas_filtradas(db, ctx.sindicato_id, f)
    if not itens:
        raise HTTPException(status_code=404, detail="Nenhuma empresa encontrada para esta busca.")
    conteudo = xlsx.gerar(titulo="Lista de empresas", criterios=_criterios(db, ctx.sindicato_id, f), empresas=itens, totais=dados.totais(itens), usuario=ctx.username, agora=_agora(), sindicato=ctx.sindicato_nome)
    audit.record(db, request, "exportacao_empresas_xlsx", user_id=ctx.user_id, username=ctx.username, sindicato_id=ctx.sindicato_id, details={"empresas": len(itens), "filtros": _filtros_usados(f)})
    db.commit()
    return _resp(conteudo, XLSX, f"empresas-{_stamp()}.xlsx")


@router.get("/empresas.pdf")
def lista_pdf(request: Request, f: Filtros = Depends(filtros_query), ctx=Depends(permissions.ctx_exportar), db: Connection = Depends(get_db)):
    _limite(db, ctx, "exp_pdf_lista")
    itens, total = dados.empresas_filtradas(db, ctx.sindicato_id, f, limite=MAX_PDF_LISTA + 1)
    if not itens:
        raise HTTPException(status_code=404, detail="Nenhuma empresa encontrada para esta busca.")
    if total > MAX_PDF_LISTA:
        raise HTTPException(status_code=422, detail=f"Esta busca tem {total} empresas e o PDF comporta até {MAX_PDF_LISTA}. Refine os filtros ou exporte em Excel.")
    conteudo = pdf_lista.gerar(titulo="Lista de empresas", criterios=_criterios(db, ctx.sindicato_id, f), empresas=itens, total=total, totais=dados.totais(itens),
                               usuario=ctx.username, agora=_agora(), sindicato=ctx.sindicato_nome)
    audit.record(db, request, "exportacao_empresas_pdf", user_id=ctx.user_id, username=ctx.username, sindicato_id=ctx.sindicato_id, details={"empresas": len(itens), "filtros": _filtros_usados(f)})
    db.commit()
    return _resp(conteudo, "application/pdf", f"empresas-{_stamp()}.pdf")


@router.get("/empresas/{empresa_id}/resumo.pdf")
def resumo_pdf(empresa_id: int, request: Request, ctx=Depends(permissions.ctx_exportar), db: Connection = Depends(get_db)):
    _limite(db, ctx, "exp_resumo")
    sid = ctx.sindicato_id
    e = csvc.carregar(db, sid, empresa_id)
    if not e:
        raise HTTPException(status_code=404, detail="Empresa não encontrada.")
    f = fin.resumo_por_empresa(db, sid, [empresa_id])[empresa_id]
    cobrancas = asvc.listar_cobrancas(db, sid, empresa_id)
    hist = asvc.historico(db, sid, empresa_id, 200)
    total_i = db.execute(text("SELECT count(*) FROM interacoes WHERE empresa_id = :e AND sindicato_id = :sid"), {"e": empresa_id, "sid": sid}).scalar_one()
    rows = db.execute(text("SELECT i.id, i.tipo, i.descricao, i.data_interacao, u.username AS usuario FROM interacoes i JOIN users u ON u.id = i.usuario_id "
                           "WHERE i.empresa_id = :e AND i.sindicato_id = :sid ORDER BY i.data_interacao DESC, i.id DESC LIMIT 30"), {"e": empresa_id, "sid": sid}).mappings().all()
    inter = [dict(r) for r in rows]
    anex = anexos_das_interacoes(db, sid, [i["id"] for i in inter])
    for i in inter:
        i["anexos"] = anex.get(i["id"], [])
    conteudo = pdf_resumo.gerar(e=e, fin=f, cobrancas=cobrancas, historico=hist, interacoes=inter, n_interacoes=total_i,
                                totais_fin=asvc.resumo_financeiro(db, sid, empresa_id), usuario=ctx.username, agora=_agora(), sindicato=ctx.sindicato_nome)
    audit.record(db, request, "exportacao_resumo_empresa", user_id=ctx.user_id, username=ctx.username, entity_type="empresa", entity_id=empresa_id, sindicato_id=sid)
    db.commit()
    return _resp(conteudo, "application/pdf", f"resumo-empresa-{empresa_id}-{_stamp()}.pdf")


def _debitos(db: Connection, ctx, empresa_id: int, situacao, de, ate, ordem):
    emp = db.execute(text("SELECT id, nome, cnpj FROM empresas WHERE id = :i AND sindicato_id = :s AND deleted_at IS NULL"),
                     {"i": empresa_id, "s": ctx.sindicato_id}).mappings().first()
    if not emp:
        raise HTTPException(status_code=404, detail="Empresa não encontrada.")
    return dict(emp), deb.relatorio(db, ctx.sindicato_id, empresa_id, situacao, de, ate, ordem or "asc")


def _exportar_debitos(request: Request, empresa_id: int, situacao, de, ate, ordem, ctx, db: Connection, formato: str):
    _limite(db, ctx, "exp_debitos")
    emp, rel = _debitos(db, ctx, empresa_id, situacao, de, ate, ordem)
    gerar = debitos_arquivos.gerar_pdf if formato == "pdf" else debitos_arquivos.gerar_xlsx
    conteudo = gerar(empresa=emp, rel=rel, usuario=ctx.username, agora=_agora(), sindicato=ctx.sindicato_nome)
    audit.record(db, request, f"exportacao_debitos_{formato}", user_id=ctx.user_id, username=ctx.username, entity_type="empresa", entity_id=empresa_id,
                 sindicato_id=ctx.sindicato_id, details={"lancamentos": rel["resumo"]["lancamentos"], "filtros": rel["filtros"]})
    db.commit()
    return _resp(conteudo, "application/pdf" if formato == "pdf" else XLSX, f"debitos-{empresa_id}-{_stamp()}.{formato}")


@router.get("/empresas/{empresa_id}/debitos.pdf")
def debitos_pdf(request: Request, empresa_id: int, situacao: str | None = None, de: str | None = None, ate: str | None = None, ordem: str | None = None,
                ctx=Depends(permissions.ctx_exportar), db: Connection = Depends(get_db)):
    return _exportar_debitos(request, empresa_id, situacao, de, ate, ordem, ctx, db, "pdf")


@router.get("/empresas/{empresa_id}/debitos.xlsx")
def debitos_xlsx(request: Request, empresa_id: int, situacao: str | None = None, de: str | None = None, ate: str | None = None, ordem: str | None = None,
                 ctx=Depends(permissions.ctx_exportar), db: Connection = Depends(get_db)):
    return _exportar_debitos(request, empresa_id, situacao, de, ate, ordem, ctx, db, "xlsx")
