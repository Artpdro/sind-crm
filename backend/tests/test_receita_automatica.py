"""Verificação automática na Receita: toda empresa cadastrada ou importada tem situação cadastral e porte consultados
em segundo plano. Nunca acessa a internet: consulta falsa."""
import pytest
from sqlalchemy import text

from app.modules.receita import client as rc
from app.modules.receita.auto import VerificacaoAutomatica
from tests.test_importacao import C1, C2, C3, L, confirmar, fmt, previa


class Falsa(rc.ConsultaReceita):
    """Responde por CNPJ: dict {cnpj: ('ATIVA', 'MICRO EMPRESA') | 'nao' | 'fora'}."""
    def __init__(self, mapa, padrao=("ATIVA", "DEMAIS")):
        super().__init__(abrir=lambda *a, **k: None, cache_segundos=0)
        self.mapa, self.padrao, self.pedidos = mapa, padrao, []

    def consultar(self, cnpj, usar_cache=True):
        self.pedidos.append(cnpj)
        r = self.mapa.get(cnpj, self.padrao)
        if r == "nao":
            raise rc.CnpjNaoEncontrado()
        if r == "fora":
            raise rc.ReceitaIndisponivel("erro 429")
        nome, cls = rc.classificar(r[0])
        return rc.Situacao(cnpj, cls, nome, "2020-01-02", "MOTIVO X", None, "RAZAO " + cnpj, None, "PAULISTA", "PE",
                           "2010-01-01", rc.porte(r[1]), r[2] if len(r) > 2 else False, "Falsa", 0)


def rodar(consulta, vezes=5):
    a = VerificacaoAutomatica()
    a._consulta = consulta
    total = 0
    for _ in range(vezes):
        total += a.rodada(esperar=lambda s: None)
    return a, total


def emp(owner_engine, eid):
    with owner_engine.begin() as db:
        return dict(db.execute(text("SELECT e.*, p.nome AS porte_nome FROM empresas e LEFT JOIN portes p ON p.id = e.porte_id "
                                    "WHERE e.id = :i"), {"i": eid}).mappings().one())


def criar(c, h, cnpj, **kw):
    r = c.post("/api/empresas", json={"nome": "EMPRESA " + (cnpj or "SEM"), "cnpj": cnpj, **kw}, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


def test_empresa_cadastrada_entra_pendente_e_e_verificada(login, owner_engine):
    c, h = login()
    e = criar(c, h, C1)
    assert e["receita_status"] == "pendente" and e["porte_id"] is None
    _, n = rodar(Falsa({C1: ("ATIVA", "MICRO EMPRESA", True)}))
    assert n == 1
    d = c.get(f"/api/empresas/{e['id']}").json()
    assert d["receita_status"] == "ok" and d["receita_classificacao"] == "ativa" and d["receita_situacao"] == "ATIVA"
    assert d["receita_porte"] == "Microempresa" and d["receita_mei"] is True and d["receita_data_situacao"] == "2020-01-02"
    assert d["porte_nome"] == "Microempresa"  # porte do sistema estava vazio: preenchido pela Receita


@pytest.mark.parametrize("sit,porte_rf,cls,porte_sistema", [
    ("INAPTA", "EMPRESA DE PEQUENO PORTE", "inapta", "Pequena"),
    ("BAIXADA", "DEMAIS", "inativa", None),  # 'Demais' não corresponde a um porte do sistema: só informado
    ("SUSPENSA", "MICRO EMPRESA", "inativa", "Microempresa"),
])
def test_classificacao_e_porte(login, owner_engine, sit, porte_rf, cls, porte_sistema):
    c, h = login()
    e = criar(c, h, C1)
    rodar(Falsa({C1: (sit, porte_rf)}))
    d = emp(owner_engine, e["id"])
    assert d["receita_classificacao"] == cls and d["porte_nome"] == porte_sistema


def test_porte_escolhido_manualmente_nao_e_sobrescrito(login, owner_engine):
    c, h = login()
    with owner_engine.begin() as db:
        grande = db.execute(text("SELECT id FROM portes WHERE nome = 'Grande'")).scalar_one()
    e = criar(c, h, C1, porte_id=grande)
    rodar(Falsa({C1: ("ATIVA", "MICRO EMPRESA")}))
    d = emp(owner_engine, e["id"])
    assert d["porte_nome"] == "Grande" and d["receita_porte"] == "Microempresa"


def test_importacao_verifica_todas(login, owner_engine):
    c, h = login(role="admin")
    imp = previa(c, h, [L(), L(nome="B", cnpj=fmt(C2), rua="Rua B"), L(nome="SEM CNPJ", cnpj="", rua="Rua C")])
    assert confirmar(c, h, imp).status_code == 200
    with owner_engine.begin() as db:
        assert db.execute(text("SELECT count(*) FROM empresas WHERE receita_status = 'pendente'")).scalar_one() == 2  # a sem CNPJ já nasce 'sem_cnpj'
    f = Falsa({C1: ("ATIVA", "MICRO EMPRESA"), C2: ("INAPTA", "EMPRESA DE PEQUENO PORTE")})
    rodar(f)
    with owner_engine.begin() as db:
        r = dict(db.execute(text("SELECT coalesce(cnpj,'-'), receita_status || ':' || coalesce(receita_classificacao,'') "
                                 "FROM empresas")).all())
    assert r == {C1: "ok:ativa", C2: "ok:inapta", "-": "sem_cnpj:"}
    assert sorted(f.pedidos) == sorted([C1, C2])  # sem CNPJ não gera consulta


def test_nao_encontrado(login, owner_engine):
    c, h = login()
    e = criar(c, h, C1)
    rodar(Falsa({C1: "nao"}))
    assert emp(owner_engine, e["id"])["receita_status"] == "nao_encontrado"


def test_servico_fora_mantem_na_fila_e_recua(login, owner_engine):
    c, h = login()
    e1, e2 = criar(c, h, C1), criar(c, h, C2)
    f = Falsa({C1: "fora"})
    a = VerificacaoAutomatica()
    a._consulta = f
    assert a.rodada(esperar=lambda s: None) == 0
    assert a.espera_extra > 0 and f.pedidos == [C1]  # parou no primeiro: não martela um serviço fora do ar
    d = emp(owner_engine, e1["id"])
    assert d["receita_status"] == "pendente" and d["receita_tentativas"] == 1 and "429" in d["receita_erro"]
    assert emp(owner_engine, e2["id"])["receita_status"] == "pendente"


def test_depois_de_varias_falhas_vira_erro(login, owner_engine):
    c, h = login()
    e = criar(c, h, C1)
    rodar(Falsa({C1: "fora"}), vezes=6)
    assert emp(owner_engine, e["id"])["receita_status"] == "erro"


def test_cnpj_alterado_volta_para_a_fila(login, owner_engine):
    c, h = login()
    e = criar(c, h, C1)
    rodar(Falsa({C1: ("BAIXADA", "DEMAIS")}))
    v = c.get(f"/api/empresas/{e['id']}").json()["version"]
    r = c.patch(f"/api/empresas/{e['id']}", json={"version": v, "cnpj": C3}, headers=h)
    assert r.status_code == 200
    d = r.json()
    assert d["receita_status"] == "pendente" and d["receita_classificacao"] is None and d["receita_situacao"] is None
    rodar(Falsa({C3: ("ATIVA", "MICRO EMPRESA")}))
    assert emp(owner_engine, e["id"])["receita_classificacao"] == "ativa"
    v = c.get(f"/api/empresas/{e['id']}").json()["version"]
    assert c.patch(f"/api/empresas/{e['id']}", json={"version": v, "nome": "OUTRO NOME"}, headers=h).json()["receita_status"] == "ok"


def test_verificar_agora_pelo_perfil(login, owner_engine):
    c, h = login()
    e = criar(c, h, C1)
    rc._instancia = Falsa({C1: ("INAPTA", "EMPRESA DE PEQUENO PORTE")})
    r = c.post(f"/api/receita/empresas/{e['id']}/verificar", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["receita_classificacao"] == "inapta" and r.json()["porte_nome"] == "Pequena"
    rc._instancia = Falsa({C1: "fora"})
    assert c.post(f"/api/receita/empresas/{e['id']}/verificar", headers=h).status_code == 503


def test_verificar_agora_exige_permissao_e_cnpj(login, client, make_user):
    c, h = login(role="operador")
    sem = criar(c, h, None)
    assert c.post(f"/api/receita/empresas/{sem['id']}/verificar", headers=h).status_code == 422
    assert c.post("/api/receita/empresas/999999/verificar", headers=h).status_code == 404
    com = criar(c, h, C1)
    c.post("/api/auth/logout", headers=h)
    c2, h2 = login(username="vera", role="visualizador")
    assert c2.post(f"/api/receita/empresas/{com['id']}/verificar", headers=h2).status_code == 403


def test_consulta_manual_atualiza_empresa_cadastrada(login, owner_engine):
    c, h = login()
    e = criar(c, h, C1)
    rc._instancia = Falsa({C1: ("ATIVA", "MICRO EMPRESA")})
    assert c.get(f"/api/receita/cnpj/{C1}").status_code == 200
    d = emp(owner_engine, e["id"])
    assert d["receita_status"] == "ok" and d["porte_nome"] == "Microempresa"


def test_visualizador_consulta_mas_nao_grava(login, owner_engine):
    c, h = login()
    e = criar(c, h, C1)
    c.post("/api/auth/logout", headers=h)
    c2, _ = login(username="vera", role="visualizador")
    rc._instancia = Falsa({C1: ("ATIVA", "MICRO EMPRESA")})
    assert c2.get(f"/api/receita/cnpj/{C1}").status_code == 200
    assert emp(owner_engine, e["id"])["receita_status"] == "pendente"


def test_resumo(login):
    c, h = login()
    criar(c, h, C1)
    criar(c, h, C2)
    rodar(Falsa({C1: ("ATIVA", "MICRO EMPRESA"), C2: ("INAPTA", "DEMAIS")}))
    r = c.get("/api/receita/resumo").json()
    assert r["status"]["ok"] == 2 and r["classificacao"] == {"ativa": 1, "inapta": 1}


def test_porte_dos_servicos():
    assert rc.porte("MICRO EMPRESA") == "Microempresa" and rc.porte("Micro Empresa") == "Microempresa"
    assert rc.porte("EMPRESA DE PEQUENO PORTE") == "Empresa de Pequeno Porte" and rc.porte("03") == "Empresa de Pequeno Porte"
    assert rc.porte("DEMAIS") == "Demais" and rc.porte("NÃO INFORMADO") is None and rc.porte(None) is None
    s = rc._brasilapi(C1, {"descricao_situacao_cadastral": "ATIVA", "porte": "MICRO EMPRESA", "opcao_pelo_mei": True})
    assert s.porte == "Microempresa" and s.mei is True
    s = rc._receitaws(C1, {"situacao": "ATIVA", "porte": "EMPRESA DE PEQUENO PORTE", "simei": {"optante": False}})
    assert s.porte == "Empresa de Pequeno Porte" and s.mei is False
    s = rc._cnpjws(C1, {"porte": {"id": "05", "descricao": "Demais"}, "simples": {"mei": "Sim"},
                        "estabelecimento": {"situacao_cadastral": "Ativa"}})
    assert s.porte == "Demais" and s.mei is True


def test_migracao_marca_existentes(owner_engine):
    with owner_engine.begin() as db:
        cols = {r[1] for r in db.execute(text("PRAGMA table_info(empresas)"))}
    assert {"receita_status", "receita_classificacao", "receita_porte", "receita_mei"} <= cols
