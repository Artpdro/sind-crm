"""Migração v12: multitenancy por sindicato (um banco, coluna sindicato_id em tudo que é do CRM).

Escrita em Python (e não só SQL) porque precisa decidir em tempo de execução se já existem dados e copiar colunas
sem listá-las à mão. Segue o procedimento de 12 passos do SQLite para trocar constraints: cria a tabela nova, copia,
apaga a antiga, renomeia. Tudo em UMA transação, com chaves estrangeiras desligadas durante a troca e conferidas
(`PRAGMA foreign_key_check`) antes do COMMIT: qualquer falha desfaz tudo. O backup antes de migrar é feito por `init_db`.

Dados existentes: pertencem ao primeiro sindicato (nome em SINDICATO_INICIAL_NOME, padrão "Sindinorte"); os administradores
atuais viram `superadmin`. Banco SEM dados (instalação nova) não ganha sindicato nenhum: o superadmin cria o primeiro."""
import os
import re
import sqlite3
import unicodedata

NOW = "strftime('%Y-%m-%d %H:%M:%f','now')"

# Tabelas do CRM que passam a ter sindicato_id (cadastros primeiro: as outras apontam para elas).
_TABELAS_DO_CRM = ["situacoes", "portes", "tipos_empresa", "categorias", "campos_personalizados", "importacoes", "empresas", "interacoes",
                   "asaas_clientes", "asaas_parcelamentos", "asaas_cobrancas", "asaas_cobranca_historico", "asaas_criacoes",
                   "asaas_eventos", "asaas_sincronizacoes", "asaas_falhas"]
_NEGOCIO = ["empresas", "categorias", "campos_personalizados", "importacoes", "interacoes", "asaas_clientes", "asaas_parcelamentos",
            "asaas_cobrancas", "asaas_cobranca_historico", "asaas_criacoes", "asaas_eventos", "asaas_sincronizacoes", "asaas_falhas"]

_COL_SIND = "sindicato_id INTEGER NOT NULL REFERENCES sindicatos(id) ON DELETE RESTRICT"


def _slug(nome: str) -> str:
    base = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode("ascii").lower()
    return (re.sub(r"[^a-z0-9]+", "-", base).strip("-") or "sindicato")[:50]


def _ddl_antigo(db, tabela: str) -> str:
    return db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (tabela,)).fetchone()[0]


def _derivar(db, tabela: str, trocas: list[tuple[str, str]], extras: list[str]) -> str:
    """DDL novo a partir do atual: nome `<tabela>_novo`, coluna sindicato_id logo após a abertura e constraints extras no fim.
    Cada troca precisa casar EXATAMENTE uma vez (se o texto do banco divergir do esperado, a migração para e desfaz)."""
    sql = _ddl_antigo(db, tabela)
    m = re.match(r'\s*CREATE TABLE\s+"?(\w+)"?\s*\(', sql)
    if not (m and m.group(1) == tabela):  # não usar assert: some com python -O e a migração seguiria às cegas
        raise RuntimeError(f"DDL inesperado para {tabela}")
    sql = f"CREATE TABLE {tabela}_novo (\n    {_COL_SIND},\n" + sql[m.end():].lstrip("\n")
    for velho, novo in trocas:
        if sql.count(velho) != 1:
            raise RuntimeError(f"{tabela}: trecho esperado não encontrado: {velho[:60]}")
        sql = sql.replace(velho, novo)
    fim = sql.rstrip().rfind(")")
    return sql[:fim].rstrip() + "".join(f",\n    {e}" for e in extras) + "\n)"


def _ddl_catalogo(nome: str, extra_cols: str) -> str:
    return f"""CREATE TABLE {nome}_novo (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    {_COL_SIND},
    nome TEXT NOT NULL COLLATE NOCASE CHECK (length(nome) BETWEEN 1 AND 80),{extra_cols}
    ativa INTEGER NOT NULL DEFAULT 1 CHECK (ativa IN (0,1)),
    UNIQUE (sindicato_id, nome)
)"""


def _tabelas_novas(db) -> dict[str, str]:
    d: dict[str, str] = {}
    d["portes"] = _ddl_catalogo("portes", "")
    d["tipos_empresa"] = _ddl_catalogo("tipos_empresa", "")
    d["categorias"] = _ddl_catalogo("categorias", "")
    d["situacoes"] = f"""CREATE TABLE situacoes_novo (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    {_COL_SIND},
    nome TEXT NOT NULL COLLATE NOCASE CHECK (length(nome) BETWEEN 1 AND 80),
    cor TEXT NOT NULL DEFAULT '#6b7280' CHECK (length(cor) = 7 AND cor GLOB '#[0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F]'),
    ativa INTEGER NOT NULL DEFAULT 1 CHECK (ativa IN (0,1)),
    ordem INTEGER NOT NULL DEFAULT 0,
    UNIQUE (sindicato_id, nome)
)"""
    d["campos_personalizados"] = _derivar(
        db, "campos_personalizados",
        [("chave TEXT NOT NULL UNIQUE CHECK", "chave TEXT NOT NULL CHECK")], ["UNIQUE (sindicato_id, chave)"])
    d["importacoes"] = _derivar(db, "importacoes", [], [])
    d["empresas"] = _derivar(
        db, "empresas",
        [("cnpj                   TEXT CONSTRAINT empresas_cnpj_key UNIQUE\n                           CHECK",
          "cnpj                   TEXT\n                           CHECK")],
        ["CONSTRAINT empresas_sind_cnpj_key UNIQUE (sindicato_id, cnpj)"])
    d["interacoes"] = _derivar(db, "interacoes", [], [])
    d["asaas_clientes"] = f"""CREATE TABLE asaas_clientes_novo (
    {_COL_SIND},
    asaas_id          TEXT NOT NULL,                                      -- cus_...
    empresa_id        INTEGER NOT NULL REFERENCES empresas(id) ON DELETE RESTRICT,
    cpf_cnpj          TEXT,
    removido_no_asaas INTEGER NOT NULL DEFAULT 0 CHECK (removido_no_asaas IN (0,1)),
    payload           TEXT NOT NULL,
    sincronizado_em   TEXT NOT NULL,
    created_at        TEXT NOT NULL DEFAULT ({NOW}),
    PRIMARY KEY (sindicato_id, asaas_id),
    UNIQUE (sindicato_id, empresa_id)
)"""
    d["asaas_parcelamentos"] = f"""CREATE TABLE asaas_parcelamentos_novo (
    {_COL_SIND},
    asaas_id                TEXT NOT NULL,                                -- ins_...
    empresa_id              INTEGER NOT NULL REFERENCES empresas(id) ON DELETE RESTRICT,
    parcelas                INTEGER,
    valor_parcela_centavos  INTEGER,
    valor_total_centavos    INTEGER,
    descricao               TEXT,
    forma                   TEXT,
    primeiro_vencimento     TEXT,
    removido                INTEGER NOT NULL DEFAULT 0 CHECK (removido IN (0,1)),
    payload                 TEXT NOT NULL,
    sincronizado_em         TEXT NOT NULL,
    created_by              INTEGER REFERENCES users(id),
    created_at              TEXT NOT NULL DEFAULT ({NOW}),
    PRIMARY KEY (sindicato_id, asaas_id)
)"""
    d["asaas_cobrancas"] = f"""CREATE TABLE asaas_cobrancas_novo (
    {_COL_SIND},
    asaas_id                TEXT NOT NULL,                                -- pay_...
    empresa_id              INTEGER NOT NULL REFERENCES empresas(id) ON DELETE RESTRICT,
    parcelamento_id         TEXT,
    numero_parcela          INTEGER,
    forma                   TEXT NOT NULL,
    status                  TEXT NOT NULL,
    valor_centavos          INTEGER NOT NULL,
    valor_liquido_centavos  INTEGER,
    valor_original_centavos INTEGER,
    vencimento              TEXT NOT NULL,
    vencimento_original     TEXT,
    data_emissao            TEXT,
    data_pagamento          TEXT,
    data_credito            TEXT,
    descricao               TEXT,
    referencia_externa      TEXT,
    link_fatura             TEXT,
    link_boleto             TEXT,
    nosso_numero            TEXT,
    desconto                TEXT,
    juros                   TEXT,
    multa                   TEXT,
    removida                INTEGER NOT NULL DEFAULT 0 CHECK (removida IN (0,1)),
    payload                 TEXT NOT NULL,
    sincronizado_em         TEXT NOT NULL,
    created_by              INTEGER REFERENCES users(id),
    created_at              TEXT NOT NULL DEFAULT ({NOW}),
    PRIMARY KEY (sindicato_id, asaas_id),
    FOREIGN KEY (sindicato_id, parcelamento_id) REFERENCES asaas_parcelamentos(sindicato_id, asaas_id)
)"""
    d["asaas_cobranca_historico"] = f"""CREATE TABLE asaas_cobranca_historico_novo (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    {_COL_SIND},
    cobranca_id        TEXT NOT NULL,
    empresa_id         INTEGER NOT NULL,
    origem             TEXT NOT NULL CHECK (origem IN ('webhook','sincronizacao','sistema')),
    evento             TEXT NOT NULL,
    status_antes       TEXT,
    status_depois      TEXT,
    valor_antes        INTEGER,
    valor_depois       INTEGER,
    vencimento_antes   TEXT,
    vencimento_depois  TEXT,
    usuario_id         INTEGER REFERENCES users(id),
    created_at         TEXT NOT NULL DEFAULT ({NOW})
)"""
    d["asaas_criacoes"] = f"""CREATE TABLE asaas_criacoes_novo (
    {_COL_SIND},
    chave        TEXT NOT NULL,
    empresa_id   INTEGER NOT NULL REFERENCES empresas(id),
    usuario_id   INTEGER NOT NULL REFERENCES users(id),
    cobranca_id  TEXT,
    situacao     TEXT NOT NULL CHECK (situacao IN ('criando','criada','falhou')),
    erro         TEXT,
    created_at   TEXT NOT NULL DEFAULT ({NOW}),
    PRIMARY KEY (sindicato_id, chave)
)"""
    d["asaas_eventos"] = f"""CREATE TABLE asaas_eventos_novo (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    {_COL_SIND},
    evento_id     TEXT NOT NULL,
    evento        TEXT NOT NULL,
    pagamento_id  TEXT,
    empresa_id    INTEGER,
    situacao      TEXT NOT NULL DEFAULT 'recebido' CHECK (situacao IN ('recebido','processado','erro','ignorado')),
    tentativas    INTEGER NOT NULL DEFAULT 0,
    erro          TEXT,
    payload       TEXT NOT NULL,
    recebido_em   TEXT NOT NULL DEFAULT ({NOW}),
    processado_em TEXT,
    UNIQUE (sindicato_id, evento_id)
)"""
    d["asaas_sincronizacoes"] = f"""CREATE TABLE asaas_sincronizacoes_novo (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    {_COL_SIND},
    tipo           TEXT NOT NULL,
    origem         TEXT NOT NULL,                                          -- manual | automatica
    situacao       TEXT NOT NULL CHECK (situacao IN ('rodando','ok','parcial','erro')),
    usuario_id     INTEGER REFERENCES users(id),
    resumo         TEXT,
    erro           TEXT,
    iniciado_em    TEXT NOT NULL DEFAULT ({NOW}),
    finalizado_em  TEXT
)"""
    d["asaas_falhas"] = f"""CREATE TABLE asaas_falhas_novo (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    {_COL_SIND},
    operacao    TEXT NOT NULL,
    status_http INTEGER,
    mensagem    TEXT NOT NULL,
    created_at  TEXT NOT NULL DEFAULT ({NOW})
)"""
    return d


_INDICES = [
    "CREATE INDEX empresas_sind_cidade_idx ON empresas (sindicato_id, cidade, bairro)",
    "CREATE INDEX empresas_sind_nome_idx ON empresas (sindicato_id, nome COLLATE NOCASE)",
    "CREATE INDEX empresas_sind_rua_idx ON empresas (sindicato_id, rua COLLATE NOCASE)",
    "CREATE INDEX empresas_sind_porte_idx ON empresas (sindicato_id, porte_id)",
    "CREATE INDEX empresas_sind_situacao_idx ON empresas (sindicato_id, situacao_id)",
    "CREATE INDEX empresas_sind_tipo_idx ON empresas (sindicato_id, tipo_empresa_id)",
    "CREATE INDEX empresas_sind_revisao_idx ON empresas (sindicato_id, precisa_revisao)",
    "CREATE INDEX empresas_sind_receita_idx ON empresas (sindicato_id, receita_classificacao)",
    "CREATE INDEX empresas_geo_idx ON empresas (latitude, longitude)",
    "CREATE INDEX empresas_geocode_status_idx ON empresas (geocode_status)",       # fila do geocodificador (todas as contas)
    "CREATE INDEX empresas_receita_status_idx ON empresas (receita_status)",       # fila da verificação na Receita (todas as contas)
    "CREATE INDEX interacoes_empresa_idx ON interacoes (empresa_id, data_interacao)",
    "CREATE INDEX interacoes_sind_idx ON interacoes (sindicato_id, data_interacao)",
    "CREATE INDEX asaas_cobrancas_empresa_idx ON asaas_cobrancas (sindicato_id, empresa_id, vencimento)",
    "CREATE INDEX asaas_cobrancas_parcel_idx ON asaas_cobrancas (sindicato_id, parcelamento_id)",
    "CREATE INDEX asaas_cobrancas_ref_idx ON asaas_cobrancas (sindicato_id, referencia_externa)",
    "CREATE INDEX asaas_cobrancas_status_idx ON asaas_cobrancas (sindicato_id, status)",
    "CREATE INDEX asaas_eventos_situacao_idx ON asaas_eventos (sindicato_id, situacao, id)",
    "CREATE INDEX asaas_historico_cobranca_idx ON asaas_cobranca_historico (sindicato_id, cobranca_id, id)",
    "CREATE INDEX asaas_historico_empresa_idx ON asaas_cobranca_historico (sindicato_id, empresa_id, id)",
    "CREATE INDEX asaas_parcelamentos_empresa_idx ON asaas_parcelamentos (sindicato_id, empresa_id)",
    "CREATE INDEX importacoes_sind_idx ON importacoes (sindicato_id, criada_em)",
]

_GATILHOS_EXISTENTES = [
    f"""CREATE TRIGGER empresas_updated AFTER UPDATE ON empresas
BEGIN UPDATE empresas SET updated_at = {NOW} WHERE id = NEW.id; END""",  # nosec B608 - DDL: nomes vêm de listas fixas do código, nunca de entrada externa
    """CREATE TRIGGER empresas_cnpj_receita AFTER UPDATE OF cnpj ON empresas WHEN OLD.cnpj IS NOT NEW.cnpj
BEGIN
    UPDATE empresas SET receita_status = CASE WHEN NEW.cnpj IS NULL THEN 'sem_cnpj' ELSE 'pendente' END,
        receita_classificacao = NULL, receita_situacao = NULL, receita_data_situacao = NULL, receita_motivo = NULL,
        receita_porte = NULL, receita_mei = NULL, receita_razao_social = NULL, receita_fonte = NULL,
        receita_consultado_em = NULL, receita_tentativas = 0, receita_erro = NULL
    WHERE id = NEW.id;
END""",
    """CREATE TRIGGER empresas_receita_sem_cnpj AFTER INSERT ON empresas WHEN NEW.cnpj IS NULL AND NEW.receita_status = 'pendente'
BEGIN
    UPDATE empresas SET receita_status = 'sem_cnpj' WHERE id = NEW.id;
END""",
    """CREATE TRIGGER interacoes_no_delete BEFORE DELETE ON interacoes
BEGIN SELECT RAISE(ABORT, 'O histórico de interações é imutável (append-only).'); END""",
    """CREATE TRIGGER interacoes_no_update BEFORE UPDATE ON interacoes
BEGIN SELECT RAISE(ABORT, 'O histórico de interações é imutável (append-only).'); END""",
]

_AUDIT_GATILHOS = [
    """CREATE TRIGGER audit_log_no_delete BEFORE DELETE ON audit_log
BEGIN SELECT RAISE(ABORT, 'A trilha de auditoria é imutável.'); END""",
    """CREATE TRIGGER audit_log_no_update BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'A trilha de auditoria é imutável.'); END""",
]

# (tabela filha, coluna que aponta, tabela pai): o pai precisa ser do MESMO sindicato da filha.
_MESMO_SINDICATO = [
    ("empresas", "situacao_id", "situacoes"), ("empresas", "porte_id", "portes"), ("empresas", "tipo_empresa_id", "tipos_empresa"),
    ("empresas", "importacao_id", "importacoes"),
    ("interacoes", "empresa_id", "empresas"), ("interacoes", "situacao_resultante_id", "situacoes"),
    ("asaas_clientes", "empresa_id", "empresas"), ("asaas_parcelamentos", "empresa_id", "empresas"),
    ("asaas_cobrancas", "empresa_id", "empresas"), ("asaas_cobranca_historico", "empresa_id", "empresas"),
    ("asaas_criacoes", "empresa_id", "empresas"), ("asaas_eventos", "empresa_id", "empresas"),
]


def _gatilhos_de_defesa() -> list[str]:
    msg = "Registro de outro sindicato (isolamento entre sindicatos)."
    out = []
    for filha, col, pai in _MESMO_SINDICATO:
        eventos = ["INSERT"] if filha == "interacoes" else ["INSERT", "UPDATE"]  # interações já são imutáveis
        for ev in eventos:
            out.append(f"""CREATE TRIGGER {filha}_{col}_mesmo_sind_{ev.lower()[:3]} BEFORE {ev} ON {filha}
WHEN NEW.{col} IS NOT NULL AND (SELECT sindicato_id FROM {pai} WHERE id = NEW.{col}) IS NOT NEW.sindicato_id
BEGIN SELECT RAISE(ABORT, '{msg}'); END""")  # nosec B608 - DDL: nomes vêm de listas fixas do código, nunca de entrada externa
    for filha, col, pai in (("empresa_categorias", "categoria_id", "categorias"), ("empresa_campos_valores", "campo_id", "campos_personalizados")):
        for ev in ("INSERT", "UPDATE"):
            out.append(f"""CREATE TRIGGER {filha}_mesmo_sind_{ev.lower()[:3]} BEFORE {ev} ON {filha}
WHEN (SELECT sindicato_id FROM empresas WHERE id = NEW.empresa_id) IS NOT (SELECT sindicato_id FROM {pai} WHERE id = NEW.{col})
BEGIN SELECT RAISE(ABORT, '{msg}'); END""")  # nosec B608 - DDL: nomes vêm de listas fixas do código, nunca de entrada externa
    out.append(f"""CREATE TRIGGER interacao_anexos_mesma_empresa BEFORE INSERT ON interacao_anexos
WHEN (SELECT empresa_id FROM interacoes WHERE id = NEW.interacao_id) IS NOT NEW.empresa_id
BEGIN SELECT RAISE(ABORT, '{msg}'); END""")  # nosec B608 - DDL: nomes vêm de listas fixas do código, nunca de entrada externa
    out.append(f"""CREATE TRIGGER importacao_linhas_mesma_empresa BEFORE INSERT ON importacao_linhas
WHEN NEW.empresa_id IS NOT NULL AND (SELECT sindicato_id FROM empresas WHERE id = NEW.empresa_id)
     IS NOT (SELECT sindicato_id FROM importacoes WHERE id = NEW.importacao_id)
BEGIN SELECT RAISE(ABORT, '{msg}'); END""")  # nosec B608 - DDL: nomes vêm de listas fixas do código, nunca de entrada externa
    return out


def _sequencia(db, tabela: str):
    r = db.execute("SELECT seq FROM sqlite_sequence WHERE name=?", (tabela,)).fetchone()
    return r[0] if r else None


def _reconstruir(db, tabela: str, ddl_novo: str, sid: int | None) -> None:
    """Cria <tabela>_novo, copia as linhas (todas as colunas antigas + sindicato_id), troca e preserva o AUTOINCREMENT."""
    antigas = [r[1] for r in db.execute(f"PRAGMA table_info({tabela})")]  # nosec B608 (nomes fixos do código)
    seq = _sequencia(db, tabela)
    db.execute(ddl_novo)
    existe = db.execute(f"SELECT COUNT(*) FROM {tabela}").fetchone()[0]  # nosec B608
    if existe:
        if sid is None:
            raise RuntimeError(f"{tabela} tem dados mas não há sindicato para recebê-los")
        cols = ", ".join(antigas)
        db.execute(f"INSERT INTO {tabela}_novo ({cols}, sindicato_id) SELECT {cols}, ? FROM {tabela}", (sid,))  # nosec B608
    db.execute(f"DROP TABLE {tabela}")  # nosec B608
    db.execute(f"ALTER TABLE {tabela}_novo RENAME TO {tabela}")  # nosec B608
    if seq is not None:
        if db.execute("SELECT 1 FROM sqlite_sequence WHERE name=?", (tabela,)).fetchone():
            db.execute("UPDATE sqlite_sequence SET seq=? WHERE name=?", (seq, tabela))
        else:
            db.execute("INSERT INTO sqlite_sequence (name, seq) VALUES (?, ?)", (tabela, seq))


def migrar(drv: sqlite3.Connection) -> None:
    """Aplica a v12. Chamada por init_db com a conexão sqlite3 crua. Tudo ou nada."""
    modo_antes = drv.isolation_level
    drv.isolation_level = None  # controle manual de transação
    drv.execute("PRAGMA foreign_keys=OFF")
    try:
        drv.execute("BEGIN IMMEDIATE")
        db = drv
        n_users = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        tem_negocio = any(db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in _NEGOCIO)  # nosec B608
        existente = bool(n_users or tem_negocio)

        db.execute(f"""CREATE TABLE sindicatos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL UNIQUE COLLATE NOCASE CHECK (length(nome) BETWEEN 2 AND 120),
    slug TEXT NOT NULL UNIQUE CHECK (length(slug) BETWEEN 2 AND 50 AND slug NOT GLOB '*[^a-z0-9-]*'),
    ativo INTEGER NOT NULL DEFAULT 1 CHECK (ativo IN (0,1)),
    created_at TEXT NOT NULL DEFAULT ({NOW}),
    updated_at TEXT NOT NULL DEFAULT ({NOW})
)""")
        db.execute(f"CREATE TRIGGER sindicatos_updated AFTER UPDATE ON sindicatos\nBEGIN UPDATE sindicatos SET updated_at = {NOW} WHERE id = NEW.id; END")  # nosec B608 - DDL com constante do código ({NOW}), sem entrada externa
        db.execute(f"""CREATE TABLE asaas_contas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sindicato_id INTEGER NOT NULL UNIQUE REFERENCES sindicatos(id) ON DELETE RESTRICT,
    api_key_cifrada TEXT NOT NULL,                              -- AES-GCM (APP_SECRET_KEY); nunca em claro
    key_final TEXT NOT NULL CHECK (length(key_final) <= 8),     -- só os últimos caracteres, para a tela
    ambiente TEXT NOT NULL CHECK (ambiente IN ('sandbox','producao')),
    webhook_id TEXT NOT NULL UNIQUE,                            -- parte aleatória e opaca da URL do webhook
    webhook_token_cifrado TEXT,
    webhook_email TEXT CHECK (webhook_email IS NULL OR length(webhook_email) <= 320),
    sync_auto_minutos INTEGER NOT NULL DEFAULT 30 CHECK (sync_auto_minutos >= 0),
    ativa INTEGER NOT NULL DEFAULT 1 CHECK (ativa IN (0,1)),
    ultima_validacao_em TEXT,
    ultimo_erro TEXT CHECK (ultimo_erro IS NULL OR length(ultimo_erro) <= 300),
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL DEFAULT ({NOW}),
    updated_at TEXT NOT NULL DEFAULT ({NOW})
)""")
        db.execute(f"CREATE TRIGGER asaas_contas_updated AFTER UPDATE ON asaas_contas\nBEGIN UPDATE asaas_contas SET updated_at = {NOW} WHERE id = NEW.id; END")  # nosec B608 - DDL com constante do código ({NOW}), sem entrada externa

        sid = None
        if existente:
            nome = (os.environ.get("SINDICATO_INICIAL_NOME") or "Sindinorte").strip() or "Sindinorte"
            sid = db.execute("INSERT INTO sindicatos (nome, slug) VALUES (?, ?)", (nome, _slug(nome))).lastrowid
        else:
            # instalação nova: os cadastros-padrão antigos (sem dono) saem; cada sindicato criado recebe os seus
            for t in ("situacoes", "portes", "tipos_empresa"):
                db.execute(f"DELETE FROM {t}")  # nosec B608
                db.execute("DELETE FROM sqlite_sequence WHERE name = ?", (t,))  # ids dos cadastros do primeiro sindicato começam em 1

        novas = _tabelas_novas(db)
        for t in _TABELAS_DO_CRM:
            _reconstruir(db, t, novas[t], sid)
        for ddl in _INDICES + _GATILHOS_EXISTENTES:
            db.execute(ddl)

        # users: papel superadmin (sem sindicato) / admin e comum (com sindicato)
        db.execute(f"""CREATE TABLE users_novo (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    sindicato_id          INTEGER REFERENCES sindicatos(id) ON DELETE RESTRICT,
    username              TEXT NOT NULL UNIQUE COLLATE NOCASE
                          CHECK (length(username) BETWEEN 3 AND 50 AND username NOT GLOB '*[^A-Za-z0-9._-]*'),
    email                 TEXT UNIQUE COLLATE NOCASE CHECK (email IS NULL OR length(email) <= 320),
    full_name             TEXT,
    password_hash         TEXT NOT NULL,
    role                  TEXT NOT NULL CHECK (role IN ('superadmin','admin','comum')),
    is_active             INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0,1)),
    must_change_password  INTEGER NOT NULL DEFAULT 0 CHECK (must_change_password IN (0,1)),
    failed_attempts       INTEGER NOT NULL DEFAULT 0,
    locked_until          TEXT,
    last_login_at         TEXT,
    created_at            TEXT NOT NULL DEFAULT ({NOW}),
    updated_at            TEXT NOT NULL DEFAULT ({NOW}),
    CONSTRAINT users_papel_sindicato CHECK ((role = 'superadmin' AND sindicato_id IS NULL) OR (role <> 'superadmin' AND sindicato_id IS NOT NULL))
)""")
        db.execute("""INSERT INTO users_novo (id, sindicato_id, username, email, full_name, password_hash, role, is_active,
                        must_change_password, failed_attempts, locked_until, last_login_at, created_at, updated_at)
SELECT id, CASE WHEN role = 'admin' THEN NULL ELSE ? END, username, email, full_name, password_hash,
       CASE WHEN role = 'admin' THEN 'superadmin' ELSE 'comum' END,
       is_active, must_change_password, failed_attempts, locked_until, last_login_at, created_at, updated_at FROM users""", (sid,))
        seq = _sequencia(db, "users")
        db.execute("DROP TABLE users")
        db.execute("ALTER TABLE users_novo RENAME TO users")
        if seq is not None:
            db.execute("UPDATE sqlite_sequence SET seq=? WHERE name='users'", (seq,))
        db.execute(f"CREATE TRIGGER users_updated AFTER UPDATE ON users\nBEGIN UPDATE users SET updated_at = {NOW} WHERE id = NEW.id; END")  # nosec B608 - DDL com constante do código ({NOW}), sem entrada externa
        db.execute("CREATE INDEX users_sindicato_idx ON users(sindicato_id)")

        # sessions: sindicato ativo (só o superadmin usa). Sessões que já existem ficam no sindicato inicial.
        db.execute("ALTER TABLE sessions ADD COLUMN sindicato_ativo_id INTEGER REFERENCES sindicatos(id) ON DELETE SET NULL")
        if sid is not None:
            db.execute("UPDATE sessions SET sindicato_ativo_id = ? WHERE user_id IN (SELECT id FROM users WHERE role = 'superadmin')", (sid,))

        # audit_log: sindicato_id (nulo = evento global). Só ETIQUETA as linhas antigas; o conteúdo não muda.
        db.execute("DROP TRIGGER audit_log_no_update")
        db.execute("DROP TRIGGER audit_log_no_delete")
        db.execute("ALTER TABLE audit_log ADD COLUMN sindicato_id INTEGER REFERENCES sindicatos(id) ON DELETE RESTRICT")
        if sid is not None:
            db.execute("UPDATE audit_log SET sindicato_id = ?", (sid,))
        db.execute("CREATE INDEX audit_log_sind_idx ON audit_log (sindicato_id, occurred_at)")
        for ddl in _AUDIT_GATILHOS:
            db.execute(ddl)

        for ddl in _gatilhos_de_defesa():
            db.execute(ddl)

        # conferência final: nada pode ter ficado órfão nem corrompido; senão tudo é desfeito
        quebras = db.execute("PRAGMA foreign_key_check").fetchall()
        if quebras:
            raise RuntimeError(f"Migração v12 cancelada: chaves estrangeiras quebradas {quebras[:3]}")
        ok = db.execute("PRAGMA integrity_check").fetchone()[0]
        if ok != "ok":
            raise RuntimeError(f"Migração v12 cancelada: integrity_check = {ok}")
        db.execute("INSERT INTO schema_migrations (version) VALUES (12)")
        drv.execute("COMMIT")
    except BaseException:
        if drv.in_transaction:
            drv.execute("ROLLBACK")
        raise
    finally:
        drv.execute("PRAGMA foreign_keys=ON")
        drv.isolation_level = modo_antes
