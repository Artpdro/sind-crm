"""Sindicato ativo da sessão. Só o superadmin troca de sindicato; os demais enxergam apenas o seu."""
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import Connection, text

from app.db import get_db
from app.modules.audit import service as audit
from app.modules.auth.schemas import Strict
from app.security import sessions

router = APIRouter(prefix="/api/sessao", tags=["sessao"])


class TrocarSindicato(Strict):
    sindicato_id: int


@router.get("/sindicatos")
def sindicatos_disponiveis(user: sessions.SessionUser = Depends(sessions.current_user), db: Connection = Depends(get_db)):
    """Os sindicatos que a pessoa pode usar: o superadmin vê todos os ativos; os demais, só o seu."""
    if user.role == "superadmin":
        rows = db.execute(text("SELECT id, nome, slug FROM sindicatos WHERE ativo = 1 ORDER BY nome COLLATE NOCASE")).mappings().all()
    else:
        rows = db.execute(text("SELECT id, nome, slug FROM sindicatos WHERE id = :i AND ativo = 1"), {"i": user.sindicato_id}).mappings().all()
    return {"sindicatos": [dict(r) for r in rows], "ativo_id": user.sindicato_id}


@router.post("/sindicato")
def trocar_sindicato(body: TrocarSindicato, request: Request, user: sessions.SessionUser = Depends(sessions.current_user),
                     db: Connection = Depends(get_db)):
    """Só o superadmin. O sindicato escolhido fica gravado NA SESSÃO (servidor): o navegador não consegue forjar outro."""
    if user.role != "superadmin":
        audit.record(db, request, "troca_sindicato_negada", user_id=user.user_id, username=user.username, sindicato_id=user.sindicato_id)
        db.commit()
        raise HTTPException(status_code=403, detail="Sem permissão para esta operação.")
    s = db.execute(text("SELECT id, nome, slug FROM sindicatos WHERE id = :i AND ativo = 1"), {"i": body.sindicato_id}).mappings().first()
    if not s:
        db.rollback()
        raise HTTPException(status_code=404, detail="Sindicato não encontrado ou inativo.")
    db.execute(text("UPDATE sessions SET sindicato_ativo_id = :s WHERE id = :i"), {"s": s["id"], "i": user.session_id})
    audit.record(db, request, "sindicato_ativo_alterado", user_id=user.user_id, username=user.username, entity_type="sindicato",
                 entity_id=s["id"], details={"de": user.sindicato_id, "para": s["id"]}, sindicato_id=s["id"])
    db.commit()
    return {"sindicato": dict(s)}
