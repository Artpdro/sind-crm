from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import Connection, text

from app.config import get_settings
from app.db import get_db
from app.modules.audit import service as audit
from app.modules.companies import normalizers as nz
from app.modules.companies import service as csvc
from app.modules.receita import service as rsvc
from app.modules.receita.client import CnpjNaoEncontrado, ReceitaIndisponivel, get_consulta
from app.security import permissions, ratelimit

router = APIRouter(prefix="/api/receita", tags=["receita"])


@router.get("/cnpj/{cnpj:path}")  # :path aceita o CNPJ formatado, que contém "/"
def situacao_cadastral(cnpj: str, atualizar: bool = Query(False), ctx=Depends(permissions.ctx_ver),
                       db: Connection = Depends(get_db)):
    """Situação cadastral do CNPJ na Receita Federal: ativa, inapta ou inativa (baixada/suspensa/nula)."""
    if not get_settings().receita_consulta:
        raise HTTPException(status_code=503, detail="A consulta à Receita Federal está desligada (RECEITA_CONSULTA=false).")
    if len(cnpj) > 30:
        raise HTTPException(status_code=422, detail="CNPJ inválido.")
    try:
        normalizado = nz.normalize_cnpj(cnpj)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    if not normalizado:
        raise HTTPException(status_code=422, detail="Informe o CNPJ.")
    # os serviços gratuitos limitam consultas por minuto: limite por usuário para não esgotar a cota de todos
    if not ratelimit.allow(db, "receita_query", str(ctx.user_id), 20, 60):
        raise HTTPException(status_code=429, detail="Muitas consultas à Receita. Aguarde um minuto.")
    db.commit()  # libera o banco antes da chamada externa (pode levar alguns segundos)
    sid = ctx.sindicato_id
    row = None  # empresa cadastrada: a consulta atualiza a situação/porte gravados nela (só quem pode editar)
    if permissions.tem(ctx.role, permissions.Perm.ESCREVER):
        row = db.execute(text("SELECT id FROM empresas WHERE cnpj = :c AND sindicato_id = :sid AND deleted_at IS NULL"), {"c": normalizado, "sid": sid}).first()
    try:
        s = get_consulta().consultar(normalizado, usar_cache=not atualizar)
    except CnpjNaoEncontrado:
        if row:
            rsvc.gravar_nao_encontrado(db, sid, row[0], normalizado)
            db.commit()
        return JSONResponse({"encontrado": False, "cnpj": normalizado,
                             "detail": "CNPJ não encontrado na base da Receita Federal."}, status_code=404)
    except ReceitaIndisponivel:
        raise HTTPException(status_code=503, detail="Não foi possível consultar a Receita Federal agora. Tente novamente em instantes.")
    if row:
        rsvc.gravar_ok(db, sid, row[0], normalizado, s)
        db.commit()
    return {"encontrado": True, **s.to_dict()}


@router.post("/empresas/{empresa_id}/verificar")
def verificar_empresa(empresa_id: int, request: Request, ctx=Depends(permissions.ctx_escrever),
                      db: Connection = Depends(get_db)):
    """Botão "Verificar agora" do perfil: consulta na hora (sem cache) e grava situação e porte."""
    if not get_settings().receita_consulta:
        raise HTTPException(status_code=503, detail="A consulta à Receita Federal está desligada (RECEITA_CONSULTA=false).")
    e = db.execute(text("SELECT id, cnpj FROM empresas WHERE id = :i AND sindicato_id = :sid AND deleted_at IS NULL"), {"i": empresa_id, "sid": ctx.sindicato_id}).first()
    if not e:
        raise HTTPException(status_code=404, detail="Empresa não encontrada.")
    if not e[1]:
        raise HTTPException(status_code=422, detail="A empresa não tem CNPJ cadastrado.")
    if not ratelimit.allow(db, "receita_query", str(ctx.user_id), 20, 60):
        raise HTTPException(status_code=429, detail="Muitas consultas à Receita. Aguarde um minuto.")
    db.commit()
    r = rsvc.verificar(db, ctx.sindicato_id, get_consulta(), e[0], e[1], usar_cache=False)
    audit.record(db, request, "receita_verificada", user_id=ctx.user_id, username=ctx.username, entity_type="empresa",
                 entity_id=empresa_id, details={"resultado": r}, sindicato_id=ctx.sindicato_id)
    db.commit()
    if r == "indisponivel":
        raise HTTPException(status_code=503, detail="Não foi possível consultar a Receita Federal agora. Tente novamente em instantes.")
    return csvc.carregar(db, ctx.sindicato_id, empresa_id)


@router.get("/resumo")
def resumo(ctx=Depends(permissions.ctx_ver), db: Connection = Depends(get_db)):
    """Andamento da verificação automática e quantas empresas estão ativas/inaptas/inativas."""
    from app.modules.receita.auto import auto_receita
    return {"automatica": auto_receita.ativo, **rsvc.resumo(db, ctx.sindicato_id)}
