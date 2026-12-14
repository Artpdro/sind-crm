"""Isolamento entre sindicatos: prova automática, rota por rota.

1. CLASSIFICAÇÃO: toda rota de /api tem de estar listada abaixo como ESCOPADA, GLOBAL_SUPER, PUBLICA (ou das duas
   categorias de "usuário/sessão", que só mexem no próprio usuário). Rota nova sem classificação FAZ ESTE TESTE FALHAR:
   quem cria a rota é obrigado a decidir, por escrito, se ela é do sindicato, só do superadmin ou pública.
   A classificação escrita é conferida contra o que a rota realmente exige (árvore de dependências).
2. COMPORTAMENTO: um administrador do sindicato A chama CADA rota escopada usando ids/CNPJ do sindicato B.
   Nada de B pode aparecer na resposta, a resposta tem de ser 404 (nunca 403) e o banco de B não pode mudar um byte.
3. Superadmin sem sindicato ativo recebe 409; trocar de sindicato troca os resultados; sindicato inativo bloqueia.
"""
import re

import pytest
from sqlalchemy import text

from app.main import app
from app.security import permissions, sessions, tenant
from tests.asaas_fake import segredo_app  # noqa: F401  (autouse: APP_SECRET_KEY de teste)
from tests.conftest import ORIGIN, PASSWORD

ESCOPADA = """
POST /api/asaas/empresas/{empresa_id}/cobrancas
PATCH /api/asaas/empresas/{empresa_id}/cobrancas/{pid}
DELETE /api/asaas/empresas/{empresa_id}/cobrancas/{pid}
POST /api/asaas/empresas/{empresa_id}/cobrancas/{pid}/atualizar
GET /api/asaas/empresas/{empresa_id}/cobrancas/{pid}/boleto.pdf
GET /api/asaas/empresas/{empresa_id}/cobrancas/{pid}/linha-digitavel
POST /api/asaas/empresas/{empresa_id}/cobrancas/{pid}/restaurar
POST /api/asaas/empresas/{empresa_id}/enviar
GET /api/asaas/empresas/{empresa_id}/debitos
GET /api/asaas/empresas/{empresa_id}/financeiro
GET /api/asaas/empresas/{empresa_id}/parcelamentos/{iid}/carne.pdf
POST /api/asaas/empresas/{empresa_id}/sincronizar
GET /api/asaas/eventos
GET /api/asaas/falhas
GET /api/asaas/ignorados
GET /api/asaas/painel
POST /api/asaas/sincronizar
GET /api/asaas/status
POST /api/asaas/webhook/registrar
GET /api/cadastros/{nome}
POST /api/cadastros/{nome}
PATCH /api/cadastros/{nome}/{item_id}
DELETE /api/cadastros/{nome}/{item_id}
GET /api/campos
POST /api/campos
PATCH /api/campos/{campo_id}
DELETE /api/campos/{campo_id}
GET /api/dashboard
GET /api/empresas
POST /api/empresas
GET /api/empresas/cnpj/{cnpj:path}
GET /api/empresas/{empresa_id}
PATCH /api/empresas/{empresa_id}
DELETE /api/empresas/{empresa_id}
GET /api/empresas/{empresa_id}/anexos/{anexo_id}
DELETE /api/empresas/{empresa_id}/anexos/{anexo_id}
POST /api/empresas/{empresa_id}/geocodificar
GET /api/empresas/{empresa_id}/interacoes
POST /api/empresas/{empresa_id}/interacoes
POST /api/empresas/{empresa_id}/interacoes/{interacao_id}/anexos
PUT /api/empresas/{empresa_id}/localizacao
POST /api/empresas/{empresa_id}/revisado
GET /api/exportar/empresas.pdf
GET /api/exportar/empresas.xlsx
GET /api/exportar/empresas/{empresa_id}/debitos.pdf
GET /api/exportar/empresas/{empresa_id}/debitos.xlsx
GET /api/exportar/empresas/{empresa_id}/resumo.pdf
GET /api/geocodificacao/diagnostico
POST /api/geocodificacao/lote
POST /api/geocodificacao/reprocessar
GET /api/geocodificacao/resumo
POST /api/geocodificacao/testar
GET /api/grupos
POST /api/grupos
PATCH /api/grupos/{gid}
DELETE /api/grupos/{gid}
GET /api/grupos/{gid}/empresas
POST /api/grupos/{gid}/empresas
POST /api/grupos/{gid}/incluir-busca
POST /api/grupos/{gid}/remover
POST /api/importacoes
GET /api/importacoes
GET /api/importacoes/{imp_id}
POST /api/importacoes/{imp_id}/cancelar
POST /api/importacoes/{imp_id}/confirmar
GET /api/importacoes/{imp_id}/linhas
GET /api/mapa/empresas
GET /api/mapa/empresas/{empresa_id}
GET /api/mapa/proximas
GET /api/receita/cnpj/{cnpj:path}
POST /api/receita/empresas/{empresa_id}/verificar
GET /api/receita/resumo
GET /api/relatorios/atividades
GET /api/relatorios/atividades.pdf
GET /api/relatorios/consulta.pdf
GET /api/relatorios/empresas.pdf
GET /api/relatorios/usuarios
"""
GLOBAL_SUPER = """
GET /api/sindicatos
POST /api/sindicatos
PUT /api/sindicatos/{sid}
DELETE /api/sindicatos/{sid}
PUT /api/sindicatos/{sid}/asaas
POST /api/sindicatos/{sid}/asaas/testar
POST /api/sessao/sindicato
"""
PUBLICA = """
GET /api/health
POST /api/auth/login
POST /api/auth/logout
POST /api/auth/password-reset/request
POST /api/auth/password-reset/confirm
POST /api/asaas/webhook
POST /api/asaas/webhook/{webhook_id}
"""
# Só mexem no PRÓPRIO usuário/sessão (não existe "dado de outro sindicato" para vazar).
PROPRIA_SESSAO = """
GET /api/auth/me
POST /api/auth/refresh
POST /api/auth/change-password
GET /api/sessao/sindicatos
"""
# Gestão de usuários: escopo pelo sindicato do chamador (admin) ou global (superadmin) — ver test_tenant_sessao_usuarios.
USUARIOS = """
GET /api/users
POST /api/users
PATCH /api/users/{user_id}
DELETE /api/users/{user_id}
POST /api/users/{user_id}/senha
"""
# O admin do sindicato registra o aviso da conta do PRÓPRIO sindicato; o superadmin, de qualquer um.
SINDICATO_PROPRIO = """
POST /api/sindicatos/{sid}/asaas/webhook
"""


def _tabela(s):
    return {tuple(l.split(" ", 1)) for l in s.strip().splitlines()}


CLASSES = {"ESCOPADA": _tabela(ESCOPADA), "GLOBAL_SUPER": _tabela(GLOBAL_SUPER), "PUBLICA": _tabela(PUBLICA),
           "PROPRIA_SESSAO": _tabela(PROPRIA_SESSAO), "USUARIOS": _tabela(USUARIOS), "SINDICATO_PROPRIO": _tabela(SINDICATO_PROPRIO)}


def _todas(rs, pre=""):
    for r in rs:
        if type(r).__name__ == "_IncludedRouter":
            yield from _todas(r.original_router.routes, pre + getattr(r.include_context, "prefix", ""))
        elif hasattr(r, "dependant"):
            yield pre + r.path, r


def _dependencias(d, acc):
    """Conjunto de CHAMÁVEIS (não nomes: as dependências de perfil são closures, todas chamadas `dep`)."""
    for s in d.dependencies:
        acc.add(s.call)
        _dependencias(s, acc)
    return acc


def _rotas_api():
    out = {}
    for path, r in _todas(app.routes):
        if path.startswith("/api"):
            for m in r.methods - {"HEAD", "OPTIONS"}:
                out[(m, path)] = _dependencias(r.dependant, set())
    return out


ROTAS = _rotas_api()


def _classe_declarada(rota):
    achadas = [c for c, t in CLASSES.items() if rota in t]
    return achadas


def test_toda_rota_esta_classificada_e_so_uma_vez():
    sem, duplas = [], []
    for rota in sorted(ROTAS):
        c = _classe_declarada(rota)
        if not c:
            sem.append(rota)
        if len(c) > 1:
            duplas.append((rota, c))
    assert not sem, ("Rota nova sem classificação de isolamento (edite tests/test_isolamento_multitenant.py e diga se é "
                     f"ESCOPADA, GLOBAL_SUPER ou PUBLICA): {sem}")
    assert not duplas, duplas
    # o inverso: nada classificado que não exista mais (tabela não pode apodrecer)
    fantasmas = [r for t in CLASSES.values() for r in t if r not in ROTAS]
    assert not fantasmas, f"Classificadas mas inexistentes: {fantasmas}"


def test_classificacao_escrita_bate_com_o_que_a_rota_exige():
    """Uma rota declarada ESCOPADA tem de usar o contexto de sindicato; GLOBAL_SUPER tem de exigir superadmin;
    PUBLICA não pode exigir sessão. Impede declarar 'escopada' sem de fato escopar."""
    erros = []
    for rota, deps in sorted(ROTAS.items()):
        usa_tenant = tenant.tenant in deps
        usa_sessao = bool(deps & {sessions.current_user, sessions.current_user_allow_pending}) or usa_tenant
        usa_super = permissions.so_super in deps
        if rota in CLASSES["ESCOPADA"] and not usa_tenant:
            erros.append(("ESCOPADA sem contexto de sindicato", rota))
        if rota in CLASSES["GLOBAL_SUPER"] and not (usa_super or rota == ("POST", "/api/sessao/sindicato")):
            erros.append(("GLOBAL_SUPER sem exigir superadmin", rota))
        if rota in CLASSES["PUBLICA"] and usa_sessao:
            erros.append(("PUBLICA exigindo sessão", rota))
        if rota in CLASSES["USUARIOS"] | CLASSES["PROPRIA_SESSAO"] and not usa_sessao:
            erros.append(("exige sessão e não exige", rota))
    assert not erros, erros


# ---------------------------------------------------------------- dados de dois sindicatos

MARCA_B = "SEGREDO-DO-SINDICATO-B"
CNPJ_B = "11222333000181"
CNPJ_A = "45997418000153"


@pytest.fixture
def mundo(owner_engine, make_user, make_sindicato, asaas):
    """A (id 1, padrão dos testes) e B, cada um com dados completos. Devolve os ids de B e os logins de A."""
    b = make_sindicato("Sindicato B")
    make_user("admin_a", "admin", sindicato_id=1)
    make_user("comum_a", "comum", sindicato_id=1)
    make_user("admin_b", "admin", sindicato_id=b)
    make_user("super", "superadmin")
    ids = {"sid_b": b}
    # Os DOIS sindicatos têm conta do Asaas (simulado): assim as rotas financeiras chegam até a checagem de isolamento
    # em vez de parar no "sindicato sem conta" (503), que provaria nada.
    from tests.asaas_fake import CHAVE_A, CHAVE_B, gravar_conta
    gravar_conta(owner_engine, 1, CHAVE_A)
    gravar_conta(owner_engine, b, CHAVE_B)
    with owner_engine.begin() as c:
        ub = c.execute(text("SELECT id FROM users WHERE username='admin_b'")).scalar_one()
        ids["eA"] = c.execute(text("INSERT INTO empresas (sindicato_id, nome, cnpj) VALUES (1, 'Empresa da A', :c) RETURNING id"),
                              {"c": CNPJ_A}).scalar_one()
        ids["eB"] = c.execute(text("INSERT INTO empresas (sindicato_id, nome, cnpj, email) VALUES (:s, :n, :c, 'b@b.com') RETURNING id"),
                              {"s": b, "n": f"{MARCA_B} LTDA", "c": CNPJ_B}).scalar_one()
        ids["gB"] = c.execute(text("INSERT INTO categorias (sindicato_id, nome) VALUES (:s, :n) RETURNING id"),
                              {"s": b, "n": f"Grupo {MARCA_B}"}).scalar_one()
        c.execute(text("INSERT INTO empresa_categorias (empresa_id, categoria_id) VALUES (:e, :g)"), {"e": ids["eB"], "g": ids["gB"]})
        ids["iB"] = c.execute(text("INSERT INTO interacoes (sindicato_id, empresa_id, usuario_id, tipo, descricao) "
                                   "VALUES (:s, :e, :u, 'visita', :d) RETURNING id"),
                              {"s": b, "e": ids["eB"], "u": ub, "d": f"visita {MARCA_B}"}).scalar_one()
        ids["aB"] = c.execute(text("INSERT INTO interacao_anexos (interacao_id, empresa_id, usuario_id, nome, mime, tamanho, sha256, conteudo) "
                                   "VALUES (:i, :e, :u, 'foto.png', 'image/png', 3, 'x', :b) RETURNING id"),
                              {"i": ids["iB"], "e": ids["eB"], "u": ub, "b": b"abc"}).scalar_one()
        ids["impB"] = c.execute(text("INSERT INTO importacoes (sindicato_id, usuario_id, nome_arquivo, sha256, tamanho, status) "
                                     "VALUES (:s, :u, :n, 'h', 1, 'previa') RETURNING id"),
                                {"s": b, "u": ub, "n": f"{MARCA_B}.xlsx"}).scalar_one()
        ids["cB"] = c.execute(text("INSERT INTO campos_personalizados (sindicato_id, chave, rotulo, tipo) "
                                   "VALUES (:s, 'campo_b', :r, 'texto') RETURNING id"), {"s": b, "r": f"Campo {MARCA_B}"}).scalar_one()
        ids["sitB"] = c.execute(text("INSERT INTO situacoes (sindicato_id, nome) VALUES (:s, :n) RETURNING id"),
                                {"s": b, "n": f"Situação {MARCA_B}"}).scalar_one()
        c.execute(text("INSERT INTO asaas_clientes (sindicato_id, asaas_id, empresa_id, payload, sincronizado_em) "
                       "VALUES (:s, 'cus_b', :e, '{}', '2026-01-01')"), {"s": b, "e": ids["eB"]})
        c.execute(text("INSERT INTO asaas_parcelamentos (sindicato_id, asaas_id, empresa_id, payload, sincronizado_em) "
                       "VALUES (:s, 'ins_b', :e, '{}', '2026-01-01')"), {"s": b, "e": ids["eB"]})
        c.execute(text("INSERT INTO asaas_cobrancas (sindicato_id, asaas_id, empresa_id, forma, status, valor_centavos, vencimento, payload, sincronizado_em) "
                       "VALUES (:s, 'pay_b', :e, 'BOLETO', 'PENDING', 12345, '2026-02-01', :p, '2026-01-01')"),
                  {"s": b, "e": ids["eB"], "p": f'{{"descricao": "{MARCA_B}"}}'})
        ids["pidB"] = c.execute(text("SELECT id FROM asaas_cobrancas WHERE asaas_id='pay_b'")).scalar() if False else "pay_b"
        ids["iidB"] = "ins_b"
    return ids


def _login(client, username):
    r = client.post("/api/auth/login", json={"username": username, "password": PASSWORD}, headers=ORIGIN)
    assert r.status_code == 200, r.text
    return {**ORIGIN, "X-CSRF-Token": r.json()["csrf_token"]}


def _snapshot_b(owner_engine, sid_b):
    """Tudo que pertence a B, em ordem estável: se qualquer rota mexer, a comparação acusa."""
    tabelas = ["empresas", "categorias", "interacoes", "importacoes", "campos_personalizados", "situacoes", "portes",
               "tipos_empresa", "asaas_clientes", "asaas_parcelamentos", "asaas_cobrancas"]
    out = {}
    with owner_engine.connect() as c:
        for t in tabelas:
            out[t] = [tuple(r) for r in c.execute(text(f"SELECT * FROM {t} WHERE sindicato_id = :s ORDER BY 1"), {"s": sid_b})]
        out["anexos"] = [tuple(r) for r in c.execute(text("SELECT id, interacao_id, nome FROM interacao_anexos ORDER BY id"))]
        out["emp_cat"] = [tuple(r) for r in c.execute(text("SELECT * FROM empresa_categorias WHERE empresa_id IN "
                                                           "(SELECT id FROM empresas WHERE sindicato_id=:s) ORDER BY 1,2"), {"s": sid_b})]
    return out


def _preencher(path, ids):
    mapa = {"empresa_id": ids["eB"], "pid": ids["pidB"], "iid": ids["iidB"], "item_id": ids["sitB"], "campo_id": ids["cB"],
            "anexo_id": ids["aB"], "interacao_id": ids["iB"], "gid": ids["gB"], "imp_id": ids["impB"], "nome": "situacoes",
            "cnpj": CNPJ_B}
    def sub(m):
        return str(mapa[m.group(1)])
    return re.sub(r"\{(\w+)(?::path)?\}", sub, path)


CORPOS = {  # corpos plausíveis (aceitos pelo esquema) para que a recusa venha do ISOLAMENTO, não da validação
    ("PATCH", "/api/empresas/{empresa_id}"): {"nome": "INVADIDA"},
    ("POST", "/api/empresas/{empresa_id}/interacoes"): {"tipo": "visita", "descricao": "invasão"},
    ("PUT", "/api/empresas/{empresa_id}/localizacao"): {"latitude": -8.0, "longitude": -35.0},
    ("PATCH", "/api/grupos/{gid}"): {"nome": "INVADIDO"},
    ("POST", "/api/grupos/{gid}/empresas"): {"empresa_ids": "EB"},
    ("POST", "/api/grupos/{gid}/remover"): {"empresa_ids": "EB"},
    ("PATCH", "/api/cadastros/{nome}/{item_id}"): {"nome": "INVADIDO"},
    ("PATCH", "/api/campos/{campo_id}"): {"rotulo": "INVADIDO"},
    ("POST", "/api/asaas/empresas/{empresa_id}/cobrancas"): {"forma": "BOLETO", "valor": 10.0, "vencimento": "2030-01-01"},
}
# Estas só devolvem 404 quando o recurso é de B; as demais (listas, painéis) devolvem 200 SEM dados de B.
COM_ID_DE_B = re.compile(r"\{(empresa_id|pid|iid|item_id|campo_id|anexo_id|interacao_id|gid|imp_id|cnpj)")


def _corpo(rota, ids, m):
    c = CORPOS.get(rota)
    if c is None:
        return {} if m != "GET" else None
    return {k: ([ids["eB"]] if v == "EB" else v) for k, v in c.items()}


@pytest.mark.parametrize("rota", sorted(CLASSES["ESCOPADA"]), ids=lambda r: f"{r[0]} {r[1]}")
def test_admin_de_a_nao_enxerga_nem_altera_nada_de_b(client, owner_engine, mundo, rota):
    m, path = rota
    h = _login(client, "admin_a")
    antes = _snapshot_b(owner_engine, mundo["sid_b"])
    r = client.request(m, _preencher(path, mundo), json=_corpo(rota, mundo, m), headers=h)
    # 503 = serviço externo indisponível (ex.: Receita sem internet no teste); 500 = erro não tratado, isso nunca pode.
    assert r.status_code != 500, f"{m} {path} quebrou (HTTP 500): {r.text[:200]}"
    corpo = r.content.decode("utf-8", "ignore")
    # a rota por CNPJ devolve o CNPJ que o próprio chamador digitou ("não encontrada"): isso não é vazamento
    cnpj_vaza = CNPJ_B in corpo and "{cnpj" not in path
    assert MARCA_B not in corpo and not cnpj_vaza and "pay_b" not in corpo and "cus_b" not in corpo, \
        f"{m} {path} devolveu dado do sindicato B"
    if COM_ID_DE_B.search(path) and "{cnpj" not in path:
        assert r.status_code in (404, 422), f"{m} {path} com id de B respondeu {r.status_code} (esperado 404)"
    assert _snapshot_b(owner_engine, mundo["sid_b"]) == antes, f"{m} {path} alterou dados do sindicato B"


def test_sindicato_id_no_corpo_e_sempre_recusado(client, mundo):
    h = _login(client, "admin_a")
    r = client.post("/api/empresas", json={"nome": "X", "sindicato_id": mundo["sid_b"]}, headers=h)
    assert r.status_code == 422
    r = client.post("/api/grupos", json={"nome": "G", "sindicato_id": mundo["sid_b"]}, headers=h)
    assert r.status_code == 422
    r = client.post("/api/users", json={"username": "novo.user", "password": PASSWORD, "role": "comum",
                                          "sindicato_id": mundo["sid_b"]}, headers=h)
    assert r.status_code in (403, 422)


def test_sindicato_id_na_query_nao_muda_o_escopo(client, mundo):
    h = _login(client, "admin_a")
    for url in (f"/api/empresas?sindicato_id={mundo['sid_b']}", f"/api/dashboard?sindicato_id={mundo['sid_b']}",
                f"/api/mapa/empresas?sindicato_id={mundo['sid_b']}", f"/api/grupos?sindicato_id={mundo['sid_b']}"):
        r = client.get(url, headers=h)
        assert r.status_code < 500 and MARCA_B not in r.text, url


def test_mesmo_cnpj_em_dois_sindicatos_e_permitido_e_nao_vaza(client, mundo):
    h = _login(client, "admin_a")
    r = client.post("/api/empresas", json={"nome": "Minha empresa com CNPJ igual", "cnpj": CNPJ_B}, headers=h)
    assert r.status_code == 201, r.text
    assert MARCA_B not in r.text
    r = client.get(f"/api/empresas/cnpj/{CNPJ_B}", headers=h)
    assert r.status_code == 200 and MARCA_B not in r.text            # devolve a empresa de A, nunca a de B
    r = client.post("/api/empresas", json={"nome": "Duplicada em A", "cnpj": CNPJ_B}, headers=h)
    assert r.status_code in (409, 422)                               # dentro do MESMO sindicato continua único


def test_listas_de_a_nao_trazem_b_mesmo_buscando_pela_marca(client, mundo):
    h = _login(client, "admin_a")
    for url in ("/api/empresas?q=SEGREDO", f"/api/empresas?q={CNPJ_B}", "/api/grupos", "/api/campos",
                "/api/cadastros/situacoes", "/api/importacoes", "/api/relatorios/usuarios", "/api/dashboard"):
        r = client.get(url, headers=h)
        assert r.status_code == 200 and MARCA_B not in r.text, url
    for q in ("SEGREDO", CNPJ_B):
        r = client.get(f"/api/empresas?q={q}", headers=h)
        assert r.json()["total"] == 0, r.text[:800]
    # contraprova: a MESMA busca, feita por quem é de B, acha a empresa (o filtro funciona; é o escopo que separa)
    r = client.get("/api/empresas?q=SEGREDO", headers=_login(client, "admin_b"))
    assert r.json()["total"] == 1


def test_comum_de_a_tambem_nao_enxerga_b_pelas_exportacoes(client, mundo):
    h = _login(client, "comum_a")
    for url in ("/api/exportar/empresas.xlsx", "/api/exportar/empresas.pdf", "/api/relatorios/empresas.pdf"):
        r = client.get(url, headers=h)
        assert r.status_code == 200 and MARCA_B.encode() not in r.content and b"Sindicato B" not in r.content, url
    r = client.get(f"/api/exportar/empresas/{mundo['eB']}/resumo.pdf", headers=h)
    assert r.status_code == 404


def test_admin_de_a_nao_ve_nem_mexe_em_usuario_de_b(client, owner_engine, mundo):
    h = _login(client, "admin_a")
    with owner_engine.connect() as c:
        ub = c.execute(text("SELECT id FROM users WHERE username='admin_b'")).scalar_one()
        sup = c.execute(text("SELECT id FROM users WHERE username='super'")).scalar_one()
    nomes = [u["username"] for u in client.get("/api/users", headers=h).json()]
    assert "admin_b" not in nomes and "super" not in nomes
    for uid in (ub, sup):
        assert client.patch(f"/api/users/{uid}", json={"is_active": False}, headers=h).status_code == 404
        assert client.delete(f"/api/users/{uid}", headers=h).status_code == 404


def test_admin_de_a_nao_registra_webhook_de_b(client, mundo):
    h = _login(client, "admin_a")
    r = client.post(f"/api/sindicatos/{mundo['sid_b']}/asaas/webhook", json={}, headers=h)
    assert r.status_code in (403, 404)


# ---------------------------------------------------------------- superadmin e sindicato ativo

def test_superadmin_sem_sindicato_ativo_recebe_409_nas_rotas_de_dados(client, mundo, owner_engine):
    h = _login(client, "super")                                   # com 2 sindicatos ativos, começa sem nenhum selecionado
    for url in ("/api/empresas", "/api/dashboard", "/api/grupos", "/api/mapa/empresas", "/api/exportar/empresas.xlsx"):
        r = client.get(url, headers=h)
        assert r.status_code == 409, (url, r.status_code)
        assert r.json()["detail"] == "Selecione um sindicato para continuar."
    # as rotas globais continuam funcionando sem sindicato ativo
    assert client.get("/api/sindicatos", headers=h).status_code == 200


def test_trocar_de_sindicato_troca_os_resultados(client, mundo):
    h = _login(client, "super")
    assert client.post("/api/sessao/sindicato", json={"sindicato_id": mundo["sid_b"]}, headers=h).status_code == 200
    r = client.get("/api/empresas", headers=h)
    assert r.status_code == 200 and MARCA_B in r.text and "Empresa da A" not in r.text
    assert client.post("/api/sessao/sindicato", json={"sindicato_id": 1}, headers=h).status_code == 200
    r = client.get("/api/empresas", headers=h)
    assert "Empresa da A" in r.text and MARCA_B not in r.text
    # id de B enquanto A está ativo: 404, igual a qualquer usuário
    assert client.get(f"/api/empresas/{mundo['eB']}", headers=h).status_code == 404


def test_sindicato_inexistente_ou_inativo_nao_pode_ser_escolhido(client, mundo, owner_engine):
    h = _login(client, "super")
    assert client.post("/api/sessao/sindicato", json={"sindicato_id": 9999}, headers=h).status_code == 404
    with owner_engine.begin() as c:
        c.execute(text("UPDATE sindicatos SET ativo = 0 WHERE id = :s"), {"s": mundo["sid_b"]})
    assert client.post("/api/sessao/sindicato", json={"sindicato_id": mundo["sid_b"]}, headers=h).status_code == 404


def test_sindicato_inativo_bloqueia_login_e_derruba_a_sessao(client, mundo, owner_engine):
    h = _login(client, "admin_b")
    assert client.get("/api/empresas", headers=h).status_code == 200
    with owner_engine.begin() as c:
        c.execute(text("UPDATE sindicatos SET ativo = 0 WHERE id = :s"), {"s": mundo["sid_b"]})
    assert client.get("/api/empresas", headers=h).status_code == 401           # a sessão cai na hora
    r = client.post("/api/auth/login", json={"username": "admin_b", "password": PASSWORD}, headers=ORIGIN)
    assert r.status_code == 401                                                 # e não entra de novo
    # os demais sindicatos seguem normais
    assert client.get("/api/empresas", headers=_login(client, "admin_a")).status_code == 200


# ---------------------------------------------------------------- ataques cruzados: ids de B DENTRO de objetos de A

def _b_inalterado(owner_engine, mundo, antes):
    assert _snapshot_b(owner_engine, mundo["sid_b"]) == antes


def test_ids_de_b_dentro_de_objetos_de_a_sao_recusados(client, owner_engine, mundo):
    """Empresa/grupo/interação DE A apontando para situação, porte, grupo, empresa ou interação DE B: tudo recusado."""
    h = _login(client, "admin_a")
    antes = _snapshot_b(owner_engine, mundo["sid_b"])
    with owner_engine.connect() as c:
        porte_b = c.execute(text("SELECT id FROM portes WHERE sindicato_id = :s LIMIT 1"), {"s": mundo["sid_b"]}).scalar_one()
        tipo_b = c.execute(text("SELECT id FROM tipos_empresa WHERE sindicato_id = :s LIMIT 1"), {"s": mundo["sid_b"]}).scalar_one()
    eA = mundo["eA"]
    # empresa de A com situação / porte / tipo / grupo de B
    for corpo in ({"situacao_id": mundo["sitB"]}, {"porte_id": porte_b}, {"tipo_empresa_id": tipo_b}, {"categoria_ids": [mundo["gB"]]}):
        r = client.patch(f"/api/empresas/{eA}", json=corpo, headers=h)
        assert r.status_code in (404, 422), (corpo, r.status_code, r.text[:150])
    r = client.post("/api/empresas", json={"nome": "Nova de A", "situacao_id": mundo["sitB"]}, headers=h)
    assert r.status_code in (404, 422)
    # interação de A com situação resultante de B
    r = client.post(f"/api/empresas/{eA}/interacoes", json={"tipo": "visita", "descricao": "x", "situacao_resultante_id": mundo["sitB"]}, headers=h)
    assert r.status_code in (404, 422)
    # grupo de A recebendo empresa de B (e o inverso: grupo de B recebendo empresa de A)
    g = client.post("/api/grupos", json={"nome": "Grupo de A"}, headers=h)
    assert g.status_code == 201, g.text
    gA = g.json()["id"]
    r = client.post(f"/api/grupos/{gA}/empresas", json={"empresa_ids": [mundo["eB"]]}, headers=h)
    # o sistema ignora ids que não são do sindicato (igual a id inexistente): nada entra, nada vaza
    assert r.status_code in (404, 422) or (r.status_code == 200 and r.json()["incluidas"] == 0 and r.json()["ignoradas"] == 1), r.text
    assert client.get(f"/api/grupos/{gA}/empresas", headers=h).json()["total"] == 0
    r = client.post(f"/api/grupos/{mundo['gB']}/empresas", json={"empresa_ids": [eA]}, headers=h)
    assert r.status_code == 404
    # anexo: arquivo na interação de B usando a empresa de A, e o contrário
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 32
    r = client.post(f"/api/empresas/{eA}/interacoes/{mundo['iB']}/anexos", files={"arquivo": ("x.png", png, "image/png")}, headers=h)
    assert r.status_code in (404, 422)
    r = client.post(f"/api/empresas/{mundo['eB']}/interacoes/{mundo['iB']}/anexos", files={"arquivo": ("x.png", png, "image/png")}, headers=h)
    assert r.status_code == 404
    # anexo de B lido/removido pelo caminho da empresa de A
    assert client.get(f"/api/empresas/{eA}/anexos/{mundo['aB']}", headers=h).status_code == 404
    assert client.delete(f"/api/empresas/{eA}/anexos/{mundo['aB']}", headers=h).status_code == 404
    # importação de B
    assert client.get(f"/api/importacoes/{mundo['impB']}/linhas", headers=h).status_code == 404
    _b_inalterado(owner_engine, mundo, antes)


def test_defesa_no_banco_barra_vinculo_entre_sindicatos_mesmo_sem_a_api(owner_engine, mundo):
    """Mesmo um bug futuro numa rota não consegue gravar vínculo entre sindicatos: os gatilhos do banco recusam."""
    from sqlalchemy.exc import IntegrityError
    with owner_engine.begin() as c:
        gA = c.execute(text("INSERT INTO categorias (sindicato_id, nome) VALUES (1, 'G da A') RETURNING id")).scalar_one()
    with pytest.raises(IntegrityError, match="outro sindicato"):
        with owner_engine.begin() as c:
            c.execute(text("INSERT INTO empresa_categorias (empresa_id, categoria_id) VALUES (:e, :g)"), {"e": mundo["eB"], "g": gA})
    with pytest.raises(IntegrityError, match="outro sindicato"):
        with owner_engine.begin() as c:
            c.execute(text("UPDATE empresas SET situacao_id = :s WHERE id = :e"), {"s": mundo["sitB"], "e": mundo["eA"]})
