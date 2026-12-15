"""Isolamento por sindicato em dashboard, mapa, relatórios e exportações: o usuário do sindicato A (id 1) só recebe dados de A,
em JSON, XLSX e PDF (lidos como texto), e empresa de B por id direto responde 404."""
import io
import json

import pytest
from openpyxl import load_workbook
from pypdf import PdfReader
from sqlalchemy import text

from tests.conftest import ORIGIN, PASSWORD
from tests.test_filtro_financeiro import _cob, _empresa, d

def _cnpj(base: str) -> str:
    """Completa os dois dígitos verificadores (a rota de consulta valida o CNPJ)."""
    n = [int(c) for c in base]
    for pesos in ([5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2], [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]):
        r = sum(a * b for a, b in zip(n, pesos)) % 11
        n.append(0 if r < 2 else 11 - r)
    return "".join(map(str, n))


A_NOMES = ("Alfa Padaria", "Alfa Oficina")
B_NOMES = ("Beta Mercearia", "Beta Farmacia", "Beta Papelaria")
B_CNPJS = tuple(_cnpj(f"44555666{n:04d}") for n in (1, 2, 3))
CNPJ_A = _cnpj("112223330001")
LAT_B, LON_B = -8.5, -35.5  # longe de A: a busca por proximidade em B não pode achar nada de A, nem o inverso


def _geo(db, eid, cidade, lat, lon, rua):
    db.execute(text("UPDATE empresas SET cidade=:c, latitude=:la, longitude=:lo, geocode_status='localizado', rua=:r, numero='10', numero_base=10 WHERE id=:i"),
               {"c": cidade, "la": lat, "lo": lon, "r": rua, "i": eid})


def _interacao(db, sid, eid, uid, desc):
    db.execute(text("INSERT INTO interacoes (sindicato_id, empresa_id, usuario_id, tipo, descricao, data_interacao) VALUES (:s,:e,:u,'ligacao',:d,'2026-10-10 15:00:00.000')"),
               {"s": sid, "e": eid, "u": uid, "d": desc})


@pytest.fixture
def mundo(make_sindicato, make_user, owner_engine, client):
    sb = make_sindicato("Sindicato Beta")
    make_user("admin_a", "admin"); make_user("comum_a", "comum"); make_user("admin_b", "admin", sindicato_id=sb)
    with owner_engine.begin() as db:
        ua = db.execute(text("SELECT id FROM users WHERE username='admin_a'")).scalar_one()
        ub = db.execute(text("SELECT id FROM users WHERE username='admin_b'")).scalar_one()
        ids = {"a": [], "b": []}
        for n, nome in enumerate(A_NOMES):
            e = _empresa(db, nome, cnpj=CNPJ_A if n == 0 else "11222333000262", sid=1)
            _geo(db, e, "Cidade Alfa", -7.94 - n * 0.001, -34.87, "Rua Alfa")
            _interacao(db, 1, e, ua, f"contato alfa {n}")
            ids["a"].append(e)
        _cob(db, ids["a"][0], "OVERDUE", d(-5), valor=12300, sid=1)
        for n, (nome, cnpj) in enumerate(zip(B_NOMES, B_CNPJS)):
            e = _empresa(db, nome, cnpj=cnpj, sid=sb)
            _geo(db, e, "Cidade Beta", LAT_B - n * 0.001, LON_B, "Rua Beta")
            _interacao(db, sb, e, ub, f"contato beta {n}")
            ids["b"].append(e)
            _cob(db, e, "OVERDUE", d(-5), valor=98700, sid=sb)
    ids["sb"] = sb
    return ids


def _entrar(client, user):
    r = client.post("/api/auth/login", json={"username": user, "password": PASSWORD}, headers=ORIGIN)
    assert r.status_code == 200, r.text
    return {**ORIGIN, "X-CSRF-Token": r.json()["csrf_token"]}


@pytest.fixture
def a(client, mundo):
    _entrar(client, "admin_a")
    return client


def _pdf(r):
    assert r.status_code == 200, r.text
    assert r.content[:5] == b"%PDF-"
    return "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(r.content)).pages)


def _sem_b(txt: str):
    for x in (*B_NOMES, *B_CNPJS, "Cidade Beta", "Beta", "987,00", "contato beta"):
        assert x not in txt, x
    fmt = [f"{c[:2]}.{c[2:5]}.{c[5:8]}/{c[8:12]}-{c[12:]}" for c in B_CNPJS]
    assert not any(f in txt for f in fmt)


def _xlsx_texto(r):
    assert r.status_code == 200, r.text
    wb = load_workbook(io.BytesIO(r.content))
    return "\n".join(str(c.value) for ws in wb for row in ws.iter_rows() for c in row if c.value is not None)


def test_dashboard_so_do_sindicato(a, mundo):
    j = a.get("/api/dashboard").json()
    assert j["total"] == 2 and j["com_localizacao"] == 2 and j["interacoes_30_dias"] >= 0
    assert [x["nome"] for x in j["por_cidade"]] == ["Cidade Alfa"] and j["por_cidade"][0]["total"] == 2
    assert sum(x["total"] for x in j["por_situacao"]) == 2 and sum(x["total"] for x in j["por_porte"]) == 2 and sum(x["total"] for x in j["por_tipo"]) == 2
    assert {x["nome"] for x in j["empresas_recentes"]} == set(A_NOMES)
    assert {x["empresa"] for x in j["interacoes_recentes"]} == set(A_NOMES)
    _sem_b(json.dumps(j, ensure_ascii=False))


def test_dashboard_de_b_conta_so_b(client, mundo):
    _entrar(client, "admin_b")
    j = client.get("/api/dashboard").json()
    assert j["total"] == 3 and [x["nome"] for x in j["por_cidade"]] == ["Cidade Beta"]
    assert {x["nome"] for x in j["empresas_recentes"]} == set(B_NOMES)


def test_dashboard_categorias_so_do_sindicato(a, mundo, owner_engine):
    with owner_engine.begin() as db:
        ca = db.execute(text("INSERT INTO categorias (sindicato_id, nome) VALUES (1, 'Grupo Alfa') RETURNING id")).scalar_one()
        cb = db.execute(text("INSERT INTO categorias (sindicato_id, nome) VALUES (:s, 'Grupo Beta') RETURNING id"), {"s": mundo["sb"]}).scalar_one()
        db.execute(text("INSERT INTO empresa_categorias VALUES (:e,:c)"), {"e": mundo["a"][0], "c": ca})
        for e in mundo["b"]:
            db.execute(text("INSERT INTO empresa_categorias VALUES (:e,:c)"), {"e": e, "c": cb})
    j = a.get("/api/dashboard").json()
    assert [(x["nome"], x["total"]) for x in j["por_categoria"]] == [("Grupo Alfa", 1)]


def test_mapa_so_do_sindicato(a, mundo):
    r = a.get("/api/mapa/empresas").json()
    assert r["total"] == 2 and {m["id"] for m in r["marcadores"]} == set(mundo["a"])
    assert a.get("/api/mapa/empresas", params={"cidade": "Cidade Beta"}).json()["total"] == 0
    assert a.get("/api/mapa/empresas", params={"q": "Beta"}).json()["total"] == 0
    assert a.get("/api/mapa/empresas", params={"q": B_CNPJS[0]}).json()["total"] == 0
    # bbox em volta de B: nada
    assert a.get("/api/mapa/empresas", params={"sul": -9, "oeste": -36, "norte": -8, "leste": -35}).json()["marcadores"] == []
    # situação (id) de outro sindicato como filtro não revela nada
    with_sit = a.get("/api/mapa/empresas", params={"situacao_id": 999999}).json()
    assert with_sit["total"] == 0


def test_mapa_detalhe_e_proximas(a, mundo):
    assert a.get(f"/api/mapa/empresas/{mundo['a'][0]}").status_code == 200
    for eid in mundo["b"]:
        assert a.get(f"/api/mapa/empresas/{eid}").status_code == 404
    assert a.get("/api/mapa/proximas", params={"lat": LAT_B, "lon": LON_B, "raio_m": 20000}).json()["itens"] == []
    perto = a.get("/api/mapa/proximas", params={"lat": -7.94, "lon": -34.87, "raio_m": 5000}).json()["itens"]
    assert {i["id"] for i in perto} == set(mundo["a"])


def test_relatorio_pdf_empresas(a, mundo):
    t = _pdf(a.get("/api/relatorios/empresas.pdf"))
    assert "Alfa Padaria" in t and "Sindicato Teste" in t
    _sem_b(t)
    r = a.get("/api/relatorios/empresas.pdf", params={"q": "Beta"})
    assert r.status_code == 404
    r = a.get("/api/relatorios/empresas.pdf", params={"cidade": "Cidade Beta"})
    assert r.status_code == 404


def test_relatorio_atividades(a, mundo):
    p = {"inicio": "2026-10-01", "fim": "2026-10-31"}
    j = a.get("/api/relatorios/atividades", params=p).json()
    assert j["resumo"]["total"] == 2 and j["resumo"]["empresas"] == 2
    assert {i["nome"] for i in j["itens"]} == set(A_NOMES)
    _sem_b(json.dumps(j, ensure_ascii=False))
    assert {u["username"] for u in a.get("/api/relatorios/usuarios").json()} == {"admin_a"}
    t = _pdf(a.get("/api/relatorios/atividades.pdf", params=p))
    assert "contato alfa" in t and "Sindicato Teste" in t
    _sem_b(t)
    # filtro por usuário de B: vazio, e o nome dele não vira critério do PDF
    with_ub = a.get("/api/relatorios/atividades", params={**p, "usuario_id": 99999}).json()
    assert with_ub["itens"] == []


def test_relatorio_consulta_pdf_cnpj_de_b_nao_acha_cadastro(a, mundo):
    t = _pdf(a.get("/api/relatorios/consulta.pdf", params={"cnpj": B_CNPJS[0]}))
    # o CNPJ digitado pode aparecer; o cadastro de B (nome, cidade, cobranças) não
    for x in (*B_NOMES, "Cidade Beta", "987,00", "contato beta"):
        assert x not in t


def test_lista_xlsx_e_pdf(a, mundo):
    x = _xlsx_texto(a.get("/api/exportar/empresas.xlsx"))
    assert "Alfa Padaria" in x and "Sindicato Teste" in x and "123,00" not in x
    _sem_b(x)
    t = _pdf(a.get("/api/exportar/empresas.pdf"))
    assert "Alfa Padaria" in t and "Sindicato Teste" in t and "R$ 123,00" in t
    _sem_b(t)
    for rota in ("empresas.xlsx", "empresas.pdf"):
        assert a.get(f"/api/exportar/{rota}", params={"q": "Beta"}).status_code == 404
        assert a.get(f"/api/exportar/{rota}", params={"financeiro": "em_debito", "cidade": "Cidade Beta"}).status_code == 404


def test_xlsx_so_a_com_financeiro_em_debito(a, mundo):
    x = _xlsx_texto(a.get("/api/exportar/empresas.xlsx", params={"financeiro": "em_debito"}))
    assert "Alfa Padaria" in x and "Alfa Oficina" not in x
    _sem_b(x)


def test_resumo_pdf_proprio_ok_e_de_b_404(a, mundo):
    t = _pdf(a.get(f"/api/exportar/empresas/{mundo['a'][0]}/resumo.pdf"))
    assert "Alfa Padaria" in t and "R$ 123,00" in t and "Sindicato Teste" in t
    _sem_b(t)
    for eid in mundo["b"]:
        assert a.get(f"/api/exportar/empresas/{eid}/resumo.pdf").status_code == 404
    assert a.get("/api/exportar/empresas/99999999/resumo.pdf").status_code == 404


def test_comum_exporta_mas_nao_altera(client, mundo):
    h = _entrar(client, "comum_a")
    assert client.get("/api/exportar/empresas.xlsx").status_code == 200
    assert client.get("/api/relatorios/empresas.pdf").status_code == 200
    assert client.get("/api/dashboard").status_code == 200
    r = client.post("/api/empresas", json={"nome": "Nova"}, headers=h)
    assert r.status_code == 403
    r = client.delete(f"/api/empresas/{mundo['a'][0]}", headers=h)
    assert r.status_code == 403


def test_auditoria_das_exportacoes_leva_o_sindicato(a, mundo, owner_engine):
    a.get("/api/exportar/empresas.xlsx")
    a.get("/api/exportar/empresas.pdf")
    a.get(f"/api/exportar/empresas/{mundo['a'][0]}/resumo.pdf")
    a.get("/api/relatorios/empresas.pdf")
    a.get("/api/relatorios/atividades.pdf", params={"inicio": "2026-10-01", "fim": "2026-10-31"})
    with owner_engine.connect() as db:
        rows = db.execute(text("SELECT action, sindicato_id FROM audit_log WHERE action LIKE 'exportacao%' OR action LIKE 'relatorio%'")).all()
    assert len(rows) == 5 and {r[1] for r in rows} == {1}


def test_superadmin_sem_sindicato_409_e_troca_muda_o_resultado(client, mundo, make_user):
    make_user("super", "superadmin")
    _entrar(client, "super")
    for rota in ("/api/dashboard", "/api/mapa/empresas", "/api/exportar/empresas.xlsx", "/api/relatorios/empresas.pdf"):
        assert client.get(rota).status_code == 409, rota
    r = client.post("/api/auth/login", json={"username": "super", "password": PASSWORD}, headers=ORIGIN)
    h = {**ORIGIN, "X-CSRF-Token": r.json()["csrf_token"]}
    assert client.post("/api/sessao/sindicato", json={"sindicato_id": mundo["sb"]}, headers=h).status_code == 200
    assert client.get("/api/dashboard").json()["total"] == 3
    assert client.get(f"/api/exportar/empresas/{mundo['a'][0]}/resumo.pdf").status_code == 404
    t = _pdf(client.get("/api/exportar/empresas/%d/resumo.pdf" % mundo["b"][0]))
    assert "Beta Mercearia" in t and "Sindicato Beta" in t and "Alfa" not in t
