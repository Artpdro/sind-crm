"""Versão local (INICIAR.bat): o servidor entrega as telas compiladas e os scripts de usuários funcionam."""
import pytest
from sqlalchemy import text

from app.config import get_settings
from scripts import admin
from scripts.iniciar import _ler_env


@pytest.fixture
def telas(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<!doctype html><div id=root></div>", encoding="utf-8")
    (tmp_path / "assets" / "app-123.js").write_text("console.log(1)", encoding="utf-8")
    (tmp_path / "favicon.png").write_bytes(b"\x89PNG")
    (tmp_path.parent / "segredo.txt").write_text("NAO PODE SAIR", encoding="utf-8")
    s = get_settings()
    antigo, s.frontend_dist = s.frontend_dist, str(tmp_path)
    yield tmp_path
    s.frontend_dist = antigo


def test_rotas_do_react_devolvem_a_tela(client, telas):
    for caminho in ("/", "/empresas", "/empresas/12/editar", "/mapa"):
        r = client.get(caminho)
        assert r.status_code == 200 and "id=root" in r.text, caminho
        assert r.headers["content-type"].startswith("text/html")
        assert "script-src 'self'" in r.headers["content-security-policy"]


def test_arquivos_com_tipo_correto_e_cache(client, telas):
    r = client.get("/assets/app-123.js")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/javascript")  # no Windows viria text/plain
    assert "immutable" in r.headers["cache-control"]
    assert client.get("/favicon.png").headers["content-type"] == "image/png"
    assert client.get("/assets/nao-existe.js").status_code == 404


def test_api_continua_json_e_sem_cache(client, telas):
    r = client.get("/api/rota-que-nao-existe")
    assert r.status_code == 404 and r.headers["content-type"].startswith("application/json")
    assert client.get("/api/health").json() == {"status": "ok"}
    assert client.get("/api/health").headers["content-security-policy"].startswith("default-src 'none'")


@pytest.mark.parametrize("caminho", ["/../segredo.txt", "/%2e%2e/segredo.txt", "/assets/../../segredo.txt", "/..%2fsegredo.txt"])
def test_nao_sai_da_pasta_das_telas(client, telas, caminho):
    r = client.get(caminho)
    assert "NAO PODE SAIR" not in r.text


def test_sem_telas_compiladas_avisa(client, tmp_path):
    s = get_settings()
    antigo, s.frontend_dist = s.frontend_dist, str(tmp_path / "vazio")
    try:
        r = client.get("/empresas")
        assert r.status_code == 404 and "npm run build" in r.json()["detail"]
    finally:
        s.frontend_dist = antigo


def test_cli_cria_usuario_com_perfil_e_login(client, owner_engine):
    admin.criar_usuario("maria.op", "Outra-Senha-456", "admin", "maria@ex.com", "Maria", trocar_senha=False,
                        sindicato="sindicato-teste")
    r = client.post("/api/auth/login", json={"username": "maria.op", "password": "Outra-Senha-456"})
    assert r.status_code == 200 and r.json()["user"]["role"] == "admin"
    with owner_engine.begin() as db:
        assert db.execute(text("SELECT count(*) FROM audit_log WHERE action = 'usuario_criado_via_cli'")).scalar_one() == 1


def test_cli_exige_troca_de_senha_por_padrao(owner_engine):
    admin.criar_usuario("vis.um", "Senha-Forte-789", "comum", sindicato="sindicato-teste")
    with owner_engine.begin() as db:
        assert db.execute(text("SELECT must_change_password FROM users WHERE username = 'vis.um'")).scalar_one() == 1


@pytest.mark.parametrize("args,erro", [
    (("ab", "Senha-Forte-123", "superadmin"), "Nome de usuário inválido"),
    (("joão", "Senha-Forte-123", "superadmin"), "Nome de usuário inválido"),
    (("pedro", "curta", "superadmin"), "senha"),
    (("pedro", "Senha-Forte-123", "chefe"), "Perfil inválido"),
])
def test_cli_valida_entradas(args, erro):
    with pytest.raises(admin.ErroUsuario, match=f"(?i){erro}"):
        admin.criar_usuario(*args)


def test_cli_nao_duplica_usuario_nem_email():
    admin.criar_usuario("ana", "Senha-Forte-123", "superadmin", "ana@ex.com")
    with pytest.raises(admin.ErroUsuario, match="Já existe"):
        admin.criar_usuario("ANA", "Senha-Forte-123", "superadmin")
    with pytest.raises(admin.ErroUsuario, match="e-mail"):
        admin.criar_usuario("ana2", "Senha-Forte-123", "superadmin", "ANA@ex.com")


def test_cli_valida_sindicato_e_perfil():
    with pytest.raises(admin.ErroUsuario, match="Informe o sindicato"):
        admin.criar_usuario("pedro", "Senha-Forte-123", "admin")
    with pytest.raises(admin.ErroUsuario, match="não pertence"):
        admin.criar_usuario("pedro", "Senha-Forte-123", "superadmin", sindicato="sindicato-teste")
    with pytest.raises(admin.ErroUsuario, match="não encontrado"):
        admin.criar_usuario("pedro", "Senha-Forte-123", "comum", sindicato="nao-existe")


def test_cli_nao_desativa_unico_admin_e_desativar_bloqueia_login(client):
    admin.criar_usuario("chefe", "Senha-Forte-123", "superadmin", trocar_senha=False)
    with pytest.raises(admin.ErroUsuario, match="único superadministrador"):
        admin.ativar("chefe", False)
    admin.criar_usuario("op1", "Senha-Forte-123", "superadmin", trocar_senha=False)
    admin.ativar("op1", False)
    assert client.post("/api/auth/login", json={"username": "op1", "password": "Senha-Forte-123"}).status_code == 401
    admin.ativar("op1", True)
    assert client.post("/api/auth/login", json={"username": "op1", "password": "Senha-Forte-123"}).status_code == 200


def test_cli_redefinir_senha(client):
    admin.criar_usuario("op2", "Senha-Forte-123", "superadmin", trocar_senha=False)
    admin.redefinir_senha("op2", "Nova-Senha-999")
    assert client.post("/api/auth/login", json={"username": "op2", "password": "Nova-Senha-999"}).json()["user"]["must_change_password"]
    with pytest.raises(admin.ErroUsuario, match="não encontrado"):
        admin.redefinir_senha("ninguem", "Nova-Senha-999")


def test_tem_admin_ativo():  # agora significa: existe superadmin ativo
    assert not admin.tem_admin_ativo()
    admin.criar_usuario("chefe", "Senha-Forte-123", "superadmin")
    assert admin.tem_admin_ativo()


def test_leitura_do_env_local(tmp_path):
    e = tmp_path / ".env"
    e.write_text("# c\nPORTA=8010   # comentario\nACESSO_REDE=true\nX='a'\n", encoding="utf-8")
    assert _ler_env(e) == {"PORTA": "8010", "ACESSO_REDE": "true", "X": "a"}
    assert _ler_env(tmp_path / "nao") == {}
