"""API da integração com o Asaas. Todas as operações financeiras passam pelo backend; a chave nunca sai daqui."""
import hmac
import json
import re
import threading
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import Connection, text

from app.db import get_db, get_engine
from app.modules.asaas import client as ac
from app.modules.asaas import debitos
from app.modules.asaas import service as svc
from app.modules.audit import service as audit
from app.modules.asaas import conta as contas
from app.security import crypto, permissions, ratelimit
from app.security.net import client_ip
from app.security.sessions import SessionUser

router = APIRouter(prefix="/api/asaas", tags=["asaas"])
UUID_RE = re.compile(r"^[A-Za-z0-9\-]{16,64}$")


def _cli(user: SessionUser, db: Connection) -> ac.AsaasClient:
    """Cliente da conta Asaas do sindicato (503 claro se a conta não está configurada/ativa)."""
    try:
        return ac.get_asaas(db)
    except ac.AsaasNaoConfigurado as e:
        raise HTTPException(status_code=503, detail=str(e)) from e


def _erro(db: Connection, operacao: str, e: Exception):
    """Traduz erro do Asaas em resposta clara e registra a falha de comunicação."""
    if isinstance(e, ac.AsaasErro):
        if e.status in (401, 403) or e.status >= 500:
            svc.falha(db, operacao, e)
            return HTTPException(status_code=502, detail=e.mensagem)
        return HTTPException(status_code=e.status if e.status in (404, 409) else 422, detail=e.mensagem)
    svc.falha(db, operacao, e)
    return HTTPException(status_code=502, detail="O Asaas não respondeu. Nada foi perdido: tente de novo em instantes.")


def _empresa(db: Connection, empresa_id: int) -> None:
    if not db.execute(text("SELECT 1 FROM empresas WHERE id = :i AND deleted_at IS NULL"), {"i": empresa_id}).first():
        raise HTTPException(status_code=404, detail="Empresa não encontrada.")


def _ambiente(db: Connection) -> str | None:
    return db.execute(text("SELECT ambiente FROM asaas_contas WHERE id = 1")).scalar_one_or_none()


# ───────── status / sincronização ─────────
@router.get("/status")
def status(user: SessionUser = Depends(permissions.so_admin), db: Connection = Depends(get_db)):
    """Situação da integração com o Asaas. NUNCA devolve chave, final da chave nem token (isso só o superadmin vê, na tela Configurações)."""
    um = lambda q: db.execute(text(q), {}).scalar_one()  # noqa: E731
    conta = db.execute(text("SELECT ambiente, webhook_token_cifrado IS NOT NULL AS tem_token, sync_auto_minutos, ultimo_erro FROM asaas_contas "
                            "WHERE id = 1")).mappings().first()
    ult = db.execute(text("SELECT id, tipo, origem, situacao, resumo, erro, iniciado_em, finalizado_em FROM asaas_sincronizacoes "
                          "ORDER BY id DESC LIMIT 5"), {}).mappings().all()
    return {
        "configurado": ac.configurado(db), "ambiente": conta["ambiente"] if conta else None,
        "webhook_token_configurado": bool(conta and conta["tem_token"]),
        "sincronizando": svc.sincronizacao_em_andamento(),
        "empresas_vinculadas": um("SELECT count(*) FROM asaas_clientes WHERE removido_no_asaas = 0"),
        "cobrancas": um("SELECT count(*) FROM asaas_cobrancas"),
        "eventos_recebidos": um("SELECT count(*) FROM asaas_eventos"),
        "eventos_com_erro": um("SELECT count(*) FROM asaas_eventos WHERE situacao = 'erro'"),
        "ultimo_evento_em": um("SELECT max(recebido_em) FROM asaas_eventos"),
        "sync_automatica_minutos": conta["sync_auto_minutos"] if conta else 0,
        "ultimo_erro": conta["ultimo_erro"] if conta else None,
        "ultimas_sincronizacoes": [{**dict(r), "resumo": json.loads(r["resumo"]) if r["resumo"] else None} for r in ult],
    }


@router.get("/painel")
def painel(user: SessionUser = Depends(permissions.pode_ver), db: Connection = Depends(get_db)):
    """Resumo financeiro de TODAS as empresas (para a tela inicial): totais por situação e quem mais deve."""
    tot = {g: {"valor_centavos": 0, "quantidade": 0} for g in ("pendente", "vencida", "paga", "estornada")}
    for r in db.execute(text("SELECT status, removida, count(*) AS n, sum(valor_centavos) AS v FROM asaas_cobrancas GROUP BY status, removida"), {}).mappings():
        g = svc.grupo_status(r["status"], bool(r["removida"]))
        if g != "cancelada":
            tot[g]["valor_centavos"] += r["v"] or 0
            tot[g]["quantidade"] += r["n"]
    vencidas = db.execute(text(
        "SELECT e.id, e.nome, count(*) AS quantidade, sum(c.valor_centavos) AS valor_centavos, min(c.vencimento) AS mais_antiga "
        "FROM asaas_cobrancas c JOIN empresas e ON e.id = c.empresa_id "
        "WHERE c.removida = 0 AND c.status IN ('OVERDUE','DUNNING_REQUESTED') "
        "AND e.deleted_at IS NULL GROUP BY e.id ORDER BY valor_centavos DESC LIMIT 5"), {}).mappings().all()
    return {"configurado": ac.configurado(db), "ambiente": _ambiente(db),
            "empresas_vinculadas": db.execute(text("SELECT count(*) FROM asaas_clientes WHERE removido_no_asaas = 0"), {}).scalar_one(),
            "totais": tot, "maiores_vencidos": [dict(r) for r in vencidas],
            "ultima_sincronizacao": db.execute(text("SELECT max(finalizado_em) FROM asaas_sincronizacoes WHERE situacao IN ('ok','parcial')"), {}).scalar_one()}


@router.post("/sincronizar", status_code=202)
def sincronizar(request: Request, tipo: Literal["completa", "clientes", "cobrancas"] = Query("completa"),
                user: SessionUser = Depends(permissions.so_admin), db: Connection = Depends(get_db)):
    cli = _cli(user, db)
    if not ratelimit.allow(db, "asaas_sync", str(user.user_id), 20, 3600):
        db.commit()
        raise HTTPException(status_code=429, detail="Muitas sincronizações seguidas. Aguarde um pouco.")
    if svc.sincronizacao_em_andamento():
        db.commit()
        raise HTTPException(status_code=409, detail="Já existe uma sincronização em andamento.")
    audit.record(db, request, "asaas_sincronizacao_iniciada", user_id=user.user_id, username=user.username, entity_type="asaas", details={"tipo": tipo})
    db.commit()
    threading.Thread(target=svc.executar_sincronizacao, args=(get_engine(), cli, tipo, "manual", user.user_id), daemon=True, name="asaas-sync").start()
    return {"iniciada": True, "tipo": tipo}


@router.get("/ignorados")
def ignorados(user: SessionUser = Depends(permissions.so_admin), db: Connection = Depends(get_db)):
    """Clientes do Asaas que NÃO viraram empresa na última sincronização de clientes (CPF, CNPJ inválido, duplicado...)."""
    for r in db.execute(text("SELECT resumo FROM asaas_sincronizacoes WHERE situacao IN ('ok','parcial') AND resumo LIKE '%\"clientes\"%' ORDER BY id DESC LIMIT 1"), {}).all():
        c = (json.loads(r[0]).get("clientes") or {})
        return {"ignoradas": c.get("ignoradas", {}), "exemplos": c.get("ignoradas_exemplos", [])}
    return {"ignoradas": {}, "exemplos": []}


@router.get("/falhas")
def falhas(user: SessionUser = Depends(permissions.so_admin), db: Connection = Depends(get_db)):
    return [dict(r) for r in db.execute(text("SELECT operacao, status_http, mensagem, created_at FROM asaas_falhas ORDER BY id DESC LIMIT 50"), {}).mappings()]


@router.get("/eventos")
def eventos(user: SessionUser = Depends(permissions.so_admin), db: Connection = Depends(get_db)):
    return [dict(r) for r in db.execute(text(
        "SELECT id, evento, pagamento_id, situacao, tentativas, erro, recebido_em, processado_em FROM asaas_eventos ORDER BY id DESC LIMIT 100"),
        {}).mappings()]


# ───────── empresa ↔ cliente Asaas ─────────
@router.post("/empresas/{empresa_id}/enviar")
def enviar_empresa(empresa_id: int, request: Request, user: SessionUser = Depends(permissions.pode_escrever), db: Connection = Depends(get_db)):
    _empresa(db, empresa_id)
    cli = _cli(user, db)
    try:
        r = svc.enviar_empresa(db, cli, empresa_id, user.user_id)
    except (ac.AsaasErro, ac.AsaasIndisponivel) as e:
        raise _erro(db, "enviar_empresa", e) from e
    audit.record(db, request, "asaas_empresa_" + r["acao"], user_id=user.user_id, username=user.username, entity_type="empresa", entity_id=empresa_id)
    db.commit()
    return r


@router.get("/empresas/{empresa_id}/financeiro")
def financeiro(empresa_id: int, user: SessionUser = Depends(permissions.pode_ver), db: Connection = Depends(get_db)):
    _empresa(db, empresa_id)
    v = svc.vinculo_da_empresa(db, empresa_id)
    return {"configurado": ac.configurado(db), "ambiente": _ambiente(db), "vinculada": bool(v),
            "removido_no_asaas": bool(v and v["removido_no_asaas"]), "sincronizado_em": v["sincronizado_em"] if v else None,
            "resumo": svc.resumo_financeiro(db, empresa_id), "cobrancas": svc.listar_cobrancas(db, empresa_id),
            "parcelamentos": svc.listar_parcelamentos(db, empresa_id), "historico": svc.historico(db, empresa_id)}


@router.get("/empresas/{empresa_id}/debitos")
def relatorio_debitos(empresa_id: int, situacao: str | None = None, de: str | None = None, ate: str | None = None, ordem: str | None = None,
                      user: SessionUser = Depends(permissions.pode_ver), db: Connection = Depends(get_db)):
    """Relatório de Débitos da empresa (somente leitura): lançamentos, resumo e filtros por situação/período."""
    _empresa(db, empresa_id)
    return debitos.relatorio(db, empresa_id, situacao, de, ate, ordem or "asc")


@router.post("/empresas/{empresa_id}/sincronizar")
def sincronizar_empresa(empresa_id: int, user: SessionUser = Depends(permissions.pode_escrever), db: Connection = Depends(get_db)):
    _empresa(db, empresa_id)
    if not ratelimit.allow(db, "asaas_sync_emp", str(user.user_id), 60, 3600):
        db.commit()
        raise HTTPException(status_code=429, detail="Muitas atualizações seguidas. Aguarde um pouco.")
    db.commit()
    cli = _cli(user, db)
    try:
        return svc.sync_cobrancas(db, cli, empresa_id, user.user_id)
    except (ac.AsaasErro, ac.AsaasIndisponivel) as e:
        raise _erro(db, "sync_empresa", e) from e


# ───────── cobranças ─────────
class CobrancaIn(BaseModel):
    chave: str = Field(description="UUID gerado pelo formulário: impede cobrança duplicada")
    valor: float = Field(gt=0, le=10_000_000)
    descricao: str = Field(min_length=1, max_length=500)
    vencimento: str
    desconto_valor: float | None = Field(None, ge=0, le=10_000_000)
    desconto_tipo: Literal["FIXED", "PERCENTAGE"] = "FIXED"
    desconto_dias: int | None = Field(None, ge=0, le=60)
    juros_percentual: float | None = Field(None, ge=0, le=100)
    multa_valor: float | None = Field(None, ge=0, le=100)
    multa_tipo: Literal["FIXED", "PERCENTAGE"] = "PERCENTAGE"
    parcelas: int | None = Field(None, ge=2, le=24)
    valor_e_total: bool = False

    @field_validator("chave")
    @classmethod
    def _chave(cls, v: str) -> str:
        if not UUID_RE.match(v):
            raise ValueError("Chave de envio inválida.")
        return v

    @field_validator("vencimento")
    @classmethod
    def _venc(cls, v: str) -> str:
        if not svc.vencimento_valido(v):
            raise ValueError("Informe o vencimento como AAAA-MM-DD, de hoje em diante.")
        return v

    @field_validator("descricao")
    @classmethod
    def _desc(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Informe a descrição.")
        return v


class CobrancaEdit(BaseModel):
    valor: float | None = Field(None, gt=0, le=10_000_000)
    descricao: str | None = Field(None, min_length=1, max_length=500)
    vencimento: str | None = None
    desconto_valor: float | None = Field(None, ge=0, le=10_000_000)
    desconto_tipo: Literal["FIXED", "PERCENTAGE"] = "FIXED"
    desconto_dias: int | None = Field(None, ge=0, le=60)
    juros_percentual: float | None = Field(None, ge=0, le=100)
    multa_valor: float | None = Field(None, ge=0, le=100)
    multa_tipo: Literal["FIXED", "PERCENTAGE"] = "PERCENTAGE"

    @field_validator("vencimento")
    @classmethod
    def _venc(cls, v):
        if v is not None and not svc.vencimento_valido(v):
            raise ValueError("Informe o vencimento como AAAA-MM-DD, de hoje em diante.")
        return v


def _validar_extras(d: dict) -> None:
    if d.get("desconto_valor") and d["desconto_tipo"] == "PERCENTAGE" and d["desconto_valor"] >= 100:
        raise HTTPException(status_code=422, detail="Desconto percentual deve ser menor que 100%.")
    if d.get("desconto_valor") and d["desconto_tipo"] == "FIXED" and d.get("valor") and d["desconto_valor"] >= d["valor"]:
        raise HTTPException(status_code=422, detail="O desconto deve ser menor que o valor da cobrança.")


@router.post("/empresas/{empresa_id}/cobrancas", status_code=201)
def criar_cobranca(empresa_id: int, body: CobrancaIn, request: Request, user: SessionUser = Depends(permissions.pode_escrever), db: Connection = Depends(get_db)):
    _empresa(db, empresa_id)
    d = body.model_dump()
    _validar_extras(d)
    if not ratelimit.allow(db, "asaas_cobranca", str(user.user_id), 60, 3600):
        db.commit()
        raise HTTPException(status_code=429, detail="Muitas cobranças em pouco tempo. Aguarde um pouco.")
    db.commit()
    cli = _cli(user, db)
    try:
        r = svc.criar_cobranca(db, cli, empresa_id, d, user.user_id)
    except (ac.AsaasErro, ac.AsaasIndisponivel) as e:
        raise _erro(db, "criar_cobranca", e) from e
    audit.record(db, request, "asaas_cobranca_criada" if not r["repetida"] else "asaas_cobranca_repetida_ignorada", user_id=user.user_id,
                 username=user.username, entity_type="empresa", entity_id=empresa_id,
                 details={"cobranca": r["cobranca"]["asaas_id"], "valor_centavos": r["cobranca"]["valor_centavos"], "parcelas": body.parcelas or 1})
    db.commit()
    return JSONResponse(r, status_code=200 if r["repetida"] else 201)


@router.patch("/empresas/{empresa_id}/cobrancas/{pid}")
def editar_cobranca(empresa_id: int, pid: str, body: CobrancaEdit, request: Request, user: SessionUser = Depends(permissions.pode_escrever), db: Connection = Depends(get_db)):
    d = body.model_dump(exclude_unset=True)
    _validar_extras({"desconto_tipo": "FIXED", **d})
    cli = _cli(user, db)
    try:
        r = svc.editar_cobranca(db, cli, empresa_id, pid, d, user.user_id)
    except (ac.AsaasErro, ac.AsaasIndisponivel) as e:
        raise _erro(db, "editar_cobranca", e) from e
    audit.record(db, request, "asaas_cobranca_editada", user_id=user.user_id, username=user.username, entity_type="empresa", entity_id=empresa_id,
                 details={"cobranca": pid, "campos": sorted(d)})
    db.commit()
    return r


@router.delete("/empresas/{empresa_id}/cobrancas/{pid}")
def cancelar_cobranca(empresa_id: int, pid: str, request: Request, user: SessionUser = Depends(permissions.so_admin), db: Connection = Depends(get_db)):
    cli = _cli(user, db)
    try:
        r = svc.excluir_cobranca(db, cli, empresa_id, pid, user.user_id)
    except (ac.AsaasErro, ac.AsaasIndisponivel) as e:
        raise _erro(db, "excluir_cobranca", e) from e
    audit.record(db, request, "asaas_cobranca_cancelada", user_id=user.user_id, username=user.username, entity_type="empresa", entity_id=empresa_id,
                 details={"cobranca": pid})
    db.commit()
    return r


@router.post("/empresas/{empresa_id}/cobrancas/{pid}/restaurar")
def restaurar_cobranca(empresa_id: int, pid: str, request: Request, user: SessionUser = Depends(permissions.so_admin), db: Connection = Depends(get_db)):
    cli = _cli(user, db)
    try:
        r = svc.restaurar_cobranca(db, cli, empresa_id, pid, user.user_id)
    except (ac.AsaasErro, ac.AsaasIndisponivel) as e:
        raise _erro(db, "restaurar_cobranca", e) from e
    audit.record(db, request, "asaas_cobranca_restaurada", user_id=user.user_id, username=user.username, entity_type="empresa", entity_id=empresa_id,
                 details={"cobranca": pid})
    db.commit()
    return r


@router.post("/empresas/{empresa_id}/cobrancas/{pid}/atualizar")
def atualizar_status(empresa_id: int, pid: str, user: SessionUser = Depends(permissions.pode_escrever), db: Connection = Depends(get_db)):
    cli = _cli(user, db)
    try:
        return svc.atualizar_status(db, cli, empresa_id, pid, user.user_id)
    except (ac.AsaasErro, ac.AsaasIndisponivel) as e:
        raise _erro(db, "atualizar_status", e) from e


@router.get("/empresas/{empresa_id}/cobrancas/{pid}/linha-digitavel")
def linha_digitavel(empresa_id: int, pid: str, user: SessionUser = Depends(permissions.pode_ver), db: Connection = Depends(get_db)):
    try:
        svc._cobranca_row(db, pid, empresa_id)
        d = _cli(user, db).linha_digitavel(pid)
    except (ac.AsaasErro, ac.AsaasIndisponivel) as e:
        raise _erro(db, "linha_digitavel", e) from e
    return {"linha_digitavel": d.get("identificationField"), "codigo_barras": d.get("barCode"), "nosso_numero": d.get("nossoNumero")}


@router.get("/empresas/{empresa_id}/cobrancas/{pid}/boleto.pdf")
def boleto_pdf(empresa_id: int, pid: str, baixar: bool = Query(False), user: SessionUser = Depends(permissions.pode_ver), db: Connection = Depends(get_db)):
    try:
        row = svc._cobranca_row(db, pid, empresa_id)
        if not row["link_boleto"]:
            raise ac.AsaasErro(404, "Esta cobrança não tem boleto (PDF) disponível.")
        pdf = _cli(user, db).baixar_documento(row["link_boleto"])
    except (ac.AsaasErro, ac.AsaasIndisponivel) as e:
        raise _erro(db, "boleto_pdf", e) from e
    if not pdf.startswith(b"%PDF"):
        raise HTTPException(status_code=502, detail="O Asaas não devolveu um PDF. Use o link da fatura.")
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'{"attachment" if baixar else "inline"}; filename="boleto-{pid}.pdf"'})


@router.get("/empresas/{empresa_id}/parcelamentos/{iid}/carne.pdf")
def carne_pdf(empresa_id: int, iid: str, user: SessionUser = Depends(permissions.pode_ver), db: Connection = Depends(get_db)):
    if not db.execute(text("SELECT 1 FROM asaas_parcelamentos WHERE asaas_id = :i AND empresa_id = :e"), {"i": iid, "e": empresa_id}).first():
        raise HTTPException(status_code=404, detail="Parcelamento não encontrado.")
    try:
        pdf = _cli(user, db).carne_pdf(iid)
    except (ac.AsaasErro, ac.AsaasIndisponivel) as e:
        raise _erro(db, "carne_pdf", e) from e
    if not pdf.startswith(b"%PDF"):
        raise HTTPException(status_code=502, detail="O Asaas não devolveu o carnê em PDF.")
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="carne-{iid}.pdf"'})


# ───────── webhook ─────────
def _conta_do_webhook(db: Connection, webhook_id: str | None):
    """Conta (ativa) dona do webhook. `webhook_id=None` = rota antiga (sem o id na URL): a conta única do sistema."""
    base = "SELECT c.webhook_token_cifrado FROM asaas_contas c WHERE c.ativa = 1 AND "
    if webhook_id is None:
        return db.execute(text(base + "c.id = 1")).first()  # nosec B608 (fragmentos fixos)
    return db.execute(text(base + "c.webhook_id = :w"), {"w": webhook_id}).first()  # nosec B608 (fragmentos fixos)


async def _receber(request: Request, db: Connection, conta, falha_status: int, falha_msg: str):
    """Valida o token DA CONTA (tempo constante), grava o evento e processa com a credencial da conta.
    Resposta de falha idêntica para conta inexistente e token errado (não revela quais IDs existem)."""
    ip = client_ip(request)
    esperado = ""
    if conta and conta.webhook_token_cifrado:
        try:
            esperado = crypto.decifrar(conta.webhook_token_cifrado, crypto.CTX_ASAAS_WEBHOOK_TOKEN)
        except crypto.SegredoIndisponivel:
            esperado = ""
    recebido = request.headers.get("asaas-access-token", "")
    ok = len(esperado) >= 32 and hmac.compare_digest(recebido.encode(), esperado.encode())
    if not ok:
        if not ratelimit.allow(db, "asaas_webhook_falha", ip, 1000, 600):
            raise HTTPException(status_code=429, detail="Muitas tentativas.")
        raise HTTPException(status_code=falha_status, detail=falha_msg)
    try:
        corpo = json.loads((await request.body()).decode("utf-8"))
        if not isinstance(corpo, dict):
            raise ValueError
        iid, estado = svc.registrar_evento(db, corpo)
    except ValueError as e:
        raise HTTPException(status_code=400, detail="Evento inválido.") from e
    if estado == "duplicado":
        return {"ok": True, "duplicado": True}
    try:
        cli = ac.get_asaas(db) if ac.configurado(db) else None
    except ac.AsaasNaoConfigurado:
        cli = None
    return {"ok": True, "situacao": svc.processar_evento(db, iid, cli)}


@router.post("/webhook/registrar")
def registrar_webhook(request: Request, user: SessionUser = Depends(permissions.so_admin), db: Connection = Depends(get_db)):
    """Cadastra/atualiza o webhook da conta no Asaas (URL e token gerados pelo sistema; o token não é mostrado). A URL só volta para o superadmin."""
    cli = _cli(user, db)
    try:
        r = contas.registrar_webhook(db, cli)
    except (ac.AsaasErro, ac.AsaasIndisponivel) as e:
        raise _erro(db, "registrar_webhook", e) from e
    audit.record(db, request, "asaas_webhook_registrado", user_id=user.user_id, username=user.username, entity_type="asaas")
    db.commit()
    if user.role == "superadmin":
        r["url"] = contas.url_webhook(contas.obter(db)["webhook_id"])
    return r


@router.post("/webhook/{webhook_id}")
async def webhook_da_conta(webhook_id: str, request: Request, db: Connection = Depends(get_db)):
    """Recebe eventos do Asaas para UMA conta. Sem sessão: autenticado pelo token da conta (cabeçalho asaas-access-token).
    Grava o evento ANTES de processar e responde 200; evento repetido (mesmo id) é reconhecido mas não processado de novo."""
    return await _receber(request, db, _conta_do_webhook(db, webhook_id[:64]), 404, "Não encontrado.")


@router.post("/webhook")
async def webhook(request: Request, db: Connection = Depends(get_db)):
    """Rota ANTIGA, mantida só por compatibilidade com o webhook já cadastrado no Asaas: vale para a conta única do sistema."""
    conta = _conta_do_webhook(db, None)
    if not conta or not conta.webhook_token_cifrado:
        raise HTTPException(status_code=503, detail="Webhook não configurado.")
    return await _receber(request, db, conta, 401, "Token inválido.")
