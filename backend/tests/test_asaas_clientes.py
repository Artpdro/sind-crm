"""Integração Asaas: cliente HTTP, sincronização de clientes, vínculo, edição de empresa vinculada, migração/backup."""
import json
import sqlite3

import pytest
from sqlalchemy import text

from app.modules.asaas import client as ac
from app.modules.asaas import service as svc
from tests.asaas_fake import CHAVE, FakeAsaas, cnpj, gravar_conta, segredo_app  # noqa: F401


def _sync(owner_engine, fake, uid=None):
    with owner_engine.connect() as db:
        return svc.sync_clientes(db, 1, fake.cliente(), uid)


def _empresas(owner_engine):
    with owner_engine.connect() as db:
        return [dict(r) for r in db.execute(text("SELECT * FROM empresas ORDER BY id")).mappings()]


# ───────── cliente HTTP ─────────
def test_cliente_envia_chave_no_cabecalho_e_url_fixa_do_ambiente():
    f = FakeAsaas()
    f.add_cliente()
    f.cliente().obter_cliente("cus_000001")
    metodo, url, _ = f.chamadas[0]
    assert url.startswith("https://api-sandbox.asaas.com/v3/customers/")
    prod = ac.AsaasClient(CHAVE, "producao", transporte=f)
    prod.obter_cliente("cus_000001")
    assert f.chamadas[-1][1].startswith("https://api.asaas.com/v3/")


def test_sem_chave_nao_cria_cliente():
    with pytest.raises(ac.AsaasNaoConfigurado):
        ac.AsaasClient("", "sandbox")


def test_chave_errada_vira_erro_claro_e_nao_vaza():
    f = FakeAsaas()
    c = ac.AsaasClient("chave-errada-1234567890", "sandbox", transporte=f, espera=lambda s: None)
    with pytest.raises(ac.AsaasErro) as e:
        c.obter_cliente("cus_000001")
    assert e.value.status == 401 and "chave-errada" not in str(e.value)


def test_id_com_caracteres_perigosos_e_recusado():
    c = FakeAsaas().cliente()
    for ruim in ("../payments", "cus_1?x=1", "a/b", "", "x" * 100):
        with pytest.raises(ac.AsaasErro):
            c.obter_cliente(ruim)


def test_repete_em_erro_temporario_e_desiste_depois_de_3():
    f = FakeAsaas()
    f.add_cliente()
    f.falhas = [503, "timeout"]
    esperas = []
    c = ac.AsaasClient(CHAVE, "sandbox", transporte=f, espera=esperas.append)
    assert c.obter_cliente("cus_000001")["id"] == "cus_000001"
    assert len(esperas) == 2
    f.falhas = [503, 503, 503]
    with pytest.raises(ac.AsaasIndisponivel):
        c.obter_cliente("cus_000001")


def test_post_de_criacao_nunca_e_repetido_as_cegas():
    f = FakeAsaas()
    f.falhas = ["timeout"]
    with pytest.raises(ac.AsaasIndisponivel):
        f.cliente().criar_cobranca({"customer": "x"})
    assert f.chamou("POST", "/payments") == 1


def test_baixar_documento_so_em_dominio_do_asaas():
    c = FakeAsaas().cliente()
    assert c.baixar_documento("https://sandbox.asaas.com/b/pdf/1").startswith(b"%PDF")
    for ruim in ("http://sandbox.asaas.com/b/pdf/1", "https://evil.com/b/pdf/1", "https://sandbox.asaas.com.evil.com/x",
                 "https://user@sandbox.asaas.com/x", "file:///etc/passwd", "https://169.254.169.254/"):
        with pytest.raises(ac.AsaasErro):
            c.baixar_documento(ruim)


def test_paginacao_percorre_todas_as_paginas():
    f = FakeAsaas()
    for i in range(250):
        f.add_cliente(f"Empresa {i}", cnpj(i + 1))
    paginas = list(f.cliente().listar_clientes())
    assert [len(p) for p in paginas] == [100, 100, 50]
    assert all("limit=100" in u for m, u, _ in f.chamadas)


# ───────── sincronização de clientes ─────────
def test_importa_todos_os_clientes_sem_duplicar(owner_engine):
    f = FakeAsaas()
    for i in range(230):
        f.add_cliente(f"Empresa {i}", cnpj(i + 1), email=f"e{i}@x.com")
    r = _sync(owner_engine, f)
    assert r["total_asaas"] == 230 and r["criadas"] == 230
    r2 = _sync(owner_engine, f)  # repetir não duplica nada
    assert r2["criadas"] == 0 and r2["iguais"] == 230
    emp = _empresas(owner_engine)
    assert len(emp) == 230 and len({e["cnpj"] for e in emp}) == 230
    with owner_engine.connect() as db:
        assert db.execute(text("SELECT count(*) FROM asaas_clientes")).scalar_one() == 230


def test_casa_empresa_existente_por_cnpj_e_asaas_vence_campos_preenchidos(owner_engine):
    doc = cnpj(7)
    with owner_engine.begin() as db:
        db.execute(text("INSERT INTO empresas (sindicato_id, nome, cnpj, email, rua, bairro, informacoes_adicionais) VALUES (1, 'Nome Antigo', :c, 'antigo@x.com', 'Rua Velha', 'Centro', 'nota interna')"), {"c": doc})
    f = FakeAsaas()
    f.add_cliente("Nome Novo LTDA", doc, email="novo@x.com", address="Rua Nova", addressNumber="10", province=None)
    r = _sync(owner_engine, f)
    assert r["vinculadas"] == 1 and r["criadas"] == 0 and r["atualizadas"] == 1
    e = _empresas(owner_engine)[0]
    assert e["nome"] == "Nome Novo LTDA" and e["email"] == "novo@x.com" and e["rua"] == "Rua Nova" and e["numero"] == "10"
    assert e["bairro"] == "Centro"  # vazio no Asaas NÃO apaga o dado local
    assert e["informacoes_adicionais"] == "nota interna"  # dado só do sistema é preservado
    assert e["geocode_status"] == "pendente"  # endereço mudou: volta para a fila do mapa
    assert len(_empresas(owner_engine)) == 1


def test_ignora_cpf_sem_documento_cnpj_invalido_e_duplicado(owner_engine):
    f = FakeAsaas()
    f.add_cliente("Pessoa", "12345678909")
    f.add_cliente("Sem doc", "")
    f.add_cliente("Invalido", "11111111111111")
    f.add_cliente("Primeiro", cnpj(5))
    f.add_cliente("Duplicado do primeiro", cnpj(5))
    f.add_cliente("Excluido", cnpj(6), deleted=True)
    r = _sync(owner_engine, f)
    assert r["criadas"] == 1
    assert r["ignoradas"] == {"cpf": 1, "sem_documento": 1, "cnpj_invalido": 1, "cnpj_duplicado_no_asaas": 1}
    assert [e["nome"] for e in _empresas(owner_engine)] == ["Primeiro"]


def test_empresa_excluida_localmente_nao_e_recriada(owner_engine):
    doc = cnpj(9)
    with owner_engine.begin() as db:
        db.execute(text("INSERT INTO empresas (sindicato_id, nome, cnpj, deleted_at) VALUES (1, 'Apagada', :c, '2026-01-01T00:00:00')"), {"c": doc})
    f = FakeAsaas()
    f.add_cliente("Apagada", doc)
    r = _sync(owner_engine, f)
    assert r["ignoradas"] == {"excluida_localmente": 1} and r["criadas"] == 0


def test_cliente_removido_no_asaas_marca_vinculo_e_mantem_empresa(owner_engine):
    f = FakeAsaas()
    c = f.add_cliente("Some Depois", cnpj(3))
    _sync(owner_engine, f)
    c["deleted"] = True
    r = _sync(owner_engine, f)
    assert r["removidos_no_asaas"] == 1
    assert len(_empresas(owner_engine)) == 1
    with owner_engine.connect() as db:
        assert db.execute(text("SELECT removido_no_asaas FROM asaas_clientes")).scalar_one() == 1


def test_campos_do_asaas_sao_normalizados(owner_engine):
    f = FakeAsaas()
    f.add_cliente("Loja X", cnpj(11), mobilePhone="(81) 99999-8888", phone="8133334444", postalCode="53400-000", cityName="Paulista",
                  state="pe", additionalEmails="a@x.com; b@x.com", company="Fantasia X", complement="Loja 2", addressNumber="100A")
    _sync(owner_engine, f)
    e = _empresas(owner_engine)[0]
    assert (e["celular"], e["fone"], e["cep"], e["cidade"], e["estado"], e["nome_fantasia"], e["numero_base"]) == \
           ("81999998888", "8133334444", "53400000", "Paulista", "PE", "Fantasia X", 100)
    assert json.loads(e["emails_adicionais"]) == ["a@x.com", "b@x.com"]


def test_sincronizacao_falha_no_meio_nao_perde_o_que_ja_veio(owner_engine):
    f = FakeAsaas()
    for i in range(150):
        f.add_cliente(f"E{i}", cnpj(i + 1))
    f.falhas = ["ok", 503, 503, 503]  # 1ª página normal; a 2ª fica indisponível
    with owner_engine.connect() as db:
        with pytest.raises(ac.AsaasIndisponivel):
            svc.sync_clientes(db, 1, f.cliente())
        assert db.execute(text("SELECT count(*) FROM empresas")).scalar_one() == 100  # a 1ª página foi gravada


# ───────── enviar empresa / editar vinculada ─────────
def _empresa(owner_engine, nome="Padaria", doc=None, **kw):
    cols = {"sindicato_id": 1, "nome": nome, "cnpj": doc or cnpj(21), **kw}
    with owner_engine.begin() as db:
        return db.execute(text(f"INSERT INTO empresas ({', '.join(cols)}) VALUES ({', '.join(':' + k for k in cols)}) RETURNING id"), cols).scalar_one()  # nosec


def test_enviar_cria_cliente_no_asaas_e_nao_duplica(asaas, login, owner_engine):
    c, h = login("chefe", role="admin")
    eid = _empresa(owner_engine, email="p@x.com", celular="81999998888", cep="53400000", rua="Rua A", numero="5")
    r = c.post(f"/api/asaas/empresas/{eid}/enviar", headers=h)
    assert r.status_code == 200 and r.json()["acao"] == "criada"
    cli = list(asaas.clientes.values())[0]
    assert cli["cpfCnpj"] == cnpj(21) and cli["mobilePhone"] == "81999998888" and cli["externalReference"] == str(eid)
    r2 = c.post(f"/api/asaas/empresas/{eid}/enviar", headers=h)
    assert r2.json()["acao"] == "atualizada" and len(asaas.clientes) == 1


def test_enviar_vincula_cliente_que_ja_existe_no_asaas_pelo_cnpj(asaas, login, owner_engine):
    c, h = login("chefe", role="admin")
    eid = _empresa(owner_engine, nome="Local", doc=cnpj(22))
    asaas.add_cliente("Do Asaas", cnpj(22))
    r = c.post(f"/api/asaas/empresas/{eid}/enviar", headers=h)
    assert r.json()["acao"] == "vinculada" and len(asaas.clientes) == 1
    assert c.get(f"/api/empresas/{eid}").json()["nome"] == "Do Asaas" and c.get(f"/api/empresas/{eid}").json()["asaas_vinculada"] is True


def test_enviar_exige_cnpj(asaas, login, owner_engine):
    c, h = login("chefe", role="admin")
    with owner_engine.begin() as db:
        eid = db.execute(text("INSERT INTO empresas (sindicato_id, nome) VALUES (1, 'Sem CNPJ') RETURNING id")).scalar_one()
    assert c.post(f"/api/asaas/empresas/{eid}/enviar", headers=h).status_code == 422


def test_editar_empresa_vinculada_atualiza_asaas_primeiro(asaas, login, owner_engine):
    c, h = login("chefe", role="admin")
    eid = _empresa(owner_engine, doc=cnpj(23), email="a@x.com")
    c.post(f"/api/asaas/empresas/{eid}/enviar", headers=h)
    v = c.get(f"/api/empresas/{eid}").json()["version"]
    r = c.patch(f"/api/empresas/{eid}", json={"version": v, "email": "novo@x.com"}, headers=h)
    assert r.status_code == 200 and r.json()["email"] == "novo@x.com"
    assert list(asaas.clientes.values())[0]["email"] == "novo@x.com"


def test_asaas_recusa_edicao_nada_e_salvo(asaas, login, owner_engine):
    c, h = login("chefe", role="admin")
    eid = _empresa(owner_engine, doc=cnpj(24), email="a@x.com")
    c.post(f"/api/asaas/empresas/{eid}/enviar", headers=h)
    v = c.get(f"/api/empresas/{eid}").json()["version"]
    asaas.falhas = [400]
    r = c.patch(f"/api/empresas/{eid}", json={"version": v, "email": "novo@x.com"}, headers=h)
    assert r.status_code == 422 and "Asaas recusou" in r.json()["detail"]
    assert c.get(f"/api/empresas/{eid}").json()["email"] == "a@x.com"
    asaas.falhas = ["timeout", "timeout", "timeout"]
    r = c.patch(f"/api/empresas/{eid}", json={"version": v, "email": "novo@x.com"}, headers=h)
    assert r.status_code == 502 and c.get(f"/api/empresas/{eid}").json()["email"] == "a@x.com"


def test_cnpj_de_empresa_vinculada_nao_muda_mas_outros_campos_livres_sim(asaas, login, owner_engine):
    c, h = login("chefe", role="admin")
    eid = _empresa(owner_engine, doc=cnpj(25))
    c.post(f"/api/asaas/empresas/{eid}/enviar", headers=h)
    v = c.get(f"/api/empresas/{eid}").json()["version"]
    r = c.patch(f"/api/empresas/{eid}", json={"version": v, "cnpj": cnpj(26)}, headers=h)
    assert r.status_code == 422 and "CNPJ" in r.json()["detail"]
    chamadas = len(asaas.chamadas)
    r = c.patch(f"/api/empresas/{eid}", json={"version": v, "informacoes_adicionais": "só nossa"}, headers=h)
    assert r.status_code == 200 and len(asaas.chamadas) == chamadas  # campo local: não toca no Asaas


def test_filtro_e_selo_asaas_na_lista(asaas, login, owner_engine):
    c, h = login("chefe", role="admin")
    a = _empresa(owner_engine, "Com Asaas", cnpj(31))
    _empresa(owner_engine, "Sem Asaas", cnpj(32))
    c.post(f"/api/asaas/empresas/{a}/enviar", headers=h)
    assert [i["nome"] for i in c.get("/api/empresas?asaas=sim").json()["itens"]] == ["Com Asaas"]
    assert [i["nome"] for i in c.get("/api/empresas?asaas=nao").json()["itens"]] == ["Sem Asaas"]
    assert c.get("/api/empresas?asaas=talvez").status_code == 422


# ───────── configuração / segredos / permissões ─────────
def test_sem_chave_configurada_a_api_responde_503_claro(login, owner_engine):
    c, h = login("chefe", role="admin")
    eid = _empresa(owner_engine)
    r = c.post(f"/api/asaas/empresas/{eid}/enviar", headers=h)
    assert r.status_code == 503 and "conta do Asaas" in r.json()["detail"]
    s = c.get("/api/asaas/status").json()
    assert s["configurado"] is False and s["ambiente"] is None  # sem conta cadastrada no sindicato


def test_chave_nunca_aparece_em_nenhuma_resposta(asaas, login, owner_engine):
    gravar_conta(owner_engine, 1, CHAVE)
    c, h = login("chefe", role="admin")
    eid = _empresa(owner_engine)
    corpos = [c.get("/api/asaas/status").text, c.post(f"/api/asaas/empresas/{eid}/enviar", headers=h).text,
              c.get(f"/api/asaas/empresas/{eid}/financeiro").text, c.get("/api/asaas/falhas").text, c.get("/api/asaas/eventos").text]
    assert all(CHAVE not in t for t in corpos)


def test_permissoes_basicas(asaas, login, owner_engine, client):
    eid = _empresa(owner_engine)
    c, h = login("vera", role="comum")
    assert c.get(f"/api/asaas/empresas/{eid}/financeiro").status_code == 200
    assert c.post(f"/api/asaas/empresas/{eid}/enviar", headers=h).status_code == 403
    assert c.post("/api/asaas/sincronizar", headers=h).status_code == 403
    assert c.get("/api/asaas/falhas").status_code == 403
    c, h = login("ana", role="comum")
    assert c.post("/api/asaas/sincronizar", headers=h).status_code == 403  # só admin sincroniza tudo
    client.cookies.clear()
    assert client.get(f"/api/asaas/empresas/{eid}/financeiro").status_code == 401


def test_sincronizar_pela_api_roda_em_segundo_plano(asaas, login, owner_engine):
    import time
    c, h = login("chefe", role="admin")
    for i in range(3):
        asaas.add_cliente(f"E{i}", cnpj(40 + i))
    assert c.post("/api/asaas/sincronizar", headers=h).status_code == 202
    for _ in range(100):
        s = c.get("/api/asaas/status").json()
        if not s["sincronizando"] and s["ultimas_sincronizacoes"] and s["ultimas_sincronizacoes"][0]["situacao"] != "rodando":
            break
        time.sleep(0.05)
    ult = s["ultimas_sincronizacoes"][0]
    assert ult["situacao"] == "ok" and ult["resumo"]["clientes"]["criadas"] == 3 and s["empresas_vinculadas"] == 3


def test_falha_de_comunicacao_e_registrada(asaas, login, owner_engine):
    c, h = login("chefe", role="admin")
    eid = _empresa(owner_engine)
    asaas.falhas = ["timeout"] * 3
    assert c.post(f"/api/asaas/empresas/{eid}/enviar", headers=h).status_code == 502
    assert c.get("/api/asaas/falhas").json()[0]["operacao"] == "enviar_empresa"


# ───────── migração e backup ─────────
def test_migracao_v10_faz_backup_antes_e_preserva_dados(tmp_path):
    from sqlalchemy import create_engine
    from app.schema import MIGRACOES, init_db
    pasta = tmp_path / "data"
    pasta.mkdir()
    banco = pasta / "velho.db"
    raw = sqlite3.connect(banco)
    for v, sql in MIGRACOES:
        if v <= 9:
            raw.executescript(sql)
    raw.execute("INSERT INTO empresas (nome, cnpj) VALUES ('Antiga', ?)", (cnpj(77),))
    raw.commit()
    raw.close()
    eng = create_engine(f"sqlite:///{banco}")
    assert init_db(eng) is True
    backups = list((tmp_path / "backups").glob("pre-migracao-v10-*.db"))
    assert len(backups) == 1
    ant = sqlite3.connect(backups[0])
    assert ant.execute("SELECT nome FROM empresas").fetchone()[0] == "Antiga"
    assert ant.execute("SELECT max(version) FROM schema_migrations").fetchone()[0] == 9  # cópia é do estado ANTES
    ant.close()
    with eng.connect() as db:
        assert db.execute(text("SELECT nome FROM empresas")).scalar_one() == "Antiga"
        assert db.execute(text("SELECT count(*) FROM asaas_cobrancas")).scalar_one() == 0
    assert init_db(eng) is False and len(list((tmp_path / "backups").glob("*.db"))) == 1  # nada novo: sem backup novo
