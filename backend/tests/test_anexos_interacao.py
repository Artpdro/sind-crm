"""Anexos (foto/arquivo) nas interações, ex.: comprovar uma visita. Sempre opcionais."""
import io
import zipfile

from sqlalchemy import text

JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 200
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100
PDF = b"%PDF-1.4\n%fake\n"
HEIC = b"\x00\x00\x00\x18ftypheic" + b"\x00" * 50


def _docx() -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("[Content_Types].xml", "<x/>")
        z.writestr("word/document.xml", "<x/>")
    return b.getvalue()


def _zip_qualquer() -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("virus.exe", "MZ")
    return b.getvalue()


def _empresa_com_visita(c, h):
    eid = c.post("/api/empresas", json={"nome": "Padaria Teste"}, headers=h).json()["id"]
    r = c.post(f"/api/empresas/{eid}/interacoes", json={"tipo": "visita", "descricao": "Visitei a loja"}, headers=h)
    assert r.status_code == 201, r.text
    return eid, r.json()["id"]


def _enviar(c, h, eid, iid, nome, data, mime="application/octet-stream"):
    return c.post(f"/api/empresas/{eid}/interacoes/{iid}/anexos", files={"arquivo": (nome, data, mime)}, headers=h)


def test_interacao_continua_sem_anexo_obrigatorio(login):
    c, h = login()
    eid, iid = _empresa_com_visita(c, h)
    itens = c.get(f"/api/empresas/{eid}/interacoes").json()["itens"]
    assert itens[0]["id"] == iid and itens[0]["anexos"] == []


def test_envia_foto_lista_e_abre(login):
    c, h = login()
    eid, iid = _empresa_com_visita(c, h)
    r = _enviar(c, h, eid, iid, "fachada.jpg", JPG, "image/jpeg")
    assert r.status_code == 201, r.text
    a = r.json()
    assert a["mime"] == "image/jpeg" and a["imagem"] is True and a["tamanho"] == len(JPG)
    anexos = c.get(f"/api/empresas/{eid}/interacoes").json()["itens"][0]["anexos"]
    assert [x["nome"] for x in anexos] == ["fachada.jpg"] and anexos[0]["usuario"] == "ana"
    g = c.get(f"/api/empresas/{eid}/anexos/{a['id']}")
    assert g.status_code == 200 and g.content == JPG
    assert g.headers["content-type"] == "image/jpeg" and g.headers["content-disposition"].startswith("inline")
    assert g.headers["x-content-type-options"] == "nosniff" and "no-store" in g.headers["cache-control"]
    assert c.get(f"/api/empresas/{eid}/anexos/{a['id']}?baixar=1").headers["content-disposition"].startswith("attachment")


def test_tipos_aceitos_pelo_conteudo(login):
    c, h = login()
    eid, iid = _empresa_com_visita(c, h)
    for nome, data, mime in (("a.png", PNG, "image/png"), ("rel.pdf", PDF, "application/pdf"), ("iphone.HEIC", HEIC, "image/heic"),
                             ("ata.docx", _docx(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")):
        r = _enviar(c, h, eid, iid, nome, data)
        assert r.status_code == 201, (nome, r.text)
        assert r.json()["mime"] == mime
    pdf = [x for x in c.get(f"/api/empresas/{eid}/interacoes").json()["itens"][0]["anexos"] if x["mime"] == "application/pdf"][0]
    assert c.get(f"/api/empresas/{eid}/anexos/{pdf['id']}").headers["content-disposition"].startswith("attachment")  # só imagem abre na tela


def test_recusa_tipo_falso_html_svg_e_zip(login, owner_engine):
    c, h = login()
    eid, iid = _empresa_com_visita(c, h)
    for nome, data in (("foto.jpg", b"<html><script>alert(1)</script>"), ("x.svg", b"<svg onload=alert(1)>"),
                       ("x.exe", b"MZ\x90\x00"), ("pacote.docx", _zip_qualquer())):
        r = _enviar(c, h, eid, iid, nome, data, "image/jpeg")
        assert r.status_code == 422, nome
        assert "Tipo de arquivo não aceito" in r.json()["detail"]
    with owner_engine.begin() as db:
        assert db.execute(text("SELECT count(*) FROM interacao_anexos")).scalar_one() == 0
        assert db.execute(text("SELECT count(*) FROM audit_log WHERE action = 'anexo_recusado'")).scalar_one() == 4


def test_extensao_corrigida_e_nome_sem_caminho(login):
    c, h = login()
    eid, iid = _empresa_com_visita(c, h)
    r = _enviar(c, h, eid, iid, "..\\..\\pasta/foto.pdf", JPG)
    assert r.status_code == 201
    assert r.json()["nome"] == "foto.jpg"


def test_arquivo_vazio_e_grande_demais(login, monkeypatch):
    from app.config import get_settings
    c, h = login()
    eid, iid = _empresa_com_visita(c, h)
    assert _enviar(c, h, eid, iid, "v.jpg", b"").status_code == 422
    monkeypatch.setattr(get_settings(), "max_anexo_bytes", 1000)
    r = _enviar(c, h, eid, iid, "g.jpg", JPG + b"\x00" * 2000)
    assert r.status_code == 413


def test_interacao_de_outra_empresa_ou_inexistente(login):
    c, h = login()
    eid, iid = _empresa_com_visita(c, h)
    outra = c.post("/api/empresas", json={"nome": "Outra"}, headers=h).json()["id"]
    assert _enviar(c, h, outra, iid, "a.jpg", JPG).status_code == 404
    assert _enviar(c, h, eid, 999999, "a.jpg", JPG).status_code == 404
    aid = _enviar(c, h, eid, iid, "a.jpg", JPG).json()["id"]
    assert c.get(f"/api/empresas/{outra}/anexos/{aid}").status_code == 404


def test_permissoes(login, client):
    c, h = login("chefe", role="admin")
    eid, iid = _empresa_com_visita(c, h)
    aid = _enviar(c, h, eid, iid, "a.jpg", JPG).json()["id"]
    c, h = login("vera", role="visualizador")
    assert _enviar(c, h, eid, iid, "b.jpg", JPG).status_code == 403
    assert c.get(f"/api/empresas/{eid}/anexos/{aid}").status_code == 200  # visualizador vê
    assert c.delete(f"/api/empresas/{eid}/anexos/{aid}", headers=h).status_code == 403
    c, h = login("ana", role="operador")
    assert c.delete(f"/api/empresas/{eid}/anexos/{aid}", headers=h).status_code == 403  # só admin remove
    client.cookies.clear()
    assert client.get(f"/api/empresas/{eid}/anexos/{aid}").status_code == 401


def test_admin_remove_com_auditoria(login, owner_engine):
    c, h = login("chefe", role="admin")
    eid, iid = _empresa_com_visita(c, h)
    aid = _enviar(c, h, eid, iid, "a.jpg", JPG).json()["id"]
    assert c.delete(f"/api/empresas/{eid}/anexos/{aid}", headers=h).status_code == 204
    assert c.get(f"/api/empresas/{eid}/anexos/{aid}").status_code == 404
    with owner_engine.begin() as db:
        acoes = db.execute(text("SELECT action FROM audit_log WHERE action LIKE 'anexo_%' ORDER BY id")).scalars().all()
    assert acoes == ["anexo_adicionado", "anexo_removido"]


def test_sem_csrf_recusado(login):
    c, h = login()
    eid, iid = _empresa_com_visita(c, h)
    sem = {k: v for k, v in h.items() if k != "X-CSRF-Token"}
    assert _enviar(c, sem, eid, iid, "a.jpg", JPG).status_code == 403


def test_limite_por_interacao(login, monkeypatch):
    from app.modules.anexos import router as r
    monkeypatch.setattr(r, "MAX_POR_INTERACAO", 2)
    c, h = login()
    eid, iid = _empresa_com_visita(c, h)
    assert _enviar(c, h, eid, iid, "1.jpg", JPG).status_code == 201
    assert _enviar(c, h, eid, iid, "2.jpg", JPG).status_code == 201
    assert _enviar(c, h, eid, iid, "3.jpg", JPG).status_code == 422
