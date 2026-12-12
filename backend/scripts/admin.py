"""CLI administrativa (rodar no computador do sistema, nunca exposta na web).
  python -m scripts.admin create-superadmin USUARIO [--email E]
  python -m scripts.admin create-user USUARIO --perfil comum|admin --sindicato SLUG [--email E] [--nome "Nome"] [--sem-troca]
  python -m scripts.admin reset-password USUARIO
  python -m scripts.admin list-users
  python -m scripts.admin set-active USUARIO sim|nao
A senha é lida de forma interativa (getpass) ou da variável ADMIN_PASSWORD; nunca vai na linha de comando.
Para um menu passo a passo (usado pelo USUARIOS.bat): python -m scripts.usuarios"""
import argparse
import getpass
import json
import os
import re
import sys

from sqlalchemy import text

from app import timeutil
from app.db import get_engine
from app.schema import init_db
from app.security.passwords import hash_password, validate_password_policy

PERFIS = ("superadmin", "admin", "comum")  # superadmin: sem sindicato; admin e comum: dentro de um sindicato (--sindicato SLUG)
USUARIO_RE = re.compile(r"[A-Za-z0-9._-]{3,50}")


class ErroUsuario(Exception):
    """Erro de uso com mensagem pronta para mostrar."""


def _password(username: str) -> str:
    pw = os.environ.get("ADMIN_PASSWORD") or getpass.getpass("Nova senha: ")
    err = validate_password_policy(pw, username)
    if err:
        sys.exit(err)
    return pw


def validar_usuario(username: str) -> str:
    username = (username or "").strip()
    if not USUARIO_RE.fullmatch(username):
        raise ErroUsuario("Nome de usuário inválido: use de 3 a 50 caracteres (letras sem acento, números, ponto, _ ou -).")
    return username


def criar_usuario(username: str, senha: str, perfil: str, email: str | None = None, nome: str | None = None,
                  trocar_senha: bool = True, sindicato: str | None = None) -> None:
    username = validar_usuario(username)
    if perfil not in PERFIS:
        raise ErroUsuario(f"Perfil inválido: use {', '.join(PERFIS)}.")
    if perfil == "superadmin" and sindicato:
        raise ErroUsuario("O superadministrador não pertence a um sindicato.")
    if perfil != "superadmin" and not sindicato:
        raise ErroUsuario("Informe o sindicato (identificador/slug) do usuário.")
    err = validate_password_policy(senha, username)
    if err:
        raise ErroUsuario(err)
    email = (email or "").strip() or None
    if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise ErroUsuario("E-mail inválido.")
    init_db(get_engine())
    with get_engine().begin() as db:
        sid = None
        if sindicato:
            sid = db.execute(text("SELECT id FROM sindicatos WHERE slug = :s AND ativo = 1"), {"s": sindicato.strip().lower()}).scalar()
            if sid is None:
                raise ErroUsuario(f"Sindicato '{sindicato}' não encontrado (ou inativo). Veja os identificadores na tela Sindicatos.")
        if db.execute(text("SELECT 1 FROM users WHERE username = :u"), {"u": username}).first():
            raise ErroUsuario("Já existe um usuário com esse nome.")
        if email and db.execute(text("SELECT 1 FROM users WHERE email = :e"), {"e": email}).first():
            raise ErroUsuario("Esse e-mail já está em uso por outro usuário.")
        db.execute(text("INSERT INTO users (username, email, full_name, role, sindicato_id, password_hash, must_change_password) "
                        "VALUES (:u, :e, :n, :r, :s, :h, :t)"),
                   {"u": username, "e": email, "n": (nome or "").strip() or None, "r": perfil, "s": sid, "h": hash_password(senha),
                    "t": int(trocar_senha)})
        db.execute(text("INSERT INTO audit_log (username, action, details, sindicato_id) VALUES (:u, 'usuario_criado_via_cli', :d, :s)"),
                   {"u": username, "d": json.dumps({"perfil": perfil}), "s": sid})


def redefinir_senha(username: str, senha: str) -> None:
    err = validate_password_policy(senha, username)
    if err:
        raise ErroUsuario(err)
    init_db(get_engine())
    with get_engine().begin() as db:
        n = db.execute(text("UPDATE users SET password_hash=:h, must_change_password=1, failed_attempts=0, locked_until=NULL "
                            "WHERE username=:u"), {"u": username, "h": hash_password(senha)}).rowcount
        if not n:
            raise ErroUsuario("Usuário não encontrado.")
        db.execute(text("UPDATE sessions SET revoked_at=:now WHERE user_id=(SELECT id FROM users WHERE username=:u) AND revoked_at IS NULL"),
                   {"u": username, "now": timeutil.now()})
        db.execute(text("INSERT INTO audit_log (username, action, details, sindicato_id) VALUES (:u, 'senha_resetada_via_cli', '{}', "
                        "(SELECT sindicato_id FROM users WHERE username = :u))"), {"u": username})


def ativar(username: str, ativo: bool) -> None:
    init_db(get_engine())
    with get_engine().begin() as db:
        u = db.execute(text("SELECT id, role, is_active FROM users WHERE username = :u"), {"u": username}).first()
        if not u:
            raise ErroUsuario("Usuário não encontrado.")
        if not ativo and u[1] == "superadmin" and db.execute(text(
                "SELECT count(*) FROM users WHERE role = 'superadmin' AND is_active = 1 AND id != :i"), {"i": u[0]}).scalar_one() == 0:
            raise ErroUsuario("Não é possível desativar o único superadministrador ativo.")
        db.execute(text("UPDATE users SET is_active = :a WHERE id = :i"), {"a": int(ativo), "i": u[0]})
        if not ativo:
            db.execute(text("UPDATE sessions SET revoked_at=:now WHERE user_id=:i AND revoked_at IS NULL"),
                       {"i": u[0], "now": timeutil.now()})
        db.execute(text("INSERT INTO audit_log (username, action, details, sindicato_id) VALUES (:u, :a, '{}', "
                        "(SELECT sindicato_id FROM users WHERE username = :u))"),
                   {"u": username, "a": "usuario_ativado_via_cli" if ativo else "usuario_desativado_via_cli"})


def listar() -> list[dict]:
    init_db(get_engine())
    with get_engine().connect() as db:
        return [dict(r) for r in db.execute(text(
            "SELECT u.username, u.role, u.email, u.full_name, u.is_active, u.must_change_password, u.last_login_at, s.slug AS sindicato "
            "FROM users u LEFT JOIN sindicatos s ON s.id = u.sindicato_id ORDER BY u.username"
        )).mappings()]


def tem_admin_ativo() -> bool:
    """Existe um superadministrador ativo? (quem cria sindicatos, contas Asaas e os demais usuários)"""
    init_db(get_engine())
    with get_engine().connect() as db:
        return bool(db.execute(text("SELECT 1 FROM users WHERE role = 'superadmin' AND is_active = 1")).first())


def imprimir_lista() -> None:
    us = listar()
    if not us:
        print("Nenhum usuário cadastrado.")
        return
    print(f"{'USUÁRIO':<22}{'PERFIL':<13}{'SINDICATO':<18}{'SITUAÇÃO':<14}{'ÚLTIMO ACESSO':<18}E-MAIL")
    for u in us:
        sit = "ativo" if u["is_active"] else "desativado"
        if u["is_active"] and u["must_change_password"]:
            sit = "trocar senha"
        acesso = (u["last_login_at"] or "nunca")[:16].replace("T", " ")
        print(f"{u['username']:<22}{u['role']:<13}{(u['sindicato'] or '(todos)'):<18}{sit:<14}{acesso:<18}{u['email'] or ''}")


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create-superadmin"); c.add_argument("username"); c.add_argument("--email")
    u = sub.add_parser("create-user"); u.add_argument("username"); u.add_argument("--perfil", required=True, choices=("admin", "comum"))
    u.add_argument("--sindicato", required=True, help="identificador (slug) do sindicato, ex.: sindinorte")
    u.add_argument("--email"); u.add_argument("--nome"); u.add_argument("--sem-troca", action="store_true",
                                                                         help="não exigir troca de senha no primeiro acesso")
    r = sub.add_parser("reset-password"); r.add_argument("username")
    sub.add_parser("list-users")
    a_ = sub.add_parser("set-active"); a_.add_argument("username"); a_.add_argument("ativo", choices=("sim", "nao"))
    a = ap.parse_args()
    try:
        if a.cmd == "create-superadmin":
            criar_usuario(a.username, _password(a.username), "superadmin", a.email, trocar_senha=False)
            print("Superadministrador criado. Entre no sistema e cadastre os sindicatos na tela Sindicatos.")
        elif a.cmd == "create-user":
            criar_usuario(a.username, _password(a.username), a.perfil, a.email, a.nome, trocar_senha=not a.sem_troca, sindicato=a.sindicato)
            print(f"Usuário criado ({a.perfil}, sindicato {a.sindicato}).")
        elif a.cmd == "reset-password":
            redefinir_senha(a.username, _password(a.username))
            print("Senha redefinida; o usuário precisará trocá-la no próximo login.")
        elif a.cmd == "list-users":
            imprimir_lista()
        else:
            ativar(a.username, a.ativo == "sim")
            print("Usuário ativado." if a.ativo == "sim" else "Usuário desativado (sessões encerradas).")
    except ErroUsuario as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
