import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, ApiError } from "../api";
import { dataBr } from "../lib-financeiro";

type Sync = { id: number; tipo: string; origem: string; situacao: string; resumo: { clientes?: Record<string, unknown>; cobrancas?: Record<string, number>; eventos_reprocessados?: number } | null; erro: string | null; iniciado_em: string; finalizado_em: string | null };
type Status = { configurado: boolean; ambiente: string; webhook_token_configurado: boolean; sincronizando: boolean; empresas_vinculadas: number; cobrancas: number;
  eventos_recebidos: number; eventos_com_erro: number; ultimo_evento_em: string | null; sync_automatica_minutos: number; ultimas_sincronizacoes: Sync[] };
type Evento = { id: number; evento: string; pagamento_id: string | null; situacao: string; tentativas: number; erro: string | null; recebido_em: string };
type Falha = { operacao: string; status_http: number | null; mensagem: string; created_at: string };

const MOTIVO: Record<string, string> = { cpf: "Cliente com CPF (o sistema é de empresas)", sem_documento: "Sem CPF/CNPJ", cnpj_invalido: "CNPJ inválido",
  cnpj_duplicado_no_asaas: "CNPJ repetido em outro cliente do Asaas", excluida_localmente: "Empresa excluída aqui", sem_nome: "Sem nome", sem_id: "Sem identificador" };

export default function Asaas() {
  const [s, setS] = useState<Status | null>(null); const [err, setErr] = useState(""); const [msg, setMsg] = useState("");
  const [ign, setIgn] = useState<{ ignoradas: Record<string, number>; exemplos: { asaas_id: string; nome: string; motivo: string }[] } | null>(null);
  const [ev, setEv] = useState<Evento[]>([]); const [falhas, setFalhas] = useState<Falha[]>([]); const [url, setUrl] = useState("");

  const carregar = useCallback(async () => {
    try {
      setS(await api<Status>("/api/asaas/status")); setIgn(await api("/api/asaas/ignorados"));
      setEv(await api<Evento[]>("/api/asaas/eventos")); setFalhas(await api<Falha[]>("/api/asaas/falhas"));
    } catch (x) { setErr((x as Error).message); }
  }, []);
  useEffect(() => { void carregar(); }, [carregar]);
  useEffect(() => { if (!s?.sincronizando) return; const t = setInterval(() => void carregar(), 2500); return () => clearInterval(t); }, [s?.sincronizando, carregar]);

  async function sincronizar(tipo: string) {
    setErr(""); setMsg("");
    try { await api(`/api/asaas/sincronizar?tipo=${tipo}`, { method: "POST" }); setMsg("Sincronização iniciada. Esta tela atualiza sozinha."); setTimeout(() => void carregar(), 800); }
    catch (x) { setErr(x instanceof ApiError ? x.message : "Falha de conexão."); }
  }
  async function registrar(e: FormEvent) {
    e.preventDefault(); setErr(""); setMsg("");
    try { const r = await api<{ atualizado: boolean }>("/api/asaas/webhook/registrar", { method: "POST", body: { url: url.trim() } }); setMsg(r.atualizado ? "Webhook atualizado no Asaas." : "Webhook cadastrado no Asaas."); }
    catch (x) { setErr(x instanceof ApiError ? x.message : "Falha de conexão."); }
  }
  if (!s) return err ? <p role="alert" className="error">{err}</p> : <p className="muted">Carregando…</p>;
  const ult = s.ultimas_sincronizacoes[0];
  const nIgn = ign ? Object.values(ign.ignoradas).reduce((a, b) => a + b, 0) : 0;

  return (
    <section>
      <h1>Integração com o Asaas</h1>
      {err && <p role="alert" className="error">{err}</p>}{msg && <p role="status" className="ok-msg">{msg}</p>}
      <ol className="passos" aria-label="Situação da integração">
        <li><span className={"marca " + (s.configurado ? "ok" : "pendente")}>{s.configurado ? "✓" : "1"}</span><div><strong>Chave de API</strong><br />
          <span className="muted">{s.configurado ? "Configurada no servidor." : "Falta informar ASAAS_API_KEY no arquivo .env e reiniciar o sistema."}</span></div></li>
        <li><span className={"marca " + (s.empresas_vinculadas > 0 ? "ok" : "pendente")}>{s.empresas_vinculadas > 0 ? "✓" : "2"}</span><div><strong>Clientes importados do Asaas</strong><br />
          <span className="muted">{s.empresas_vinculadas > 0 ? `${s.empresas_vinculadas} empresa(s) vinculada(s).` : "Clique em “Sincronizar tudo agora” abaixo."}</span></div></li>
        <li><span className={"marca " + (s.eventos_recebidos > 0 ? "ok" : "")}>{s.eventos_recebidos > 0 ? "✓" : "3"}</span><div><strong>Pagamentos em tempo real (opcional)</strong><br />
          <span className="muted">{s.eventos_recebidos > 0 ? "Webhook funcionando." : "Sem webhook, os pagamentos se atualizam pela conferência automática."}</span></div></li>
      </ol>
      <div className="grid2">
        <article className="card"><h2>Situação</h2><dl>
          <dt>Chave de API</dt><dd>{s.configurado ? "Configurada (no servidor)" : <span className="error">Não configurada — defina ASAAS_API_KEY no .env e reinicie</span>}</dd>
          <dt>Ambiente</dt><dd><span className="badge" style={{ background: s.ambiente === "producao" ? "#2f6b3f" : "#84662f" }}>{s.ambiente === "producao" ? "Produção" : "Sandbox (testes)"}</span></dd>
          <dt>Empresas vinculadas</dt><dd>{s.empresas_vinculadas}</dd><dt>Cobranças na cópia local</dt><dd>{s.cobrancas}</dd>
          <dt>Conferência automática</dt><dd>{s.sync_automatica_minutos > 0 ? `a cada ${Math.max(s.sync_automatica_minutos, 5)} min` : "desligada"}</dd></dl>
          <div className="row">
            <button className="btn btn-primary" disabled={!s.configurado || s.sincronizando} onClick={() => void sincronizar("completa")}>{s.sincronizando ? "Sincronizando…" : "Sincronizar tudo agora"}</button>
            <button className="btn btn-outline" disabled={!s.configurado || s.sincronizando} onClick={() => void sincronizar("clientes")}>Só clientes</button>
            <button className="btn btn-outline" disabled={!s.configurado || s.sincronizando} onClick={() => void sincronizar("cobrancas")}>Só cobranças</button></div></article>
        <article className="card"><h2>Webhook (pagamentos em tempo real)</h2>
          <p className="muted">O Asaas só consegue avisar um endereço <strong>público na internet</strong>. Se o sistema roda só neste computador, use um túnel (ex.: Cloudflare Tunnel) ou hospedagem. Sem isso, a conferência automática mantém tudo atualizado.</p>
          <dl><dt>Token do webhook</dt><dd>{s.webhook_token_configurado ? "Configurado" : <span className="error">Defina ASAAS_WEBHOOK_TOKEN (32+ caracteres) no .env</span>}</dd>
            <dt>Eventos recebidos</dt><dd>{s.eventos_recebidos}{s.eventos_com_erro ? <span className="error"> · {s.eventos_com_erro} com erro (serão reprocessados)</span> : ""}</dd>
            <dt>Último evento</dt><dd>{s.ultimo_evento_em ? dataBr(s.ultimo_evento_em) : "nenhum ainda"}</dd></dl>
          <form className="form-grid" onSubmit={registrar}>
            <label className="full">Endereço público (https) que recebe os eventos<input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://seu-endereco.com.br/api/asaas/webhook" required /></label>
            <div className="full"><button className="btn btn-outline" disabled={!s.configurado}>Cadastrar / atualizar no Asaas</button></div></form></article>
      </div>

      <article className="card"><h2>Últimas sincronizações</h2>
        {s.ultimas_sincronizacoes.length === 0 ? <p className="muted">Nenhuma ainda.</p> : (
          <div className="table-wrap"><table><thead><tr><th>Início</th><th>Tipo</th><th>Origem</th><th>Resultado</th><th>Resumo</th></tr></thead>
            <tbody>{s.ultimas_sincronizacoes.map((r) => (
              <tr key={r.id}><td>{dataBr(r.iniciado_em)}</td><td>{r.tipo}</td><td>{r.origem}</td>
                <td><span className="badge" style={{ background: r.situacao === "ok" ? "#2f6b3f" : r.situacao === "rodando" ? "#84662f" : "#a33b2d" }}>{r.situacao}</span>{r.erro && <small className="error"> {r.erro}</small>}</td>
                <td><small>{r.resumo?.clientes ? `clientes: ${r.resumo.clientes.criadas} novos, ${r.resumo.clientes.atualizadas} atualizados, ${r.resumo.clientes.iguais} iguais. ` : ""}
                  {r.resumo?.cobrancas ? `cobranças: ${r.resumo.cobrancas.criadas} novas, ${r.resumo.cobrancas.alteradas} alteradas.` : ""}</small></td></tr>))}</tbody></table></div>)}
        {ult?.resumo?.clientes && <p className="muted">Último total no Asaas: {String(ult.resumo.clientes.total_asaas)} cliente(s).</p>}</article>

      {nIgn > 0 && ign && (<article className="card"><h2>Clientes do Asaas que não viraram empresa ({nIgn})</h2>
        <ul>{Object.entries(ign.ignoradas).map(([k, n]) => <li key={k}>{MOTIVO[k] ?? k}: <strong>{n}</strong></li>)}</ul>
        {ign.exemplos.length > 0 && <details><summary>Ver exemplos</summary><ul>{ign.exemplos.map((x, i) => <li key={i}>{x.nome ?? x.asaas_id} — {MOTIVO[x.motivo] ?? x.motivo}</li>)}</ul></details>}</article>)}

      <article className="card"><h2>Eventos do webhook (últimos 100)</h2>
        {ev.length === 0 ? <p className="muted">Nenhum evento recebido.</p> : (
          <div className="table-wrap"><table><thead><tr><th>Recebido</th><th>Evento</th><th>Cobrança</th><th>Situação</th></tr></thead>
            <tbody>{ev.map((e) => (<tr key={e.id}><td>{dataBr(e.recebido_em)}</td><td>{e.evento}</td><td>{e.pagamento_id ?? "—"}</td>
              <td>{e.situacao}{e.tentativas > 1 ? ` (${e.tentativas} tentativas)` : ""}{e.erro && <small className="error"> {e.erro}</small>}</td></tr>))}</tbody></table></div>)}</article>

      <article className="card"><h2>Falhas de comunicação com o Asaas</h2>
        {falhas.length === 0 ? <p className="muted">Nenhuma falha registrada.</p> : <ul>{falhas.map((f, i) => <li key={i}>{dataBr(f.created_at)} · {f.operacao}{f.status_http ? ` · HTTP ${f.status_http}` : ""} · {f.mensagem}</li>)}</ul>}</article>
    </section>
  );
}
