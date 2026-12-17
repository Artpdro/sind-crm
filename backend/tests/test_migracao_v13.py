"""Migração v13: banco do sistema antigo (vários sindicatos) -> sistema de um único sindicato."""
import sqlite3
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

from app.config import get_settings
from app.schema import init_db
from app.security import crypto
from tests.asaas_fake import segredo_app  # noqa: F401

FIXTURE = Path(__file__).parent / "fixtures" / "v12_multisindicato.sql"


@pytest.fixture
def banco_v12(tmp_path):
    """Banco v12 com dois sindicatos (sa e sb): 1 admin e 1 empresa em cada, 1 superadmin e a conta Asaas do sa."""
    caminho = tmp_path / "v12.db"
    con = sqlite3.connect(caminho)
    con.executescript(FIXTURE.read_text(encoding="utf-8"))
    con.execute("UPDATE asaas_contas SET api_key_cifrada = ? WHERE sindicato_id = 1", (crypto.cifrar("chave-secreta", "asaas:1:api_key"),))
    con.commit(); con.close()
    return create_engine(f"sqlite:///{caminho}")


def test_varios_sindicatos_sem_escolha_recusa_e_nao_altera_nada(banco_v12, monkeypatch):
    monkeypatch.setattr(get_settings(), "sindicato_manter", "")
    with pytest.raises(RuntimeError):
        init_db(banco_v12)
    with banco_v12.connect() as c:
        assert c.execute(text("SELECT max(version) FROM schema_migrations")).scalar_one() == 12
        assert c.execute(text("SELECT count(*) FROM sindicatos")).scalar_one() == 2


def test_mantem_o_sindicato_escolhido_e_remove_o_resto(banco_v12, monkeypatch):
    monkeypatch.setattr(get_settings(), "sindicato_manter", "sa")
    assert init_db(banco_v12) is True
    with banco_v12.connect() as c:
        assert c.execute(text("SELECT max(version) FROM schema_migrations")).scalar_one() == 13
        assert {r[0] for r in c.execute(text("SELECT username FROM users"))} == {"admsa", "super"}
        assert c.execute(text("SELECT role FROM users WHERE username='super'")).scalar_one() == "superadmin"
        assert [r[0] for r in c.execute(text("SELECT nome FROM empresas"))] == ["Emp sa"]
        assert c.execute(text("SELECT count(*) FROM sqlite_master WHERE sql LIKE '%sindicato%' OR name LIKE '%sindicato%'")).scalar_one() == 0
        assert c.execute(text("PRAGMA foreign_key_check")).all() == []
        assert c.execute(text("PRAGMA integrity_check")).scalar_one() == "ok"
        # a conta do Asaas virou conta única e a chave continua decifrável (no contexto novo)
        id_, cifrada, wid = c.execute(text("SELECT id, api_key_cifrada, webhook_id FROM asaas_contas")).one()
        assert id_ == 1 and wid == "wid1"
        assert crypto.decifrar(cifrada, crypto.CTX_ASAAS_API_KEY) == "chave-secreta"
    assert init_db(banco_v12) is False  # idempotente


def test_cnpj_volta_a_ser_unico_no_sistema(banco_v12, monkeypatch):
    from sqlalchemy.exc import IntegrityError
    monkeypatch.setattr(get_settings(), "sindicato_manter", "sa")
    init_db(banco_v12)
    with pytest.raises(IntegrityError):
        with banco_v12.begin() as c:
            c.execute(text("INSERT INTO empresas (nome, cnpj) VALUES ('Duplicada', '12345678000195')"))


def test_chave_de_aplicacao_errada_aborta_e_desfaz(banco_v12, monkeypatch):
    monkeypatch.setattr(get_settings(), "sindicato_manter", "sa")
    monkeypatch.setattr(get_settings(), "app_secret_key", "outra-chave-totalmente-diferente-1234567890")
    with pytest.raises(Exception):
        init_db(banco_v12)
    with banco_v12.connect() as c:
        assert c.execute(text("SELECT max(version) FROM schema_migrations")).scalar_one() == 12
        assert c.execute(text("SELECT count(*) FROM sindicatos")).scalar_one() == 2
