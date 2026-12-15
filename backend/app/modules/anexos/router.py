"""Anexos das interações: foto ou arquivo que comprova uma visita (ou qualquer outra interação).

São SEMPRE opcionais: a interação é registrada sem eles e o anexo pode ser enviado junto ou depois.
O tipo do arquivo é decidido pelo CONTEÚDO (assinatura dos bytes), nunca pelo que o navegador informa;
o nome enviado só serve para exibição e nunca vira caminho de disco (o conteúdo fica no banco).
"""
import hashlib
import io
import re
import zipfile
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response
from sqlalchemy import Connection, text

from app import timeutil
from app.config import get_settings
from app.db import get_db
from app.modules.audit import service as audit
from app.security import permissions, ratelimit

router = APIRouter(prefix="/api/empresas", tags=["anexos"])

MAX_POR_INTERACAO = 20
# Imagens que o navegador mostra direto (prévia na tela). HEIC (iPhone) é aceito, mas só para baixar.
MOSTRA_NA_TELA = {"image/jpeg", "image/png", "image/webp", "image/gif"}
EXTENSOES = {
    "image/jpeg": (".jpg", ".jpeg", ".jfif"), "image/png": (".png",), "image/webp": (".webp",), "image/gif": (".gif",),
    "image/heic": (".heic", ".heif"), "application/pdf": (".pdf",),
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": (".docx",),
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": (".xlsx",),
}
TIPOS_ACEITOS = "foto (JPG, PNG, WEBP, GIF ou HEIC), PDF, Word (.docx) ou Excel (.xlsx)"


def _nome_seguro(nome: str | None) -> str:
    base = re.split(r"[\\/]", nome or "")[-1]
    base = "".join(c for c in base if ord(c) >= 32 and c not in '<>:"|?*;').strip()[:120].strip()
    return base or "anexo"


def _tipo_pelo_conteudo(data: bytes) -> str | None:
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[4:8] == b"ftyp" and data[8:12] in (b"heic", b"heix", b"hevc", b"heim", b"heis", b"mif1", b"msf1", b"heif"):
        return "image/heic"
    if data[:5] == b"%PDF-":
        return "application/pdf"
    if data[:4] == b"PK\x03\x04":  # .docx/.xlsx são ZIP: confere a estrutura interna (outro ZIP qualquer é recusado)
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                nomes = set(z.namelist())
        except (zipfile.BadZipFile, ValueError):
            return None
        if "[Content_Types].xml" in nomes:
            if "word/document.xml" in nomes:
                return "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            if "xl/workbook.xml" in nomes:
                return "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return None


def _interacao(db: Connection, sid: int, empresa_id: int, interacao_id: int):
    # A interação e a empresa precisam ser do sindicato: de outro sindicato responde 404, como se não existisse.
    row = db.execute(text(
        "SELECT i.id FROM interacoes i JOIN empresas e ON e.id = i.empresa_id AND e.sindicato_id = i.sindicato_id "
        "WHERE i.id = :i AND i.empresa_id = :e AND i.sindicato_id = :sid AND e.deleted_at IS NULL"),
        {"i": interacao_id, "e": empresa_id, "sid": sid}).first()
    if not row:
        raise HTTPException(status_code=404, detail="Interação não encontrada.")


def anexos_das_interacoes(db: Connection, sid: int, ids: list[int]) -> dict[int, list[dict]]:
    """Metadados (sem o conteúdo) dos anexos de várias interações, para a listagem do histórico."""
    if not ids:
        return {}
    marcadores = ", ".join(f":i{n}" for n in range(len(ids)))
    rows = db.execute(text(  # nosec B608 (marcadores :iN gerados pelo código; valores como parâmetros)
        f"SELECT a.id, a.interacao_id, a.nome, a.mime, a.tamanho, a.created_at, u.username AS usuario "  # nosec B608
        f"FROM interacao_anexos a JOIN users u ON u.id = a.usuario_id "  # nosec B608
        f"JOIN interacoes i ON i.id = a.interacao_id WHERE i.sindicato_id = :sid AND a.interacao_id IN ({marcadores}) ORDER BY a.id"),
        {"sid": sid, **{f"i{n}": v for n, v in enumerate(ids)}}).mappings().all()
    saida: dict[int, list[dict]] = {}
    for r in rows:
        d = dict(r)
        d["imagem"] = d["mime"] in MOSTRA_NA_TELA
        saida.setdefault(d.pop("interacao_id"), []).append(d)
    return saida


@router.post("/{empresa_id}/interacoes/{interacao_id}/anexos", status_code=201)
def enviar_anexo(empresa_id: int, interacao_id: int, request: Request, arquivo: UploadFile = File(...),
                 ctx=Depends(permissions.ctx_registrar), db: Connection = Depends(get_db)):
    s = get_settings()
    sid = ctx.sindicato_id
    _interacao(db, sid, empresa_id, interacao_id)
    # Usuário Comum só anexa à interação QUE ELE registrou (não mexe no histórico de outras pessoas); quem edita cadastro anexa a qualquer uma.
    if not permissions.tem(ctx.role, permissions.Perm.ESCREVER):
        dono = db.execute(text("SELECT usuario_id FROM interacoes WHERE id = :i AND sindicato_id = :sid"), {"i": interacao_id, "sid": sid}).scalar_one_or_none()
        if dono != ctx.user_id:
            raise HTTPException(status_code=403, detail="Você só pode anexar arquivos às interações que você mesmo registrou.")
    if not ratelimit.allow(db, "anexo_upload", str(ctx.user_id), 120, 3600):
        db.commit()
        raise HTTPException(status_code=429, detail="Muitos envios de anexos. Aguarde um pouco antes de tentar de novo.")
    qtd = db.execute(text("SELECT count(*) FROM interacao_anexos WHERE interacao_id = :i"), {"i": interacao_id}).scalar_one()
    if qtd >= MAX_POR_INTERACAO:
        db.commit()
        raise HTTPException(status_code=422, detail=f"Esta interação já tem o máximo de {MAX_POR_INTERACAO} anexos.")
    data = arquivo.file.read(s.max_anexo_bytes + 1)
    if len(data) > s.max_anexo_bytes:
        db.commit()
        raise HTTPException(status_code=413, detail=f"Arquivo maior que o limite de {s.max_anexo_bytes // (1024 * 1024)} MB.")
    if not data:
        db.commit()
        raise HTTPException(status_code=422, detail="O arquivo está vazio.")
    mime = _tipo_pelo_conteudo(data)
    nome = _nome_seguro(arquivo.filename)
    if not mime:
        audit.record(db, request, "anexo_recusado", user_id=ctx.user_id, username=ctx.username, entity_type="empresa",
                     entity_id=empresa_id, sindicato_id=sid, details={"interacao_id": interacao_id, "tamanho": len(data)})
        db.commit()
        raise HTTPException(status_code=422, detail=f"Tipo de arquivo não aceito. Envie {TIPOS_ACEITOS}.")
    if not nome.lower().endswith(EXTENSOES[mime]):  # extensão errada ou ausente: corrige para a do conteúdo real
        nome = (nome.rsplit(".", 1)[0] if "." in nome else nome)[:110] + EXTENSOES[mime][0]
    aid = db.execute(text(
        "INSERT INTO interacao_anexos (interacao_id, empresa_id, usuario_id, nome, mime, tamanho, sha256, conteudo, created_at) "
        "VALUES (:i, :e, :u, :n, :m, :t, :h, :c, :now) RETURNING id"),
        {"i": interacao_id, "e": empresa_id, "u": ctx.user_id, "n": nome, "m": mime, "t": len(data),
         "h": hashlib.sha256(data).hexdigest(), "c": data, "now": timeutil.now()}).scalar_one()
    audit.record(db, request, "anexo_adicionado", user_id=ctx.user_id, username=ctx.username, entity_type="empresa",
                 entity_id=empresa_id, sindicato_id=sid, details={"interacao_id": interacao_id, "anexo_id": aid, "tipo": mime, "tamanho": len(data)})
    db.commit()
    return {"id": aid, "nome": nome, "mime": mime, "tamanho": len(data), "imagem": mime in MOSTRA_NA_TELA}


@router.get("/{empresa_id}/anexos/{anexo_id}")
def abrir_anexo(empresa_id: int, anexo_id: int, baixar: bool = Query(False), ctx=Depends(permissions.ctx_ver),
                db: Connection = Depends(get_db)):
    row = db.execute(text(
        "SELECT a.nome, a.mime, a.conteudo FROM interacao_anexos a "
        "JOIN interacoes i ON i.id = a.interacao_id AND i.empresa_id = a.empresa_id "
        "JOIN empresas e ON e.id = i.empresa_id AND e.sindicato_id = i.sindicato_id "
        "WHERE a.id = :a AND a.empresa_id = :e AND e.sindicato_id = :sid AND e.deleted_at IS NULL"),
        {"a": anexo_id, "e": empresa_id, "sid": ctx.sindicato_id}).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Anexo não encontrado.")
    modo = "inline" if row["mime"] in MOSTRA_NA_TELA and not baixar else "attachment"
    ascii_nome = row["nome"].encode("ascii", "ignore").decode().replace('"', "") or "anexo"
    # CSP restrita, nosniff e no-store vêm do middleware de segurança (valem para toda a API)
    return Response(content=bytes(row["conteudo"]), media_type=row["mime"], headers={
        "Content-Disposition": f"{modo}; filename=\"{ascii_nome}\"; filename*=UTF-8''{quote(row['nome'])}",
    })


@router.delete("/{empresa_id}/anexos/{anexo_id}", status_code=204)
def remover_anexo(empresa_id: int, anexo_id: int, request: Request, ctx=Depends(permissions.ctx_admin), db: Connection = Depends(get_db)):
    sid = ctx.sindicato_id
    row = db.execute(text("SELECT a.interacao_id, a.nome, a.sha256 FROM interacao_anexos a "
                          "JOIN interacoes i ON i.id = a.interacao_id AND i.empresa_id = a.empresa_id "
                          "JOIN empresas e ON e.id = i.empresa_id AND e.sindicato_id = i.sindicato_id "
                          "WHERE a.id = :a AND a.empresa_id = :e AND e.sindicato_id = :sid"),
                     {"a": anexo_id, "e": empresa_id, "sid": sid}).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Anexo não encontrado.")
    db.execute(text("DELETE FROM interacao_anexos WHERE id = :a"), {"a": anexo_id})
    audit.record(db, request, "anexo_removido", user_id=ctx.user_id, username=ctx.username, entity_type="empresa",
                 entity_id=empresa_id, sindicato_id=sid, details={"interacao_id": row["interacao_id"], "anexo_id": anexo_id, "sha256": row["sha256"]})
    db.commit()
