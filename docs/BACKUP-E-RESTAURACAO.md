# Backup e restauração

O banco é **um único arquivo** (`sindnorte.db`) com empresas, usuários, interações, anexos (fotos/arquivos de visita), cobranças e auditoria. Copiar esse arquivo é fazer backup — mas **só com a ferramenta abaixo**, que usa a API de backup do SQLite e produz uma cópia consistente **mesmo com o sistema ligado** e verifica a integridade antes de aceitá-la.

## No servidor (Hostinger VPS)

| O quê | Como |
|---|---|
| **Automático** | Todo dia às 03:10 (`/etc/cron.d/sindnorte`): grava `/opt/sindnorte/backups/sindnorte-AAAAMMDD-HHMMSS.db` e mantém as **30 mais recentes**. Log em `/opt/sindnorte/backups/backup.log`. |
| **Antes de migrar** | Toda atualização que muda o banco faz sozinha `pre-migracao-vN-*.db` na mesma pasta. |
| **Manual** | `sudo -u sindnorte /opt/sindnorte/app/deploy/hostinger/backup.sh` |
| **Restaurar** | `sudo bash /opt/sindnorte/app/deploy/hostinger/restaurar.sh /opt/sindnorte/backups/ARQUIVO.db` |

A restauração: confere a integridade da cópia → para o serviço → guarda o banco atual como `antes-da-restauracao-*.db` (nada se perde) → troca o arquivo → sobe o serviço e confirma.

### Copiar para FORA do servidor (obrigatório)
Backup que mora no mesmo disco não protege contra perda do servidor. Escolha um:
- **Do seu computador** (simples, semanal): `scp -r root@IP:/opt/sindnorte/backups/ ./backups-servidor/` (guarde em HD externo/nuvem **privada**).
- **Snapshots do painel da Hostinger** (VPS → Backups): ativos além, não no lugar, destes arquivos.
- Os arquivos contêm **dados pessoais e hashes de senha**: nunca em pasta pública, e-mail ou repositório.

### Teste de restauração (faça uma vez, e a cada trimestre)
```bash
cp /opt/sindnorte/backups/sindnorte-*.db /tmp/teste.db        # a cópia mais recente
sqlite3 /tmp/teste.db "PRAGMA integrity_check; SELECT count(*) FROM empresas; SELECT count(*) FROM users;"
shred -u /tmp/teste.db
```
Deve mostrar `ok` e as contagens esperadas.

## No Windows (versão local)
`BACKUP.bat` → `backend\backups\`. Para restaurar: feche o sistema, copie o arquivo por cima de `backend\data\sindnorte.db` e abra de novo.

## Mudança de servidor / migração segura
1. Backup manual no servidor antigo; 2. instale o novo (guia de implantação); 3. `restaurar.sh` com esse arquivo; 4. aponte o domínio para o IP novo; 5. só desligue o antigo depois de conferir. O sistema migra o esquema sozinho (com cópia `pre-migracao`).

## O que o backup NÃO inclui
- O arquivo `.env` (chaves do Asaas, token do webhook): guarde-o separadamente, em local seguro (gerenciador de senhas). Sem ele o sistema sobe, mas sem Asaas.
- Cache de mapas (`data/tiles`): refaz sozinho.


## Multi-sindicato: o que muda no backup

- **Um banco, vários sindicatos.** O backup leva todos juntos; restaurar devolve todos juntos. Não existe restauração de um sindicato só.
- **`APP_SECRET_KEY` fica FORA do backup.** As chaves do Asaas estão no banco **cifradas**; quem tiver só o backup não consegue lê-las. Guarde o `APP_SECRET_KEY` separado (cofre de senhas e uma cópia impressa em local seguro). Se restaurar o banco num servidor novo, coloque o **mesmo** `APP_SECRET_KEY` no `.env`; com outro, o sistema funciona, mas as chaves do Asaas aparecem como “não conseguiu abrir” e precisam ser cadastradas de novo na tela Sindicatos.
- **Migração v12 (primeira vez com este código):** o sistema copia o banco para `backups/pre-migracao-v12-AAAAMMDD-HHMMSS.db` **antes** de migrar. Para desfazer: pare o serviço, copie esse arquivo de volta sobre `data/sindnorte.db` e volte o código para a versão anterior.
