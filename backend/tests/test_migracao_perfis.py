"""Migração v11 (perfis): banco REAL com dados em v10 passa para os 2 perfis sem perder nada."""
import sqlite3

from sqlalchemy import create_engine

from app import schema
from app.security.passwords import hash_password


def _banco_v10(caminho):
    con = sqlite3.connect(caminho)
    for v, sql in schema.MIGRACOES:
        if v <= 10:
            con.executescript(sql)
    h = hash_password("Senha-Forte-2026")
    con.executemany("INSERT INTO users (username, role, password_hash, full_name) VALUES (?,?,?,?)",
                    [("chefe", "admin", h, "Chefe"), ("oper", "operador", h, "Op"), ("vis", "visualizador", h, "Vis")])
    for uid in (1, 2, 3):
        con.execute("INSERT INTO sessions (user_id, token_hash, csrf_token, expires_at) VALUES (?,?,?,?)",
                    (uid, f"hash{uid}", "c", "2099-01-01T00:00:00Z"))
    con.execute("INSERT INTO empresas (nome, created_by) VALUES ('Padaria X', 2)")
    con.commit(); con.close()


def test_migra_perfis_preserva_dados_sessoes_e_vinculos(tmp_path):
    db = tmp_path / "data" / "sindnorte.db"; db.parent.mkdir()
    _banco_v10(str(db))
    eng = create_engine(f"sqlite:///{db}", connect_args={"check_same_thread": False})
    assert schema.init_db(eng) is True
    con = sqlite3.connect(str(db))
    assert dict(con.execute("SELECT username, role FROM users")) == {"chefe": "superadmin", "oper": "comum", "vis": "comum"}  # v11 -> admin; v12 -> superadmin
    assert con.execute("SELECT count(*) FROM sessions").fetchone()[0] == 3          # DROP não apagou sessões em cascata
    assert con.execute("SELECT created_by FROM empresas WHERE nome='Padaria X'").fetchone()[0] == 2
    assert con.execute("PRAGMA foreign_key_check").fetchall() == []
    assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert [r[0] for r in con.execute("SELECT version FROM schema_migrations ORDER BY version")][-1] == 12
    assert con.execute("SELECT full_name FROM users WHERE username='oper'").fetchone()[0] == "Op"
    # a CHECK nova recusa os perfis antigos, e o trigger de updated_at foi recriado
    for ruim in ("operador", "visualizador", "root"):
        try:
            con.execute("INSERT INTO users (username, role, password_hash) VALUES ('zzz', ?, 'x')", (ruim,))
            raise AssertionError(f"aceitou {ruim}")
        except sqlite3.IntegrityError:
            pass
    assert con.execute("SELECT 1 FROM sqlite_master WHERE type='trigger' AND name='users_updated'").fetchone()
    con.close()
    backups = list((tmp_path / "backups").glob("pre-migracao-v11-*.db"))
    assert len(backups) == 1                                                        # backup automático antes de migrar
    old = sqlite3.connect(str(backups[0]))
    assert dict(old.execute("SELECT username, role FROM users"))["oper"] == "operador"  # backup guarda o estado anterior
    old.close()
    assert schema.init_db(eng) is False                                             # idempotente
