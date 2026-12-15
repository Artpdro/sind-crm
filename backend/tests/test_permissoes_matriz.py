"""Matriz de autorização: percorre TODAS as rotas da API e confirma, no servidor, quem pode o quê.

- Sem login: tudo (exceto login/recuperação/health/webhook) responde 401.
- Usuário Comum: qualquer rota que altera dados responde 403 (mesmo chamando o endpoint direto, com CSRF válido).
- Administrador: não recebe 403 em nenhuma delas.
Se alguém criar uma rota nova sem declarar permissão, este teste falha.
"""
import re

import pytest

from app.main import app
from app.security import permissions

LIVRES = {  # rotas públicas por desenho (autenticam por outro meio ou ainda não há sessão)
    ("GET", "/api/health"), ("POST", "/api/auth/login"), ("POST", "/api/auth/logout"), ("GET", "/api/auth/me"),
    ("POST", "/api/auth/refresh"), ("POST", "/api/auth/change-password"),
    ("POST", "/api/auth/password-reset/request"), ("POST", "/api/auth/password-reset/confirm"),
    ("POST", "/api/asaas/webhook"),  # autenticado por token próprio (testado em test_asaas_clientes)
    ("POST", "/api/asaas/webhook/{webhook_id}"),  # idem, por conta/sindicato (testado em test_asaas_multiconta)
}
# O Usuário Comum REGISTRA (só acrescenta): visita/observação e anexo à própria interação. Comportamento em test_comum_registra.py.
COMUM_REGISTRA = {("POST", "/api/empresas/{empresa_id}/interacoes"), ("POST", "/api/empresas/{empresa_id}/interacoes/{interacao_id}/anexos")}
# Rotas exclusivas do superadmin (gerir sindicatos, chaves do Asaas, trocar de sindicato): administrador e comum levam 403.
SO_SUPER = {"/api/sessao/sindicato"}


def _so_super(path):
    if path.endswith("/asaas/webhook"):   # exceção por desenho: o admin registra o aviso da conta do PRÓPRIO sindicato
        return False
    return path.startswith("/api/sindicatos") or path in SO_SUPER


def _corpo(m, path):
    if path == "/api/sessao/sindicato":
        return {"sindicato_id": 1}   # corpo válido: a recusa tem de vir da autorização, não da validação
    return {} if m != "GET" else None
# Rotas de leitura que, por conterem dados técnicos/administrativos, são só do administrador.
LEITURA_SO_ADMIN = {"/api/users", "/api/importacoes", "/api/asaas/status", "/api/asaas/ignorados", "/api/asaas/falhas",
                    "/api/asaas/eventos", "/api/geocodificacao/diagnostico"}


def _rotas():
    def todas(rs, pre=""):
        for r in rs:
            if type(r).__name__ == "_IncludedRouter":
                yield from todas(r.original_router.routes, pre + getattr(r.include_context, "prefix", ""))
            elif hasattr(r, "dependant"):
                yield pre + r.path, r
    out = []
    for path, r in todas(app.routes):
        if not path.startswith("/api"):
            continue
        for m in r.methods - {"HEAD", "OPTIONS"}:
            if (m, path) not in LIVRES:
                out.append((m, path))
    return sorted(out)


def _url(path):
    return re.sub(r"\{[^}]+\}", "1", path).replace("1:path", "1")


ROTAS = _rotas()


def test_ha_rotas_para_testar():
    assert len(ROTAS) > 60


@pytest.mark.parametrize("m,path", ROTAS)
def test_sem_login_nega(client, m, path):
    r = client.request(m, _url(path), json=_corpo(m, path))
    assert r.status_code == 401, (m, path, r.status_code)


@pytest.mark.parametrize("m,path", [x for x in ROTAS if (x[0] != "GET" or x[1] in LEITURA_SO_ADMIN) and x not in COMUM_REGISTRA])
def test_usuario_comum_nao_altera_nem_ve_area_administrativa(login, m, path):
    c, h = login("comum1", "comum")
    r = c.request(m, _url(path), json=_corpo(m, path), headers=h)
    assert r.status_code == 403, f"{m} {path} -> {r.status_code} (usuário comum deveria ser barrado)"


@pytest.mark.parametrize("m,path", [x for x in ROTAS if x[0] != "GET" or x[1] in LEITURA_SO_ADMIN])
def test_administrador_passa_pela_autorizacao(login, m, path):
    if path.endswith("/logout"):
        pytest.skip()
    if _so_super(path):
        # administrador de sindicato NÃO passa aqui; quem passa é o superadmin
        c, h = login("adm", "admin")
        r = c.request(m, _url(path), json=_corpo(m, path), headers=h)
        assert r.status_code == 403, f"{m} {path} -> {r.status_code}: administrador de sindicato não pode (só superadmin)"
        c, h = login("sup", "superadmin")
    else:
        c, h = login("adm", "admin")
    r = c.request(m, _url(path), json=_corpo(m, path), headers=h)
    assert r.status_code != 403, f"{m} {path} -> 403 para quem deveria passar"


def test_consultas_e_relatorios_liberados_ao_usuario_comum(login):
    c, h = login("comum1", "comum")
    for p in ["/api/dashboard", "/api/empresas", "/api/grupos", "/api/mapa/empresas", "/api/asaas/painel", "/api/cadastros/situacoes"]:
        assert c.get(p).status_code == 200, p
    # PDF da lista: banco vazio => 404 (autorizado, só não há empresas); o que importa é não ser 401/403
    assert c.get("/api/relatorios/empresas.pdf").status_code in (200, 404)


def test_papel_desconhecido_nao_tem_nenhuma_permissao():
    for perm in permissions.Perm:
        assert not permissions.tem("operador", perm) and not permissions.tem(None, perm) and not permissions.tem("", perm)
    assert permissions.tem("comum", permissions.Perm.EXPORTAR) and not permissions.tem("comum", permissions.Perm.ESCREVER)
    assert permissions.tem("comum", permissions.Perm.REGISTRAR) and not permissions.tem("comum", permissions.Perm.ADMINISTRAR)
    # administrador de sindicato tem tudo, menos o que é global (sindicatos e chaves do Asaas)
    assert all(permissions.tem("admin", p) for p in permissions.Perm if p is not permissions.Perm.GLOBAL)
    assert not permissions.tem("admin", permissions.Perm.GLOBAL) and not permissions.tem("comum", permissions.Perm.GLOBAL)
    assert all(permissions.tem("superadmin", p) for p in permissions.Perm)
