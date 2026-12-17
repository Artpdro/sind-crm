BEGIN TRANSACTION;
CREATE TABLE "asaas_clientes" (
    sindicato_id INTEGER NOT NULL REFERENCES sindicatos(id) ON DELETE RESTRICT,
    asaas_id          TEXT NOT NULL,                                      -- cus_...
    empresa_id        INTEGER NOT NULL REFERENCES empresas(id) ON DELETE RESTRICT,
    cpf_cnpj          TEXT,
    removido_no_asaas INTEGER NOT NULL DEFAULT 0 CHECK (removido_no_asaas IN (0,1)),
    payload           TEXT NOT NULL,
    sincronizado_em   TEXT NOT NULL,
    created_at        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f','now')),
    PRIMARY KEY (sindicato_id, asaas_id),
    UNIQUE (sindicato_id, empresa_id)
);
CREATE TABLE "asaas_cobranca_historico" (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    sindicato_id INTEGER NOT NULL REFERENCES sindicatos(id) ON DELETE RESTRICT,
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
    created_at         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f','now'))
);
CREATE TABLE "asaas_cobrancas" (
    sindicato_id INTEGER NOT NULL REFERENCES sindicatos(id) ON DELETE RESTRICT,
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
    created_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f','now')),
    PRIMARY KEY (sindicato_id, asaas_id),
    FOREIGN KEY (sindicato_id, parcelamento_id) REFERENCES asaas_parcelamentos(sindicato_id, asaas_id)
);
CREATE TABLE asaas_contas (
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
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f','now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f','now'))
);
INSERT INTO "asaas_contas" VALUES(1,1,'v1.j9Cojjnhw0oZI6SygzFfCWjCpzwc87JByWUHkOD0ApdeZQ==','1234','sandbox','wid1',NULL,NULL,30,1,NULL,NULL,NULL,'2026-12-16 05:23:11.002','2026-12-16 05:23:11.002');
CREATE TABLE "asaas_criacoes" (
    sindicato_id INTEGER NOT NULL REFERENCES sindicatos(id) ON DELETE RESTRICT,
    chave        TEXT NOT NULL,
    empresa_id   INTEGER NOT NULL REFERENCES empresas(id),
    usuario_id   INTEGER NOT NULL REFERENCES users(id),
    cobranca_id  TEXT,
    situacao     TEXT NOT NULL CHECK (situacao IN ('criando','criada','falhou')),
    erro         TEXT,
    created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f','now')),
    PRIMARY KEY (sindicato_id, chave)
);
CREATE TABLE "asaas_eventos" (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    sindicato_id INTEGER NOT NULL REFERENCES sindicatos(id) ON DELETE RESTRICT,
    evento_id     TEXT NOT NULL,
    evento        TEXT NOT NULL,
    pagamento_id  TEXT,
    empresa_id    INTEGER,
    situacao      TEXT NOT NULL DEFAULT 'recebido' CHECK (situacao IN ('recebido','processado','erro','ignorado')),
    tentativas    INTEGER NOT NULL DEFAULT 0,
    erro          TEXT,
    payload       TEXT NOT NULL,
    recebido_em   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f','now')),
    processado_em TEXT,
    UNIQUE (sindicato_id, evento_id)
);
CREATE TABLE "asaas_falhas" (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    sindicato_id INTEGER NOT NULL REFERENCES sindicatos(id) ON DELETE RESTRICT,
    operacao    TEXT NOT NULL,
    status_http INTEGER,
    mensagem    TEXT NOT NULL,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f','now'))
);
CREATE TABLE "asaas_parcelamentos" (
    sindicato_id INTEGER NOT NULL REFERENCES sindicatos(id) ON DELETE RESTRICT,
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
    created_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f','now')),
    PRIMARY KEY (sindicato_id, asaas_id)
);
CREATE TABLE "asaas_sincronizacoes" (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    sindicato_id INTEGER NOT NULL REFERENCES sindicatos(id) ON DELETE RESTRICT,
    tipo           TEXT NOT NULL,
    origem         TEXT NOT NULL,                                          -- manual | automatica
    situacao       TEXT NOT NULL CHECK (situacao IN ('rodando','ok','parcial','erro')),
    usuario_id     INTEGER REFERENCES users(id),
    resumo         TEXT,
    erro           TEXT,
    iniciado_em    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f','now')),
    finalizado_em  TEXT
);
CREATE TABLE audit_log (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    occurred_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f','now')),
    user_id      INTEGER,
    username     TEXT,
    action       TEXT NOT NULL,
    entity_type  TEXT,
    entity_id    INTEGER,
    ip           TEXT,
    details      TEXT NOT NULL DEFAULT '{}'
, sindicato_id INTEGER REFERENCES sindicatos(id) ON DELETE RESTRICT);
CREATE TABLE "campos_personalizados" (
    sindicato_id INTEGER NOT NULL REFERENCES sindicatos(id) ON DELETE RESTRICT,
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chave TEXT NOT NULL CHECK (length(chave) BETWEEN 2 AND 50 AND chave GLOB '[a-z]*' AND chave NOT GLOB '*[^a-z0-9_]*'),
    rotulo TEXT NOT NULL CHECK (length(rotulo) BETWEEN 1 AND 120),
    tipo TEXT NOT NULL CHECK (tipo IN ('booleano','data','texto','numero','selecao')),
    opcoes TEXT,
    obrigatorio INTEGER NOT NULL DEFAULT 0 CHECK (obrigatorio IN (0,1)),
    ativo INTEGER NOT NULL DEFAULT 1 CHECK (ativo IN (0,1)),
    ordem INTEGER NOT NULL DEFAULT 0,
    UNIQUE (sindicato_id, chave)
);
CREATE TABLE "categorias" (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sindicato_id INTEGER NOT NULL REFERENCES sindicatos(id) ON DELETE RESTRICT,
    nome TEXT NOT NULL COLLATE NOCASE CHECK (length(nome) BETWEEN 1 AND 80),
    ativa INTEGER NOT NULL DEFAULT 1 CHECK (ativa IN (0,1)),
    UNIQUE (sindicato_id, nome)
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
CREATE TABLE empresa_categorias (
    empresa_id   INTEGER NOT NULL REFERENCES empresas(id) ON DELETE CASCADE,
    categoria_id INTEGER NOT NULL REFERENCES categorias(id) ON DELETE RESTRICT,
    PRIMARY KEY (empresa_id, categoria_id)
);
CREATE TABLE "empresas" (
    sindicato_id INTEGER NOT NULL REFERENCES sindicatos(id) ON DELETE RESTRICT,
    id                     INTEGER PRIMARY KEY AUTOINCREMENT,          -- ID interno (chave primária)
    nome                   TEXT NOT NULL CHECK (length(nome) BETWEEN 1 AND 300),
    nome_fantasia          TEXT CHECK (length(nome_fantasia) <= 300),
    -- CNPJ normalizado: 14 dígitos, texto. NULL permitido (a planilha tem linhas sem CNPJ);
    -- UNIQUE aceita vários NULL e impede dois CNPJ iguais.
    cnpj                   TEXT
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
    created_at             TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f','now')),
    updated_at             TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f','now')), precisa_revisao INTEGER NOT NULL DEFAULT 0 CHECK (precisa_revisao IN (0,1)), motivos_revisao TEXT NOT NULL DEFAULT '[]', cnpj_original TEXT CHECK (cnpj_original IS NULL OR length(cnpj_original) <= 100), importacao_id INTEGER REFERENCES importacoes(id), geocode_tentativas INTEGER NOT NULL DEFAULT 0, geocode_erro TEXT CHECK (geocode_erro IS NULL OR length(geocode_erro) <= 200), geocode_fonte TEXT CHECK (geocode_fonte IS NULL OR geocode_fonte IN ('cnefe','osm','manual')), geocode_precisao TEXT CHECK (geocode_precisao IS NULL OR geocode_precisao IN ('endereco','interpolado','rua','cep','bairro','manual')), receita_status TEXT NOT NULL DEFAULT 'pendente'
    CHECK (receita_status IN ('pendente','ok','nao_encontrado','sem_cnpj','erro')), receita_classificacao TEXT
    CHECK (receita_classificacao IS NULL OR receita_classificacao IN ('ativa','inapta','inativa','desconhecida')), receita_situacao TEXT CHECK (length(receita_situacao) <= 40), receita_data_situacao TEXT CHECK (length(receita_data_situacao) <= 10), receita_motivo TEXT CHECK (length(receita_motivo) <= 300), receita_porte TEXT CHECK (length(receita_porte) <= 40), receita_mei INTEGER CHECK (receita_mei IS NULL OR receita_mei IN (0,1)), receita_razao_social TEXT CHECK (length(receita_razao_social) <= 300), receita_fonte TEXT CHECK (length(receita_fonte) <= 40), receita_consultado_em TEXT, receita_tentativas INTEGER NOT NULL DEFAULT 0, receita_erro TEXT CHECK (receita_erro IS NULL OR length(receita_erro) <= 200),
    CONSTRAINT empresas_lat_lon_juntos CHECK ((latitude IS NULL) = (longitude IS NULL)),
    CONSTRAINT empresas_sind_cnpj_key UNIQUE (sindicato_id, cnpj)
);
INSERT INTO "empresas" VALUES(1,1,'Emp sa',NULL,'12345678000195',NULL,'[]',NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,'pendente',NULL,NULL,0,1,NULL,NULL,NULL,'2026-12-16 05:23:10.991','2026-12-16 05:23:10.991',0,'[]',NULL,NULL,0,NULL,NULL,NULL,'pendente',NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,0,NULL);
INSERT INTO "empresas" VALUES(2,2,'Emp sb',NULL,'12345678000195',NULL,'[]',NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,'pendente',NULL,NULL,0,1,NULL,NULL,NULL,'2026-12-16 05:23:10.992','2026-12-16 05:23:10.992',0,'[]',NULL,NULL,0,NULL,NULL,NULL,'pendente',NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,0,NULL);
CREATE TABLE geocode_cache (
    chave      TEXT PRIMARY KEY,
    encontrado INTEGER NOT NULL CHECK (encontrado IN (0,1)),
    resultado  TEXT,
    criado_em  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f','now'))
);
CREATE TABLE geocode_lease (
    id         INTEGER PRIMARY KEY CHECK (id = 1),
    holder     TEXT,
    expires_at TEXT
);
INSERT INTO "geocode_lease" VALUES(1,NULL,NULL);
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
CREATE TABLE "importacoes" (
    sindicato_id INTEGER NOT NULL REFERENCES sindicatos(id) ON DELETE RESTRICT,
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    usuario_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    nome_arquivo  TEXT NOT NULL CHECK (length(nome_arquivo) <= 120),
    sha256        TEXT NOT NULL,
    tamanho       INTEGER NOT NULL,
    status        TEXT NOT NULL CHECK (status IN ('previa','executando','concluida','cancelada','falhou')),
    modo          TEXT CHECK (modo IN ('novos','atualizar','ambos')),
    resumo        TEXT NOT NULL DEFAULT '{}',
    resultado     TEXT,
    criada_em     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f','now')),
    concluida_em  TEXT
);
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
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f','now'))
);
CREATE TABLE "interacoes" (
    sindicato_id INTEGER NOT NULL REFERENCES sindicatos(id) ON DELETE RESTRICT,
    id                     INTEGER PRIMARY KEY AUTOINCREMENT,
    empresa_id             INTEGER NOT NULL REFERENCES empresas(id) ON DELETE RESTRICT,
    usuario_id             INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    tipo                   TEXT NOT NULL CHECK (tipo IN ('ligacao','whatsapp','email','visita','reuniao','atendimento','outro')),
    descricao              TEXT NOT NULL CHECK (length(descricao) BETWEEN 1 AND 5000),
    situacao_resultante_id INTEGER REFERENCES situacoes(id),
    observacoes            TEXT CHECK (length(observacoes) <= 5000),
    data_interacao         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f','now')),
    created_at             TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f','now'))
);
CREATE TABLE password_reset_tokens (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash  TEXT NOT NULL UNIQUE,
    expires_at  TEXT NOT NULL,
    used_at     TEXT,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f','now'))
);
CREATE TABLE "portes" (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sindicato_id INTEGER NOT NULL REFERENCES sindicatos(id) ON DELETE RESTRICT,
    nome TEXT NOT NULL COLLATE NOCASE CHECK (length(nome) BETWEEN 1 AND 80),
    ativa INTEGER NOT NULL DEFAULT 1 CHECK (ativa IN (0,1)),
    UNIQUE (sindicato_id, nome)
);
CREATE TABLE rate_limit_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    bucket      TEXT NOT NULL,
    key         TEXT NOT NULL,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f','now'))
);
CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f','now')));
INSERT INTO "schema_migrations" VALUES(1,'2026-12-16 05:23:10.916');
INSERT INTO "schema_migrations" VALUES(2,'2026-12-16 05:23:10.920');
INSERT INTO "schema_migrations" VALUES(3,'2026-12-16 05:23:10.922');
INSERT INTO "schema_migrations" VALUES(4,'2026-12-16 05:23:10.928');
INSERT INTO "schema_migrations" VALUES(5,'2026-12-16 05:23:10.933');
INSERT INTO "schema_migrations" VALUES(6,'2026-12-16 05:23:10.940');
INSERT INTO "schema_migrations" VALUES(7,'2026-12-16 05:23:10.943');
INSERT INTO "schema_migrations" VALUES(8,'2026-12-16 05:23:10.944');
INSERT INTO "schema_migrations" VALUES(9,'2026-12-16 05:23:10.944');
INSERT INTO "schema_migrations" VALUES(10,'2026-12-16 05:23:10.946');
INSERT INTO "schema_migrations" VALUES(11,'2026-12-16 05:23:10.948');
INSERT INTO "schema_migrations" VALUES(12,'2026-12-16 05:23:10.989');
CREATE TABLE sessions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash    TEXT NOT NULL UNIQUE,      -- SHA-256 do token; o token em si nunca é gravado
    csrf_token    TEXT NOT NULL,
    ip            TEXT,
    user_agent    TEXT,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f','now')),
    last_seen_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f','now')),
    expires_at    TEXT NOT NULL,             -- limite absoluto
    revoked_at    TEXT
, sindicato_ativo_id INTEGER REFERENCES sindicatos(id) ON DELETE SET NULL);
CREATE TABLE sindicatos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL UNIQUE COLLATE NOCASE CHECK (length(nome) BETWEEN 2 AND 120),
    slug TEXT NOT NULL UNIQUE CHECK (length(slug) BETWEEN 2 AND 50 AND slug NOT GLOB '*[^a-z0-9-]*'),
    ativo INTEGER NOT NULL DEFAULT 1 CHECK (ativo IN (0,1)),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f','now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f','now'))
);
INSERT INTO "sindicatos" VALUES(1,'Sind A','sa',1,'2026-12-16 05:23:10.991','2026-12-16 05:23:10.991');
INSERT INTO "sindicatos" VALUES(2,'Sind B','sb',1,'2026-12-16 05:23:10.992','2026-12-16 05:23:10.992');
CREATE TABLE "situacoes" (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sindicato_id INTEGER NOT NULL REFERENCES sindicatos(id) ON DELETE RESTRICT,
    nome TEXT NOT NULL COLLATE NOCASE CHECK (length(nome) BETWEEN 1 AND 80),
    cor TEXT NOT NULL DEFAULT '#6b7280' CHECK (length(cor) = 7 AND cor GLOB '#[0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F]'),
    ativa INTEGER NOT NULL DEFAULT 1 CHECK (ativa IN (0,1)),
    ordem INTEGER NOT NULL DEFAULT 0,
    UNIQUE (sindicato_id, nome)
);
INSERT INTO "situacoes" VALUES(1,1,'Ativa','#6b7280',1,0);
INSERT INTO "situacoes" VALUES(2,2,'Ativa','#6b7280',1,0);
CREATE TABLE "tipos_empresa" (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sindicato_id INTEGER NOT NULL REFERENCES sindicatos(id) ON DELETE RESTRICT,
    nome TEXT NOT NULL COLLATE NOCASE CHECK (length(nome) BETWEEN 1 AND 80),
    ativa INTEGER NOT NULL DEFAULT 1 CHECK (ativa IN (0,1)),
    UNIQUE (sindicato_id, nome)
);
CREATE TABLE "users" (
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
    created_at            TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f','now')),
    updated_at            TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f','now')),
    CONSTRAINT users_papel_sindicato CHECK ((role = 'superadmin' AND sindicato_id IS NULL) OR (role <> 'superadmin' AND sindicato_id IS NOT NULL))
);
INSERT INTO "users" VALUES(1,1,'admsa',NULL,NULL,'x','admin',1,0,0,NULL,NULL,'2026-12-16 05:23:10.991','2026-12-16 05:23:10.991');
INSERT INTO "users" VALUES(2,2,'admsb',NULL,NULL,'x','admin',1,0,0,NULL,NULL,'2026-12-16 05:23:10.992','2026-12-16 05:23:10.992');
INSERT INTO "users" VALUES(3,NULL,'super',NULL,NULL,'x','superadmin',1,0,0,NULL,NULL,'2026-12-16 05:23:10.992','2026-12-16 05:23:10.992');
CREATE INDEX sessions_user_idx ON sessions(user_id);
CREATE INDEX rate_limit_lookup ON rate_limit_events(bucket, key, created_at);
CREATE INDEX audit_log_time_idx ON audit_log(occurred_at);
CREATE INDEX audit_log_entity_idx ON audit_log(entity_type, entity_id);
CREATE INDEX empresa_categorias_cat_idx ON empresa_categorias(categoria_id);
CREATE INDEX importacao_linhas_idx ON importacao_linhas(importacao_id, acao, linha);
CREATE INDEX interacao_anexos_interacao_idx ON interacao_anexos(interacao_id);
CREATE TRIGGER sindicatos_updated AFTER UPDATE ON sindicatos
BEGIN UPDATE sindicatos SET updated_at = strftime('%Y-%m-%d %H:%M:%f','now') WHERE id = NEW.id; END;
CREATE TRIGGER asaas_contas_updated AFTER UPDATE ON asaas_contas
BEGIN UPDATE asaas_contas SET updated_at = strftime('%Y-%m-%d %H:%M:%f','now') WHERE id = NEW.id; END;
CREATE INDEX empresas_sind_cidade_idx ON empresas (sindicato_id, cidade, bairro);
CREATE INDEX empresas_sind_nome_idx ON empresas (sindicato_id, nome COLLATE NOCASE);
CREATE INDEX empresas_sind_rua_idx ON empresas (sindicato_id, rua COLLATE NOCASE);
CREATE INDEX empresas_sind_porte_idx ON empresas (sindicato_id, porte_id);
CREATE INDEX empresas_sind_situacao_idx ON empresas (sindicato_id, situacao_id);
CREATE INDEX empresas_sind_tipo_idx ON empresas (sindicato_id, tipo_empresa_id);
CREATE INDEX empresas_sind_revisao_idx ON empresas (sindicato_id, precisa_revisao);
CREATE INDEX empresas_sind_receita_idx ON empresas (sindicato_id, receita_classificacao);
CREATE INDEX empresas_geo_idx ON empresas (latitude, longitude);
CREATE INDEX empresas_geocode_status_idx ON empresas (geocode_status);
CREATE INDEX empresas_receita_status_idx ON empresas (receita_status);
CREATE INDEX interacoes_empresa_idx ON interacoes (empresa_id, data_interacao);
CREATE INDEX interacoes_sind_idx ON interacoes (sindicato_id, data_interacao);
CREATE INDEX asaas_cobrancas_empresa_idx ON asaas_cobrancas (sindicato_id, empresa_id, vencimento);
CREATE INDEX asaas_cobrancas_parcel_idx ON asaas_cobrancas (sindicato_id, parcelamento_id);
CREATE INDEX asaas_cobrancas_ref_idx ON asaas_cobrancas (sindicato_id, referencia_externa);
CREATE INDEX asaas_cobrancas_status_idx ON asaas_cobrancas (sindicato_id, status);
CREATE INDEX asaas_eventos_situacao_idx ON asaas_eventos (sindicato_id, situacao, id);
CREATE INDEX asaas_historico_cobranca_idx ON asaas_cobranca_historico (sindicato_id, cobranca_id, id);
CREATE INDEX asaas_historico_empresa_idx ON asaas_cobranca_historico (sindicato_id, empresa_id, id);
CREATE INDEX asaas_parcelamentos_empresa_idx ON asaas_parcelamentos (sindicato_id, empresa_id);
CREATE INDEX importacoes_sind_idx ON importacoes (sindicato_id, criada_em);
CREATE TRIGGER empresas_updated AFTER UPDATE ON empresas
BEGIN UPDATE empresas SET updated_at = strftime('%Y-%m-%d %H:%M:%f','now') WHERE id = NEW.id; END;
CREATE TRIGGER empresas_cnpj_receita AFTER UPDATE OF cnpj ON empresas WHEN OLD.cnpj IS NOT NEW.cnpj
BEGIN
    UPDATE empresas SET receita_status = CASE WHEN NEW.cnpj IS NULL THEN 'sem_cnpj' ELSE 'pendente' END,
        receita_classificacao = NULL, receita_situacao = NULL, receita_data_situacao = NULL, receita_motivo = NULL,
        receita_porte = NULL, receita_mei = NULL, receita_razao_social = NULL, receita_fonte = NULL,
        receita_consultado_em = NULL, receita_tentativas = 0, receita_erro = NULL
    WHERE id = NEW.id;
END;
CREATE TRIGGER empresas_receita_sem_cnpj AFTER INSERT ON empresas WHEN NEW.cnpj IS NULL AND NEW.receita_status = 'pendente'
BEGIN
    UPDATE empresas SET receita_status = 'sem_cnpj' WHERE id = NEW.id;
END;
CREATE TRIGGER interacoes_no_delete BEFORE DELETE ON interacoes
BEGIN SELECT RAISE(ABORT, 'O histórico de interações é imutável (append-only).'); END;
CREATE TRIGGER interacoes_no_update BEFORE UPDATE ON interacoes
BEGIN SELECT RAISE(ABORT, 'O histórico de interações é imutável (append-only).'); END;
CREATE TRIGGER users_updated AFTER UPDATE ON users
BEGIN UPDATE users SET updated_at = strftime('%Y-%m-%d %H:%M:%f','now') WHERE id = NEW.id; END;
CREATE INDEX users_sindicato_idx ON users(sindicato_id);
CREATE INDEX audit_log_sind_idx ON audit_log (sindicato_id, occurred_at);
CREATE TRIGGER audit_log_no_delete BEFORE DELETE ON audit_log
BEGIN SELECT RAISE(ABORT, 'A trilha de auditoria é imutável.'); END;
CREATE TRIGGER audit_log_no_update BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'A trilha de auditoria é imutável.'); END;
CREATE TRIGGER empresas_situacao_id_mesmo_sind_ins BEFORE INSERT ON empresas
WHEN NEW.situacao_id IS NOT NULL AND (SELECT sindicato_id FROM situacoes WHERE id = NEW.situacao_id) IS NOT NEW.sindicato_id
BEGIN SELECT RAISE(ABORT, 'Registro de outro sindicato (isolamento entre sindicatos).'); END;
CREATE TRIGGER empresas_situacao_id_mesmo_sind_upd BEFORE UPDATE ON empresas
WHEN NEW.situacao_id IS NOT NULL AND (SELECT sindicato_id FROM situacoes WHERE id = NEW.situacao_id) IS NOT NEW.sindicato_id
BEGIN SELECT RAISE(ABORT, 'Registro de outro sindicato (isolamento entre sindicatos).'); END;
CREATE TRIGGER empresas_porte_id_mesmo_sind_ins BEFORE INSERT ON empresas
WHEN NEW.porte_id IS NOT NULL AND (SELECT sindicato_id FROM portes WHERE id = NEW.porte_id) IS NOT NEW.sindicato_id
BEGIN SELECT RAISE(ABORT, 'Registro de outro sindicato (isolamento entre sindicatos).'); END;
CREATE TRIGGER empresas_porte_id_mesmo_sind_upd BEFORE UPDATE ON empresas
WHEN NEW.porte_id IS NOT NULL AND (SELECT sindicato_id FROM portes WHERE id = NEW.porte_id) IS NOT NEW.sindicato_id
BEGIN SELECT RAISE(ABORT, 'Registro de outro sindicato (isolamento entre sindicatos).'); END;
CREATE TRIGGER empresas_tipo_empresa_id_mesmo_sind_ins BEFORE INSERT ON empresas
WHEN NEW.tipo_empresa_id IS NOT NULL AND (SELECT sindicato_id FROM tipos_empresa WHERE id = NEW.tipo_empresa_id) IS NOT NEW.sindicato_id
BEGIN SELECT RAISE(ABORT, 'Registro de outro sindicato (isolamento entre sindicatos).'); END;
CREATE TRIGGER empresas_tipo_empresa_id_mesmo_sind_upd BEFORE UPDATE ON empresas
WHEN NEW.tipo_empresa_id IS NOT NULL AND (SELECT sindicato_id FROM tipos_empresa WHERE id = NEW.tipo_empresa_id) IS NOT NEW.sindicato_id
BEGIN SELECT RAISE(ABORT, 'Registro de outro sindicato (isolamento entre sindicatos).'); END;
CREATE TRIGGER empresas_importacao_id_mesmo_sind_ins BEFORE INSERT ON empresas
WHEN NEW.importacao_id IS NOT NULL AND (SELECT sindicato_id FROM importacoes WHERE id = NEW.importacao_id) IS NOT NEW.sindicato_id
BEGIN SELECT RAISE(ABORT, 'Registro de outro sindicato (isolamento entre sindicatos).'); END;
CREATE TRIGGER empresas_importacao_id_mesmo_sind_upd BEFORE UPDATE ON empresas
WHEN NEW.importacao_id IS NOT NULL AND (SELECT sindicato_id FROM importacoes WHERE id = NEW.importacao_id) IS NOT NEW.sindicato_id
BEGIN SELECT RAISE(ABORT, 'Registro de outro sindicato (isolamento entre sindicatos).'); END;
CREATE TRIGGER interacoes_empresa_id_mesmo_sind_ins BEFORE INSERT ON interacoes
WHEN NEW.empresa_id IS NOT NULL AND (SELECT sindicato_id FROM empresas WHERE id = NEW.empresa_id) IS NOT NEW.sindicato_id
BEGIN SELECT RAISE(ABORT, 'Registro de outro sindicato (isolamento entre sindicatos).'); END;
CREATE TRIGGER interacoes_situacao_resultante_id_mesmo_sind_ins BEFORE INSERT ON interacoes
WHEN NEW.situacao_resultante_id IS NOT NULL AND (SELECT sindicato_id FROM situacoes WHERE id = NEW.situacao_resultante_id) IS NOT NEW.sindicato_id
BEGIN SELECT RAISE(ABORT, 'Registro de outro sindicato (isolamento entre sindicatos).'); END;
CREATE TRIGGER asaas_clientes_empresa_id_mesmo_sind_ins BEFORE INSERT ON asaas_clientes
WHEN NEW.empresa_id IS NOT NULL AND (SELECT sindicato_id FROM empresas WHERE id = NEW.empresa_id) IS NOT NEW.sindicato_id
BEGIN SELECT RAISE(ABORT, 'Registro de outro sindicato (isolamento entre sindicatos).'); END;
CREATE TRIGGER asaas_clientes_empresa_id_mesmo_sind_upd BEFORE UPDATE ON asaas_clientes
WHEN NEW.empresa_id IS NOT NULL AND (SELECT sindicato_id FROM empresas WHERE id = NEW.empresa_id) IS NOT NEW.sindicato_id
BEGIN SELECT RAISE(ABORT, 'Registro de outro sindicato (isolamento entre sindicatos).'); END;
CREATE TRIGGER asaas_parcelamentos_empresa_id_mesmo_sind_ins BEFORE INSERT ON asaas_parcelamentos
WHEN NEW.empresa_id IS NOT NULL AND (SELECT sindicato_id FROM empresas WHERE id = NEW.empresa_id) IS NOT NEW.sindicato_id
BEGIN SELECT RAISE(ABORT, 'Registro de outro sindicato (isolamento entre sindicatos).'); END;
CREATE TRIGGER asaas_parcelamentos_empresa_id_mesmo_sind_upd BEFORE UPDATE ON asaas_parcelamentos
WHEN NEW.empresa_id IS NOT NULL AND (SELECT sindicato_id FROM empresas WHERE id = NEW.empresa_id) IS NOT NEW.sindicato_id
BEGIN SELECT RAISE(ABORT, 'Registro de outro sindicato (isolamento entre sindicatos).'); END;
CREATE TRIGGER asaas_cobrancas_empresa_id_mesmo_sind_ins BEFORE INSERT ON asaas_cobrancas
WHEN NEW.empresa_id IS NOT NULL AND (SELECT sindicato_id FROM empresas WHERE id = NEW.empresa_id) IS NOT NEW.sindicato_id
BEGIN SELECT RAISE(ABORT, 'Registro de outro sindicato (isolamento entre sindicatos).'); END;
CREATE TRIGGER asaas_cobrancas_empresa_id_mesmo_sind_upd BEFORE UPDATE ON asaas_cobrancas
WHEN NEW.empresa_id IS NOT NULL AND (SELECT sindicato_id FROM empresas WHERE id = NEW.empresa_id) IS NOT NEW.sindicato_id
BEGIN SELECT RAISE(ABORT, 'Registro de outro sindicato (isolamento entre sindicatos).'); END;
CREATE TRIGGER asaas_cobranca_historico_empresa_id_mesmo_sind_ins BEFORE INSERT ON asaas_cobranca_historico
WHEN NEW.empresa_id IS NOT NULL AND (SELECT sindicato_id FROM empresas WHERE id = NEW.empresa_id) IS NOT NEW.sindicato_id
BEGIN SELECT RAISE(ABORT, 'Registro de outro sindicato (isolamento entre sindicatos).'); END;
CREATE TRIGGER asaas_cobranca_historico_empresa_id_mesmo_sind_upd BEFORE UPDATE ON asaas_cobranca_historico
WHEN NEW.empresa_id IS NOT NULL AND (SELECT sindicato_id FROM empresas WHERE id = NEW.empresa_id) IS NOT NEW.sindicato_id
BEGIN SELECT RAISE(ABORT, 'Registro de outro sindicato (isolamento entre sindicatos).'); END;
CREATE TRIGGER asaas_criacoes_empresa_id_mesmo_sind_ins BEFORE INSERT ON asaas_criacoes
WHEN NEW.empresa_id IS NOT NULL AND (SELECT sindicato_id FROM empresas WHERE id = NEW.empresa_id) IS NOT NEW.sindicato_id
BEGIN SELECT RAISE(ABORT, 'Registro de outro sindicato (isolamento entre sindicatos).'); END;
CREATE TRIGGER asaas_criacoes_empresa_id_mesmo_sind_upd BEFORE UPDATE ON asaas_criacoes
WHEN NEW.empresa_id IS NOT NULL AND (SELECT sindicato_id FROM empresas WHERE id = NEW.empresa_id) IS NOT NEW.sindicato_id
BEGIN SELECT RAISE(ABORT, 'Registro de outro sindicato (isolamento entre sindicatos).'); END;
CREATE TRIGGER asaas_eventos_empresa_id_mesmo_sind_ins BEFORE INSERT ON asaas_eventos
WHEN NEW.empresa_id IS NOT NULL AND (SELECT sindicato_id FROM empresas WHERE id = NEW.empresa_id) IS NOT NEW.sindicato_id
BEGIN SELECT RAISE(ABORT, 'Registro de outro sindicato (isolamento entre sindicatos).'); END;
CREATE TRIGGER asaas_eventos_empresa_id_mesmo_sind_upd BEFORE UPDATE ON asaas_eventos
WHEN NEW.empresa_id IS NOT NULL AND (SELECT sindicato_id FROM empresas WHERE id = NEW.empresa_id) IS NOT NEW.sindicato_id
BEGIN SELECT RAISE(ABORT, 'Registro de outro sindicato (isolamento entre sindicatos).'); END;
CREATE TRIGGER empresa_categorias_mesmo_sind_ins BEFORE INSERT ON empresa_categorias
WHEN (SELECT sindicato_id FROM empresas WHERE id = NEW.empresa_id) IS NOT (SELECT sindicato_id FROM categorias WHERE id = NEW.categoria_id)
BEGIN SELECT RAISE(ABORT, 'Registro de outro sindicato (isolamento entre sindicatos).'); END;
CREATE TRIGGER empresa_categorias_mesmo_sind_upd BEFORE UPDATE ON empresa_categorias
WHEN (SELECT sindicato_id FROM empresas WHERE id = NEW.empresa_id) IS NOT (SELECT sindicato_id FROM categorias WHERE id = NEW.categoria_id)
BEGIN SELECT RAISE(ABORT, 'Registro de outro sindicato (isolamento entre sindicatos).'); END;
CREATE TRIGGER empresa_campos_valores_mesmo_sind_ins BEFORE INSERT ON empresa_campos_valores
WHEN (SELECT sindicato_id FROM empresas WHERE id = NEW.empresa_id) IS NOT (SELECT sindicato_id FROM campos_personalizados WHERE id = NEW.campo_id)
BEGIN SELECT RAISE(ABORT, 'Registro de outro sindicato (isolamento entre sindicatos).'); END;
CREATE TRIGGER empresa_campos_valores_mesmo_sind_upd BEFORE UPDATE ON empresa_campos_valores
WHEN (SELECT sindicato_id FROM empresas WHERE id = NEW.empresa_id) IS NOT (SELECT sindicato_id FROM campos_personalizados WHERE id = NEW.campo_id)
BEGIN SELECT RAISE(ABORT, 'Registro de outro sindicato (isolamento entre sindicatos).'); END;
CREATE TRIGGER interacao_anexos_mesma_empresa BEFORE INSERT ON interacao_anexos
WHEN (SELECT empresa_id FROM interacoes WHERE id = NEW.interacao_id) IS NOT NEW.empresa_id
BEGIN SELECT RAISE(ABORT, 'Registro de outro sindicato (isolamento entre sindicatos).'); END;
CREATE TRIGGER importacao_linhas_mesma_empresa BEFORE INSERT ON importacao_linhas
WHEN NEW.empresa_id IS NOT NULL AND (SELECT sindicato_id FROM empresas WHERE id = NEW.empresa_id)
     IS NOT (SELECT sindicato_id FROM importacoes WHERE id = NEW.importacao_id)
BEGIN SELECT RAISE(ABORT, 'Registro de outro sindicato (isolamento entre sindicatos).'); END;
DELETE FROM "sqlite_sequence";
INSERT INTO "sqlite_sequence" VALUES('users',3);
INSERT INTO "sqlite_sequence" VALUES('sindicatos',2);
INSERT INTO "sqlite_sequence" VALUES('situacoes',2);
INSERT INTO "sqlite_sequence" VALUES('empresas',2);
INSERT INTO "sqlite_sequence" VALUES('asaas_contas',1);
COMMIT;