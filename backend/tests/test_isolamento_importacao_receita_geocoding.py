"""Isolamento entre sindicatos em importação, Receita e geocodificação (A = sindicato 1, B = outro)."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.modules.geocoding import service as svc
from app.modules.geocoding.auto import Automatico
from app.modules.receita import client as rc
from app.modules.receita.auto import VerificacaoAutomatica
from tests.conftest import ORIGIN, PASSWORD
from tests.test_geocoding import FakeGeo, emp, item
from tests.test_importacao import C1, C2, L, confirmar, fmt, previa
from tests.test_receita_automatica import Falsa


def _sessao(make_user, username, role, sindicato_id):
    from app.main import app
    make_user(username, role, sindicato_id=sindicato_id)
    c = TestClient(app, base_url="http://localhost:5173", raise_server_exceptions=False)
    r = c.post("/api/auth/login", json={"username": username, "password": PASSWORD}, headers=ORIGIN)
    assert r.status_code == 200, r.text
    return c, {**ORIGIN, "X-CSRF-Token": r.json()["csrf_token"]}


@pytest.fixture
def mundo(make_user, make_sindicato):
    b_id = make_sindicato("Sindicato B")
    a, ha = _sessao(make_user, "adm_a", "admin", 1)
    b, hb = _sessao(make_user, "adm_b", "admin", b_id)
    yield {"a": a, "ha": ha, "b": b, "hb": hb, "bid": b_id}
    a.close()
    b.close()
    rc._instancia = None


LINHAS = [L(nome="EMPRESA UM", cnpj=fmt(C1)), L(nome="EMPRESA DOIS", cnpj=fmt(C2), rua="Rua Outra")]


def _por_sind(owner_engine, sid):
    with owner_engine.begin() as db:
        return [dict(r) for r in db.execute(text("SELECT * FROM empresas WHERE sindicato_id=:s ORDER BY id"), {"s": sid}).mappings()]


# ───────── importação ─────────
def test_mesma_planilha_nos_dois_sindicatos_sem_conflito_nem_vazamento(mundo, owner_engine):
    m = mundo
    ia = previa(m["a"], m["ha"], LINHAS)
    assert ia["resumo"]["novas"] == 2
    assert confirmar(m["a"], m["ha"], ia).status_code == 200
    # B importa os MESMOS CNPJs: para B são todos novos (nada de "atualizar"/"sem_alteracao" por causa de A)
    ib = previa(m["b"], m["hb"], LINHAS)
    assert ib["resumo"]["novas"] == 2 and ib["resumo"]["para_atualizar"] == 0 and ib["resumo"]["sem_alteracao"] == 0
    r = confirmar(m["b"], m["hb"], ib)
    assert r.status_code == 200 and r.json()["resultado"]["criadas"] == 2
    ea, eb = _por_sind(owner_engine, 1), _por_sind(owner_engine, m["bid"])
    assert len(ea) == len(eb) == 2 and not {e["id"] for e in ea} & {e["id"] for e in eb}
    assert {e["importacao_id"] for e in ea} == {ia["id"]} and {e["importacao_id"] for e in eb} == {ib["id"]}
    with owner_engine.begin() as db:
        assert dict(db.execute(text("SELECT id, sindicato_id FROM importacoes")).all()) == {ia["id"]: 1, ib["id"]: m["bid"]}


def test_historico_detalhe_linhas_confirmar_e_cancelar_de_outro_sindicato_da_404(mundo):
    m = mundo
    ia = previa(m["a"], m["ha"], LINHAS)
    ib = previa(m["b"], m["hb"], LINHAS)
    assert [i["id"] for i in m["a"].get("/api/importacoes").json()] == [ia["id"]]
    assert [i["id"] for i in m["b"].get("/api/importacoes").json()] == [ib["id"]]
    b, hb = m["b"], m["hb"]
    assert b.get(f"/api/importacoes/{ia['id']}").status_code == 404
    assert b.get(f"/api/importacoes/{ia['id']}/linhas").status_code == 404
    assert confirmar(b, hb, ia).status_code == 404
    assert b.post(f"/api/importacoes/{ia['id']}/cancelar", headers=hb).status_code == 404
    # a prévia de A continua intacta e confirmável por A
    assert m["a"].get(f"/api/importacoes/{ia['id']}").json()["status"] == "previa"
    assert confirmar(m["a"], m["ha"], ia).status_code == 200


def test_importacao_cria_grupos_e_usa_portes_do_proprio_sindicato(mundo, owner_engine):
    from tests.test_importacao import CHAVES, HEAD
    m = mundo
    cab = HEAD + ["Grupo", "Porte"]
    linha = L() + ["Comércio", "ME"]
    ia = previa(m["a"], m["ha"], [linha], headers=cab)
    assert confirmar(m["a"], m["ha"], ia).status_code == 200
    ib = previa(m["b"], m["hb"], [linha], headers=cab)
    assert confirmar(m["b"], m["hb"], ib).status_code == 200
    with owner_engine.begin() as db:
        assert db.execute(text("SELECT sindicato_id FROM categorias WHERE nome='Comércio' ORDER BY sindicato_id")).scalars().all() == [1, m["bid"]]
        r = db.execute(text("SELECT e.sindicato_id, p.sindicato_id, c.sindicato_id FROM empresas e JOIN portes p ON p.id=e.porte_id "
                            "JOIN empresa_categorias ec ON ec.empresa_id=e.id JOIN categorias c ON c.id=ec.categoria_id ORDER BY e.id")).all()
        assert r == [(1, 1, 1), (m["bid"], m["bid"], m["bid"])]
    assert CHAVES  # (importado só para manter o cabeçalho alinhado)


def test_atualizar_em_um_sindicato_nao_toca_o_outro(mundo, owner_engine):
    m = mundo
    for c, h in ((m["a"], m["ha"]), (m["b"], m["hb"])):
        assert confirmar(c, h, previa(c, h, LINHAS)).status_code == 200
    ia = previa(m["a"], m["ha"], [L(nome="EMPRESA UM", cnpj=fmt(C1), rua="Rua Nova do A")])
    assert ia["resumo"]["para_atualizar"] == 1
    assert confirmar(m["a"], m["ha"], ia, "atualizar").status_code == 200
    assert {e["rua"] for e in _por_sind(owner_engine, m["bid"])} == {"Rua Marcondes", "Rua Outra"}
    assert "Rua Nova do A" in {e["rua"] for e in _por_sind(owner_engine, 1)}


# ───────── Receita ─────────
def _duas_empresas(owner_engine, bid):
    with owner_engine.begin() as db:
        ids = []
        for sid, nome in ((1, "A"), (bid, "B")):
            ids.append(db.execute(text("INSERT INTO empresas (sindicato_id, nome, cnpj, receita_status) VALUES (:s, :n, :c, 'pendente') RETURNING id"),
                                  {"s": sid, "n": nome, "c": C1}).scalar_one())
    return ids


def test_receita_rotas_escopadas(mundo, owner_engine):
    m = mundo
    ea, eb = _duas_empresas(owner_engine, m["bid"])
    rc._instancia = Falsa({}, padrao=("ATIVA", "DEMAIS"))
    assert m["a"].post(f"/api/receita/empresas/{eb}/verificar", headers=m["ha"]).status_code == 404
    assert m["b"].post(f"/api/receita/empresas/{ea}/verificar", headers=m["hb"]).status_code == 404
    assert m["a"].post(f"/api/receita/empresas/{ea}/verificar", headers=m["ha"]).status_code == 200
    with owner_engine.begin() as db:
        st = dict(db.execute(text("SELECT id, receita_status FROM empresas")).all())
    assert st == {ea: "ok", eb: "pendente"}
    # resumo só do próprio sindicato
    assert m["a"].get("/api/receita/resumo").json()["status"] == {"ok": 1}
    assert m["b"].get("/api/receita/resumo").json()["status"] == {"pendente": 1}


def test_receita_consulta_por_cnpj_so_grava_na_empresa_do_proprio_sindicato(mundo, owner_engine):
    m = mundo
    ea, eb = _duas_empresas(owner_engine, m["bid"])
    rc._instancia = Falsa({}, padrao=("ATIVA", "DEMAIS"))
    assert m["b"].get(f"/api/receita/cnpj/{C1}").status_code == 200
    with owner_engine.begin() as db:
        st = dict(db.execute(text("SELECT id, receita_status FROM empresas")).all())
    assert st == {ea: "pendente", eb: "ok"}


def test_receita_automatica_varre_os_dois_sindicatos_sem_misturar(mundo, owner_engine):
    m = mundo
    ea, eb = _duas_empresas(owner_engine, m["bid"])
    with owner_engine.begin() as db:  # portes diferentes por sindicato: o porte gravado tem de ser o do sindicato da linha
        db.execute(text("UPDATE empresas SET receita_status='pendente'"))
    a = VerificacaoAutomatica()
    a._consulta = Falsa({}, padrao=("ATIVA", "MICRO EMPRESA"))
    assert a.rodada(esperar=lambda s: None) == 2
    with owner_engine.begin() as db:
        r = db.execute(text("SELECT e.sindicato_id, e.receita_status, p.sindicato_id, p.nome FROM empresas e JOIN portes p ON p.id=e.porte_id ORDER BY e.id")).all()
    assert r == [(1, "ok", 1, "ME"), (m["bid"], "ok", m["bid"], "ME")]


# ───────── geocodificação ─────────
def _geo_empresas(owner_engine, bid):
    with owner_engine.begin() as db:
        return emp(db, "A"), emp(db, "B", sindicato_id=bid)


def test_geocodificacao_resumo_diagnostico_e_filas_so_do_proprio_sindicato(mundo, owner_engine):
    m = mundo
    ea, eb = _geo_empresas(owner_engine, m["bid"])
    with owner_engine.begin() as db:
        emp(db, "B2", sindicato_id=m["bid"], geocode_status="nao_encontrado", geocode_erro="x")
    ra, rb = m["a"].get("/api/geocodificacao/resumo").json(), m["b"].get("/api/geocodificacao/resumo").json()
    assert (ra["total"], ra["pendente"], ra["nao_encontrado"]) == (1, 1, 0)
    assert (rb["total"], rb["pendente"], rb["nao_encontrado"]) == (2, 1, 1)
    assert m["a"].get("/api/geocodificacao/diagnostico").json()["motivos"] == []
    assert len(m["b"].get("/api/geocodificacao/diagnostico").json()["motivos"]) == 1


def test_geocodificacao_rotas_por_id_de_outro_sindicato_da_404(mundo, owner_engine):
    m = mundo
    ea, eb = _geo_empresas(owner_engine, m["bid"])
    corpo = {"latitude": -8.0, "longitude": -34.9}
    assert m["a"].put(f"/api/empresas/{eb}/localizacao", json=corpo, headers=m["ha"]).status_code == 404
    assert m["a"].post(f"/api/empresas/{eb}/geocodificar", headers=m["ha"]).status_code == 404
    with owner_engine.begin() as db:
        assert db.execute(text("SELECT latitude FROM empresas WHERE id=:i"), {"i": eb}).scalar() is None
    assert m["b"].put(f"/api/empresas/{eb}/localizacao", json=corpo, headers=m["hb"]).status_code == 200


def test_lote_e_reprocessar_manuais_so_mexem_no_proprio_sindicato(mundo, owner_engine, monkeypatch):
    m = mundo
    ea, eb = _geo_empresas(owner_engine, m["bid"])
    monkeypatch.setattr(svc, "criar_geocoder", lambda: FakeGeo())
    r = m["a"].post("/api/geocodificacao/lote", json={"limite": 10}, headers=m["ha"]).json()
    assert r["localizado"] == 1
    with owner_engine.begin() as db:
        st = dict(db.execute(text("SELECT id, geocode_status FROM empresas")).all())
    assert st == {ea: "localizado", eb: "pendente"}
    with owner_engine.begin() as db:
        db.execute(text("UPDATE empresas SET geocode_status='nao_encontrado'"))
    assert m["a"].post("/api/geocodificacao/reprocessar", json={"escopo": "nao_encontradas"}, headers=m["ha"]).json()["empresas_na_fila"] == 1
    with owner_engine.begin() as db:
        st = dict(db.execute(text("SELECT id, geocode_status FROM empresas")).all())
    assert st == {ea: "pendente", eb: "nao_encontrado"}


def test_geocodificacao_automatica_processa_os_dois_sindicatos_sem_cruzar(mundo, owner_engine):
    m = mundo
    with owner_engine.begin() as db:
        ea = emp(db, "A", rua="Rua do A")
        eb = emp(db, "B", sindicato_id=m["bid"], rua="Rua do B")
    # o serviço responde coordenadas diferentes conforme a rua pedida: cada linha tem de receber a SUA
    def resp(c):
        rua = c.get("street", c.get("q", ""))
        return [item(lat=-7.0, lon=-35.0)] if "Rua do A" in rua else [item(lat=-8.5, lon=-36.5)]
    a = Automatico()
    a._geo = FakeGeo(resp)
    a.rodada()
    with owner_engine.begin() as db:
        r = {i: (s, la, lo) for i, s, la, lo in db.execute(text("SELECT id, sindicato_id, latitude, longitude FROM empresas"))}
    assert r[ea] == (1, -7.0, -35.0) and r[eb] == (m["bid"], -8.5, -36.5)
