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
from app.security import permissions, ratelimit, sessions

router = APIRouter(prefix="/api/receita", tags=["receita"])


@router.get("/cnpj/{cnpj:path}")  # :path aceita o CNPJ formatado, que contém "/"
def situacao_cadastral(cnpj: str, atualizar: bool = Query(False), user=Depends(sessions.current_user),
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
    if not ratelimit.allow(db, "receita_query", str(user.user_id), 20, 60):
        raise HTTPException(status_code=429, detail="Muitas consultas à Receita. Aguarde um minuto.")
    db.commit()  # libera o banco antes da chamada externa (pode levar alguns segundos)
    row = None  # empresa cadastrada: a consulta atualiza a situação/porte gravados nela (só quem pode editar)
    if permissions.tem(user.role, permissions.Perm.ESCREVER):
        row = db.execute(text("SELECT id FROM empresas WHERE cnpj = :c AND deleted_at IS NULL"), {"c": normalizado}).first()
    try:
        s = get_consulta().consultar(normalizado, usar_cache=not atualizar)
    except CnpjNaoEncontrado:
        if row:
            rsvc.gravar_nao_encontrado(db, row[0], normalizado)
            db.commit()
        return JSONResponse({"encontrado": False, "cnpj": normalizado,
                             "detail": "CNPJ não encontrado na base da Receita Federal."}, status_code=404)
    except ReceitaIndisponivel:
        raise HTTPException(status_code=503, detail="Não foi possível consultar a Receita Federal agora. Tente novamente em instantes.")
    if row:
        rsvc.gravar_ok(db, row[0], normalizado, s)
        db.commit()
    return {"encontrado": True, **s.to_dict()}


@router.post("/empresas/{empresa_id}/verificar")
def verificar_empresa(empresa_id: int, request: Request, user=Depends(permissions.pode_escrever),
                      db: Connection = Depends(get_db)):
    """Botão "Verificar agora" do perfil: consulta na hora (sem cache) e grava situação e porte."""
    if not get_settings().receita_consulta:
        raise HTTPException(status_code=503, detail="A consulta à Receita Federal está desligada (RECEITA_CONSULTA=false).")
    e = db.execute(text("SELECT id, cnpj FROM empresas WHERE id = :i AND deleted_at IS NULL"), {"i": empresa_id}).first()
    if not e:
        raise HTTPException(status_code=404, detail="Empresa não encontrada.")
    if not e[1]:
        raise HTTPException(status_code=422, detail="A empresa não tem CNPJ cadastrado.")
    if not ratelimit.allow(db, "receita_query", str(user.user_id), 20, 60):
        raise HTTPException(status_code=429, detail="Muitas consultas à Receita. Aguarde um minuto.")
    db.commit()
    r = rsvc.verificar(db, get_consulta(), e[0], e[1], usar_cache=False)
    audit.record(db, request, "receita_verificada", user_id=user.user_id, username=user.username, entity_type="empresa",
                 entity_id=empresa_id, details={"resultado": r})
    db.commit()
    if r == "indisponivel":
        raise HTTPException(status_code=503, detail="Não foi possível consultar a Receita Federal agora. Tente novamente em instantes.")
    return csvc.carregar(db, empresa_id)


@router.get("/resumo")
def resumo(user=Depends(sessions.current_user), db: Connection = Depends(get_db)):
    """Andamento da verificação automática e quantas empresas estão ativas/inaptas/inativas."""
    from app.modules.receita.auto import auto_receita
    return {"automatica": auto_receita.ativo, **rsvc.resumo(db)}
