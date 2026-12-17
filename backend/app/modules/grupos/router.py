"""Grupos de empresas (antes chamados de "categorias"; a tabela continua `categorias` / `empresa_categorias`).
Uma empresa pode estar em vários grupos. Criar/apagar grupos e incluir/retirar empresas: administrador e operador.
Apagar um grupo só desfaz o agrupamento: nenhuma empresa é apagada."""
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import Field, field_validator
from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from app.db import get_db
from app.modules.audit import service as audit
from app.modules.auth.schemas import Strict
from app.modules.cadastros.router import _duplicado, _nome
from app.modules.companies import service as csvc
from app.modules.companies.filters import ESC, Filtros, _contem, filtros_query, montar
from app.modules.companies import normalizers as nz
from app.security import permissions

router = APIRouter(prefix="/api/grupos", tags=["grupos"])
MAX_LOTE = 1000


class GrupoIn(Strict):
    nome: str = Field(max_length=200)
    _n = field_validator("nome")(lambda cls, v: _nome(v))


class EmpresasIn(Strict):
    empresa_ids: list[int] = Field(min_length=1, max_length=MAX_LOTE)


def _grupo(db: Connection, gid: int) -> dict:
    g = db.execute(text("SELECT c.id, c.nome, (SELECT count(*) FROM empresa_categorias ec JOIN empresas e ON e.id = ec.empresa_id "
                        "WHERE ec.categoria_id = c.id AND e.deleted_at IS NULL) AS total "
                        "FROM categorias c WHERE c.id = :i"),
                   {"i": gid}).mappings().first()
    if not g:
        raise HTTPException(status_code=404, detail="Grupo não encontrado.")
    return dict(g)


@router.get("")
def listar(user=Depends(permissions.pode_ver), db: Connection = Depends(get_db)):
    return [dict(r) for r in db.execute(text(
        "SELECT c.id, c.nome, count(e.id) AS total FROM categorias c "
        "LEFT JOIN empresa_categorias ec ON ec.categoria_id = c.id "
        "LEFT JOIN empresas e ON e.id = ec.empresa_id AND e.deleted_at IS NULL "
        "GROUP BY c.id ORDER BY c.nome COLLATE NOCASE")).mappings()]


@router.post("", status_code=201)
def criar(body: GrupoIn, request: Request, user=Depends(permissions.pode_escrever), db: Connection = Depends(get_db)):
    if _duplicado(db, "categorias", body.nome):
        raise HTTPException(status_code=409, detail="Já existe um grupo com este nome.")
    try:
        gid = db.execute(text("INSERT INTO categorias (nome) VALUES (:n) RETURNING id"), {"n": body.nome}).scalar_one()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Já existe um grupo com este nome.")
    audit.record(db, request, "grupo_criado", user_id=user.user_id, username=user.username, entity_type="grupo", entity_id=gid,
                 details={"nome": body.nome})
    db.commit()
    return _grupo(db, gid)


@router.patch("/{gid}")
def renomear(gid: int, body: GrupoIn, request: Request, user=Depends(permissions.pode_escrever), db: Connection = Depends(get_db)):
    antigo = _grupo(db, gid)["nome"]
    if _duplicado(db, "categorias", body.nome, gid):
        raise HTTPException(status_code=409, detail="Já existe um grupo com este nome.")
    db.execute(text("UPDATE categorias SET nome = :n WHERE id = :i"), {"n": body.nome, "i": gid})
    audit.record(db, request, "grupo_renomeado", user_id=user.user_id, username=user.username, entity_type="grupo", entity_id=gid,
                 details={"de": antigo, "para": body.nome})
    db.commit()
    return _grupo(db, gid)


@router.delete("/{gid}")
def apagar(gid: int, request: Request, user=Depends(permissions.pode_escrever), db: Connection = Depends(get_db)):
    g = _grupo(db, gid)  # 404 se não existir: nada abaixo roda
    n = db.execute(text("DELETE FROM empresa_categorias WHERE categoria_id = :i"), {"i": gid}).rowcount
    db.execute(text("DELETE FROM categorias WHERE id = :i"), {"i": gid})
    audit.record(db, request, "grupo_apagado", user_id=user.user_id, username=user.username, entity_type="grupo", entity_id=gid,
                 details={"nome": g["nome"], "empresas_retiradas": n})
    db.commit()
    return {"apagado": True, "empresas_retiradas": n}


@router.get("/{gid}/empresas")
def membros(gid: int, q: str | None = Query(None, max_length=100), page: int = Query(1, ge=1, le=100000),
            page_size: int = Query(25, ge=1, le=100), user=Depends(permissions.pode_ver), db: Connection = Depends(get_db)):
    _grupo(db, gid)
    w, p = ["e.deleted_at IS NULL", "EXISTS (SELECT 1 FROM empresa_categorias x WHERE x.empresa_id = e.id AND x.categoria_id = :g)"], {"g": gid}
    if q and q.strip():
        partes = [f"unaccent(e.nome) LIKE :q{ESC}", f"unaccent(e.nome_fantasia) LIKE :q{ESC}"]
        p["q"] = _contem(q.strip())
        dig = nz.digits_only(q)
        if len(dig) >= 3:
            partes.append("e.cnpj LIKE :qd")
            p["qd"] = dig + "%"
        w.append("(" + " OR ".join(partes) + ")")
    onde = " AND ".join(w)  # fragmentos fixos; valores como parâmetros
    total = db.execute(text("SELECT count(*) FROM empresas e WHERE " + onde), p).scalar_one()  # nosec B608
    rows = db.execute(text(csvc.BASE_SELECT + "WHERE " + onde + " ORDER BY unaccent(e.nome), e.id LIMIT :l OFFSET :o"),  # nosec B608
                      {**p, "l": page_size, "o": (page - 1) * page_size}).mappings().all()
    return {"total": total, "page": page, "page_size": page_size, "itens": [csvc._base(r) for r in rows]}


def _ids_validos(db: Connection, ids: list[int]) -> list[int]:
    ids = list(dict.fromkeys(ids))
    ok: list[int] = []
    for i in range(0, len(ids), 400):
        parte = ids[i:i + 400]
        ph = ", ".join(f":i{n}" for n in range(len(parte)))  # só placeholders
        ok += [r[0] for r in db.execute(text(f"SELECT id FROM empresas WHERE deleted_at IS NULL AND id IN ({ph})"),  # nosec B608
                                        {**{f"i{n}": v for n, v in enumerate(parte)}})]
    return ok


def _tocar(db: Connection, ids: list[int], uid: int) -> None:
    """Muda a versão das empresas: quem estiver com o formulário aberto não sobrescreve os grupos sem perceber."""
    for i in ids:
        db.execute(text("UPDATE empresas SET version = version + 1, updated_by = :u WHERE id = :i"), {"u": uid, "i": i})


@router.post("/{gid}/empresas")
def incluir(gid: int, body: EmpresasIn, request: Request, user=Depends(permissions.pode_escrever), db: Connection = Depends(get_db)):
    _grupo(db, gid)
    ids = _ids_validos(db, body.empresa_ids)
    novos = [i for i in ids if db.execute(text("INSERT OR IGNORE INTO empresa_categorias (empresa_id, categoria_id) VALUES (:e, :g)"),
                                          {"e": i, "g": gid}).rowcount]
    _tocar(db, novos, user.user_id)
    audit.record(db, request, "grupo_empresas_incluidas", user_id=user.user_id, username=user.username, entity_type="grupo", entity_id=gid,
                 details={"incluidas": len(novos), "ids": novos[:200]})
    db.commit()
    return {"incluidas": len(novos), "ja_estavam": len(ids) - len(novos), "ignoradas": len(set(body.empresa_ids)) - len(ids), "grupo": _grupo(db, gid)}


@router.post("/{gid}/remover")
def retirar(gid: int, body: EmpresasIn, request: Request, user=Depends(permissions.pode_escrever), db: Connection = Depends(get_db)):
    _grupo(db, gid)
    tirados = [i for i in dict.fromkeys(body.empresa_ids)
               if db.execute(text("DELETE FROM empresa_categorias WHERE empresa_id = :e AND categoria_id = :g"), {"e": i, "g": gid}).rowcount]
    _tocar(db, tirados, user.user_id)
    audit.record(db, request, "grupo_empresas_retiradas", user_id=user.user_id, username=user.username, entity_type="grupo", entity_id=gid,
                 details={"retiradas": len(tirados), "ids": tirados[:200]})
    db.commit()
    return {"retiradas": len(tirados), "grupo": _grupo(db, gid)}


@router.post("/{gid}/incluir-busca")
def incluir_busca(gid: int, request: Request, f: Filtros = Depends(filtros_query), user=Depends(permissions.pode_escrever), db: Connection = Depends(get_db)):
    """Inclui no grupo TODAS as empresas de uma busca (mesmos filtros da aba Empresas), até 5.000 por vez."""
    _grupo(db, gid)
    if not any(v not in (None, "", [], "todos", False) for v in vars(f).values()):
        raise HTTPException(status_code=422, detail="Use pelo menos um filtro para incluir empresas em lote.")
    w, p = montar(db, f)
    ids = [r[0] for r in db.execute(text("SELECT e.id FROM empresas e WHERE " + w + " AND NOT EXISTS (SELECT 1 FROM empresa_categorias x "  # nosec B608
                                         "WHERE x.empresa_id = e.id AND x.categoria_id = :gid_) LIMIT 5001"), {**p, "gid_": gid})]
    if len(ids) > 5000:
        raise HTTPException(status_code=422, detail="A busca tem mais de 5.000 empresas fora do grupo. Refine os filtros.")
    for i in ids:
        db.execute(text("INSERT OR IGNORE INTO empresa_categorias (empresa_id, categoria_id) VALUES (:e, :g)"), {"e": i, "g": gid})
    _tocar(db, ids, user.user_id)
    audit.record(db, request, "grupo_empresas_incluidas", user_id=user.user_id, username=user.username, entity_type="grupo", entity_id=gid,
                 details={"incluidas": len(ids), "em_lote": True})
    db.commit()
    return {"incluidas": len(ids), "grupo": _grupo(db, gid)}
