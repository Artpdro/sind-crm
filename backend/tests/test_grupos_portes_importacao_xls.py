"""Grupos (antes 'categorias'), portes da Receita (MEI/ME/EPP/Demais), ordenação, tipos de interação no relatório e importação .xls."""
import io
import sqlite3

import pytest
from sqlalchemy import create_engine, text

from app.schema import MIGRACOES, init_db
from tests.test_importacao import C1, C2, C3, confirmar, empresas, enviar, fmt

xlwt = pytest.importorskip("xlwt")


def _porte(owner_engine, nome):
    with owner_engine.begin() as db:
        return db.execute(text("SELECT id FROM portes WHERE nome = :n"), {"n": nome}).scalar_one()


def nova(c, h, nome, **kw):
    r = c.post("/api/empresas", json={"nome": nome, **kw}, headers=h)
    assert r.status_code == 201, r.text
    return r.json()["id"]


# ───────── Portes ─────────
def test_portes_sao_os_da_receita(login):
    c, _ = login()
    assert sorted(p["nome"] for p in c.get("/api/cadastros/portes").json()) == ["Demais", "EPP", "ME", "MEI"]


def test_migracao_converte_portes_antigos_e_preenche_pela_receita(tmp_path):
    arq = tmp_path / "velho.db"
    con = sqlite3.connect(arq)
    for v, sql in MIGRACOES[:7]:
        con.executescript(sql)
    ids = {n: i for i, n in con.execute("SELECT id, nome FROM portes")}
    ins = "INSERT INTO empresas (nome, porte_id, receita_porte, receita_mei, receita_status) VALUES (?, ?, ?, ?, 'ok')"
    for nome, p, rp, mei in (("micro", ids["Microempresa"], None, None), ("peq", ids["Pequena"], None, None), ("media", ids["Média"], None, None),
                             ("grande", ids["Grande"], None, None), ("mei", ids["Microempresa"], "Microempresa", 1),
                             ("so_receita", None, "Demais", 0), ("so_receita_epp", None, "Empresa de Pequeno Porte", 0), ("nada", None, None, None)):
        con.execute(ins, (nome, p, rp, mei))
    con.execute("INSERT INTO categorias (nome, ativa) VALUES ('Antiga inativa', 0)")
    con.commit()
    con.close()
    eng = create_engine(f"sqlite:///{arq}")
    assert init_db(eng)
    with eng.begin() as db:
        assert sorted(db.execute(text("SELECT nome FROM portes")).scalars()) == ["Demais", "EPP", "ME", "MEI"]
        r = dict(db.execute(text("SELECT e.nome, p.nome FROM empresas e LEFT JOIN portes p ON p.id = e.porte_id")).all())
        assert r == {"micro": "ME", "peq": "EPP", "media": "Demais", "grande": "Demais", "mei": "MEI", "so_receita": "Demais",
                     "so_receita_epp": "EPP", "nada": None}
        assert db.execute(text("SELECT ativa FROM categorias")).scalar_one() == 1
    eng.dispose()


# ───────── Grupos ─────────
def test_grupos_criar_incluir_retirar_apagar(login, owner_engine):
    c, h = login()
    a, b, x = nova(c, h, "Alfa"), nova(c, h, "Beta"), nova(c, h, "Xis")
    g = c.post("/api/grupos", json={"nome": "Associadas 2026"}, headers=h)
    assert g.status_code == 201 and g.json()["total"] == 0
    gid = g.json()["id"]
    assert c.post("/api/grupos", json={"nome": "ASSOCIADAS 2026"}, headers=h).status_code == 409
    r = c.post(f"/api/grupos/{gid}/empresas", json={"empresa_ids": [a, b, a, 999999]}, headers=h).json()
    assert r["incluidas"] == 2 and r["ignoradas"] == 1 and r["grupo"]["total"] == 2
    assert c.post(f"/api/grupos/{gid}/empresas", json={"empresa_ids": [a]}, headers=h).json()["ja_estavam"] == 1
    assert [e["nome"] for e in c.get(f"/api/grupos/{gid}/empresas").json()["itens"]] == ["Alfa", "Beta"]
    assert [e["nome"] for e in c.get(f"/api/grupos/{gid}/empresas?q=bet").json()["itens"]] == ["Beta"]
    # filtro da aba Empresas
    assert sorted(e["nome"] for e in c.get(f"/api/empresas?categoria_id={gid}").json()["itens"]) == ["Alfa", "Beta"]
    # retirar muda a versão (o formulário aberto não sobrescreve sem perceber)
    v = c.get(f"/api/empresas/{a}").json()["version"]
    assert c.post(f"/api/grupos/{gid}/remover", json={"empresa_ids": [a]}, headers=h).json()["retiradas"] == 1
    assert c.get(f"/api/empresas/{a}").json()["version"] == v + 1
    assert c.patch(f"/api/grupos/{gid}", json={"nome": "Sócias"}, headers=h).json()["nome"] == "Sócias"
    assert c.delete(f"/api/grupos/{gid}", headers=h).json() == {"apagado": True, "empresas_retiradas": 1}
    assert c.get("/api/grupos").json() == [] and len(empresas(owner_engine)) == 3  # nenhuma empresa apagada
    with owner_engine.begin() as db:
        acoes = set(db.execute(text("SELECT action FROM audit_log WHERE action LIKE 'grupo_%'")).scalars())
    assert acoes == {"grupo_criado", "grupo_empresas_incluidas", "grupo_empresas_retiradas", "grupo_renomeado", "grupo_apagado"}
    assert x


def test_incluir_todas_da_busca(login, owner_engine):
    c, h = login()
    for n, cid in (("A", "Paulista"), ("B", "Paulista"), ("C", "Olinda")):
        nova(c, h, n, cidade=cid)
    gid = c.post("/api/grupos", json={"nome": "Paulista"}, headers=h).json()["id"]
    assert c.post(f"/api/grupos/{gid}/incluir-busca", headers=h).status_code == 422  # sem filtro: não inclui o banco inteiro
    assert c.post(f"/api/grupos/{gid}/incluir-busca?cidade=paulista", headers=h).json()["incluidas"] == 2
    assert c.post(f"/api/grupos/{gid}/incluir-busca?cidade=paulista", headers=h).json()["incluidas"] == 0


def test_grupos_permissoes(login, client, make_user):
    c, h = login()
    gid = c.post("/api/grupos", json={"nome": "G"}, headers=h).json()["id"]
    e = nova(c, h, "E")
    c.post("/api/auth/logout", headers=h)
    v, hv = login(username="vera", role="visualizador")
    assert v.get("/api/grupos").status_code == 200 and v.get(f"/api/grupos/{gid}/empresas").status_code == 200
    assert v.post("/api/grupos", json={"nome": "X"}, headers=hv).status_code == 403
    assert v.post(f"/api/grupos/{gid}/empresas", json={"empresa_ids": [e]}, headers=hv).status_code == 403
    assert v.delete(f"/api/grupos/{gid}", headers=hv).status_code == 403
    assert v.post(f"/api/grupos/{gid}/empresas", json={"empresa_ids": [e]}).status_code == 403  # sem CSRF


# ───────── Ordenação ─────────
def test_ordenacao_da_lista(login):
    c, h = login()
    for n, f in (("banana", "Zeta"), ("Ábaco", None), ("12.345.678 FULANO", "Alfa"), ("carro", "Beta")):
        nova(c, h, n, nome_fantasia=f)
    nomes = lambda o: [e["nome"] for e in c.get(f"/api/empresas?ordem={o}").json()["itens"]]  # noqa: E731
    assert nomes("nome") == ["Ábaco", "banana", "carro", "12.345.678 FULANO"]  # acento/maiúscula não importam; números no fim
    assert nomes("nome_desc") == ["12.345.678 FULANO", "carro", "banana", "Ábaco"]
    assert nomes("fantasia") == ["12.345.678 FULANO", "carro", "banana", "Ábaco"]  # Alfa, Beta, Zeta; sem fantasia no fim
    assert nomes("recentes")[0] == "carro"
    assert c.get("/api/empresas?ordem=x").status_code == 422


# ───────── Relatório: tipos de interação ─────────
def test_relatorio_escolhe_tipos_de_interacao(login):
    c, h = login()
    e = nova(c, h, "E")
    for t in ("ligacao", "visita", "email"):
        assert c.post(f"/api/empresas/{e}/interacoes", json={"tipo": t, "descricao": t}, headers=h).status_code == 201
    from datetime import date, timedelta
    per = f"inicio={(date.today() - timedelta(days=2)).isoformat()}&fim={(date.today() + timedelta(days=1)).isoformat()}"
    tot = lambda q: c.get(f"/api/relatorios/atividades?{per}{q}").json()["resumo"]["total"]  # noqa: E731
    assert tot("") == 3
    assert tot("&tipo=visita") == 1 and tot("&tipo=visita&tipo=email") == 2
    assert tot("".join(f"&tipo={t}" for t in ("ligacao", "whatsapp", "email", "visita", "reuniao", "atendimento", "outro"))) == 3
    assert c.get(f"/api/relatorios/atividades?{per}&tipo=nada").status_code == 422
    r = c.get(f"/api/relatorios/atividades.pdf?{per}&tipo=visita&tipo=email")
    assert r.status_code == 200 and r.content.startswith(b"%PDF")


# ───────── Importação .xls (modelo "CPF ou CNPJ") ─────────
CAB_WOW = ["Identificador externo", "Nome", "Email", "Emails adicionais", "Celular", "Empresa", "CPF ou CNPJ", "Fone", "Rua", "Número",
           "Complemento", "Bairro", "Cidade", "CEP", "Estado", "Valor vencido", "Valor pago", "Valor a vencer"]


def xls(linhas, cab=CAB_WOW) -> bytes:
    wb = xlwt.Workbook()
    ws = wb.add_sheet("Sheet0")
    for j, v in enumerate(cab):
        ws.write(0, j, v)
    for i, linha in enumerate(linhas, 1):
        for j, v in enumerate(linha):
            if v not in (None, ""):
                ws.write(i, j, v)
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def wow(nome="HAPPY KIDS BRINQUEDOS LTDA", fantasia="HAPPY KIDS", doc=None, **kw):
    d = {"Nome": nome, "Email": "contato@happy.com", "Celular": "87991384045", "Empresa": fantasia, "CPF ou CNPJ": doc if doc is not None else C1,
         "Rua": "R GENERAL DANTAS BARRETO", "Número": "38", "Bairro": "SANTO ANTONIO", "Cidade": "Garanhuns - Pernambuco", "CEP": "55293465",
         "Estado": "PE", "Valor vencido": "R$ 0,00", "Valor pago": "R$ 700,00", **kw}
    return [d.get(k, "") for k in CAB_WOW]


def test_importa_planilha_xls_do_modelo_cpf_ou_cnpj(login, owner_engine):
    c, h = login("adm", "admin")
    r = enviar(c, h, xls([wow(), wow(nome="FULANO DE TAL", fantasia="", doc="198.827.424-91"), wow(nome="NUMERICO", doc=float(C2))]),
               nome="CLIENTES_TESTE.xls", mime="application/vnd.ms-excel")
    assert r.status_code == 201, r.text
    imp = r.json()
    assert imp["resumo"]["novas"] == 3 and imp["resumo"]["rejeitadas"] == 0
    assert set(imp["resumo"]["cabecalhos_ignorados"]) == {"Identificador externo", "Valor vencido", "Valor pago", "Valor a vencer"}
    assert confirmar(c, h, imp).status_code == 200
    a, cpf, num = empresas(owner_engine)
    assert (a["nome"], a["nome_fantasia"], a["cnpj"], a["cidade"], a["estado"]) == ("HAPPY KIDS BRINQUEDOS LTDA", "HAPPY KIDS", C1, "Garanhuns", "PE")
    assert cpf["cnpj"] is None and cpf["precisa_revisao"] == 1 and "CPF" in cpf["motivos_revisao"]
    assert num["cnpj"] == C2  # CNPJ gravado como número na célula


def test_importa_porte_e_grupos(login, owner_engine):
    c, h = login("adm", "admin")
    gid = c.post("/api/grupos", json={"nome": "Lojistas"}, headers=h).json()["id"]
    cab = CAB_WOW + ["Porte", "Grupo"]
    imp = enviar(c, h, xls([wow() + ["EPP", "lojistas; Centro"], wow(nome="B", doc=C2) + ["Microempreendedor Individual", ""],
                            wow(nome="C", doc=C3) + ["Gigante", ""]], cab=cab), nome="p.xls").json()
    assert any("1 grupo(s) novo(s)" in a and "Centro" in a for a in imp["resumo"]["avisos"])
    res = confirmar(c, h, imp).json()["resultado"]
    assert res["criadas"] == 3 and res["grupos_criados"] == 1
    with owner_engine.begin() as db:
        portes = dict(db.execute(text("SELECT e.nome, p.nome FROM empresas e LEFT JOIN portes p ON p.id = e.porte_id")).all())
        grupos = sorted(db.execute(text("SELECT c.nome FROM empresa_categorias ec JOIN categorias c ON c.id = ec.categoria_id")).scalars())
    assert portes == {"HAPPY KIDS BRINQUEDOS LTDA": "EPP", "B": "MEI", "C": None}  # 'Gigante' não é porte: ignorado com aviso
    assert grupos == ["Centro", "Lojistas"]
    # reimportar acrescenta grupo e corrige porte, sem tirar a empresa dos grupos que já tem
    imp = enviar(c, h, xls([wow() + ["ME", "Novos"]], cab=cab), nome="p.xls").json()
    assert imp["resumo"]["para_atualizar"] == 1
    assert confirmar(c, h, imp, modo="atualizar").json()["resultado"]["atualizadas"] == 1
    with owner_engine.begin() as db:
        e = db.execute(text("SELECT id, (SELECT nome FROM portes WHERE id = porte_id) FROM empresas WHERE cnpj = :c"), {"c": C1}).one()
        assert e[1] == "ME"
        assert sorted(db.execute(text("SELECT c.nome FROM empresa_categorias ec JOIN categorias c ON c.id = ec.categoria_id WHERE ec.empresa_id = :e"),
                                 {"e": e[0]}).scalars()) == ["Centro", "Lojistas", "Novos"]
    assert gid


def test_xls_corrompido_ou_falso(login):
    c, h = login("adm", "admin")
    assert enviar(c, h, b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"lixo" * 200, nome="x.xls").status_code == 422
    assert enviar(c, h, b"texto qualquer", nome="x.xls").status_code == 422
    assert enviar(c, h, xls([wow()], cab=["Nome", "Empresa"]), nome="x.xls").status_code == 422  # cabeçalhos faltando
    assert enviar(c, h, xls([wow()], cab=["Nome", "Nome da Empresa"] + CAB_WOW[2:]), nome="x.xls").status_code == 422  # coluna repetida
