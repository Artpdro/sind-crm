"""Usuários. Dois níveis de gestão:
  superadmin – lista/cria/edita/exclui usuários de QUALQUER sindicato e escolhe o sindicato de cada um;
  admin      – só enxerga e gerencia os usuários do SEU sindicato (nunca superadmin), não muda sindicato de ninguém.
O sindicato do alvo nunca é aceito de quem não é superadmin."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import EmailStr, Field
from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from app.db import get_db
from app.modules.audit import service as audit
from app.modules.auth.schemas import Strict
from app.security import permissions, sessions
from app.security.passwords import hash_password, validate_password_policy

router = APIRouter(prefix="/api/users", tags=["users"])

_COLS = ("u.id, u.username, u.email, u.full_name, u.role, u.is_active, u.must_change_password, u.last_login_at, u.created_at, "
         "u.sindicato_id, s.nome AS sindicato_nome")
_FROM = "FROM users u LEFT JOIN sindicatos s ON s.id = u.sindicato_id"


def _out(row) -> dict:
    d = dict(row)
    d["is_active"] = bool(d["is_active"])
    d["must_change_password"] = bool(d["must_change_password"])
    return d


Role = Literal["superadmin", "admin", "comum"]


class UserCreate(Strict):
    username: str = Field(pattern=r"^[A-Za-z0-9._-]{3,50}$")
    email: EmailStr | None = None
    full_name: str | None = Field(default=None, max_length=150)
    role: Role
    sindicato_id: int | None = None  # só o superadmin informa; é obrigatório para admin/comum e proibido para superadmin
    password: str = Field(min_length=1, max_length=256)


class UserUpdate(Strict):
    role: Role | None = None
    is_active: bool | None = None
    full_name: str | None = Field(default=None, max_length=150)
    email: EmailStr | None = None
    sindicato_id: int | None = None  # só o superadmin


class SenhaTemporaria(Strict):
    password: str = Field(min_length=1, max_length=256)


def _eh_super(ator: sessions.SessionUser) -> bool:
    return ator.role == "superadmin"


def _alvo(db: Connection, ator: sessions.SessionUser, user_id: int):
    """Carrega o alvo respeitando o escopo: admin só alcança usuários do próprio sindicato e nunca superadmin
    (qualquer outro caso responde 404, igual a um id que não existe)."""
    sql = "SELECT id, username, role, is_active, sindicato_id FROM users WHERE id = :i"
    p: dict = {"i": user_id}
    if not _eh_super(ator):
        sql += " AND sindicato_id = :s AND role <> 'superadmin'"
        p["s"] = ator.sindicato_id
    alvo = db.execute(text(sql), p).mappings().first()
    if not alvo:
        db.rollback()
        raise HTTPException(status_code=404, detail="Usuário não encontrado.")
    return alvo


def _sindicato_existe(db: Connection, sid: int) -> bool:
    return db.execute(text("SELECT 1 FROM sindicatos WHERE id = :i"), {"i": sid}).first() is not None


def _ultimo_superadmin(db: Connection, user_id: int) -> bool:
    return db.execute(text("SELECT count(*) FROM users WHERE role = 'superadmin' AND is_active = 1 AND id <> :i"), {"i": user_id}).scalar_one() == 0


@router.get("")
def list_users(sindicato_id: int | None = None, ator: sessions.SessionUser = Depends(permissions.exigir(permissions.Perm.ADMINISTRAR)),
               db: Connection = Depends(get_db)):
    if _eh_super(ator):
        sql, p = f"SELECT {_COLS} {_FROM}", {}  # nosec B608 (constantes do código)
        if sindicato_id is not None:
            sql += " WHERE u.sindicato_id = :s"
            p["s"] = sindicato_id
    else:
        sql, p = f"SELECT {_COLS} {_FROM} WHERE u.sindicato_id = :s AND u.role <> 'superadmin'", {"s": ator.sindicato_id}  # nosec B608
    rows = db.execute(text(sql + " ORDER BY u.username"), p).mappings().all()
    return [_out(r) for r in rows]


@router.post("", status_code=201)
def create_user(body: UserCreate, request: Request, ator: sessions.SessionUser = Depends(permissions.exigir(permissions.Perm.ADMINISTRAR)),
                db: Connection = Depends(get_db)):
    if not _eh_super(ator):
        if body.sindicato_id is not None:
            raise HTTPException(status_code=403, detail="Sem permissão para esta operação.")  # o sindicato nunca vem do cliente
        if body.role == "superadmin":
            raise HTTPException(status_code=403, detail="Sem permissão para esta operação.")
        sid = ator.sindicato_id
    elif body.role == "superadmin":
        if body.sindicato_id is not None:
            raise HTTPException(status_code=422, detail="O superadministrador não pertence a um sindicato.")
        sid = None
    else:
        if body.sindicato_id is None:
            raise HTTPException(status_code=422, detail="Escolha o sindicato do usuário.")
        if not _sindicato_existe(db, body.sindicato_id):
            raise HTTPException(status_code=422, detail="Sindicato não encontrado.")
        sid = body.sindicato_id
    err = validate_password_policy(body.password, body.username)
    if err:
        raise HTTPException(status_code=422, detail=err)
    try:
        novo = db.execute(
            text("INSERT INTO users (username, email, full_name, role, sindicato_id, password_hash, must_change_password) "
                 "VALUES (:u, :e, :f, :r, :s, :h, 1) RETURNING id"),
            {"u": body.username, "e": body.email, "f": body.full_name, "r": body.role, "s": sid, "h": hash_password(body.password)},
        ).scalar_one()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Usuário ou e-mail já cadastrado.")
    audit.record(db, request, "usuario_criado", user_id=ator.user_id, username=ator.username, entity_type="user", entity_id=novo,
                 details={"role": body.role, "username": body.username}, sindicato_id=sid)
    row = db.execute(text(f"SELECT {_COLS} {_FROM} WHERE u.id = :i"), {"i": novo}).mappings().one()  # nosec B608
    db.commit()
    return _out(row)


@router.patch("/{user_id}")
def update_user(user_id: int, body: UserUpdate, request: Request, ator: sessions.SessionUser = Depends(permissions.exigir(permissions.Perm.ADMINISTRAR)),
                db: Connection = Depends(get_db)):
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=422, detail="Nada para atualizar.")
    # A transação já é exclusiva (BEGIN IMMEDIATE): duas requisições simultâneas não removem o último superadmin.
    alvo = _alvo(db, ator, user_id)
    if not _eh_super(ator):
        if "sindicato_id" in changes or changes.get("role") == "superadmin":
            db.rollback()
            raise HTTPException(status_code=403, detail="Sem permissão para esta operação.")
    new_role = changes.get("role", alvo["role"])
    new_active = bool(changes.get("is_active", bool(alvo["is_active"])))
    new_sid = changes["sindicato_id"] if "sindicato_id" in changes else alvo["sindicato_id"]
    if user_id == ator.user_id and (new_role != alvo["role"] or new_sid != alvo["sindicato_id"] or not new_active):
        db.rollback()
        raise HTTPException(status_code=409, detail="Você não pode alterar o seu próprio perfil, sindicato ou bloquear a si mesmo.")
    if new_role == "superadmin":
        new_sid = None  # superadmin não pertence a sindicato
    elif new_sid is None:
        db.rollback()
        raise HTTPException(status_code=422, detail="Escolha o sindicato do usuário.")
    elif new_sid != alvo["sindicato_id"] and not _sindicato_existe(db, new_sid):
        db.rollback()
        raise HTTPException(status_code=422, detail="Sindicato não encontrado.")
    if alvo["role"] == "superadmin" and alvo["is_active"] and not (new_role == "superadmin" and new_active) and _ultimo_superadmin(db, user_id):
        db.rollback()
        raise HTTPException(status_code=409, detail="Não é possível remover o último superadministrador ativo.")
    db.execute(text("UPDATE users SET role = :r, is_active = :a, sindicato_id = :s, full_name = COALESCE(:f, full_name), email = COALESCE(:e, email) WHERE id = :i"),
               {"r": new_role, "a": int(new_active), "s": new_sid, "i": user_id, "f": changes.get("full_name"), "e": changes.get("email")})
    mudou_acesso = (not new_active) or new_role != alvo["role"] or new_sid != alvo["sindicato_id"]
    if mudou_acesso:
        sessions.revoke_all_sessions(db, user_id)  # permissão/sindicato mudou: sessões antigas caem
    action = "permissao_alterada" if new_role != alvo["role"] else ("usuario_sindicato_alterado" if new_sid != alvo["sindicato_id"] else "usuario_atualizado")
    audit.record(db, request, action, user_id=ator.user_id, username=ator.username, entity_type="user", entity_id=user_id,
                 details={"de": alvo["role"], "para": new_role, "ativo": new_active, "sindicato_de": alvo["sindicato_id"], "sindicato_para": new_sid},
                 sindicato_id=new_sid if new_sid is not None else ator.sindicato_id)
    db.commit()
    return _out(db.execute(text(f"SELECT {_COLS} {_FROM} WHERE u.id = :i"), {"i": user_id}).mappings().one())  # nosec B608


@router.post("/{user_id}/senha")
def definir_senha_temporaria(user_id: int, body: SenhaTemporaria, request: Request,
                             ator: sessions.SessionUser = Depends(permissions.exigir(permissions.Perm.ADMINISTRAR)), db: Connection = Depends(get_db)):
    """Define uma senha provisória: o usuário é obrigado a trocá-la no próximo acesso e as sessões antigas caem."""
    alvo = _alvo(db, ator, user_id)
    err = validate_password_policy(body.password, alvo["username"])
    if err:
        db.rollback()
        raise HTTPException(status_code=422, detail=err)
    db.execute(text("UPDATE users SET password_hash = :h, must_change_password = 1, failed_attempts = 0, locked_until = NULL WHERE id = :i"),
               {"h": hash_password(body.password), "i": user_id})
    sessions.revoke_all_sessions(db, user_id)
    audit.record(db, request, "senha_redefinida_admin", user_id=ator.user_id, username=ator.username,
                 entity_type="user", entity_id=user_id, details={"username": alvo["username"]},
                 sindicato_id=alvo["sindicato_id"] if alvo["sindicato_id"] is not None else ator.sindicato_id)
    db.commit()
    return {"ok": True}


@router.delete("/{user_id}", status_code=204)
def excluir_usuario(user_id: int, request: Request, ator: sessions.SessionUser = Depends(permissions.exigir(permissions.Perm.ADMINISTRAR)),
                    db: Connection = Depends(get_db)):
    """Exclui a conta. Contas com histórico (interações, auditoria…) NÃO podem ser apagadas (o histórico precisa de autor) e
    devem ser bloqueadas. Ninguém exclui a si mesmo nem o último superadministrador ativo."""
    alvo = _alvo(db, ator, user_id)
    if alvo["id"] == ator.user_id:
        db.rollback()
        raise HTTPException(status_code=409, detail="Você não pode excluir a sua própria conta.")
    if alvo["role"] == "superadmin" and alvo["is_active"] and _ultimo_superadmin(db, user_id):
        db.rollback()
        raise HTTPException(status_code=409, detail="Não é possível remover o último superadministrador ativo.")
    try:
        db.execute(text("DELETE FROM users WHERE id = :i"), {"i": user_id})
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Esta conta tem histórico no sistema e não pode ser excluída. Bloqueie o acesso em vez disso.")
    audit.record(db, request, "usuario_excluido", user_id=ator.user_id, username=ator.username, entity_type="user", entity_id=user_id,
                 details={"username": alvo["username"], "role": alvo["role"]},
                 sindicato_id=alvo["sindicato_id"] if alvo["sindicato_id"] is not None else ator.sindicato_id)
    db.commit()
