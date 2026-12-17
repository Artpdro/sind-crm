"""Usuários. Hierarquia de gestão (decidida em `permissions.pode_gerenciar`):
  superadmin – lista/cria/edita/exclui administradores e usuários comuns (e outros superadministradores) e define o perfil de cada um;
  admin      – só enxerga e gerencia usuários COMUNS: nunca administradores nem superadministradores, e não muda perfil de ninguém;
  comum      – não acessa esta área.
Quem não pode gerenciar o perfil do alvo recebe 404 (igual a um id que não existe)."""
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

_COLS = "id, username, email, full_name, role, is_active, must_change_password, last_login_at, created_at"
NEGADO = "Sem permissão para esta operação."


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
    password: str = Field(min_length=1, max_length=256)


class UserUpdate(Strict):
    role: Role | None = None
    is_active: bool | None = None
    full_name: str | None = Field(default=None, max_length=150)
    email: EmailStr | None = None


class SenhaTemporaria(Strict):
    password: str = Field(min_length=1, max_length=256)


def _alvo(db: Connection, ator: sessions.SessionUser, user_id: int):
    """Carrega o alvo; se o ator não gerencia o perfil dele, responde 404 (não revela que o id existe)."""
    alvo = db.execute(text("SELECT id, username, role, is_active FROM users WHERE id = :i"), {"i": user_id}).mappings().first()
    if not alvo or not (alvo["id"] == ator.user_id or permissions.pode_gerenciar(ator.role, alvo["role"])):
        db.rollback()
        raise HTTPException(status_code=404, detail="Usuário não encontrado.")
    return alvo


def _ultimo_superadmin(db: Connection, user_id: int) -> bool:
    return db.execute(text("SELECT count(*) FROM users WHERE role = 'superadmin' AND is_active = 1 AND id <> :i"), {"i": user_id}).scalar_one() == 0


@router.get("")
def list_users(ator: sessions.SessionUser = Depends(permissions.so_admin), db: Connection = Depends(get_db)):
    """Superadmin vê todos; admin vê só os usuários comuns (e a si mesmo não: a conta dele é gerida pelo superadmin)."""
    perfis = [p for p in permissions.PERFIS if permissions.pode_gerenciar(ator.role, p)]
    marcas = ",".join(f":p{i}" for i in range(len(perfis)))
    rows = db.execute(text(f"SELECT {_COLS} FROM users WHERE role IN ({marcas}) ORDER BY username"),  # nosec B608 (só marcadores gerados aqui)
                      {f"p{i}": p for i, p in enumerate(perfis)}).mappings().all()
    return [_out(r) for r in rows]


@router.post("", status_code=201)
def create_user(body: UserCreate, request: Request, ator: sessions.SessionUser = Depends(permissions.so_admin), db: Connection = Depends(get_db)):
    if not permissions.pode_gerenciar(ator.role, body.role):
        raise HTTPException(status_code=403, detail=NEGADO)
    err = validate_password_policy(body.password, body.username)
    if err:
        raise HTTPException(status_code=422, detail=err)
    try:
        novo = db.execute(
            text("INSERT INTO users (username, email, full_name, role, password_hash, must_change_password) "
                 "VALUES (:u, :e, :f, :r, :h, 1) RETURNING id"),
            {"u": body.username, "e": body.email, "f": body.full_name, "r": body.role, "h": hash_password(body.password)},
        ).scalar_one()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Usuário ou e-mail já cadastrado.")
    audit.record(db, request, "usuario_criado", user_id=ator.user_id, username=ator.username, entity_type="user", entity_id=novo,
                 details={"role": body.role, "username": body.username})
    row = db.execute(text(f"SELECT {_COLS} FROM users WHERE id = :i"), {"i": novo}).mappings().one()  # nosec B608
    db.commit()
    return _out(row)


@router.patch("/{user_id}")
def update_user(user_id: int, body: UserUpdate, request: Request, ator: sessions.SessionUser = Depends(permissions.so_admin),
                db: Connection = Depends(get_db)):
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=422, detail="Nada para atualizar.")
    # A transação já é exclusiva (BEGIN IMMEDIATE): duas requisições simultâneas não removem o último superadmin.
    alvo = _alvo(db, ator, user_id)
    new_role = changes.get("role", alvo["role"])
    new_active = bool(changes.get("is_active", bool(alvo["is_active"])))
    if new_role != alvo["role"] and not permissions.pode_gerenciar(ator.role, new_role):
        db.rollback()
        raise HTTPException(status_code=403, detail=NEGADO)  # admin não promove ninguém a admin/superadmin
    if user_id == ator.user_id and (new_role != alvo["role"] or not new_active):
        db.rollback()
        raise HTTPException(status_code=409, detail="Você não pode alterar o seu próprio perfil nem bloquear a si mesmo.")
    if alvo["role"] == "superadmin" and alvo["is_active"] and not (new_role == "superadmin" and new_active) and _ultimo_superadmin(db, user_id):
        db.rollback()
        raise HTTPException(status_code=409, detail="Não é possível remover o último superadministrador ativo.")
    db.execute(text("UPDATE users SET role = :r, is_active = :a, full_name = COALESCE(:f, full_name), email = COALESCE(:e, email) WHERE id = :i"),
               {"r": new_role, "a": int(new_active), "i": user_id, "f": changes.get("full_name"), "e": changes.get("email")})
    if (not new_active) or new_role != alvo["role"]:
        sessions.revoke_all_sessions(db, user_id)  # permissão mudou ou conta bloqueada: sessões antigas caem
    action = "permissao_alterada" if new_role != alvo["role"] else "usuario_atualizado"
    audit.record(db, request, action, user_id=ator.user_id, username=ator.username, entity_type="user", entity_id=user_id,
                 details={"de": alvo["role"], "para": new_role, "ativo": new_active})
    db.commit()
    return _out(db.execute(text(f"SELECT {_COLS} FROM users WHERE id = :i"), {"i": user_id}).mappings().one())  # nosec B608


@router.post("/{user_id}/senha")
def definir_senha_temporaria(user_id: int, body: SenhaTemporaria, request: Request,
                             ator: sessions.SessionUser = Depends(permissions.so_admin), db: Connection = Depends(get_db)):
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
                 entity_type="user", entity_id=user_id, details={"username": alvo["username"]})
    db.commit()
    return {"ok": True}


@router.delete("/{user_id}", status_code=204)
def excluir_usuario(user_id: int, request: Request, ator: sessions.SessionUser = Depends(permissions.so_admin),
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
                 details={"username": alvo["username"], "role": alvo["role"]})
    db.commit()
