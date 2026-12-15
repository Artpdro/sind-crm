"""Regressões das falhas achadas na varredura de testes de todas as abas (nov/2026)."""
import pytest
from sqlalchemy import text


def test_uf_inexistente_e_rejeitada_no_cadastro(login):
    c, h = login()
    r = c.post("/api/empresas", json={"nome": "UF ERRADA", "estado": "XX"}, headers=h)
    assert r.status_code == 422
    assert r.json()["erros"][0]["erro"].startswith("Estado inválido")
    assert c.post("/api/empresas", json={"nome": "UF OK", "estado": "pe"}, headers=h).json()["estado"] == "PE"


def test_uf_inexistente_e_rejeitada_na_edicao(login):
    c, h = login()
    e = c.post("/api/empresas", json={"nome": "X", "estado": "PE"}, headers=h).json()
    r = c.patch(f"/api/empresas/{e['id']}", json={"version": e["version"], "estado": "ZZ"}, headers=h)
    assert r.status_code == 422


def test_mensagens_de_validacao_em_portugues_sem_prefixo_tecnico(login):
    c, h = login()
    r = c.post("/api/empresas", json={"nome": "X", "cnpj": "11222333000180"}, headers=h)
    assert r.status_code == 422
    msg = r.json()["erros"][0]["erro"]
    assert "Value error" not in msg and "dígito verificador" in msg
    r = c.post("/api/empresas", json={}, headers=h)
    assert r.json()["erros"][0]["erro"] == "campo obrigatório"
    e = c.post("/api/empresas", json={"nome": "LOC"}, headers=h).json()
    r = c.put(f"/api/empresas/{e['id']}/localizacao", json={"latitude": 999, "longitude": 0}, headers=h)
    assert r.status_code == 422 and r.json()["erros"][0]["erro"] == "deve ser no máximo 90"
    r = c.get("/api/empresas?page=0")
    assert r.json()["erros"][0]["erro"] == "deve ser no mínimo 1"


@pytest.mark.parametrize("nome,repetido", [("Situação Nova", "SITUAÇÃO NOVA"), ("Ação", "ação"), ("Pequeno  Porte X", "pequeno porte x")])
def test_cadastro_duplicado_com_acento_em_outra_caixa(login, nome, repetido):
    c, h = login(role="admin")
    assert c.post("/api/cadastros/categorias", json={"nome": nome}, headers=h).status_code == 201
    assert c.post("/api/cadastros/categorias", json={"nome": repetido}, headers=h).status_code == 409


def test_renomear_para_nome_existente_com_acento(login):
    c, h = login(role="admin")
    c.post("/api/cadastros/categorias", json={"nome": "Indústria"}, headers=h)
    b = c.post("/api/cadastros/categorias", json={"nome": "Comércio"}, headers=h).json()
    assert c.patch(f"/api/cadastros/categorias/{b['id']}", json={"nome": "INDÚSTRIA"}, headers=h).status_code == 409
    assert c.patch(f"/api/cadastros/categorias/{b['id']}", json={"nome": "COMÉRCIO"}, headers=h).status_code == 200  # o próprio item


def test_empresa_sem_cnpj_ja_nasce_sem_cnpj_na_receita(login, owner_engine):
    c, h = login()
    e = c.post("/api/empresas", json={"nome": "SEM CNPJ"}, headers=h).json()
    assert e["receita_status"] == "sem_cnpj"
    with owner_engine.begin() as db:
        db.execute(text("INSERT INTO empresas (sindicato_id, nome) VALUES (1, 'IMPORTADA SEM CNPJ')"))
        assert db.execute(text("SELECT receita_status FROM empresas WHERE nome = 'IMPORTADA SEM CNPJ'")).scalar_one() == "sem_cnpj"
    com = c.post("/api/empresas", json={"nome": "COM", "cnpj": "11222333000181"}, headers=h).json()
    assert com["receita_status"] == "pendente"
