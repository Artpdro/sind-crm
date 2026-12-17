"""Schema do banco (SQLite). Aplicado por `python -m scripts.init_db` (idempotente).
Regras de integridade ficam no BANCO: PK interna, CNPJ UNIQUE, CHECKs, chaves estrangeiras,
histórico e auditoria imutáveis por trigger."""
from sqlalchemy.engine import Engine

from app import migracao_v13

NOW = "strftime('%Y-%m-%d %H:%M:%f','now')"

_SCHEMA_TEMPLATE = """
BEGIN;
CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT (__NOW__));

-- ───────── Usuários e sessões ─────────
CREATE TABLE users (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    username              TEXT NOT NULL UNIQUE COLLATE NOCASE
                          CHECK (length(username) BETWEEN 3 AND 50 AND username NOT GLOB '*[^A-Za-z0-9._-]*'),
    email                 TEXT UNIQUE COLLATE NOCASE CHECK (email IS NULL OR length(email) <= 320),
    full_name             TEXT,
    password_hash         TEXT NOT NULL,
    role                  TEXT NOT NULL CHECK (role IN ('admin','operador','visualizador')),
    is_active             INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0,1)),
    must_change_password  INTEGER NOT NULL DEFAULT 0 CHECK (must_change_password IN (0,1)),
    failed_attempts       INTEGER NOT NULL DEFAULT 0,
    locked_until          TEXT,
    last_login_at         TEXT,
    created_at            TEXT NOT NULL DEFAULT (__NOW__),
    updated_at            TEXT NOT NULL DEFAULT (__NOW__)
);
CREATE TRIGGER users_updated AFTER UPDATE ON users
BEGIN UPDATE users SET updated_at = __NOW__ WHERE id = NEW.id; END;

CREATE TABLE sessions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash    TEXT NOT NULL UNIQUE,      -- SHA-256 do token; o token em si nunca é gravado
    csrf_token    TEXT NOT NULL,
    ip            TEXT,
    user_agent    TEXT,
    created_at    TEXT NOT NULL DEFAULT (__NOW__),
    last_seen_at  TEXT NOT NULL DEFAULT (__NOW__),
    expires_at    TEXT NOT NULL,             -- limite absoluto
    revoked_at    TEXT
);
CREATE INDEX sessions_user_idx ON sessions(user_id);

CREATE TABLE password_reset_tokens (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash  TEXT NOT NULL UNIQUE,
    expires_at  TEXT NOT NULL,
    used_at     TEXT,
    created_at  TEXT NOT NULL DEFAULT (__NOW__)
);

CREATE TABLE rate_limit_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    bucket      TEXT NOT NULL,
    key         TEXT NOT NULL,
    created_at  TEXT NOT NULL DEFAULT (__NOW__)
);
CREATE INDEX rate_limit_lookup ON rate_limit_events(bucket, key, created_at);

CREATE TABLE audit_log (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    occurred_at  TEXT NOT NULL DEFAULT (__NOW__),
    user_id      INTEGER,
    username     TEXT,
    action       TEXT NOT NULL,
    entity_type  TEXT,
    entity_id    INTEGER,
    ip           TEXT,
    details      TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX audit_log_time_idx ON audit_log(occurred_at);
CREATE INDEX audit_log_entity_idx ON audit_log(entity_type, entity_id);
CREATE TRIGGER audit_log_no_update BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'A trilha de auditoria é imutável.'); END;
CREATE TRIGGER audit_log_no_delete BEFORE DELETE ON audit_log
BEGIN SELECT RAISE(ABORT, 'A trilha de auditoria é imutável.'); END;

-- ───────── Tabelas de apoio configuráveis pelo administrador ─────────
CREATE TABLE situacoes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL UNIQUE COLLATE NOCASE CHECK (length(nome) BETWEEN 1 AND 80),
    cor TEXT NOT NULL DEFAULT '#6b7280' CHECK (length(cor) = 7 AND cor GLOB '#[0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F]'),
    ativa INTEGER NOT NULL DEFAULT 1 CHECK (ativa IN (0,1)),
    ordem INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE categorias (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL UNIQUE COLLATE NOCASE CHECK (length(nome) BETWEEN 1 AND 80),
    ativa INTEGER NOT NULL DEFAULT 1 CHECK (ativa IN (0,1))
);
CREATE TABLE portes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL UNIQUE COLLATE NOCASE CHECK (length(nome) BETWEEN 1 AND 80),
    ativa INTEGER NOT NULL DEFAULT 1 CHECK (ativa IN (0,1))
);
CREATE TABLE tipos_empresa (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL UNIQUE COLLATE NOCASE CHECK (length(nome) BETWEEN 1 AND 80),
    ativa INTEGER NOT NULL DEFAULT 1 CHECK (ativa IN (0,1))
);

-- ───────── Empresas ─────────
CREATE TABLE empresas (
    id                     INTEGER PRIMARY KEY AUTOINCREMENT,          -- ID interno (chave primária)
    nome                   TEXT NOT NULL CHECK (length(nome) BETWEEN 1 AND 300),
    nome_fantasia          TEXT CHECK (length(nome_fantasia) <= 300),
    -- CNPJ normalizado: 14 dígitos, texto. NULL permitido (a planilha tem linhas sem CNPJ);
    -- UNIQUE aceita vários NULL e impede dois CNPJ iguais.
    cnpj                   TEXT CONSTRAINT empresas_cnpj_key UNIQUE
                           CHECK (cnpj IS NULL OR (length(cnpj) = 14 AND cnpj NOT GLOB '*[^0-9]*')),
    email                  TEXT CHECK (length(email) <= 320),
    emails_adicionais      TEXT NOT NULL DEFAULT '[]',                 -- lista em JSON
    celular                TEXT CHECK (celular IS NULL OR (length(celular) BETWEEN 8 AND 13 AND celular NOT GLOB '*[^0-9]*')),
    fone                   TEXT CHECK (fone IS NULL OR (length(fone) BETWEEN 8 AND 13 AND fone NOT GLOB '*[^0-9]*')),
    cep                    TEXT CHECK (cep IS NULL OR (length(cep) BETWEEN 1 AND 8 AND cep NOT GLOB '*[^0-9]*')),
    rua                    TEXT CHECK (length(rua) <= 300),
    numero                 TEXT CHECK (length(numero) <= 60),          -- texto: 10A, S/N, Loja 01...
    numero_base            INTEGER,                                    -- parte numérica (preenchida pela aplicação); NULL p/ S/N
    complemento            TEXT CHECK (length(complemento) <= 300),
    bairro                 TEXT CHECK (length(bairro) <= 150),
    cidade                 TEXT CHECK (length(cidade) <= 150),
    estado                 TEXT CHECK (estado IS NULL OR (length(estado) = 2 AND estado NOT GLOB '*[^A-Z]*')),
    situacao_id            INTEGER REFERENCES situacoes(id),
    porte_id               INTEGER REFERENCES portes(id),
    tipo_empresa_id        INTEGER REFERENCES tipos_empresa(id),
    informacoes_adicionais TEXT CHECK (length(informacoes_adicionais) <= 20000),

    -- Geolocalização persistida (o mapa NUNCA geocodifica ao abrir)
    latitude               REAL CHECK (latitude  BETWEEN -90  AND 90),
    longitude              REAL CHECK (longitude BETWEEN -180 AND 180),
    geocode_status         TEXT NOT NULL DEFAULT 'pendente'
                           CHECK (geocode_status IN ('localizado','pendente','nao_encontrado','revisao')),
    geocode_endereco_usado TEXT,
    geocoded_at            TEXT,
    geocode_desatualizada  INTEGER NOT NULL DEFAULT 0 CHECK (geocode_desatualizada IN (0,1)),

    version                INTEGER NOT NULL DEFAULT 1,                 -- bloqueio otimista
    deleted_at             TEXT,                                       -- exclusão lógica
    created_by             INTEGER REFERENCES users(id),
    updated_by             INTEGER REFERENCES users(id),
    created_at             TEXT NOT NULL DEFAULT (__NOW__),
    updated_at             TEXT NOT NULL DEFAULT (__NOW__),
    CONSTRAINT empresas_lat_lon_juntos CHECK ((latitude IS NULL) = (longitude IS NULL))
);
CREATE TRIGGER empresas_updated AFTER UPDATE ON empresas
BEGIN UPDATE empresas SET updated_at = __NOW__ WHERE id = NEW.id; END;
CREATE INDEX empresas_geo_idx ON empresas (latitude, longitude);
CREATE INDEX empresas_cidade_bairro_idx ON empresas (cidade, bairro);
CREATE INDEX empresas_rua_idx ON empresas (rua COLLATE NOCASE);
CREATE INDEX empresas_situacao_idx ON empresas (situacao_id);
CREATE INDEX empresas_porte_idx ON empresas (porte_id);
CREATE INDEX empresas_tipo_idx ON empresas (tipo_empresa_id);
CREATE INDEX empresas_nome_idx ON empresas (nome COLLATE NOCASE);

CREATE TABLE empresa_categorias (
    empresa_id   INTEGER NOT NULL REFERENCES empresas(id) ON DELETE CASCADE,
    categoria_id INTEGER NOT NULL REFERENCES categorias(id) ON DELETE RESTRICT,
    PRIMARY KEY (empresa_id, categoria_id)
);
CREATE INDEX empresa_categorias_cat_idx ON empresa_categorias(categoria_id);

-- ───────── Campos personalizados ─────────
CREATE TABLE campos_personalizados (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chave TEXT NOT NULL UNIQUE CHECK (length(chave) BETWEEN 2 AND 50 AND chave GLOB '[a-z]*' AND chave NOT GLOB '*[^a-z0-9_]*'),
    rotulo TEXT NOT NULL CHECK (length(rotulo) BETWEEN 1 AND 120),
    tipo TEXT NOT NULL CHECK (tipo IN ('booleano','data','texto','numero','selecao')),
    opcoes TEXT,
    obrigatorio INTEGER NOT NULL DEFAULT 0 CHECK (obrigatorio IN (0,1)),
    ativo INTEGER NOT NULL DEFAULT 1 CHECK (ativo IN (0,1)),
    ordem INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE empresa_campos_valores (
    empresa_id   INTEGER NOT NULL REFERENCES empresas(id) ON DELETE CASCADE,
    campo_id     INTEGER NOT NULL REFERENCES campos_personalizados(id) ON DELETE CASCADE,
    valor_texto  TEXT CHECK (length(valor_texto) <= 5000),
    valor_numero REAL,
    valor_data   TEXT,
    valor_bool   INTEGER CHECK (valor_bool IN (0,1)),
    PRIMARY KEY (empresa_id, campo_id)
);

-- ───────── Histórico de interações (append-only) ─────────
CREATE TABLE interacoes (
    id                     INTEGER PRIMARY KEY AUTOINCREMENT,
    empresa_id             INTEGER NOT NULL REFERENCES empresas(id) ON DELETE RESTRICT,
    usuario_id             INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    tipo                   TEXT NOT NULL CHECK (tipo IN ('ligacao','whatsapp','email','visita','reuniao','atendimento','outro')),
    descricao              TEXT NOT NULL CHECK (length(descricao) BETWEEN 1 AND 5000),
    situacao_resultante_id INTEGER REFERENCES situacoes(id),
    observacoes            TEXT CHECK (length(observacoes) <= 5000),
    data_interacao         TEXT NOT NULL DEFAULT (__NOW__),
    created_at             TEXT NOT NULL DEFAULT (__NOW__)
);
CREATE INDEX interacoes_empresa_idx ON interacoes(empresa_id, data_interacao);
CREATE TRIGGER interacoes_no_update BEFORE UPDATE ON interacoes
BEGIN SELECT RAISE(ABORT, 'O histórico de interações é imutável (append-only).'); END;
CREATE TRIGGER interacoes_no_delete BEFORE DELETE ON interacoes
BEGIN SELECT RAISE(ABORT, 'O histórico de interações é imutável (append-only).'); END;

-- ───────── Dados iniciais (editáveis pelo administrador; não ficam fixos no código) ─────────
INSERT INTO situacoes (nome, cor, ordem) VALUES
 ('Ativa','#15803d',1),('Inativa','#6b7280',2),('Em acompanhamento','#b45309',3),
 ('Visitada','#1d4ed8',4),('Contato realizado','#0e7490',5),('Sem contato','#b91c1c',6),('Pendente','#a16207',7);
INSERT INTO portes (nome) VALUES ('Microempresa'),('Pequena'),('Média'),('Grande');
INSERT INTO tipos_empresa (nome) VALUES ('Matriz'),('Filial'),('MEI');

INSERT INTO schema_migrations (version) VALUES (1);
COMMIT;
"""
SCHEMA_SQL = _SCHEMA_TEMPLATE.replace("__NOW__", NOW)


_SCHEMA_V2_TEMPLATE = """
BEGIN;
-- Importação do Excel: cada envio gera uma "prévia" que só vira dado real após confirmação.
CREATE TABLE importacoes (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    usuario_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    nome_arquivo  TEXT NOT NULL CHECK (length(nome_arquivo) <= 120),
    sha256        TEXT NOT NULL,
    tamanho       INTEGER NOT NULL,
    status        TEXT NOT NULL CHECK (status IN ('previa','executando','concluida','cancelada','falhou')),
    modo          TEXT CHECK (modo IN ('novos','atualizar','ambos')),
    resumo        TEXT NOT NULL DEFAULT '{}',
    resultado     TEXT,
    criada_em     TEXT NOT NULL DEFAULT (__NOW__),
    concluida_em  TEXT
);
-- Linhas ficam guardadas só enquanto a prévia está aberta (minimização de dados / LGPD).
CREATE TABLE importacao_linhas (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    importacao_id  INTEGER NOT NULL REFERENCES importacoes(id) ON DELETE CASCADE,
    linha          INTEGER NOT NULL,
    acao           TEXT NOT NULL CHECK (acao IN ('novo','atualizar','sem_alteracao','duplicada','rejeitada','ja_existente')),
    revisao        INTEGER NOT NULL DEFAULT 0 CHECK (revisao IN (0,1)),
    dados          TEXT NOT NULL,
    motivos        TEXT NOT NULL DEFAULT '[]',
    avisos         TEXT NOT NULL DEFAULT '[]',
    erros          TEXT NOT NULL DEFAULT '[]',
    alteracoes     TEXT NOT NULL DEFAULT '[]',
    mantida_linha  INTEGER,
    empresa_id     INTEGER
);
CREATE INDEX importacao_linhas_idx ON importacao_linhas(importacao_id, acao, linha);

ALTER TABLE empresas ADD COLUMN precisa_revisao INTEGER NOT NULL DEFAULT 0 CHECK (precisa_revisao IN (0,1));
ALTER TABLE empresas ADD COLUMN motivos_revisao TEXT NOT NULL DEFAULT '[]';
ALTER TABLE empresas ADD COLUMN cnpj_original TEXT CHECK (cnpj_original IS NULL OR length(cnpj_original) <= 100);
ALTER TABLE empresas ADD COLUMN importacao_id INTEGER REFERENCES importacoes(id);
CREATE INDEX empresas_revisao_idx ON empresas (precisa_revisao);

INSERT INTO schema_migrations (version) VALUES (2);
COMMIT;
"""
SCHEMA_V2_SQL = _SCHEMA_V2_TEMPLATE.replace("__NOW__", NOW)

_SCHEMA_V3_TEMPLATE = """
BEGIN;
-- Cache: a mesma consulta nunca é enviada duas vezes ao serviço externo (inclusive resultados "não encontrado").
CREATE TABLE geocode_cache (
    chave      TEXT PRIMARY KEY,
    encontrado INTEGER NOT NULL CHECK (encontrado IN (0,1)),
    resultado  TEXT,
    criado_em  TEXT NOT NULL DEFAULT (__NOW__)
);
-- Trava de execução única: só UM processo geocodifica por vez (a API e o script dividem o limite de 1 consulta/s).
CREATE TABLE geocode_lease (
    id         INTEGER PRIMARY KEY CHECK (id = 1),
    holder     TEXT,
    expires_at TEXT
);
INSERT INTO geocode_lease (id) VALUES (1);

ALTER TABLE empresas ADD COLUMN geocode_tentativas INTEGER NOT NULL DEFAULT 0;
ALTER TABLE empresas ADD COLUMN geocode_precisao TEXT CHECK (geocode_precisao IS NULL OR geocode_precisao IN ('endereco','rua','cep','manual'));
ALTER TABLE empresas ADD COLUMN geocode_erro TEXT CHECK (geocode_erro IS NULL OR length(geocode_erro) <= 200);
CREATE INDEX empresas_geocode_status_idx ON empresas (geocode_status);

INSERT INTO schema_migrations (version) VALUES (3);
COMMIT;
"""
SCHEMA_V3_SQL = _SCHEMA_V3_TEMPLATE.replace("__NOW__", NOW)

_SCHEMA_V4_TEMPLATE = """
BEGIN;
-- Novo nível de precisão: 'bairro' (aproximada pelo bairro). O SQLite não altera CHECK; troca-se a coluna preservando os valores.
ALTER TABLE empresas ADD COLUMN geocode_precisao_novo TEXT CHECK (geocode_precisao_novo IS NULL OR geocode_precisao_novo IN ('endereco','rua','cep','bairro','manual'));
UPDATE empresas SET geocode_precisao_novo = geocode_precisao;
ALTER TABLE empresas DROP COLUMN geocode_precisao;
ALTER TABLE empresas RENAME COLUMN geocode_precisao_novo TO geocode_precisao;
INSERT INTO schema_migrations (version) VALUES (4);
COMMIT;
"""
SCHEMA_V4_SQL = _SCHEMA_V4_TEMPLATE

SCHEMA_V5_SQL = """
BEGIN;
-- Nível 'interpolado' (estimada entre números vizinhos) e a FONTE da coordenada (cnefe = IBGE, osm = OpenStreetMap, manual).
ALTER TABLE empresas ADD COLUMN geocode_fonte TEXT CHECK (geocode_fonte IS NULL OR geocode_fonte IN ('cnefe','osm','manual'));
UPDATE empresas SET geocode_fonte = CASE WHEN geocode_precisao = 'manual' THEN 'manual' WHEN latitude IS NOT NULL THEN 'osm' END;
ALTER TABLE empresas ADD COLUMN geocode_precisao_novo TEXT CHECK (geocode_precisao_novo IS NULL OR geocode_precisao_novo IN ('endereco','interpolado','rua','cep','bairro','manual'));
UPDATE empresas SET geocode_precisao_novo = geocode_precisao;
ALTER TABLE empresas DROP COLUMN geocode_precisao;
ALTER TABLE empresas RENAME COLUMN geocode_precisao_novo TO geocode_precisao;
INSERT INTO schema_migrations (version) VALUES (5);
COMMIT;
"""

SCHEMA_V6_SQL = """
BEGIN;
-- Situação cadastral e porte na Receita Federal, verificados automaticamente em segundo plano (cadastro e importação).
ALTER TABLE empresas ADD COLUMN receita_status TEXT NOT NULL DEFAULT 'pendente'
    CHECK (receita_status IN ('pendente','ok','nao_encontrado','sem_cnpj','erro'));
ALTER TABLE empresas ADD COLUMN receita_classificacao TEXT
    CHECK (receita_classificacao IS NULL OR receita_classificacao IN ('ativa','inapta','inativa','desconhecida'));
ALTER TABLE empresas ADD COLUMN receita_situacao TEXT CHECK (length(receita_situacao) <= 40);
ALTER TABLE empresas ADD COLUMN receita_data_situacao TEXT CHECK (length(receita_data_situacao) <= 10);
ALTER TABLE empresas ADD COLUMN receita_motivo TEXT CHECK (length(receita_motivo) <= 300);
ALTER TABLE empresas ADD COLUMN receita_porte TEXT CHECK (length(receita_porte) <= 40);
ALTER TABLE empresas ADD COLUMN receita_mei INTEGER CHECK (receita_mei IS NULL OR receita_mei IN (0,1));
ALTER TABLE empresas ADD COLUMN receita_razao_social TEXT CHECK (length(receita_razao_social) <= 300);
ALTER TABLE empresas ADD COLUMN receita_fonte TEXT CHECK (length(receita_fonte) <= 40);
ALTER TABLE empresas ADD COLUMN receita_consultado_em TEXT;
ALTER TABLE empresas ADD COLUMN receita_tentativas INTEGER NOT NULL DEFAULT 0;
ALTER TABLE empresas ADD COLUMN receita_erro TEXT CHECK (receita_erro IS NULL OR length(receita_erro) <= 200);
UPDATE empresas SET receita_status = 'sem_cnpj' WHERE cnpj IS NULL;
CREATE INDEX empresas_receita_status_idx ON empresas (receita_status);
CREATE INDEX empresas_receita_classificacao_idx ON empresas (receita_classificacao);
-- CNPJ mudou (edição, importação, qualquer caminho): o resultado antigo não vale mais; volta para a fila.
CREATE TRIGGER empresas_cnpj_receita AFTER UPDATE OF cnpj ON empresas WHEN OLD.cnpj IS NOT NEW.cnpj
BEGIN
    UPDATE empresas SET receita_status = CASE WHEN NEW.cnpj IS NULL THEN 'sem_cnpj' ELSE 'pendente' END,
        receita_classificacao = NULL, receita_situacao = NULL, receita_data_situacao = NULL, receita_motivo = NULL,
        receita_porte = NULL, receita_mei = NULL, receita_razao_social = NULL, receita_fonte = NULL,
        receita_consultado_em = NULL, receita_tentativas = 0, receita_erro = NULL
    WHERE id = NEW.id;
END;
INSERT INTO schema_migrations (version) VALUES (6);
COMMIT;
"""

SCHEMA_V7_SQL = """
BEGIN;
-- Empresa gravada sem CNPJ (cadastro ou importação) já nasce como 'sem_cnpj' na Receita, em vez de 'pendente'
-- (antes ficava mostrando "Verificando…" até a fila passar por ela).
CREATE TRIGGER empresas_receita_sem_cnpj AFTER INSERT ON empresas WHEN NEW.cnpj IS NULL AND NEW.receita_status = 'pendente'
BEGIN
    UPDATE empresas SET receita_status = 'sem_cnpj' WHERE id = NEW.id;
END;
UPDATE empresas SET receita_status = 'sem_cnpj' WHERE cnpj IS NULL AND receita_status = 'pendente';
INSERT INTO schema_migrations (version) VALUES (7);
COMMIT;
"""

SCHEMA_V8_SQL = """
BEGIN;
-- Portes passam a ser os mesmos da Receita Federal: MEI, ME, EPP e Demais.
UPDATE portes SET nome = 'ME' WHERE nome = 'Microempresa' AND NOT EXISTS (SELECT 1 FROM portes WHERE nome = 'ME');
UPDATE portes SET nome = 'EPP' WHERE nome = 'Pequena' AND NOT EXISTS (SELECT 1 FROM portes WHERE nome = 'EPP');
INSERT OR IGNORE INTO portes (nome) VALUES ('MEI'), ('ME'), ('EPP'), ('Demais');
UPDATE portes SET ativa = 1 WHERE nome IN ('MEI', 'ME', 'EPP', 'Demais');
UPDATE empresas SET porte_id = (SELECT id FROM portes WHERE nome = 'ME') WHERE porte_id IN (SELECT id FROM portes WHERE nome = 'Microempresa');
UPDATE empresas SET porte_id = (SELECT id FROM portes WHERE nome = 'EPP') WHERE porte_id IN (SELECT id FROM portes WHERE nome = 'Pequena');
UPDATE empresas SET porte_id = (SELECT id FROM portes WHERE nome = 'Demais') WHERE porte_id IN (SELECT id FROM portes WHERE nome IN ('Média', 'Grande'));
DELETE FROM portes WHERE nome IN ('Microempresa', 'Pequena', 'Média', 'Grande');
-- quem já foi verificado na Receita e está sem porte (ou é MEI marcado como ME) recebe o porte da Receita
UPDATE empresas SET porte_id = (SELECT id FROM portes WHERE nome = 'MEI')
 WHERE receita_mei = 1 AND (porte_id IS NULL OR porte_id = (SELECT id FROM portes WHERE nome = 'ME'));
UPDATE empresas SET porte_id = (SELECT id FROM portes WHERE nome = CASE receita_porte WHEN 'Microempresa' THEN 'ME'
                                WHEN 'Empresa de Pequeno Porte' THEN 'EPP' WHEN 'Demais' THEN 'Demais' END)
 WHERE porte_id IS NULL AND receita_porte IN ('Microempresa', 'Empresa de Pequeno Porte', 'Demais');
-- "Categorias" passam a se chamar Grupos (mesma tabela); grupo não tem "inativo": todos ficam disponíveis
UPDATE categorias SET ativa = 1;
INSERT INTO schema_migrations (version) VALUES (8);
COMMIT;
"""

SCHEMA_V9_SQL = """
BEGIN;
-- Anexos (fotos/arquivos) das interações, ex.: comprovar uma visita. Opcionais; o conteúdo fica no próprio banco
-- (o backup leva junto). Ficam numa tabela à parte para a listagem nunca carregar os arquivos.
CREATE TABLE interacao_anexos (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    interacao_id  INTEGER NOT NULL REFERENCES interacoes(id) ON DELETE RESTRICT,
    empresa_id    INTEGER NOT NULL REFERENCES empresas(id) ON DELETE RESTRICT,
    usuario_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    nome          TEXT NOT NULL CHECK (length(nome) BETWEEN 1 AND 120),
    mime          TEXT NOT NULL,
    tamanho       INTEGER NOT NULL CHECK (tamanho > 0),
    sha256        TEXT NOT NULL,
    conteudo      BLOB NOT NULL,
    created_at    TEXT NOT NULL DEFAULT (__NOW__)
);
CREATE INDEX interacao_anexos_interacao_idx ON interacao_anexos(interacao_id);
INSERT INTO schema_migrations (version) VALUES (9);
COMMIT;
""".replace("__NOW__", NOW)  # nosec B608 (constante do código)

SCHEMA_V11_SQL = """
-- Perfis: admin (Administrador) e comum (Usuário Comum: consulta, relatórios e registro de visitas).
-- 'operador' e 'visualizador' viram 'comum'. Reconstrução da tabela (12 passos do SQLite) com chaves
-- estrangeiras desligadas, para o DROP não apagar sessões em cascata. O backup pré-migração é automático.
PRAGMA foreign_keys=OFF;
BEGIN;
CREATE TABLE users_novo (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    username              TEXT NOT NULL UNIQUE COLLATE NOCASE
                          CHECK (length(username) BETWEEN 3 AND 50 AND username NOT GLOB '*[^A-Za-z0-9._-]*'),
    email                 TEXT UNIQUE COLLATE NOCASE CHECK (email IS NULL OR length(email) <= 320),
    full_name             TEXT,
    password_hash         TEXT NOT NULL,
    role                  TEXT NOT NULL CHECK (role IN ('admin','comum')),
    is_active             INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0,1)),
    must_change_password  INTEGER NOT NULL DEFAULT 0 CHECK (must_change_password IN (0,1)),
    failed_attempts       INTEGER NOT NULL DEFAULT 0,
    locked_until          TEXT,
    last_login_at         TEXT,
    created_at            TEXT NOT NULL DEFAULT (__NOW__),
    updated_at            TEXT NOT NULL DEFAULT (__NOW__)
);
INSERT INTO users_novo (id, username, email, full_name, password_hash, role, is_active, must_change_password,
                        failed_attempts, locked_until, last_login_at, created_at, updated_at)
SELECT id, username, email, full_name, password_hash,
       CASE WHEN role = 'admin' THEN 'admin' ELSE 'comum' END,
       is_active, must_change_password, failed_attempts, locked_until, last_login_at, created_at, updated_at
FROM users;
DROP TABLE users;
ALTER TABLE users_novo RENAME TO users;
CREATE TRIGGER users_updated AFTER UPDATE ON users
BEGIN UPDATE users SET updated_at = __NOW__ WHERE id = NEW.id; END;
INSERT INTO schema_migrations (version) VALUES (11);
COMMIT;
PRAGMA foreign_keys=ON;
""".replace("__NOW__", NOW)  # nosec B608 (constante do código)

SCHEMA_V10_SQL = """
BEGIN;
-- Integração com o Asaas (API v3). O Asaas é a fonte dos dados cadastrais e financeiros; estas tabelas são uma
-- CÓPIA sincronizada (consulta rápida) + o vínculo entre os IDs internos e os do Asaas. Valores em CENTAVOS (inteiro).
CREATE TABLE asaas_clientes (
    asaas_id          TEXT PRIMARY KEY,                                   -- cus_...
    empresa_id        INTEGER NOT NULL UNIQUE REFERENCES empresas(id) ON DELETE RESTRICT,
    cpf_cnpj          TEXT,
    removido_no_asaas INTEGER NOT NULL DEFAULT 0 CHECK (removido_no_asaas IN (0,1)),
    payload           TEXT NOT NULL,                                      -- JSON bruto devolvido pelo Asaas
    sincronizado_em   TEXT NOT NULL,
    created_at        TEXT NOT NULL DEFAULT (__NOW__)
);
CREATE TABLE asaas_parcelamentos (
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
    created_at              TEXT NOT NULL DEFAULT (__NOW__)
);
CREATE INDEX asaas_parcelamentos_empresa_idx ON asaas_parcelamentos(empresa_id);
CREATE TABLE asaas_cobrancas (
    asaas_id                TEXT PRIMARY KEY,                             -- pay_...
    empresa_id              INTEGER NOT NULL REFERENCES empresas(id) ON DELETE RESTRICT,
    parcelamento_id         TEXT REFERENCES asaas_parcelamentos(asaas_id),
    numero_parcela          INTEGER,
    forma                   TEXT NOT NULL,                                -- BOLETO, PIX, CREDIT_CARD, UNDEFINED
    status                  TEXT NOT NULL,                                -- PENDING, RECEIVED, CONFIRMED, OVERDUE, REFUNDED...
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
    desconto                TEXT,                                         -- JSON {value, dueDateLimitDays, type}
    juros                   TEXT,                                         -- JSON {value}
    multa                   TEXT,                                         -- JSON {value, type}
    removida                INTEGER NOT NULL DEFAULT 0 CHECK (removida IN (0,1)),
    payload                 TEXT NOT NULL,
    sincronizado_em         TEXT NOT NULL,
    created_by              INTEGER REFERENCES users(id),
    created_at              TEXT NOT NULL DEFAULT (__NOW__)
);
CREATE INDEX asaas_cobrancas_empresa_idx ON asaas_cobrancas(empresa_id, vencimento);
CREATE INDEX asaas_cobrancas_status_idx ON asaas_cobrancas(status);
CREATE INDEX asaas_cobrancas_parcel_idx ON asaas_cobrancas(parcelamento_id);
CREATE INDEX asaas_cobrancas_ref_idx ON asaas_cobrancas(referencia_externa);
-- Histórico de alterações financeiras (criada, status, valor, vencimento, removida/restaurada), com a origem.
CREATE TABLE asaas_cobranca_historico (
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
    created_at         TEXT NOT NULL DEFAULT (__NOW__)
);
CREATE INDEX asaas_historico_empresa_idx ON asaas_cobranca_historico(empresa_id, id);
CREATE INDEX asaas_historico_cobranca_idx ON asaas_cobranca_historico(cobranca_id, id);
-- Eventos do webhook. evento_id UNIQUE = o mesmo evento nunca é processado duas vezes.
CREATE TABLE asaas_eventos (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    evento_id     TEXT NOT NULL UNIQUE,
    evento        TEXT NOT NULL,
    pagamento_id  TEXT,
    empresa_id    INTEGER,
    situacao      TEXT NOT NULL DEFAULT 'recebido' CHECK (situacao IN ('recebido','processado','erro','ignorado')),
    tentativas    INTEGER NOT NULL DEFAULT 0,
    erro          TEXT,
    payload       TEXT NOT NULL,
    recebido_em   TEXT NOT NULL DEFAULT (__NOW__),
    processado_em TEXT
);
CREATE INDEX asaas_eventos_situacao_idx ON asaas_eventos(situacao, id);
-- Chave de idempotência da criação de cobrança (evita cobrança duplicada em duplo clique/repetição/timeout).
CREATE TABLE asaas_criacoes (
    chave        TEXT PRIMARY KEY,
    empresa_id   INTEGER NOT NULL REFERENCES empresas(id),
    usuario_id   INTEGER NOT NULL REFERENCES users(id),
    cobranca_id  TEXT,
    situacao     TEXT NOT NULL CHECK (situacao IN ('criando','criada','falhou')),
    erro         TEXT,
    created_at   TEXT NOT NULL DEFAULT (__NOW__)
);
CREATE TABLE asaas_sincronizacoes (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    tipo           TEXT NOT NULL,
    origem         TEXT NOT NULL,                                          -- manual | automatica
    situacao       TEXT NOT NULL CHECK (situacao IN ('rodando','ok','parcial','erro')),
    usuario_id     INTEGER REFERENCES users(id),
    resumo         TEXT,
    erro           TEXT,
    iniciado_em    TEXT NOT NULL DEFAULT (__NOW__),
    finalizado_em  TEXT
);
-- Erros de comunicação com a API (sem chave, sem dados pessoais).
CREATE TABLE asaas_falhas (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    operacao    TEXT NOT NULL,
    status_http INTEGER,
    mensagem    TEXT NOT NULL,
    created_at  TEXT NOT NULL DEFAULT (__NOW__)
);
INSERT INTO schema_migrations (version) VALUES (10);
COMMIT;
""".replace("__NOW__", NOW)  # nosec B608 (constante do código)

# v12 era a versão "multisindicato" (removida). O número fica reservado; a v13 converte quem já a tinha aplicado.
SCHEMA_V12_SQL = """
BEGIN;
INSERT INTO schema_migrations (version) VALUES (12);
COMMIT;
"""

MIGRACOES = [(1, SCHEMA_SQL), (2, SCHEMA_V2_SQL), (3, SCHEMA_V3_SQL), (4, SCHEMA_V4_SQL), (5, SCHEMA_V5_SQL), (6, SCHEMA_V6_SQL), (7, SCHEMA_V7_SQL),
             (8, SCHEMA_V8_SQL), (9, SCHEMA_V9_SQL), (10, SCHEMA_V10_SQL), (11, SCHEMA_V11_SQL),
             (12, SCHEMA_V12_SQL), (13, migracao_v13.migrar)]  # v13: sistema de um único sindicato (função Python; ver migracao_v13.py)


def _backup_antes_de_migrar(drv, engine: Engine, primeira: int) -> None:
    """Cópia consistente do banco ANTES de aplicar migrações novas (arquivo ao lado do banco, pasta backups/).
    Se a cópia falhar, a migração NÃO roda (melhor parar do que arriscar os dados)."""
    import sqlite3
    from datetime import datetime
    from pathlib import Path
    caminho = engine.url.database
    if engine.url.get_backend_name() != "sqlite" or not caminho or caminho == ":memory:":
        return
    pasta = Path(caminho).resolve().parent.parent / "backups"
    pasta.mkdir(parents=True, exist_ok=True)
    destino = pasta / f"pre-migracao-v{primeira}-{datetime.now().strftime('%Y%m%d-%H%M%S')}.db"
    dst = sqlite3.connect(str(destino))
    try:
        drv.backup(dst)
        ok = dst.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        dst.close()
    if ok != "ok":
        destino.unlink(missing_ok=True)
        raise RuntimeError(f"Backup antes da migração falhou na verificação de integridade ({ok}); migração cancelada.")


def init_db(engine: Engine) -> bool:
    """Aplica as migrações que faltam, em ordem, sem tocar nos dados. Retorna True se aplicou alguma."""
    raw = engine.raw_connection()
    try:
        drv = raw.driver_connection
        tem = drv.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_migrations'").fetchone()
        feitas = {r[0] for r in drv.execute("SELECT version FROM schema_migrations")} if tem else set()
        aplicou = False
        pendentes = [v for v, _ in MIGRACOES if v not in feitas]
        if feitas and pendentes:
            _backup_antes_de_migrar(drv, engine, pendentes[0])  # banco com dados + migração pendente: copia antes de mexer
        for versao, sql in MIGRACOES:
            if versao not in feitas:
                if callable(sql):
                    sql(drv)
                else:
                    drv.executescript(sql)
                aplicou = True
        return aplicou
    finally:
        raw.close()
