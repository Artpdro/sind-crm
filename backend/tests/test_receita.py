"""Consulta da situação cadastral do CNPJ na Receita Federal (aba Consultar). Nunca acessa a internet: servidor falso."""
import io
import json
import urllib.error

import pytest

from app.modules.receita import client as rc

CNPJ = "11222333000181"  # DV válido


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def servidor(respostas: dict):
    """respostas: {pedaço da URL: dict (200) | int (código HTTP de erro) | Exception}. Guarda as URLs pedidas."""
    pedidas = []

    def abrir(req, timeout=None):
        pedidas.append(req.full_url)
        for chave, r in respostas.items():
            if chave in req.full_url:
                if isinstance(r, Exception):
                    raise r
                if isinstance(r, int):
                    raise urllib.error.HTTPError(req.full_url, r, "erro", {}, None)
                return _Resp(json.dumps(r).encode())
        raise OSError("destino não esperado")
    abrir.pedidas = pedidas
    return abrir


@pytest.fixture(autouse=True)
def _sem_dns(monkeypatch):
    monkeypatch.setattr(rc, "validar_destino", lambda url: None)  # sem resolver DNS nos testes


def usar(abrir, **kw):
    rc._instancia = rc.ConsultaReceita(abrir=abrir, **kw)
    return rc._instancia


BRASILAPI = {"cnpj": CNPJ, "razao_social": "EMPRESA TESTE LTDA", "nome_fantasia": "TESTE", "situacao_cadastral": 2,
             "descricao_situacao_cadastral": "ATIVA", "data_situacao_cadastral": "2005-11-03", "municipio": "PAULISTA",
             "uf": "PE", "descricao_motivo_situacao_cadastral": "SEM MOTIVO", "data_inicio_atividade": "1999-01-10"}


@pytest.mark.parametrize("entrada,nome,cls", [
    ("ATIVA", "ATIVA", "ativa"), ("Ativa", "ATIVA", "ativa"), ("INAPTA", "INAPTA", "inapta"),
    ("BAIXADA", "BAIXADA", "inativa"), ("Suspensa", "SUSPENSA", "inativa"), ("NULA", "NULA", "inativa"),
    ("08", "BAIXADA", "inativa"), ("4", "INAPTA", "inapta"), ("", "DESCONHECIDA", "desconhecida"),
])
def test_classificacao(entrada, nome, cls):
    assert rc.classificar(entrada) == (nome, cls)


def test_consulta_ativa_pela_api(login):
    c, _ = login(role="visualizador")  # qualquer perfil pode consultar
    usar(servidor({"brasilapi": BRASILAPI}))
    r = c.get("/api/receita/cnpj/11.222.333/0001-81")
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["classificacao"] == "ativa" and j["situacao"] == "ATIVA" and j["fonte"] == "BrasilAPI"
    assert j["razao_social"] == "EMPRESA TESTE LTDA" and j["data_situacao"] == "2005-11-03" and j["uf"] == "PE"
    assert r.headers["Cache-Control"] == "no-store"


def test_inapta_e_baixada(login):
    c, _ = login()
    usar(servidor({"brasilapi": {**BRASILAPI, "descricao_situacao_cadastral": "INAPTA", "situacao_cadastral": 4}}))
    assert c.get(f"/api/receita/cnpj/{CNPJ}").json()["classificacao"] == "inapta"
    usar(servidor({"brasilapi": {**BRASILAPI, "descricao_situacao_cadastral": "BAIXADA", "situacao_cadastral": 8}}))
    j = c.get(f"/api/receita/cnpj/{CNPJ}").json()
    assert j["classificacao"] == "inativa" and j["situacao"] == "BAIXADA"


def test_cai_para_o_proximo_servico(login):
    c, _ = login()
    ab = servidor({"brasilapi": 503, "receitaws": {"status": "OK", "nome": "X LTDA", "situacao": "BAIXADA",
                                                   "data_situacao": "31/12/2020", "motivo_situacao": "EXTINCAO"}})
    usar(ab)
    j = c.get(f"/api/receita/cnpj/{CNPJ}").json()
    assert j["fonte"] == "ReceitaWS" and j["classificacao"] == "inativa" and j["data_situacao"] == "2020-12-31"
    assert len(ab.pedidas) == 2


def test_terceiro_servico_cnpjws(login):
    c, _ = login()
    usar(servidor({"brasilapi": 429, "receitaws": 429, "publica.cnpj.ws": {
        "razao_social": "Y SA", "estabelecimento": {"situacao_cadastral": "Inapta", "data_situacao_cadastral": "2019-05-01",
                                                    "motivo_situacao_cadastral": {"descricao": "OMISSAO DE DECLARACOES"},
                                                    "cidade": {"nome": "Olinda"}, "estado": {"sigla": "PE"}}}}))
    j = c.get(f"/api/receita/cnpj/{CNPJ}").json()
    assert j["fonte"] == "CNPJ.ws" and j["classificacao"] == "inapta" and j["motivo_situacao"] == "OMISSAO DE DECLARACOES"
    assert j["municipio"] == "Olinda"


def test_nao_encontrado(login):
    c, _ = login()
    usar(servidor({"brasilapi": 404, "receitaws": {"status": "ERROR", "message": "CNPJ inválido"}, "cnpj.ws": 404}))
    r = c.get(f"/api/receita/cnpj/{CNPJ}")
    assert r.status_code == 404 and r.json()["encontrado"] is False


def test_todos_fora_do_ar_nao_diz_inexistente(login):
    c, _ = login()
    usar(servidor({"brasilapi": 500, "receitaws": OSError("x"), "cnpj.ws": 502}))
    r = c.get(f"/api/receita/cnpj/{CNPJ}")
    assert r.status_code == 503 and "Receita" in r.json()["detail"]


def test_cnpj_invalido_nao_chama_servico(login):
    c, _ = login()
    ab = usar(servidor({"brasilapi": BRASILAPI}))._abrir
    assert c.get("/api/receita/cnpj/11222333000180").status_code == 422  # DV errado
    assert c.get("/api/receita/cnpj/abc").status_code == 422
    assert c.get("/api/receita/cnpj/" + "1" * 31).status_code == 422
    assert ab.pedidas == []


def test_exige_login(client):
    assert client.get(f"/api/receita/cnpj/{CNPJ}").status_code == 401


def test_cache_e_atualizar(login):
    c, _ = login()
    ab = servidor({"brasilapi": BRASILAPI})
    usar(ab)
    c.get(f"/api/receita/cnpj/{CNPJ}")
    c.get(f"/api/receita/cnpj/{CNPJ}")
    assert len(ab.pedidas) == 1  # a segunda veio do cache
    c.get(f"/api/receita/cnpj/{CNPJ}?atualizar=true")
    assert len(ab.pedidas) == 2


def test_limite_por_usuario(login):
    c, _ = login()
    usar(servidor({"brasilapi": BRASILAPI}))
    codigos = [c.get(f"/api/receita/cnpj/{CNPJ}").status_code for _ in range(21)]
    assert codigos[:20] == [200] * 20 and codigos[20] == 429


def test_cnpj_so_entra_normalizado_na_url():
    ab = servidor({"brasilapi": BRASILAPI})
    with pytest.raises(ValueError):
        rc.ConsultaReceita(abrir=ab).consultar("../../x")
    rc.ConsultaReceita(abrir=ab).consultar(CNPJ)
    assert ab.pedidas == [f"https://brasilapi.com.br/api/cnpj/v1/{CNPJ}"]


def test_destino_interno_bloqueado(monkeypatch):
    from app.modules.geocoding.client import validar_destino
    monkeypatch.setattr(rc, "validar_destino", validar_destino)
    monkeypatch.setitem(rc.PROVEDORES, "brasilapi", ("https://127.0.0.1/{cnpj}", rc._brasilapi))
    ab = servidor({"127.0.0.1": BRASILAPI})
    with pytest.raises(rc.ReceitaIndisponivel):
        rc.ConsultaReceita(["brasilapi"], abrir=ab).consultar(CNPJ)
    assert ab.pedidas == []


def test_desligada(login):
    from app.config import get_settings
    c, _ = login()
    get_settings().receita_consulta = False
    try:
        assert c.get(f"/api/receita/cnpj/{CNPJ}").status_code == 503
    finally:
        get_settings().receita_consulta = True
