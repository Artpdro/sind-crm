"""Usuário Comum: consulta, exporta e REGISTRA visitas/observações (com foto ou arquivo opcional).
Registrar só ACRESCENTA: não muda cadastro, situação, grupos nem boletos e não apaga nada."""
from tests.test_anexos_interacao import JPG, PDF, _enviar


def _empresa(login_admin):
    c, h = login_admin
    return c.post("/api/empresas", json={"nome": "Padaria do Zé", "cnpj": "45997418000153"}, headers=h).json()["id"]


def test_comum_consulta_lista_e_exporta(login, client):
    eid = _empresa(login("chefe", role="admin"))
    c, h = login("vera", role="comum")
    assert c.get("/api/empresas").status_code == 200
    assert c.get(f"/api/empresas/{eid}").status_code == 200
    assert c.get("/api/empresas/cnpj/45997418000153").status_code == 200       # tela Consultar
    assert c.get("/api/exportar/empresas.xlsx").status_code == 200
    assert c.get("/api/exportar/empresas.pdf").status_code == 200
    assert c.get(f"/api/exportar/empresas/{eid}/resumo.pdf").status_code == 200


def test_comum_registra_visita_com_foto_e_observacao(login):
    eid = _empresa(login("chefe", role="admin"))
    c, h = login("vera", role="comum")
    # visita sem foto (foto é opcional)
    r = c.post(f"/api/empresas/{eid}/interacoes", json={"tipo": "visita", "descricao": "Visitei, loja fechada"}, headers=h)
    assert r.status_code == 201, r.text
    # visita com foto
    iid = c.post(f"/api/empresas/{eid}/interacoes", json={"tipo": "visita", "descricao": "Voltei", "observacoes": "dono pediu retorno"}, headers=h).json()["id"]
    a = _enviar(c, h, eid, iid, "fachada.jpg", JPG, "image/jpeg")
    assert a.status_code == 201, a.text
    # observação avulsa (tipo "outro") com PDF
    oid = c.post(f"/api/empresas/{eid}/interacoes", json={"tipo": "outro", "descricao": "Telefone novo: 81 99999-0000"}, headers=h).json()["id"]
    assert _enviar(c, h, eid, oid, "ficha.pdf", PDF, "application/pdf").status_code == 201
    itens = c.get(f"/api/empresas/{eid}/interacoes").json()["itens"]
    assert len(itens) == 3 and all(i["usuario"] == "vera" for i in itens)       # autoria é SEMPRE a da sessão
    assert c.get(f"/api/empresas/{eid}/anexos/{a.json()['id']}").status_code == 200   # e ela abre a foto


def test_comum_nao_muda_situacao_nem_cadastro_nem_apaga(login):
    c, h = login("chefe", role="admin")
    eid = _empresa((c, h))
    sit = c.get("/api/cadastros/situacoes").json()[0]["id"]
    antes = c.get(f"/api/empresas/{eid}").json()
    c, h = login("vera", role="comum")
    r = c.post(f"/api/empresas/{eid}/interacoes", json={"tipo": "visita", "descricao": "x", "situacao_resultante_id": sit}, headers=h)
    assert r.status_code == 403
    assert c.get(f"/api/empresas/{eid}").json()["situacao_id"] == antes["situacao_id"]
    assert c.patch(f"/api/empresas/{eid}", json={"nome": "Outra", "version": antes["version"]}, headers=h).status_code == 403
    assert c.delete(f"/api/empresas/{eid}", headers=h).status_code == 403
    assert c.post("/api/empresas", json={"nome": "Nova"}, headers=h).status_code == 403
    assert c.post(f"/api/empresas/{eid}/revisado", headers=h).status_code == 403
    assert c.post("/api/grupos", json={"nome": "G"}, headers=h).status_code == 403


def test_comum_so_anexa_a_propria_interacao_e_nao_remove_anexo(login, client):
    c, h = login("chefe", role="admin")
    eid = _empresa((c, h))
    iid_chefe = c.post(f"/api/empresas/{eid}/interacoes", json={"tipo": "visita", "descricao": "do chefe"}, headers=h).json()["id"]
    c, h = login("vera", role="comum")
    assert _enviar(c, h, eid, iid_chefe, "x.jpg", JPG).status_code == 403          # histórico de outra pessoa
    iid = c.post(f"/api/empresas/{eid}/interacoes", json={"tipo": "visita", "descricao": "minha"}, headers=h).json()["id"]
    aid = _enviar(c, h, eid, iid, "x.jpg", JPG).json()["id"]
    assert c.delete(f"/api/empresas/{eid}/anexos/{aid}", headers=h).status_code == 403   # só admin remove
    from tests.conftest import ORIGIN, PASSWORD
    r = client.post("/api/auth/login", json={"username": "chefe", "password": PASSWORD}, headers=ORIGIN)
    h = {**ORIGIN, "X-CSRF-Token": r.json()["csrf_token"]}
    assert _enviar(client, h, eid, iid, "y.jpg", JPG).status_code == 201           # quem edita cadastro anexa a qualquer uma


def test_registro_do_comum_fica_na_auditoria(login, owner_engine):
    from sqlalchemy import text
    eid = _empresa(login("chefe", role="admin"))
    c, h = login("vera", role="comum")
    iid = c.post(f"/api/empresas/{eid}/interacoes", json={"tipo": "visita", "descricao": "v"}, headers=h).json()["id"]
    _enviar(c, h, eid, iid, "x.jpg", JPG)
    with owner_engine.begin() as db:
        acoes = db.execute(text("SELECT action FROM audit_log WHERE username = 'vera' AND action IN ('interacao_criada','anexo_adicionado') ORDER BY id")).scalars().all()
    assert acoes == ["interacao_criada", "anexo_adicionado"]
