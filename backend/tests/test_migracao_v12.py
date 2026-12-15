"""Migração v12 (multitenancy): preserva dados, isola por sindicato, fica de pé ou desfaz tudo."""
import sqlite3

import pytest
from sqlalchemy import create_engine

from app.schema import MIGRACOES, init_db


def _banco_v11(caminho, popular=True):
    """Banco no estado da v11 (antes do multitenancy), populado como o de produção."""
    c = sqlite3.connect(caminho)
    for versao, sql in MIGRACOES:
        if versao <= 11:
            c.executescript(sql)
    if popular:
        c.executescript("""
        INSERT INTO users (id, username, role, password_hash) VALUES (1,'chefe','admin','x'), (2,'leitora','comum','x');
        INSERT INTO sessions (user_id, token_hash, csrf_token, expires_at) VALUES (1,'t1','c1','2099-01-01'), (2,'t2','c2','2099-01-01');
        INSERT INTO categorias (nome) VALUES ('Comércio');
        INSERT INTO campos_personalizados (chave, rotulo, tipo) VALUES ('filiado','Filiado','booleano');
        INSERT INTO empresas (id, nome, cnpj, situacao_id, porte_id) VALUES (1,'Alfa','11222333000181',1,1),(2,'Beta',NULL,1,2),(3,'Gama','22333444000172',2,1);
        INSERT INTO empresa_categorias VALUES (1,1);
        INSERT INTO empresa_campos_valores (empresa_id, campo_id, valor_bool) VALUES (1,1,1);
        INSERT INTO interacoes (empresa_id, usuario_id, tipo, descricao) VALUES (1,1,'visita','Visita feita'),(2,2,'ligacao','Ligou');
        INSERT INTO interacao_anexos (interacao_id, empresa_id, usuario_id, nome, mime, tamanho, sha256, conteudo) VALUES (1,1,1,'a.png','image/png',3,'h',x'010203');
        INSERT INTO importacoes (id, usuario_id, nome_arquivo, sha256, tamanho, status) VALUES (1,1,'a.xlsx','s',10,'concluida');
        INSERT INTO importacao_linhas (importacao_id, linha, acao, dados, empresa_id) VALUES (1,2,'novo','{}',1);
        INSERT INTO asaas_clientes (asaas_id, empresa_id, payload, sincronizado_em) VALUES ('cus_1',1,'{}','2026-01-01');
        INSERT INTO asaas_parcelamentos (asaas_id, empresa_id, payload, sincronizado_em) VALUES ('ins_1',1,'{}','2026-01-01');
        INSERT INTO asaas_cobrancas (asaas_id, empresa_id, parcelamento_id, forma, status, valor_centavos, vencimento, payload, sincronizado_em)
               VALUES ('pay_1',1,'ins_1','BOLETO','PENDING',1000,'2026-02-01','{}','2026-01-01');
        INSERT INTO asaas_cobranca_historico (cobranca_id, empresa_id, origem, evento) VALUES ('pay_1',1,'sistema','CRIADA');
        INSERT INTO asaas_eventos (evento_id, evento, empresa_id, payload) VALUES ('evt_1','PAYMENT_CREATED',1,'{}');
        INSERT INTO asaas_criacoes (chave, empresa_id, usuario_id, situacao) VALUES ('k1',1,1,'criada');
        INSERT INTO asaas_sincronizacoes (tipo, origem, situacao) VALUES ('completa','manual','ok');
        INSERT INTO asaas_falhas (operacao, mensagem) VALUES ('listar','falhou');
        INSERT INTO audit_log (user_id, username, action) VALUES (1,'chefe','login');
        """)
        # uma empresa apagada de verdade deixa o contador do AUTOINCREMENT à frente do maior id
        c.execute("INSERT INTO empresas (id, nome) VALUES (99,'Temp')")
        c.execute("DELETE FROM empresas WHERE id = 99")
        c.commit()
    c.close()


def _migrar(caminho):
    init_db(create_engine(f"sqlite:///{caminho}"))


TABELAS = ["users", "sessions", "categorias", "campos_personalizados", "empresas", "empresa_categorias", "empresa_campos_valores", "interacoes",
           "interacao_anexos", "importacoes", "importacao_linhas", "asaas_clientes", "asaas_parcelamentos", "asaas_cobrancas",
           "asaas_cobranca_historico", "asaas_eventos", "asaas_criacoes", "asaas_sincronizacoes", "asaas_falhas", "audit_log", "situacoes", "portes", "tipos_empresa"]


def _contagens(caminho):
    c = sqlite3.connect(caminho)
    try:
        return {t: c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABELAS}
    finally:
        c.close()


def test_migra_banco_populado_sem_perder_nada(tmp_path):
    db = str(tmp_path / "prod.db")
    _banco_v11(db)
    antes = _contagens(db)
    _migrar(db)
    assert _contagens(db) == antes  # nenhuma linha perdida, nenhuma criada
    c = sqlite3.connect(db)
    c.execute("PRAGMA foreign_keys=ON")
    assert c.execute("PRAGMA foreign_key_check").fetchall() == []
    assert c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert c.execute("SELECT nome, slug FROM sindicatos").fetchall() == [("Sindinorte", "sindinorte")]
    # administradores viram superadmin (sem sindicato); os demais ficam no sindicato inicial
    assert c.execute("SELECT username, role, sindicato_id FROM users ORDER BY id").fetchall() == [("chefe", "superadmin", None), ("leitora", "comum", 1)]
    for t in ("empresas", "interacoes", "asaas_cobrancas", "asaas_clientes", "categorias", "situacoes", "importacoes", "audit_log"):
        assert c.execute(f"SELECT COUNT(*) FROM {t} WHERE sindicato_id IS NOT 1").fetchone()[0] == 0, t
    # a sessão do superadmin já nasce no sindicato inicial; a do usuário comum não usa isso
    assert dict(c.execute("SELECT user_id, sindicato_ativo_id FROM sessions").fetchall()) == {1: 1, 2: None}
    # o contador do AUTOINCREMENT não volta atrás (ids apagados não são reaproveitados)
    c.execute("INSERT INTO empresas (sindicato_id, nome) VALUES (1,'Nova')")
    assert c.execute("SELECT MAX(id) FROM empresas").fetchone()[0] == 100
    assert c.execute("SELECT version FROM schema_migrations WHERE version = 12").fetchone()
    c.close()


def test_faz_backup_antes_de_migrar(tmp_path):
    pasta = tmp_path / "data"
    pasta.mkdir()
    db = str(pasta / "prod.db")
    _banco_v11(db)
    _migrar(db)
    copias = list((tmp_path / "backups").glob("pre-migracao-v12-*.db"))
    assert len(copias) == 1
    c = sqlite3.connect(copias[0])
    assert c.execute("SELECT COUNT(*) FROM empresas").fetchone()[0] == 3  # a cópia é o banco de antes
    assert c.execute("SELECT COUNT(*) FROM sqlite_master WHERE name='sindicatos'").fetchone()[0] == 0
    c.close()


def test_idempotente(tmp_path):
    db = str(tmp_path / "prod.db")
    _banco_v11(db)
    _migrar(db)
    antes = _contagens(db)
    _migrar(db)  # segunda vez não faz nada
    assert _contagens(db) == antes
    assert sqlite3.connect(db).execute("SELECT COUNT(*) FROM sindicatos").fetchone()[0] == 1


def test_instalacao_nova_nao_cria_sindicato_nem_cadastros_sem_dono(tmp_path):
    db = str(tmp_path / "novo.db")
    _migrar(db)
    c = sqlite3.connect(db)
    for t in ("sindicatos", "users", "empresas", "situacoes", "portes", "tipos_empresa"):
        assert c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] == 0, t
    c.close()


def test_nome_do_sindicato_inicial_configuravel(tmp_path, monkeypatch):
    monkeypatch.setenv("SINDICATO_INICIAL_NOME", "Sindicato do Comércio de São José")
    db = str(tmp_path / "prod.db")
    _banco_v11(db)
    _migrar(db)
    assert sqlite3.connect(db).execute("SELECT nome, slug FROM sindicatos").fetchone() == ("Sindicato do Comércio de São José", "sindicato-do-comercio-de-sao-jose")


def test_migracao_com_dado_quebrado_desfaz_tudo(tmp_path):
    db = str(tmp_path / "prod.db")
    _banco_v11(db)
    c = sqlite3.connect(db)
    c.execute("PRAGMA foreign_keys=OFF")
    c.execute("INSERT INTO empresa_categorias VALUES (777, 1)")  # empresa que não existe: FK quebrada que já estava lá
    c.commit()
    c.close()
    with pytest.raises(RuntimeError, match="chaves estrangeiras"):
        _migrar(db)
    c = sqlite3.connect(db)
    assert c.execute("SELECT COUNT(*) FROM sqlite_master WHERE name='sindicatos'").fetchone()[0] == 0  # nada ficou pela metade
    assert c.execute("SELECT COUNT(*) FROM schema_migrations WHERE version = 12").fetchone()[0] == 0
    assert c.execute("SELECT COUNT(*) FROM empresas").fetchone()[0] == 3
    assert c.execute("SELECT role FROM users WHERE id = 1").fetchone()[0] == "admin"
    c.close()


# ---------- garantias do banco depois da v12 ----------

@pytest.fixture
def dois(tmp_path):
    db = str(tmp_path / "dois.db")
    _migrar(db)
    c = sqlite3.connect(db)
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("INSERT INTO sindicatos (nome, slug) VALUES ('Alfa','alfa'), ('Beta','beta')")
    for s in (1, 2):
        c.execute("INSERT INTO situacoes (sindicato_id, nome) VALUES (?, 'Ativa')", (s,))
        c.execute("INSERT INTO categorias (sindicato_id, nome) VALUES (?, 'Grupo')", (s,))
        c.execute("INSERT INTO campos_personalizados (sindicato_id, chave, rotulo, tipo) VALUES (?, 'campo', 'Campo', 'texto')", (s,))
        c.execute("INSERT INTO empresas (sindicato_id, nome, cnpj, situacao_id) VALUES (?, ?, '11222333000181', ?)", (s, f"Emp{s}", s))
    c.execute("INSERT INTO users (id, username, role, password_hash, sindicato_id) VALUES (1,'usr','admin','x',1)")
    c.commit()
    yield c
    c.close()


def test_mesmo_cnpj_em_sindicatos_diferentes_mas_nao_no_mesmo(dois):
    assert dois.execute("SELECT COUNT(*) FROM empresas WHERE cnpj='11222333000181'").fetchone()[0] == 2
    with pytest.raises(sqlite3.IntegrityError):
        dois.execute("INSERT INTO empresas (sindicato_id, nome, cnpj) VALUES (1,'Dup','11222333000181')")


def test_nomes_de_cadastro_sao_unicos_por_sindicato(dois):
    with pytest.raises(sqlite3.IntegrityError):
        dois.execute("INSERT INTO situacoes (sindicato_id, nome) VALUES (1, 'ATIVA')")  # sem diferenciar maiúsculas
    dois.execute("INSERT INTO situacoes (sindicato_id, nome) VALUES (2, 'Outra')")
    with pytest.raises(sqlite3.IntegrityError):
        dois.execute("INSERT INTO campos_personalizados (sindicato_id, chave, rotulo, tipo) VALUES (1,'campo','x','texto')")


def test_sindicato_id_e_obrigatorio_sem_valor_padrao(dois):
    with pytest.raises(sqlite3.IntegrityError):
        dois.execute("INSERT INTO empresas (nome) VALUES ('Sem dono')")
    with pytest.raises(sqlite3.IntegrityError):
        dois.execute("INSERT INTO empresas (sindicato_id, nome) VALUES (99, 'Sindicato que não existe')")


@pytest.mark.parametrize("sql", [
    # empresa de um sindicato apontando para cadastro de outro
    "INSERT INTO empresas (sindicato_id, nome, situacao_id) VALUES (1, 'X', 2)",
    "UPDATE empresas SET situacao_id = 2 WHERE id = 1",
    # interação / cobrança / cliente / parcelamento / histórico / criação / evento de um sindicato sobre empresa de outro
    "INSERT INTO interacoes (sindicato_id, empresa_id, usuario_id, tipo, descricao) VALUES (2, 1, 1, 'visita', 'x')",
    "INSERT INTO asaas_cobrancas (sindicato_id, asaas_id, empresa_id, forma, status, valor_centavos, vencimento, payload, sincronizado_em) VALUES (2,'p',1,'BOLETO','PENDING',1,'2026-01-01','{}','x')",
    "INSERT INTO asaas_clientes (sindicato_id, asaas_id, empresa_id, payload, sincronizado_em) VALUES (2,'c',1,'{}','x')",
    "INSERT INTO asaas_parcelamentos (sindicato_id, asaas_id, empresa_id, payload, sincronizado_em) VALUES (2,'i',1,'{}','x')",
    "INSERT INTO asaas_cobranca_historico (sindicato_id, cobranca_id, empresa_id, origem, evento) VALUES (2,'p',1,'sistema','E')",
    "INSERT INTO asaas_eventos (sindicato_id, evento_id, evento, empresa_id, payload) VALUES (2,'e','E',1,'{}')",
    # vínculos de grupo e campos personalizados cruzados
    "INSERT INTO empresa_categorias VALUES (1, 2)",
    "INSERT INTO empresa_campos_valores (empresa_id, campo_id, valor_texto) VALUES (1, 2, 'x')",
])
def test_gatilhos_barram_mistura_entre_sindicatos(dois, sql):
    with pytest.raises(sqlite3.IntegrityError, match="outro sindicato|FOREIGN"):
        dois.execute(sql)


def test_mesmo_sindicato_passa(dois):
    dois.execute("INSERT INTO interacoes (sindicato_id, empresa_id, usuario_id, tipo, descricao) VALUES (1, 1, 1, 'visita', 'x')")
    dois.execute("INSERT INTO empresa_categorias VALUES (1, 1)")
    dois.execute("INSERT INTO asaas_clientes (sindicato_id, asaas_id, empresa_id, payload, sincronizado_em) VALUES (1,'c',1,'{}','x')")
    # mesmo id de cliente Asaas em outra conta/sindicato é permitido (chave composta)
    dois.execute("INSERT INTO asaas_clientes (sindicato_id, asaas_id, empresa_id, payload, sincronizado_em) VALUES (2,'c',2,'{}','x')")


def test_papel_e_sindicato_coerentes(dois):
    with pytest.raises(sqlite3.IntegrityError, match="users_papel_sindicato"):  # superadmin não tem sindicato
        dois.execute("INSERT INTO users (username, role, password_hash, sindicato_id) VALUES ('super1','superadmin','x',1)")
    with pytest.raises(sqlite3.IntegrityError, match="users_papel_sindicato"):  # admin/comum precisam de sindicato
        dois.execute("INSERT INTO users (username, role, password_hash) VALUES ('adm2','admin','x')")
    with pytest.raises(sqlite3.IntegrityError):
        dois.execute("INSERT INTO users (username, role, password_hash, sindicato_id) VALUES ('op3','operador','x',1)")
    dois.execute("INSERT INTO users (username, role, password_hash) VALUES ('super4','superadmin','x')")


def test_imutabilidade_de_auditoria_e_interacoes_continua(dois):
    dois.execute("INSERT INTO interacoes (sindicato_id, empresa_id, usuario_id, tipo, descricao) VALUES (1, 1, 1, 'visita', 'x')")
    dois.execute("INSERT INTO audit_log (action, sindicato_id) VALUES ('teste', 1)")
    for sql in ("UPDATE interacoes SET descricao='y'", "DELETE FROM interacoes", "UPDATE audit_log SET action='y'", "DELETE FROM audit_log"):
        with pytest.raises(sqlite3.IntegrityError, match="imutável"):
            dois.execute(sql)


def test_triggers_de_receita_e_atualizacao_foram_recriados(dois):
    dois.execute("UPDATE empresas SET cnpj = NULL WHERE id = 1")
    assert dois.execute("SELECT receita_status FROM empresas WHERE id = 1").fetchone()[0] == "sem_cnpj"
    assert dois.execute("SELECT updated_at IS NOT NULL FROM empresas WHERE id = 1").fetchone()[0] == 1


def test_asaas_conta_um_por_sindicato(dois):
    dois.execute("INSERT INTO asaas_contas (sindicato_id, api_key_cifrada, key_final, ambiente, webhook_id) VALUES (1,'v1.x','ABCD','sandbox','w1')")
    with pytest.raises(sqlite3.IntegrityError):
        dois.execute("INSERT INTO asaas_contas (sindicato_id, api_key_cifrada, key_final, ambiente, webhook_id) VALUES (1,'v1.y','EFGH','sandbox','w2')")
    with pytest.raises(sqlite3.IntegrityError):  # webhook_id é único no sistema
        dois.execute("INSERT INTO asaas_contas (sindicato_id, api_key_cifrada, key_final, ambiente, webhook_id) VALUES (2,'v1.y','EFGH','sandbox','w1')")
    with pytest.raises(sqlite3.IntegrityError):
        dois.execute("INSERT INTO asaas_contas (sindicato_id, api_key_cifrada, key_final, ambiente, webhook_id) VALUES (2,'v1.y','EFGH','teste','w3')")


# ---------- script de carga inicial a partir do .env ----------

def test_migrar_asaas_env_grava_cifrado_e_e_idempotente(tmp_path, monkeypatch):
    from app.config import get_settings
    from app.db import get_engine
    from sqlalchemy import text
    from scripts import migrar_asaas_env
    cfg = get_settings()
    monkeypatch.setattr(cfg, "app_secret_key", "m" * 48)
    monkeypatch.setattr(cfg, "asaas_api_key", "$aact_SEGREDO_DE_TESTE_9876")
    monkeypatch.setattr(cfg, "asaas_ambiente", "producao")
    monkeypatch.setattr(cfg, "asaas_webhook_token", "t" * 40)
    monkeypatch.setattr(cfg, "asaas_webhook_email", "financeiro@exemplo.com.br")
    with get_engine().begin() as c:
        c.execute(text("INSERT INTO sindicatos (nome, slug) VALUES ('Sindinorte','sindinorte'), ('Outro','outro')"))
    msg = migrar_asaas_env.migrar()
    assert "9876" in msg and "SEGREDO" not in msg  # só o final da chave aparece
    with get_engine().connect() as c:
        linha = c.execute(text("SELECT * FROM asaas_contas")).mappings().one()
        bruto = " ".join(str(v) for v in linha.values())
        assert "SEGREDO" not in bruto and "t" * 40 not in bruto  # nada em claro no banco
        assert linha["sindicato_id"] == 1 and linha["ambiente"] == "producao" and linha["key_final"] == "9876" and len(linha["webhook_id"]) >= 30
        log = c.execute(text("SELECT details, sindicato_id FROM audit_log WHERE action='asaas_conta_migrada_do_env'")).one()
        assert "SEGREDO" not in log.details and log.sindicato_id == 1
    from app.modules.sindicatos.contas import ctx_api_key
    from app.security import crypto
    assert crypto.decifrar(linha["api_key_cifrada"], ctx_api_key(1)) == "$aact_SEGREDO_DE_TESTE_9876"
    assert "já tem conta" in migrar_asaas_env.migrar()  # segunda execução não duplica nem sobrescreve
    with get_engine().connect() as c:
        assert c.execute(text("SELECT COUNT(*) FROM asaas_contas")).scalar() == 1


def test_migrar_asaas_env_sem_chave_no_env_nao_faz_nada(monkeypatch):
    from app.config import get_settings
    from scripts import migrar_asaas_env
    monkeypatch.setattr(get_settings(), "asaas_api_key", "")
    assert "Nada a migrar" in migrar_asaas_env.migrar()
