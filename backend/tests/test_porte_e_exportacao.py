"""Filtro por porte (aba Empresas) e exportação em PDF da empresa pesquisada (aba Consultar)."""
import pytest
from sqlalchemy import text

from app.modules.receita import client as rc
from tests.test_receita import BRASILAPI, CNPJ, servidor, usar


@pytest.fixture(autouse=True)
def _sem_dns(monkeypatch):
    monkeypatch.setattr(rc, "validar_destino", lambda url: None)


def _porte(owner_engine, nome):
    with owner_engine.begin() as db:
        return db.execute(text("SELECT id FROM portes WHERE nome = :n"), {"n": nome}).scalar_one()


def test_filtra_por_porte_e_sem_porte(login, owner_engine):
    c, h = login()
    me, gr = _porte(owner_engine, "Microempresa"), _porte(owner_engine, "Grande")
    for nome, p in (("Micro A", me), ("Micro B", me), ("Grande C", gr), ("Sem D", None)):
        assert c.post("/api/empresas", json={"nome": nome, "porte_id": p}, headers=h).status_code == 201
    nomes = lambda qs: sorted(e["nome"] for e in c.get(f"/api/empresas?{qs}").json()["itens"])
    assert nomes(f"porte_id={me}") == ["Micro A", "Micro B"]
    assert nomes(f"porte_id={gr}") == ["Grande C"]
    assert nomes("sem_porte=true") == ["Sem D"]
    assert len(nomes("")) == 4
    assert c.get(f"/api/empresas?porte_id={me}").json()["itens"][0]["porte_nome"] == "Microempresa"


def test_pdf_da_busca_respeita_filtro_de_porte(login, owner_engine):
    c, h = login()
    c.post("/api/empresas", json={"nome": "Sem porte"}, headers=h)
    r = c.get("/api/relatorios/empresas.pdf?sem_porte=true&pdf_mapa=0")
    assert r.status_code == 200 and r.content.startswith(b"%PDF")


def test_exporta_consulta_com_receita_e_cadastro(login):
    usar(servidor({"brasilapi": {**BRASILAPI, "porte": "MICRO EMPRESA"}}))
    c, h = login()
    assert c.post("/api/empresas", json={"nome": "Empresa <Teste> & Cia", "cnpj": CNPJ}, headers=h).status_code == 201
    r = c.get(f"/api/relatorios/consulta.pdf?cnpj={CNPJ}")
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    assert f"consulta-{CNPJ}" in r.headers["content-disposition"]


def test_exporta_mesmo_sem_cadastro_e_sem_receita(login, owner_engine):
    usar(servidor({}))  # nenhum serviço responde
    c, _ = login(role="visualizador", username="vis")
    r = c.get("/api/relatorios/consulta.pdf?cnpj=11.222.333/0001-81")
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    with owner_engine.begin() as db:
        assert db.execute(text("SELECT count(*) FROM audit_log WHERE action = 'relatorio_pdf_consulta'")).scalar_one() == 1


@pytest.mark.parametrize("cnpj", ["123", "11222333000182", ""])
def test_exportar_cnpj_invalido(login, cnpj):
    c, _ = login()
    assert c.get(f"/api/relatorios/consulta.pdf?cnpj={cnpj}").status_code == 422


def test_exportar_exige_login(client):
    assert client.get(f"/api/relatorios/consulta.pdf?cnpj={CNPJ}").status_code == 401
