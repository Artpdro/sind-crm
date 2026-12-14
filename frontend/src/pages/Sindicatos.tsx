import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, ApiError } from "../api";
import { useAuth } from "../auth";
import { dataBr } from "../lib-financeiro";

type Conta = { configurada: boolean; ambiente?: "sandbox" | "producao"; ativa?: boolean; webhook_configurado?: boolean; sync_auto_minutos?: number;
  ultima_validacao_em?: string | null; ultimo_erro?: string | null; key_final?: string | null; webhook_email?: string | null; webhook_url?: string };
type S = { id: number; nome: string; slug: string; ativo: boolean; usuarios: number; empresas: number; asaas: Conta };

/** Painel da conta do Asaas de UM sindicato. A chave só é enviada, nunca mostrada de volta: o campo sempre começa vazio. */
function ContaAsaas({ s, onMudou }: { s: S; onMudou: () => Promise<void> }) {
  const c = s.asaas;
  const [ambiente, setAmbiente] = useState<"sandbox" | "producao">(c.ambiente ?? "sandbox");
  const [chave, setChave] = useState(""); const [email, setEmail] = useState(c.webhook_email ?? "");
  const [minutos, setMinutos] = useState(String(c.sync_auto_minutos ?? 30));
  const [msg, setMsg] = useState(""); const [err, setErr] = useState(""); const [ocupado, setOcupado] = useState(false);
  async function agir(fn: () => Promise<string>) {
    setErr(""); setMsg(""); setOcupado(true);
    try { setMsg(await fn()); await onMudou(); } catch (e) { setErr(e instanceof ApiError ? e.message : "Falha de conexão."); } finally { setOcupado(false); }
  }
  const salvar = (ev: FormEvent) => { ev.preventDefault(); void agir(async () => {
    await api(`/api/sindicatos/${s.id}/asaas`, { method: "PUT", body: {
      ambiente, ...(chave.trim() ? { api_key: chave.trim() } : {}), webhook_email: email.trim() || undefined, sync_auto_minutos: Number(minutos) } });
    setChave("");   // a chave some do navegador assim que é enviada
    return chave.trim() ? "Chave conferida no Asaas e guardada com segurança." : "Configurações salvas.";
  }); };
  const testar = () => void agir(async () => { const r = await api<{ ok: boolean; mensagem: string }>(`/api/sindicatos/${s.id}/asaas/testar`, { method: "POST" }); if (!r.ok) throw new ApiError(200, r.mensagem); return r.mensagem; });
  const aviso = () => void agir(async () => { await api(`/api/sindicatos/${s.id}/asaas/webhook`, { method: "POST" }); return "Aviso imediato ativado no Asaas."; });
  return (
    <div className="conta-asaas">
      <h3>Conta do Asaas deste sindicato</h3>
      <p className="muted">{c.configurada
        ? <>Chave cadastrada: <strong>termina em ••••{c.key_final}</strong> · Ambiente: <strong>{c.ambiente === "producao" ? "Valendo (cobranças reais)" : "Teste (não cobra de verdade)"}</strong>
          {c.ultima_validacao_em && <> · Última conferência: {dataBr(c.ultima_validacao_em)}</>}</>
        : "Ainda não há chave cadastrada. Sem ela, este sindicato não consegue emitir cobranças."}</p>
      {c.ultimo_erro && <p className="error">Último problema: {c.ultimo_erro}</p>}
      {err && <p role="alert" className="error">{err}</p>}{msg && <p role="status" className="ok-msg">{msg}</p>}
      <form className="form-grid" onSubmit={salvar}>
        <label>Ambiente<select value={ambiente} onChange={(e) => setAmbiente(e.target.value as "sandbox" | "producao")}>
          <option value="sandbox">Teste (não cobra de verdade)</option><option value="producao">Valendo (cobranças reais)</option></select></label>
        <label>{c.configurada ? "Trocar a chave (deixe vazio para manter a atual)" : "Chave de acesso do Asaas"}
          <input type="password" value={chave} onChange={(e) => setChave(e.target.value)} autoComplete="new-password" spellCheck={false}
            placeholder={c.configurada ? `Chave atual termina em ••••${c.key_final}` : "Cole aqui a chave gerada no Asaas"} /></label>
        <label>E-mail para avisos do Asaas (opcional)<input type="email" value={email} onChange={(e) => setEmail(e.target.value)} maxLength={320} /></label>
        <label>Conferir pagamentos a cada (minutos; 0 desliga)<input type="number" min={0} max={1440} value={minutos} onChange={(e) => setMinutos(e.target.value)} /></label>
        <div className="full acoes">
          <button className="btn btn-primary" disabled={ocupado || (!c.configurada && !chave.trim())}>{ocupado ? "Aguarde…" : "Salvar"}</button>
          <button type="button" className="btn btn-outline" disabled={ocupado || !c.configurada} onClick={testar}>Testar conexão</button>
          <button type="button" className="btn btn-outline" disabled={ocupado || !c.configurada} onClick={aviso}>Ativar aviso imediato de pagamento</button>
        </div></form>
      {c.configurada && <p className="muted">Aviso imediato: {c.webhook_configurado ? "ativado" : "ainda não ativado"}. Ele só funciona com o sistema disponível na internet. Endereço que o Asaas usa:
        {" "}<code>{c.webhook_url}</code></p>}
    </div>
  );
}

export default function Sindicatos() {
  const { user, reload } = useAuth();
  const [lista, setLista] = useState<S[]>([]); const [aberto, setAberto] = useState<number | null>(null);
  const [err, setErr] = useState(""); const [ok, setOk] = useState(""); const [nome, setNome] = useState("");
  const carregar = useCallback(async () => { try { setLista(await api<S[]>("/api/sindicatos")); } catch (e) { setErr((e as Error).message); } }, []);
  useEffect(() => { void carregar(); }, [carregar]);
  async function agir(fn: () => Promise<string>) {
    setErr(""); setOk("");
    try { setOk(await fn()); await carregar(); } catch (e) { setErr(e instanceof ApiError ? e.message : "Falha de conexão."); }
  }
  const criar = (ev: FormEvent) => { ev.preventDefault(); void agir(async () => { await api("/api/sindicatos", { method: "POST", body: { nome } }); setNome(""); return "Sindicato criado."; }); };
  const entrar = (s: S) => void agir(async () => { await api("/api/sessao/sindicato", { method: "POST", body: { sindicato_id: s.id } }); await reload(); window.location.assign("/"); return ""; });
  const renomear = (s: S) => { const n = prompt("Novo nome do sindicato:", s.nome); if (n && n.trim() !== s.nome) void agir(async () => { await api(`/api/sindicatos/${s.id}`, { method: "PUT", body: { nome: n.trim() } }); return "Nome alterado."; }); };
  const ativar = (s: S) => void agir(async () => { await api(`/api/sindicatos/${s.id}`, { method: "PUT", body: { ativo: !s.ativo } });
    return s.ativo ? "Sindicato desativado: os usuários dele não conseguem mais entrar." : "Sindicato reativado."; });
  const excluir = (s: S) => { if (confirm(`Excluir o sindicato "${s.nome}"? Só é possível se ele estiver vazio; com dados, ele apenas é desativado.`))
    void agir(async () => { const r = await api<{ excluido: boolean }>(`/api/sindicatos/${s.id}`, { method: "DELETE" }); return r.excluido ? "Sindicato excluído." : "O sindicato tem dados e foi apenas desativado."; }); };

  return (
    <section>
      <h1>Sindicatos</h1>
      <p className="muted">Cada sindicato tem as próprias empresas, usuários e conta do Asaas, totalmente separados dos outros. Só o superadministrador vê esta tela.
        {!user?.sindicato && <strong> Escolha abaixo em qual sindicato quer trabalhar.</strong>}</p>
      {err && <p role="alert" className="error">{err}</p>}{ok && <p role="status" className="ok-msg">{ok}</p>}
      <article className="card"><h2>Novo sindicato</h2>
        <form className="form-grid" onSubmit={criar}>
          <label className="full">Nome do sindicato<input value={nome} onChange={(e) => setNome(e.target.value)} required minLength={2} maxLength={120} /></label>
          <div className="full"><button className="btn btn-primary">Criar sindicato</button></div></form></article>
      {lista.map((s) => (
        <article key={s.id} className={"card" + (s.ativo ? "" : " riscada")}>
          <div className="sind-topo">
            <div><h2>{s.nome}{!s.ativo && <span className="muted"> (desativado)</span>}{user?.sindicato?.id === s.id && <span className="badge"> em uso agora</span>}</h2>
              <p className="muted">{s.empresas} empresa(s) · {s.usuarios} usuário(s) · Asaas: {s.asaas.configurada ? (s.asaas.ambiente === "producao" ? "valendo" : "em teste") : "sem chave"}</p></div>
            <div className="acoes">
              {s.ativo && <button type="button" className="btn btn-primary" onClick={() => entrar(s)}>Trabalhar neste sindicato</button>}
              <button type="button" className="btn btn-outline" onClick={() => setAberto(aberto === s.id ? null : s.id)}>{aberto === s.id ? "Fechar" : "Asaas e opções"}</button></div></div>
          {aberto === s.id && <>
            <ContaAsaas s={s} onMudou={carregar} />
            <div className="acoes"><button type="button" className="btn-link" onClick={() => renomear(s)}>Renomear</button>
              <button type="button" className="btn-link" onClick={() => ativar(s)}>{s.ativo ? "Desativar" : "Reativar"}</button>
              <button type="button" className="btn-link perigo" onClick={() => excluir(s)}>Excluir</button></div></>}
        </article>))}
    </section>
  );
}
