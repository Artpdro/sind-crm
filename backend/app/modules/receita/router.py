from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from sqlalchemy import Connection

from app.config import get_settings
from app.db import get_db
from app.modules.companies import normalizers as nz
from app.modules.receita.client import CnpjNaoEncontrado, ReceitaIndisponivel, get_consulta
from app.security import ratelimit, sessions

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
    try:
        s = get_consulta().consultar(normalizado, usar_cache=not atualizar)
    except CnpjNaoEncontrado:
        return JSONResponse({"encontrado": False, "cnpj": normalizado,
                             "detail": "CNPJ não encontrado na base da Receita Federal."}, status_code=404)
    except ReceitaIndisponivel:
        raise HTTPException(status_code=503, detail="Não foi possível consultar a Receita Federal agora. Tente novamente em instantes.")
    return {"encontrado": True, **s.to_dict()}
