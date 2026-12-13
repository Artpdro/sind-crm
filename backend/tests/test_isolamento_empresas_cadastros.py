"""Isolamento entre sindicatos: empresas, interações, anexos, grupos, cadastros e campos personalizados.
Usuário do sindicato A (id 1) nunca lê nem altera dado do sindicato B, e o que não é do seu sindicato responde 404."""
import pytest
from fastapi.testclient import TestClient

from tests.conftest import ORIGIN, PASSWORD

JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 200
CNPJ = "11222333000181"


def _sessao(make_user, username, role, sindicato_id):
    from app.main import app
    make_user(username, role, sindicato_id=sindicato_id)
    c = TestClient(app, base_url="http://localhost:5173", raise_server_exceptions=False)
    r = c.post("/api/auth/login", json={"username": username, "password": PASSWORD}, headers=ORIGIN)
    assert r.status_code == 200, r.text
    return c, {**ORIGIN, "X-CSRF-Token": r.json()["csrf_token"]}


@pytest.fixture
def mundo(make_user, make_sindicato):
    """A = sindicato 1, B = outro. Um admin em cada e um 'comum' em A. Cada um cria uma empresa com o MESMO CNPJ."""
    b_id = make_sindicato("Sindicato B")
    a, ha = _sessao(make_user, "adm_a", "admin", 1)
    b, hb = _sessao(make_user, "adm_b", "admin", b_id)
    ea = a.post("/api/empresas", json={"nome": "Padaria Alfa", "cnpj": CNPJ, "cidade": "Garanhuns"}, headers=ha)
    eb = b.post("/api/empresas", json={"nome": "Padaria Beta", "cnpj": CNPJ, "cidade": "Garanhuns"}, headers=hb)
    assert ea.status_code == 201 and eb.status_code == 201, (ea.text, eb.text)
    yield {"a": a, "ha": ha, "b": b, "hb": hb, "ea": ea.json()["id"], "eb": eb.json()["id"], "bid": b_id}
    a.close()
    b.close()


def test_mesmo_cnpj_em_dois_sindicatos_e_cada_um_ve_so_o_seu(mundo):
    m = mundo
    assert m["ea"] != m["eb"]
    assert [e["nome"] for e in m["a"].get("/api/empresas").json()["itens"]] == ["Padaria Alfa"]
    assert [e["nome"] for e in m["b"].get("/api/empresas").json()["itens"]] == ["Padaria Beta"]
    # duplicado DENTRO do mesmo sindicato continua 409
    r = m["a"].post("/api/empresas", json={"nome": "Outra", "cnpj": CNPJ}, headers=m["ha"])
    assert r.status_code == 409 and r.json()["empresa_id"] == m["ea"]
    # consulta por CNPJ devolve a empresa do próprio sindicato
    assert m["a"].get(f"/api/empresas/cnpj/{CNPJ}").json()["empresa"]["id"] == m["ea"]
    assert m["b"].get(f"/api/empresas/cnpj/{CNPJ}").json()["empresa"]["id"] == m["eb"]


def test_id_direto_de_outro_sindicato_da_404(mundo):
    m = mundo
    a, ha, eb = m["a"], m["ha"], m["eb"]
    assert a.get(f"/api/empresas/{eb}").status_code == 404
    assert a.patch(f"/api/empresas/{eb}", json={"version": 1, "nome": "Invadida"}, headers=ha).status_code == 404
    assert a.post(f"/api/empresas/{eb}/revisado", headers=ha).status_code == 404
    assert a.delete(f"/api/empresas/{eb}", headers=ha).status_code == 404
    assert a.get(f"/api/empresas/{eb}/interacoes").status_code == 404
    assert a.post(f"/api/empresas/{eb}/interacoes", json={"tipo": "visita", "descricao": "x"}, headers=ha).status_code == 404
    # nada mudou em B
    e = m["b"].get(f"/api/empresas/{eb}").json()
    assert e["nome"] == "Padaria Beta" and e["version"] == 1


def test_busca_filtro_e_paginacao_nao_vazam(mundo):
    m = mundo
    for i in range(3):
        m["b"].post("/api/empresas", json={"nome": f"Beta Extra {i}", "cidade": "Recife"}, headers=m["hb"])
    a = m["a"]
    assert a.get("/api/empresas?q=Beta").json()["total"] == 0
    assert a.get(f"/api/empresas?q={CNPJ}").json()["total"] == 1  # só o próprio
    assert a.get("/api/empresas?cidade=Recife").json()["total"] == 0
    assert a.get("/api/empresas?page=1&page_size=100").json()["total"] == 1
    assert a.get("/api/empresas?page=2&page_size=1").json()["itens"] == []
    assert m["b"].get("/api/empresas?page_size=100").json()["total"] == 4
    # filtro por id de situação/porte/grupo de B em A: nada (e nenhum erro)
    sit_b = m["b"].get("/api/cadastros/situacoes").json()[0]["id"]
    assert a.get(f"/api/empresas?situacao_id={sit_b}").json()["total"] == 0


def test_referencias_de_outro_sindicato_sao_422(mundo):
    m = mundo
    a, ha = m["a"], m["ha"]
    sit_b = m["b"].get("/api/cadastros/situacoes").json()[0]["id"]
    porte_b = m["b"].get("/api/cadastros/portes").json()[0]["id"]
    tipo = m["b"].get("/api/cadastros/tipos-empresa").json()
    grupo_b = m["b"].post("/api/grupos", json={"nome": "Grupo B"}, headers=m["hb"]).json()["id"]
    for corpo in ({"situacao_id": sit_b}, {"porte_id": porte_b}, {"categoria_ids": [grupo_b]}):
        r = a.post("/api/empresas", json={"nome": "Nova", **corpo}, headers=ha)
        assert r.status_code == 422, (corpo, r.text)
        r = a.patch(f"/api/empresas/{m['ea']}", json={"version": 1, **corpo}, headers=ha)
        assert r.status_code == 422, (corpo, r.text)
    if tipo:
        assert a.post("/api/empresas", json={"nome": "N", "tipo_empresa_id": tipo[0]["id"]}, headers=ha).status_code == 422
    r = a.post(f"/api/empresas/{m['ea']}/interacoes", json={"tipo": "ligacao", "descricao": "x", "situacao_resultante_id": sit_b}, headers=ha)
    assert r.status_code == 422


def test_anexos_de_outro_sindicato_da_404(mundo):
    m = mundo
    b, hb, a, ha = m["b"], m["hb"], m["a"], m["ha"]
    eb = m["eb"]
    iid = b.post(f"/api/empresas/{eb}/interacoes", json={"tipo": "visita", "descricao": "v"}, headers=hb).json()["id"]
    r = b.post(f"/api/empresas/{eb}/interacoes/{iid}/anexos", files={"arquivo": ("f.jpg", JPG, "image/jpeg")}, headers=hb)
    assert r.status_code == 201, r.text
    aid = r.json()["id"]
    # A não envia anexo na interação de B (nem pela empresa de A com id de interação de B)
    assert a.post(f"/api/empresas/{eb}/interacoes/{iid}/anexos", files={"arquivo": ("f.jpg", JPG, "image/jpeg")}, headers=ha).status_code == 404
    assert a.post(f"/api/empresas/{m['ea']}/interacoes/{iid}/anexos", files={"arquivo": ("f.jpg", JPG, "image/jpeg")}, headers=ha).status_code == 404
    # nem baixa, nem remove (nem pelo id da própria empresa)
    for emp in (eb, m["ea"]):
        assert a.get(f"/api/empresas/{emp}/anexos/{aid}").status_code == 404
        assert a.delete(f"/api/empresas/{emp}/anexos/{aid}", headers=ha).status_code == 404
    assert b.get(f"/api/empresas/{eb}/anexos/{aid}").status_code == 200  # segue intacto em B
    assert b.get(f"/api/empresas/{eb}/interacoes").json()["itens"][0]["anexos"][0]["id"] == aid
    assert a.get(f"/api/empresas/{m['ea']}/interacoes").json()["itens"] == []


def test_exclusao_so_afeta_o_proprio_sindicato(mundo):
    m = mundo
    assert m["a"].delete(f"/api/empresas/{m['ea']}", headers=m["ha"]).status_code == 204
    assert m["a"].get("/api/empresas").json()["total"] == 0
    assert m["b"].get("/api/empresas").json()["total"] == 1
    # o CNPJ do A excluído logicamente continua ocupado só em A; B não é afetado
    assert m["b"].get(f"/api/empresas/{m['eb']}").status_code == 200


def test_grupos_isolados(mundo):
    m = mundo
    a, ha, b, hb = m["a"], m["ha"], m["b"], m["hb"]
    ga = a.post("/api/grupos", json={"nome": "Comércio"}, headers=ha)
    gb = b.post("/api/grupos", json={"nome": "Comércio"}, headers=hb)  # mesmo nome em outro sindicato: ok
    assert ga.status_code == 201 and gb.status_code == 201
    ga, gb = ga.json()["id"], gb.json()["id"]
    assert a.post("/api/grupos", json={"nome": "comércio"}, headers=ha).status_code == 409
    assert [g["id"] for g in a.get("/api/grupos").json()] == [ga]
    assert [g["id"] for g in b.get("/api/grupos").json()] == [gb]
    # A não mexe no grupo de B
    assert a.patch(f"/api/grupos/{gb}", json={"nome": "X"}, headers=ha).status_code == 404
    assert a.delete(f"/api/grupos/{gb}", headers=ha).status_code == 404
    assert a.get(f"/api/grupos/{gb}/empresas").status_code == 404
    assert a.post(f"/api/grupos/{gb}/empresas", json={"empresa_ids": [m["ea"]]}, headers=ha).status_code == 404
    assert a.post(f"/api/grupos/{gb}/remover", json={"empresa_ids": [m["eb"]]}, headers=ha).status_code == 404
    assert a.post(f"/api/grupos/{gb}/incluir-busca?q=Padaria", headers=ha).status_code == 404
    # empresas de B não entram no grupo de A (ids de outro sindicato são ignorados)
    r = a.post(f"/api/grupos/{ga}/empresas", json={"empresa_ids": [m["ea"], m["eb"]]}, headers=ha).json()
    assert r["incluidas"] == 1 and r["ignoradas"] == 1
    assert b.get(f"/api/empresas/{m['eb']}").json()["categorias"] == []
    # inclusão em lote por busca só alcança o próprio sindicato
    r = a.post(f"/api/grupos/{ga}/incluir-busca?q=Beta", headers=ha).json()
    assert r["incluidas"] == 0
    # apagar o grupo de A não toca o de B
    assert a.delete(f"/api/grupos/{ga}", headers=ha).status_code == 200
    assert b.get(f"/api/grupos/{gb}/empresas").status_code == 200


def test_cadastros_isolados(mundo):
    m = mundo
    a, ha, b, hb = m["a"], m["ha"], m["b"], m["hb"]
    sit_b = {s["nome"]: s["id"] for s in b.get("/api/cadastros/situacoes").json()}
    assert set(sit_b.values()).isdisjoint({s["id"] for s in a.get("/api/cadastros/situacoes").json()})
    nome_b = next(iter(sit_b))
    for rota in (f"/api/cadastros/situacoes/{sit_b[nome_b]}",):
        assert a.patch(rota, json={"ativa": False}, headers=ha).status_code == 404
        assert a.delete(rota, headers=ha).status_code == 404
    # nome único é por sindicato: criar em A um item com nome que só existe em B funciona; repetir em A, não
    assert a.post("/api/cadastros/portes", json={"nome": "Porte Local"}, headers=ha).status_code == 201
    assert b.post("/api/cadastros/portes", json={"nome": "Porte Local"}, headers=hb).status_code == 201
    assert a.post("/api/cadastros/portes", json={"nome": "porte local"}, headers=ha).status_code == 409
    assert "Porte Local" in {p["nome"] for p in b.get("/api/cadastros/portes").json()}
    # situação de B ainda ativa e intacta
    assert nome_b in {s["nome"] for s in b.get("/api/cadastros/situacoes").json()}


def test_campos_personalizados_isolados(mundo):
    m = mundo
    a, ha, b, hb = m["a"], m["ha"], m["b"], m["hb"]
    corpo = {"chave": "turno", "rotulo": "Turno", "tipo": "texto"}
    ca = a.post("/api/campos", json=corpo, headers=ha)
    cb = b.post("/api/campos", json={**corpo, "rotulo": "Turno B"}, headers=hb)  # mesma chave em outro sindicato: ok
    assert ca.status_code == 201 and cb.status_code == 201
    assert a.post("/api/campos", json=corpo, headers=ha).status_code == 409
    assert [c["rotulo"] for c in a.get("/api/campos").json()] == ["Turno"]
    assert [c["rotulo"] for c in b.get("/api/campos").json()] == ["Turno B"]
    # A não edita nem apaga o campo de B
    assert a.patch(f"/api/campos/{cb.json()['id']}", json={"rotulo": "X"}, headers=ha).status_code == 404
    assert a.delete(f"/api/campos/{cb.json()['id']}", headers=ha).status_code == 404
    # valor gravado em A não aparece em B, e a chave de B não vale em A
    r = a.patch(f"/api/empresas/{m['ea']}", json={"version": 1, "campos": {"turno": "manhã"}}, headers=ha)
    assert r.status_code == 200, r.text
    assert {c["chave"]: c["valor"] for c in a.get(f"/api/empresas/{m['ea']}").json()["campos"]}["turno"] == "manhã"
    assert {c["chave"]: c["valor"] for c in b.get(f"/api/empresas/{m['eb']}").json()["campos"]}["turno"] is None
    assert a.get("/api/empresas?campo=turno:manh").json()["total"] == 1
    assert b.get("/api/empresas?campo=turno:manh").json()["total"] == 0
    cc = b.post("/api/campos", json={"chave": "so_b", "rotulo": "So B", "tipo": "texto"}, headers=hb)
    assert cc.status_code == 201
    assert a.get("/api/empresas?campo=so_b:x").status_code == 422  # campo desconhecido neste sindicato
    assert a.post("/api/empresas", json={"nome": "N", "campos": {"so_b": "x"}}, headers=ha).status_code == 422


def test_comum_continua_so_lendo(make_user, mundo):
    c, h = _sessao(make_user, "comum_a", "comum", 1)
    try:
        assert c.get("/api/empresas").json()["total"] == 1
        assert c.post("/api/empresas", json={"nome": "X"}, headers=h).status_code == 403
        assert c.post("/api/grupos", json={"nome": "G"}, headers=h).status_code == 403
        assert c.post("/api/cadastros/portes", json={"nome": "P"}, headers=h).status_code == 403
        assert c.post("/api/campos", json={"chave": "abc", "rotulo": "A", "tipo": "texto"}, headers=h).status_code == 403
        assert c.delete(f"/api/empresas/{mundo['ea']}", headers=h).status_code == 403
        assert c.get(f"/api/empresas/{mundo['eb']}").status_code == 404
    finally:
        c.close()
