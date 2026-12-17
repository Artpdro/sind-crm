"""Migração v13: o sistema passa a administrar UM único sindicato (fim do "multisindicatos").

Hierarquia de usuários mantida: `superadmin`, `admin` e `comum`. O que muda no banco:
  * a tabela `sindicatos` e todas as colunas `sindicato_id` / `sessions.sindicato_ativo_id` deixam de existir;
  * as chaves únicas voltam a ser globais (CNPJ, nome de situação/porte/tipo/grupo, chave de campo personalizado...);
  * a conta do Asaas, que era uma por sindicato, vira UMA só (`asaas_contas`, linha id = 1), com a chave recifrada;
  * os gatilhos de "mesmo sindicato" saem; ficam os de integridade (histórico imutável, anexo da mesma empresa...).

Bancos que NUNCA foram multisindicato (versão 11 ou anterior) só ganham o perfil `superadmin` (os antigos administradores
viram superadministradores, como já acontecia ao migrar para multisindicato) e a tabela da conta única do Asaas.

Bancos multisindicato (versão 12): se existe UM sindicato, ele é o sindicato do sistema. Se existem VÁRIOS, só é possível
manter um: defina SINDICATO_MANTER=<identificador (slug), número ou nome> no .env. Os dados dos demais (empresas, cobranças,
usuários, auditoria, conta do Asaas) são REMOVIDOS; o backup automático feito por `init_db` antes da migração os preserva.
Se vários sindicatos têm dados e SINDICATO_MANTER não está definido, a migração se recusa a rodar e nada é alterado.

Segue o procedimento de 12 passos do SQLite (tabela nova, cópia, apaga a antiga, renomeia), numa ÚNICA transação com chaves
estrangeiras desligadas durante a troca e conferidas (`PRAGMA foreign_key_check`) antes do COMMIT: qualquer falha desfaz tudo."""
import re
import sqlite3

from app.config import get_settings
from app.security import crypto

NOW = "strftime('%Y-%m-%d %H:%M:%f','now')"

_CATALOGOS = ["situacoes", "portes", "tipos_empresa", "categorias"]
_DERIVADAS = ["campos_personalizados", "importacoes", "empresas", "interacoes"]
_ASAAS = ["asaas_clientes", "asaas_parcelamentos", "asaas_cobrancas", "asaas_cobranca_historico", "asaas_criacoes",
          "asaas_eventos", "asaas_sincronizacoes", "asaas_falhas"]
# tabelas com dado do sindicato: servem para saber se um sindicato "tem dados" (decide qual manter)
_NEGOCIO = ["empresas", "categorias", "campos_personalizados", "importacoes", "interacoes", "asaas_clientes", "asaas_parcelamentos",
            "asaas_cobrancas", "asaas_cobranca_historico", "asaas_criacoes", "asaas_eventos", "asaas_sincronizacoes", "asaas_falhas"]
# (tabela, coluna) que apontam para users: quem aparece aqui não pode ser apagado
_REFS_USUARIO = [("empresas", "created_by"), ("empresas", "updated_by"), ("interacoes", "usuario_id"), ("importacoes", "usuario_id"),
                 ("interacao_anexos", "usuario_id"), ("asaas_parcelamentos", "created_by"), ("asaas_cobrancas", "created_by"),
                 ("asaas_cobranca_historico", "usuario_id"), ("asaas_criacoes", "usuario_id"), ("asaas_sincronizacoes", "usuario_id")]

_COL = "sindicato_id INTEGER NOT NULL REFERENCES sindicatos(id) ON DELETE RESTRICT"


def _ddl_catalogo(nome: str, extra: str = "") -> str:
    return f"""CREATE TABLE {nome}_novo (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL UNIQUE COLLATE NOCASE CHECK (length(nome) BETWEEN 1 AND 80),{extra}
    ativa INTEGER NOT NULL DEFAULT 1 CHECK (ativa IN (0,1))
)"""


_SITUACOES_EXTRA = """
    cor TEXT NOT NULL DEFAULT '#6b7280' CHECK (length(cor) = 7 AND cor GLOB '#[0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F]'),"""

# tabelas cujo DDL vem do que já está no banco (e só perde a coluna sindicato_id e as chaves por sindicato)
_TROCAS = {
    "campos_personalizados": [(r"chave\s+TEXT\s+NOT\s+NULL\s+CHECK", "chave TEXT NOT NULL UNIQUE CHECK")],
    "empresas": [(r"cnpj\s+TEXT\s+CHECK", "cnpj TEXT CONSTRAINT empresas_cnpj_key UNIQUE\n                           CHECK")],
}
_EXTRAS_A_REMOVER = {
    "campos_personalizados": r",\s*UNIQUE\s*\(sindicato_id,\s*chave\)",
    "empresas": r",\s*CONSTRAINT\s+empresas_sind_cnpj_key\s+UNIQUE\s*\(sindicato_id,\s*cnpj\)",
}


def _ddl_atual(db, tabela: str) -> str:
    return db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (tabela,)).fetchone()[0]


def _ddl_sem_sindicato(db, tabela: str) -> str:
    """DDL atual da tabela sem a coluna sindicato_id e sem as chaves por sindicato; nome `<tabela>_novo`.
    Cada ajuste precisa casar EXATAMENTE uma vez: se o texto do banco divergir do esperado, a migração para e desfaz."""
    sql = _ddl_atual(db, tabela)
    m = re.match(r'\s*CREATE TABLE\s+"?(\w+)"?\s*\(', sql)
    if not (m and m.group(1) == tabela):  # não usar assert: some com python -O e a migração seguiria às cegas
        raise RuntimeError(f"DDL inesperado para {tabela}")
    resto = sql[m.end():]
    ajustes = [(r"\s*" + re.escape(_COL) + r",", "")]
    if tabela in _EXTRAS_A_REMOVER:
        ajustes.append((_EXTRAS_A_REMOVER[tabela], ""))
    ajustes += [(p, n) for p, n in _TROCAS.get(tabela, [])]
    for padrao, novo in ajustes:
        resto, n = re.subn(padrao, lambda _m, novo=novo: novo, resto, count=2)
        if n != 1:
            raise RuntimeError(f"{tabela}: trecho esperado não encontrado ({padrao[:50]})")
    if "sindicato" in resto.lower():
        raise RuntimeError(f"{tabela}: ainda há referência a sindicato após a conversão")
    return f"CREATE TABLE {tabela}_novo ({resto}"


_DDL_FIXOS = {
    "situacoes": _ddl_catalogo("situacoes", _SITUACOES_EXTRA).replace("    ativa INTEGER NOT NULL DEFAULT 1 CHECK (ativa IN (0,1))\n)",
                                                                     "    ativa INTEGER NOT NULL DEFAULT 1 CHECK (ativa IN (0,1)),\n    ordem INTEGER NOT NULL DEFAULT 0\n)"),
    "portes": _ddl_catalogo("portes"),
    "tipos_empresa": _ddl_catalogo("tipos_empresa"),
    "categorias": _ddl_catalogo("categorias"),
    "asaas_clientes": f"""CREATE TABLE asaas_clientes_novo (
    asaas_id          TEXT PRIMARY KEY,                                   -- cus_...
    empresa_id        INTEGER NOT NULL UNIQUE REFERENCES empresas(id) ON DELETE RESTRICT,
    cpf_cnpj          TEXT,
    removido_no_asaas INTEGER NOT NULL DEFAULT 0 CHECK (removido_no_asaas IN (0,1)),
    payload           TEXT NOT NULL,
    sincronizado_em   TEXT NOT NULL,
    created_at        TEXT NOT NULL DEFAULT ({NOW})
)""",
    "asaas_parcelamentos": f"""CREATE TABLE asaas_parcelamentos_novo (
    asaas_id                TEXT PRIMARY KEY,                             -- ins_...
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
    created_at              TEXT NOT NULL DEFAULT ({NOW})
)""",
    "asaas_cobrancas": f"""CREATE TABLE asaas_cobrancas_novo (
    asaas_id                TEXT PRIMARY KEY,                             -- pay_...
    empresa_id              INTEGER NOT NULL REFERENCES empresas(id) ON DELETE RESTRICT,
    parcelamento_id         TEXT REFERENCES asaas_parcelamentos(asaas_id),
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
    created_at              TEXT NOT NULL DEFAULT ({NOW})
)""",
    "asaas_cobranca_historico": f"""CREATE TABLE asaas_cobranca_historico_novo (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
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
)""",
    "asaas_criacoes": f"""CREATE TABLE asaas_criacoes_novo (
    chave        TEXT PRIMARY KEY,
    empresa_id   INTEGER NOT NULL REFERENCES empresas(id),
    usuario_id   INTEGER NOT NULL REFERENCES users(id),
    cobranca_id  TEXT,
    situacao     TEXT NOT NULL CHECK (situacao IN ('criando','criada','falhou')),
    erro         TEXT,
    created_at   TEXT NOT NULL DEFAULT ({NOW})
)""",
    "asaas_eventos": f"""CREATE TABLE asaas_eventos_novo (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    evento_id     TEXT NOT NULL UNIQUE,
    evento        TEXT NOT NULL,
    pagamento_id  TEXT,
    empresa_id    INTEGER,
    situacao      TEXT NOT NULL DEFAULT 'recebido' CHECK (situacao IN ('recebido','processado','erro','ignorado')),
    tentativas    INTEGER NOT NULL DEFAULT 0,
    erro          TEXT,
    payload       TEXT NOT NULL,
    recebido_em   TEXT NOT NULL DEFAULT ({NOW}),
    processado_em TEXT
)""",
    "asaas_sincronizacoes": f"""CREATE TABLE asaas_sincronizacoes_novo (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    tipo           TEXT NOT NULL,
    origem         TEXT NOT NULL,                                          -- manual | automatica
    situacao       TEXT NOT NULL CHECK (situacao IN ('rodando','ok','parcial','erro')),
    usuario_id     INTEGER REFERENCES users(id),
    resumo         TEXT,
    erro           TEXT,
    iniciado_em    TEXT NOT NULL DEFAULT ({NOW}),
    finalizado_em  TEXT
)""",
    "asaas_falhas": f"""CREATE TABLE asaas_falhas_novo (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    operacao    TEXT NOT NULL,
    status_http INTEGER,
    mensagem    TEXT NOT NULL,
    created_at  TEXT NOT NULL DEFAULT ({NOW})
)""",
    "sessions": f"""CREATE TABLE sessions_novo (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash    TEXT NOT NULL UNIQUE,      -- SHA-256 do token; o token em si nunca é gravado
    csrf_token    TEXT NOT NULL,
    ip            TEXT,
    user_agent    TEXT,
    created_at    TEXT NOT NULL DEFAULT ({NOW}),
    last_seen_at  TEXT NOT NULL DEFAULT ({NOW}),
    expires_at    TEXT NOT NULL,             -- limite absoluto
    revoked_at    TEXT
)""",
    "audit_log": f"""CREATE TABLE audit_log_novo (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    occurred_at  TEXT NOT NULL DEFAULT ({NOW}),
    user_id      INTEGER,
    username     TEXT,
    action       TEXT NOT NULL,
    entity_type  TEXT,
    entity_id    INTEGER,
    ip           TEXT,
    details      TEXT NOT NULL DEFAULT '{{}}'
)""",
}


def _ddl_users(papel_check: str = "role IN ('superadmin','admin','comum')") -> str:
    return f"""CREATE TABLE users_novo (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    username              TEXT NOT NULL UNIQUE COLLATE NOCASE
                          CHECK (length(username) BETWEEN 3 AND 50 AND username NOT GLOB '*[^A-Za-z0-9._-]*'),
    email                 TEXT UNIQUE COLLATE NOCASE CHECK (email IS NULL OR length(email) <= 320),
    full_name             TEXT,
    password_hash         TEXT NOT NULL,
    role                  TEXT NOT NULL CHECK ({papel_check}),
    is_active             INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0,1)),
    must_change_password  INTEGER NOT NULL DEFAULT 0 CHECK (must_change_password IN (0,1)),
    failed_attempts       INTEGER NOT NULL DEFAULT 0,
    locked_until          TEXT,
    last_login_at         TEXT,
    created_at            TEXT NOT NULL DEFAULT ({NOW}),
    updated_at            TEXT NOT NULL DEFAULT ({NOW})
)"""


_DDL_ASAAS_CONTA = f"""CREATE TABLE asaas_contas (
    id INTEGER PRIMARY KEY CHECK (id = 1),                      -- UMA conta só no sistema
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
)"""

_INDICES = [
    "CREATE INDEX sessions_user_idx ON sessions(user_id)",
    "CREATE INDEX audit_log_time_idx ON audit_log(occurred_at)",
    "CREATE INDEX audit_log_entity_idx ON audit_log(entity_type, entity_id)",
    "CREATE INDEX empresas_geo_idx ON empresas (latitude, longitude)",
    "CREATE INDEX empresas_cidade_bairro_idx ON empresas (cidade, bairro)",
    "CREATE INDEX empresas_rua_idx ON empresas (rua COLLATE NOCASE)",
    "CREATE INDEX empresas_situacao_idx ON empresas (situacao_id)",
    "CREATE INDEX empresas_porte_idx ON empresas (porte_id)",
    "CREATE INDEX empresas_tipo_idx ON empresas (tipo_empresa_id)",
    "CREATE INDEX empresas_nome_idx ON empresas (nome COLLATE NOCASE)",
    "CREATE INDEX empresas_revisao_idx ON empresas (precisa_revisao)",
    "CREATE INDEX empresas_geocode_status_idx ON empresas (geocode_status)",
    "CREATE INDEX empresas_receita_status_idx ON empresas (receita_status)",
    "CREATE INDEX empresas_receita_classificacao_idx ON empresas (receita_classificacao)",
    "CREATE INDEX interacoes_empresa_idx ON interacoes (empresa_id, data_interacao)",
    "CREATE INDEX asaas_parcelamentos_empresa_idx ON asaas_parcelamentos(empresa_id)",
    "CREATE INDEX asaas_cobrancas_empresa_idx ON asaas_cobrancas(empresa_id, vencimento)",
    "CREATE INDEX asaas_cobrancas_status_idx ON asaas_cobrancas(status)",
    "CREATE INDEX asaas_cobrancas_parcel_idx ON asaas_cobrancas(parcelamento_id)",
    "CREATE INDEX asaas_cobrancas_ref_idx ON asaas_cobrancas(referencia_externa)",
    "CREATE INDEX asaas_historico_empresa_idx ON asaas_cobranca_historico(empresa_id, id)",
    "CREATE INDEX asaas_historico_cobranca_idx ON asaas_cobranca_historico(cobranca_id, id)",
    "CREATE INDEX asaas_eventos_situacao_idx ON asaas_eventos(situacao, id)",
]

_GATILHOS_BASE = [
    f"CREATE TRIGGER users_updated AFTER UPDATE ON users\nBEGIN UPDATE users SET updated_at = {NOW} WHERE id = NEW.id; END",  # nosec B608 - DDL com constante do código
    f"CREATE TRIGGER asaas_contas_updated AFTER UPDATE ON asaas_contas\nBEGIN UPDATE asaas_contas SET updated_at = {NOW} WHERE id = NEW.id; END",  # nosec B608
]

# recriados só quando as tabelas do CRM são reconstruídas (banco que vinha de multisindicato)
_GATILHOS_CRM = [
    f"CREATE TRIGGER empresas_updated AFTER UPDATE ON empresas\nBEGIN UPDATE empresas SET updated_at = {NOW} WHERE id = NEW.id; END",  # nosec B608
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
    """CREATE TRIGGER audit_log_no_delete BEFORE DELETE ON audit_log
BEGIN SELECT RAISE(ABORT, 'A trilha de auditoria é imutável.'); END""",
    """CREATE TRIGGER audit_log_no_update BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'A trilha de auditoria é imutável.'); END""",
]

# gatilhos da v12 em tabelas que NÃO são reconstruídas (precisam sair antes: mencionam sindicato_id)
_GATILHOS_DA_V12 = ["empresa_categorias_mesmo_sind_ins", "empresa_categorias_mesmo_sind_upd", "empresa_campos_valores_mesmo_sind_ins",
                    "empresa_campos_valores_mesmo_sind_upd", "importacao_linhas_mesma_empresa", "interacao_anexos_mesma_empresa"]
_GATILHO_ANEXO = """CREATE TRIGGER interacao_anexos_mesma_empresa BEFORE INSERT ON interacao_anexos
WHEN (SELECT empresa_id FROM interacoes WHERE id = NEW.interacao_id) IS NOT NEW.empresa_id
BEGIN SELECT RAISE(ABORT, 'O anexo precisa ser da mesma empresa da interação.'); END"""


def _existe(db, nome: str) -> bool:
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (nome,)).fetchone() is not None


def _sequencia(db, tabela: str):
    r = db.execute("SELECT seq FROM sqlite_sequence WHERE name=?", (tabela,)).fetchone()
    return r[0] if r else None


def _reconstruir(db, tabela: str, ddl_novo: str, filtro: str = "1", params: tuple = ()) -> None:
    """Cria <tabela>_novo, copia as linhas que passam no `filtro` (sem a coluna sindicato_id), troca e preserva o AUTOINCREMENT."""
    antigas = [r[1] for r in db.execute(f"PRAGMA table_info({tabela})") if r[1] != "sindicato_id" and r[1] != "sindicato_ativo_id"]  # nosec B608 (nomes fixos do código)
    seq = _sequencia(db, tabela)
    db.execute(ddl_novo)
    cols = ", ".join(antigas)
    db.execute(f"INSERT INTO {tabela}_novo ({cols}) SELECT {cols} FROM {tabela} WHERE {filtro}", params)  # nosec B608 (nomes e filtro fixos do código)
    db.execute(f"DROP TABLE {tabela}")  # nosec B608
    db.execute(f"ALTER TABLE {tabela}_novo RENAME TO {tabela}")  # nosec B608
    if seq is not None:
        if db.execute("SELECT 1 FROM sqlite_sequence WHERE name=?", (tabela,)).fetchone():
            db.execute("UPDATE sqlite_sequence SET seq=? WHERE name=?", (seq, tabela))
        else:
            db.execute("INSERT INTO sqlite_sequence (name, seq) VALUES (?, ?)", (tabela, seq))


def _tem_dados(db, sid: int) -> bool:
    if db.execute("SELECT 1 FROM users WHERE sindicato_id = ? AND role <> 'superadmin' LIMIT 1", (sid,)).fetchone():
        return True
    return any(db.execute(f"SELECT 1 FROM {t} WHERE sindicato_id = ? LIMIT 1", (sid,)).fetchone() for t in _NEGOCIO)  # nosec B608


def _escolher_sindicato(db) -> int | None:
    """Qual sindicato vira o sindicato do sistema. None = banco sem sindicato algum."""
    todos = db.execute("SELECT id, nome, slug FROM sindicatos ORDER BY id").fetchall()
    if not todos:
        return None
    if len(todos) == 1:
        return todos[0][0]
    alvo = (get_settings().sindicato_manter or "").strip().lower()
    if alvo:
        for sid, nome, slug in todos:
            if alvo in (str(sid), (slug or "").lower(), (nome or "").lower()):
                return sid
        raise RuntimeError(f"Migração v13 cancelada: SINDICATO_MANTER='{alvo}' não corresponde a nenhum sindicato "
                           f"({', '.join(f'{s[2]}' for s in todos)}).")
    com_dados = [t for t in todos if _tem_dados(db, t[0])]
    if len(com_dados) <= 1:
        return (com_dados[0] if com_dados else todos[0])[0]
    raise RuntimeError(
        "Migração v13 cancelada: o sistema agora atende UM sindicato e este banco tem dados de vários "
        f"({', '.join(t[2] for t in com_dados)}). Defina SINDICATO_MANTER=<identificador> no arquivo .env com o sindicato que deve "
        "continuar (os dados dos demais serão removidos; uma cópia de segurança do banco é feita antes em backups/) e inicie de novo.")


def _recifrar(valor: str | None, ctx_antigo: str, ctx_novo: str) -> str | None:
    if not valor:
        return None
    try:
        return crypto.cifrar(crypto.decifrar(valor, ctx_antigo), ctx_novo)
    except crypto.SegredoIndisponivel as e:
        raise RuntimeError("Migração v13 cancelada: não foi possível abrir a chave do Asaas gravada (APP_SECRET_KEY ausente ou diferente da "
                           "usada ao gravar). Restaure a APP_SECRET_KEY original no .env e inicie de novo.") from e


def _migrar_conta_asaas(db, sid: int | None) -> None:
    """A conta do Asaas do sindicato mantido vira a conta única do sistema (mesmo webhook_id: o endereço já cadastrado no Asaas continua valendo)."""
    if _existe(db, "asaas_contas"):
        db.execute("ALTER TABLE asaas_contas RENAME TO asaas_contas_antiga")
    db.execute(_DDL_ASAAS_CONTA)
    if sid is not None and _existe(db, "asaas_contas_antiga"):
        c = db.execute("SELECT api_key_cifrada, key_final, ambiente, webhook_id, webhook_token_cifrado, webhook_email, sync_auto_minutos, ativa, "
                       "ultima_validacao_em, ultimo_erro, created_by, created_at FROM asaas_contas_antiga WHERE sindicato_id = ?", (sid,)).fetchone()
        if c:
            chave = _recifrar(c[0], f"asaas:{sid}:api_key", crypto.CTX_ASAAS_API_KEY)
            token = _recifrar(c[4], f"asaas:{sid}:webhook_token", crypto.CTX_ASAAS_WEBHOOK_TOKEN)
            db.execute("INSERT INTO asaas_contas (id, api_key_cifrada, key_final, ambiente, webhook_id, webhook_token_cifrado, webhook_email, "
                       "sync_auto_minutos, ativa, ultima_validacao_em, ultimo_erro, created_by, created_at) VALUES (1,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (chave, c[1], c[2], c[3], token, c[5], c[6], c[7], c[8], c[9], c[10], c[11]))
    if _existe(db, "asaas_contas_antiga"):
        db.execute("DROP TABLE asaas_contas_antiga")


def _semear_padroes(db) -> None:
    """Cadastros-padrão (iguais aos da instalação nova), só nas tabelas que ficaram vazias (ex.: banco multisindicato sem nenhum sindicato)."""
    vazia = lambda t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] == 0  # noqa: E731  # nosec B608 (nomes fixos)
    if vazia("situacoes"):
        for ordem, (nome, cor) in enumerate([("Ativa", "#15803d"), ("Inativa", "#6b7280"), ("Em acompanhamento", "#b45309"), ("Visitada", "#1d4ed8"),
                                             ("Contato realizado", "#0e7490"), ("Sem contato", "#b91c1c"), ("Pendente", "#a16207")], start=1):
            db.execute("INSERT INTO situacoes (nome, cor, ordem) VALUES (?, ?, ?)", (nome, cor, ordem))
    if vazia("portes"):
        for nome in ("ME", "EPP", "MEI", "Demais"):
            db.execute("INSERT INTO portes (nome) VALUES (?)", (nome,))
    if vazia("tipos_empresa"):
        for nome in ("Matriz", "Filial", "MEI"):
            db.execute("INSERT INTO tipos_empresa (nome) VALUES (?)", (nome,))


def _remover_multisindicato(db, manter: int | None) -> None:
    filtro, par = ("sindicato_id = ?", (manter,)) if manter is not None else ("0", ())
    # TODOS os gatilhos da v12 (isolamento por sindicato) saem antes: um que cite tabela já trocada faria o RENAME falhar
    marcas = ",".join("?" * len(_GATILHOS_DA_V12))
    for (g,) in db.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND (sql LIKE '%sindicato%' OR name IN (" + marcas + "))",  # nosec B608
                           _GATILHOS_DA_V12).fetchall():
        db.execute(f'DROP TRIGGER IF EXISTS "{g}"')  # nosec B608 (nome vindo do próprio banco)
    # users por último dos CRM, mas a decisão de quem sai vem antes: quem é de outro sindicato (nunca superadmin)
    removidos = [r[0] for r in db.execute("SELECT id FROM users WHERE role <> 'superadmin' AND sindicato_id IS NOT ?", (manter,))]

    for t in _CATALOGOS:
        _reconstruir(db, t, _DDL_FIXOS[t], filtro, par)
    for t in _DERIVADAS:
        _reconstruir(db, t, _ddl_sem_sindicato(db, t), filtro, par)
    for t in _ASAAS:
        _reconstruir(db, t, _DDL_FIXOS[t], filtro, par)

    # linhas-filhas de empresas/cadastros de outros sindicatos (tabelas sem sindicato_id) não podem ficar órfãs
    db.execute("DELETE FROM empresa_categorias WHERE empresa_id NOT IN (SELECT id FROM empresas) OR categoria_id NOT IN (SELECT id FROM categorias)")
    db.execute("DELETE FROM empresa_campos_valores WHERE empresa_id NOT IN (SELECT id FROM empresas) OR campo_id NOT IN (SELECT id FROM campos_personalizados)")
    db.execute("DELETE FROM interacao_anexos WHERE interacao_id NOT IN (SELECT id FROM interacoes)")
    db.execute("DELETE FROM importacao_linhas WHERE importacao_id NOT IN (SELECT id FROM importacoes)")

    # usuários: o sindicato mantido + superadmins; sem sindicato_id. Quem é de outro sindicato sai (ou é bloqueado se ainda for citado).
    _reconstruir(db, "users", _ddl_users(), "1")
    for uid in removidos:
        citado = any(db.execute(f"SELECT 1 FROM {t} WHERE {c} = ? LIMIT 1", (uid,)).fetchone() for t, c in _REFS_USUARIO)  # nosec B608
        if citado:
            db.execute("UPDATE users SET is_active = 0 WHERE id = ?", (uid,))
        else:
            db.execute("DELETE FROM users WHERE id = ?", (uid,))
    db.execute("DELETE FROM password_reset_tokens WHERE user_id NOT IN (SELECT id FROM users)")
    db.execute("DELETE FROM sessions WHERE user_id NOT IN (SELECT id FROM users)")

    _reconstruir(db, "sessions", _DDL_FIXOS["sessions"], "user_id IN (SELECT id FROM users)")
    # auditoria: eventos do sindicato mantido e os globais; o conteúdo das linhas nunca é alterado
    _reconstruir(db, "audit_log", _DDL_FIXOS["audit_log"], "sindicato_id IS NULL OR sindicato_id = ?", (manter,) if manter is not None else (-1,))
    _migrar_conta_asaas(db, manter)
    db.execute("DROP TABLE sindicatos")


def _preparar_banco_unico(db) -> None:
    """Banco que nunca foi multisindicato: só o perfil `superadmin` (antigos `admin` viram superadmin) e a conta única do Asaas."""
    antigas = [r[1] for r in db.execute("PRAGMA table_info(users)")]
    seq = _sequencia(db, "users")
    db.execute(_ddl_users())
    cols = ", ".join(antigas)
    sel = ", ".join("CASE WHEN role = 'admin' THEN 'superadmin' ELSE role END" if c == "role" else c for c in antigas)
    db.execute(f"INSERT INTO users_novo ({cols}) SELECT {sel} FROM users")  # nosec B608 (nomes vindos do próprio banco)
    db.execute("DROP TABLE users")
    db.execute("ALTER TABLE users_novo RENAME TO users")
    if seq is not None:
        db.execute("UPDATE sqlite_sequence SET seq=? WHERE name='users'", (seq,))
    db.execute(_DDL_ASAAS_CONTA)


def migrar(drv: sqlite3.Connection) -> None:
    """Aplica a v13. Chamada por init_db com a conexão sqlite3 crua. Tudo ou nada."""
    modo_antes = drv.isolation_level
    drv.isolation_level = None  # controle manual de transação
    drv.execute("PRAGMA foreign_keys=OFF")
    try:
        drv.execute("BEGIN IMMEDIATE")
        db = drv
        if _existe(db, "sindicatos"):
            _remover_multisindicato(db, _escolher_sindicato(db))
            for ddl in _INDICES + _GATILHOS_BASE + _GATILHOS_CRM + [_GATILHO_ANEXO]:
                db.execute(ddl)
            _semear_padroes(db)
        else:
            _preparar_banco_unico(db)
            for ddl in _GATILHOS_BASE:
                db.execute(ddl)

        # conferência final: nada pode ter ficado órfão, corrompido nem com resto de multisindicato; senão tudo é desfeito
        quebras = db.execute("PRAGMA foreign_key_check").fetchall()
        if quebras:
            raise RuntimeError(f"Migração v13 cancelada: chaves estrangeiras quebradas {quebras[:3]}")
        ok = db.execute("PRAGMA integrity_check").fetchone()[0]
        if ok != "ok":
            raise RuntimeError(f"Migração v13 cancelada: integrity_check = {ok}")
        resto = db.execute("SELECT name FROM sqlite_master WHERE sql LIKE '%sindicato%'").fetchall()
        if resto:
            raise RuntimeError(f"Migração v13 cancelada: ainda há referência a sindicato em {[r[0] for r in resto][:5]}")
        db.execute("INSERT INTO schema_migrations (version) VALUES (13)")
        drv.execute("COMMIT")
    except BaseException:
        if drv.in_transaction:
            drv.execute("ROLLBACK")
        raise
    finally:
        drv.execute("PRAGMA foreign_keys=ON")
        drv.isolation_level = modo_antes
