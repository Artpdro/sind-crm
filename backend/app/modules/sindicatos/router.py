"""Sindicatos e a conta Asaas de cada um. Escrita só do superadmin; o `admin` do sindicato só registra o webhook da PRÓPRIA conta
(sem ver chave nem token). A chave do Asaas é cifrada (AES-GCM) e nunca volta pela API: só `key_final` (4 últimos caracteres),
e só para o superadmin."""
import hmac
import re
import unicodedata
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from app.db import get_db
from app.modules.asaas import client as ac
from app.modules.audit import service as audit
from app.modules.sindicatos import contas
from app.security import crypto, permissions, ratelimit, sessions
from app.seed import semear_cadastros

router = APIRouter(prefix="/api/sindicatos", tags=["sindicatos"])
so_super = permissions.so_super
# tabelas com dado do sindicato (além dos cadastros-padrão semeados): qualquer linha aqui impede a exclusão
_COM_DADOS = ("users", "empresas", "importacoes", "categorias", "campos_personalizados", "asaas_clientes", "asaas_parcelamentos",
              "asaas_cobrancas", "asaas_cobranca_historico", "asaas_criacoes", "asaas_eventos", "asaas_sincronizacoes", "asaas_falhas",
              "asaas_contas", "audit_log")


def _slug(nome: str) -> str:
    base = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", base).strip("-")[:50].strip("-") or "sindicato"


def _slug_livre(db: Connection, nome: str) -> str:
    base = _slug(nome)
    slug, n = base, 1
    while db.execute(text("SELECT 1 FROM sindicatos WHERE slug = :s"), {"s": slug}).first():
        n += 1
        sufixo = f"-{n}"
        slug = base[:50 - len(sufixo)] + sufixo
    return slug


def _sindicato(db: Connection, sid: int):
    s = db.execute(text("SELECT id, nome, slug, ativo, created_at FROM sindicatos WHERE id = :i"), {"i": sid}).mappings().first()
    if not s:
        raise HTTPException(status_code=404, detail="Sindicato não encontrado.")
    return s


def _linha(db: Connection, s) -> dict:
    sid = s["id"]
    n = lambda q: db.execute(text(q), {"s": sid}).scalar_one()  # noqa: E731
    return {"id": sid, "nome": s["nome"], "slug": s["slug"], "ativo": bool(s["ativo"]), "criado_em": s["created_at"],
            "usuarios": n("SELECT count(*) FROM users WHERE sindicato_id = :s"), "empresas": n("SELECT count(*) FROM empresas WHERE sindicato_id = :s AND deleted_at IS NULL"),
            "asaas": contas.resumo_publico(contas.obter(db, sid), superadmin=True)}


class SindicatoIn(BaseModel):
    nome: str = Field(min_length=2, max_length=120)

    @field_validator("nome")
    @classmethod
    def _nome(cls, v: str) -> str:
        v = " ".join(v.split())
        if len(v) < 2:
            raise ValueError("Informe o nome do sindicato.")
        return v


class SindicatoEdit(BaseModel):
    nome: str | None = Field(None, min_length=2, max_length=120)
    ativo: bool | None = None


@router.get("")
def listar(user=Depends(so_super), db: Connection = Depends(get_db)):
    return [_linha(db, s) for s in db.execute(text("SELECT id, nome, slug, ativo, created_at FROM sindicatos ORDER BY nome COLLATE NOCASE")).mappings().all()]


@router.post("", status_code=201)
def criar(body: SindicatoIn, request: Request, user=Depends(so_super), db: Connection = Depends(get_db)):
    if db.execute(text("SELECT 1 FROM sindicatos WHERE nome = :n"), {"n": body.nome}).first():
        raise HTTPException(status_code=409, detail="Já existe um sindicato com este nome.")
    sid = db.execute(text("INSERT INTO sindicatos (nome, slug) VALUES (:n, :s) RETURNING id"), {"n": body.nome, "s": _slug_livre(db, body.nome)}).scalar_one()
    semear_cadastros(db, sid)  # situações, portes e tipos padrão do sindicato novo
    # evento GLOBAL (sindicato_id nulo): assim um sindicato recém-criado e ainda vazio continua podendo ser excluído
    audit.record(db, request, "sindicato_criado", user_id=user.user_id, username=user.username, entity_type="sindicato", entity_id=sid, details={"nome": body.nome})
    db.commit()
    return _linha(db, _sindicato(db, sid))


@router.put("/{sid}")
def editar(sid: int, body: SindicatoEdit, request: Request, user=Depends(so_super), db: Connection = Depends(get_db)):
    s = _sindicato(db, sid)
    campos = body.model_dump(exclude_unset=True)
    nome = " ".join(campos["nome"].split()) if campos.get("nome") else s["nome"]
    if nome.lower() != s["nome"].lower() and db.execute(text("SELECT 1 FROM sindicatos WHERE nome = :n AND id <> :i"), {"n": nome, "i": sid}).first():
        raise HTTPException(status_code=409, detail="Já existe um sindicato com este nome.")
    ativo = int(campos["ativo"]) if campos.get("ativo") is not None else s["ativo"]
    db.execute(text("UPDATE sindicatos SET nome = :n, ativo = :a WHERE id = :i"), {"n": nome, "a": ativo, "i": sid})  # slug não muda (é identificador estável)
    audit.record(db, request, "sindicato_editado", user_id=user.user_id, username=user.username, entity_type="sindicato", entity_id=sid,
                 details={"campos": sorted(campos)})
    db.commit()
    return _linha(db, _sindicato(db, sid))


@router.delete("/{sid}")
def excluir(sid: int, request: Request, user=Depends(so_super), db: Connection = Depends(get_db)):
    """Exclui só se o sindicato estiver VAZIO (sem usuários, empresas, conta Asaas, auditoria...). Com dados, apenas inativa."""
    s = _sindicato(db, sid)
    vazio = not any(db.execute(text(f"SELECT 1 FROM {t} WHERE sindicato_id = :s LIMIT 1"), {"s": sid}).first() for t in _COM_DADOS)  # nosec B608 - nomes da lista fixa
    if vazio:
        try:
            for t in ("situacoes", "portes", "tipos_empresa"):  # só os cadastros-padrão semeados
                db.execute(text(f"DELETE FROM {t} WHERE sindicato_id = :s"), {"s": sid})  # nosec B608 - nomes da lista fixa
            db.execute(text("DELETE FROM sindicatos WHERE id = :i"), {"i": sid})
            audit.record(db, request, "sindicato_excluido", user_id=user.user_id, username=user.username, entity_type="sindicato", entity_id=sid, details={"nome": s["nome"]})
            db.commit()
            return {"excluido": True, "inativado": False}
        except IntegrityError:  # algo ainda aponta para ele (ex.: cadastro usado): não perde nada, apenas inativa
            db.rollback()
    db.execute(text("UPDATE sindicatos SET ativo = 0 WHERE id = :i"), {"i": sid})
    audit.record(db, request, "sindicato_inativado", user_id=user.user_id, username=user.username, entity_type="sindicato", entity_id=sid, details={"nome": s["nome"]})
    db.commit()
    return {"excluido": False, "inativado": True}


# ───────── conta Asaas ─────────
class AsaasIn(BaseModel):
    api_key: str | None = Field(None, min_length=10, max_length=300)
    ambiente: Literal["sandbox", "producao"]
    webhook_email: str | None = Field(None, max_length=320)
    sync_auto_minutos: int | None = Field(None, ge=0, le=1440)

    @field_validator("api_key")
    @classmethod
    def _chave(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        if len(v) < 10 or re.search(r"\s", v):
            raise ValueError("Chave de API inválida.")
        return v

    @field_validator("webhook_email")
    @classmethod
    def _email(cls, v: str | None) -> str | None:
        v = (v or "").strip()
        if v and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v):
            raise ValueError("E-mail inválido.")
        return v or None


def _recusa(e: Exception) -> HTTPException:
    """Mensagem para o superadmin quando a chave não passa na validação. Nunca inclui a chave."""
    if isinstance(e, ac.AsaasErro) and e.status in (401, 403):
        return HTTPException(status_code=422, detail="O Asaas recusou esta chave. Confira se ela é do ambiente escolhido (sandbox ou produção) e está ativa. Nada foi gravado.")
    if isinstance(e, ac.AsaasErro):
        return HTTPException(status_code=422, detail="Não foi possível validar a chave no Asaas. Nada foi gravado.")
    return HTTPException(status_code=502, detail="O Asaas não respondeu agora; a chave não pôde ser validada. Nada foi gravado: tente de novo em instantes.")


@router.put("/{sid}/asaas")
def salvar_asaas(sid: int, body: AsaasIn, request: Request, user=Depends(so_super), db: Connection = Depends(get_db)):
    """Grava (cifrada) a chave da conta Asaas do sindicato, DEPOIS de validá-la com uma chamada leve ao Asaas (consulta de saldo).
    Sem `api_key` só atualiza e-mail do webhook e intervalo da conferência automática (o ambiente tem de ser o atual)."""
    _sindicato(db, sid)
    if not ratelimit.allow(db, "asaas_conta", str(user.user_id), 30, 3600):
        raise HTTPException(status_code=429, detail="Muitas tentativas. Aguarde um pouco.")
    atual = contas.obter(db, sid)
    if body.api_key is None:
        if not atual:
            raise HTTPException(status_code=422, detail="Informe a chave de API do Asaas.")
        if body.ambiente != atual["ambiente"]:
            raise HTTPException(status_code=422, detail="Para trocar o ambiente informe também a chave de API.")
        db.execute(text("UPDATE asaas_contas SET webhook_email = COALESCE(:e, webhook_email), sync_auto_minutos = COALESCE(:m, sync_auto_minutos) WHERE sindicato_id = :s"),
                   {"e": body.webhook_email, "m": body.sync_auto_minutos, "s": sid})
    else:
        try:
            contas.validar_chave(body.api_key, body.ambiente)
        except (ac.AsaasErro, ac.AsaasIndisponivel) as e:
            raise _recusa(e) from e
        if not atual:
            contas.gravar_conta(db, sid, api_key=body.api_key, ambiente=body.ambiente, webhook_email=body.webhook_email,
                                sync_auto_minutos=30 if body.sync_auto_minutos is None else body.sync_auto_minutos, created_by=user.user_id)
        else:
            mesma = False  # mesma chave e ambiente: preserva o webhook já cadastrado no Asaas
            if body.ambiente == atual["ambiente"]:
                try:
                    antiga = db.execute(text("SELECT api_key_cifrada FROM asaas_contas WHERE sindicato_id = :s"), {"s": sid}).scalar_one()
                    mesma = hmac.compare_digest(crypto.decifrar(antiga, contas.ctx_api_key(sid)).encode(), body.api_key.encode())
                except crypto.SegredoIndisponivel:
                    mesma = False
            db.execute(text("UPDATE asaas_contas SET api_key_cifrada = :k, key_final = :f, ambiente = :a, ativa = 1, "
                            "webhook_email = COALESCE(:e, webhook_email), sync_auto_minutos = COALESCE(:m, sync_auto_minutos) WHERE sindicato_id = :s"),
                       {"k": crypto.cifrar(body.api_key, contas.ctx_api_key(sid)), "f": body.api_key[-4:], "a": body.ambiente,
                        "e": body.webhook_email, "m": body.sync_auto_minutos, "s": sid})
            if not mesma:  # outra conta do Asaas: o webhook antigo não vale mais; novo endereço, token a registrar de novo
                db.execute(text("UPDATE asaas_contas SET webhook_id = :w, webhook_token_cifrado = NULL WHERE sindicato_id = :s"), {"w": contas.novo_webhook_id(), "s": sid})
        contas.marcar_validacao(db, sid, None)
    # auditoria SEM chave, final da chave ou token
    audit.record(db, request, "asaas_conta_salva", user_id=user.user_id, username=user.username, entity_type="sindicato", entity_id=sid,
                 details={"ambiente": body.ambiente, "chave_trocada": body.api_key is not None}, sindicato_id=sid)
    db.commit()
    return contas.resumo_publico(contas.obter(db, sid), superadmin=True)


@router.post("/{sid}/asaas/testar")
def testar_asaas(sid: int, request: Request, user=Depends(so_super), db: Connection = Depends(get_db)):
    """Testa a conexão com a chave JÁ gravada (consulta de saldo). Não devolve nada da credencial."""
    _sindicato(db, sid)
    if not contas.obter(db, sid):
        raise HTTPException(status_code=404, detail="Este sindicato não tem conta do Asaas.")
    if not ratelimit.allow(db, "asaas_conta_teste", str(user.user_id), 60, 3600):
        raise HTTPException(status_code=429, detail="Muitos testes seguidos. Aguarde um pouco.")
    try:
        ac.get_asaas(sid, db).saldo()
        erro, ok = None, True
    except ac.AsaasNaoConfigurado as e:
        erro, ok = str(e), False
    except ac.AsaasErro as e:
        erro, ok = ("O Asaas recusou a chave desta conta." if e.status in (401, 403) else "O Asaas recusou a consulta."), False
    except ac.AsaasIndisponivel:
        erro, ok = "O Asaas não respondeu agora.", False
    contas.marcar_validacao(db, sid, erro)
    audit.record(db, request, "asaas_conta_testada", user_id=user.user_id, username=user.username, entity_type="sindicato", entity_id=sid,
                 details={"ok": ok}, sindicato_id=sid)
    db.commit()
    c = contas.obter(db, sid)
    return {"ok": ok, "mensagem": "Conexão com o Asaas funcionando." if ok else erro, "ambiente": c["ambiente"], "ultima_validacao_em": c["ultima_validacao_em"]}


@router.post("/{sid}/asaas/webhook")
def registrar_webhook(sid: int, request: Request, user: sessions.SessionUser = Depends(permissions.exigir(permissions.Perm.ADMINISTRAR)),
                      db: Connection = Depends(get_db)):
    """Gera um token novo e registra/atualiza o webhook da conta no Asaas. Superadmin: qualquer sindicato (vê a URL). Admin: só o
    próprio sindicato (outro id responde 404) e nunca vê o token."""
    super_ = user.role == "superadmin"
    if not super_ and user.sindicato_id != sid:
        raise HTTPException(status_code=404, detail="Sindicato não encontrado.")
    _sindicato(db, sid)
    if not ratelimit.allow(db, "asaas_webhook_reg", f"{sid}:{user.user_id}", 20, 3600):
        raise HTTPException(status_code=429, detail="Muitas tentativas. Aguarde um pouco.")
    if not contas.obter(db, sid):
        raise HTTPException(status_code=404, detail="Este sindicato não tem conta do Asaas.")
    try:
        r = contas.registrar_webhook(db, sid, ac.get_asaas(sid, db))
    except ac.AsaasNaoConfigurado as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    except (ac.AsaasErro, ac.AsaasIndisponivel) as e:
        db.rollback()
        raise HTTPException(status_code=502, detail=e.mensagem if isinstance(e, ac.AsaasErro) and e.status not in (401, 403) else
                            "O Asaas recusou ou não respondeu ao registro do webhook. Nada foi alterado.") from e
    audit.record(db, request, "asaas_webhook_registrado", user_id=user.user_id, username=user.username, entity_type="sindicato", entity_id=sid, sindicato_id=sid)
    db.commit()
    if super_:
        r["url"] = contas.url_webhook(contas.obter(db, sid)["webhook_id"])
    return r
