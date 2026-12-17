import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, ApiError } from "../api";
import { dataBr } from "../lib-financeiro";

type Conta = { configurada: boolean; ambiente?: "sandbox" | "producao"; ativa?: boolean; webhook_configurado?: boolean; sync_auto_minutos?: number;
  ultima_validacao_em?: string | null; ultimo_erro?: string | null; key_final?: string | null; webhook_email?: string | null; webhook_url?: string };

/** Painel da conta do Asaas do sindicato. A chave só é enviada, nunca mostrada de volta: o campo sempre começa vazio. */
function ContaAsaas({ c, onMudou }: { c: Conta; onMudou: () => Promise<void> }) {
  const [ambiente, setAmbiente] = useState<"sandbox" | "producao">(c.ambiente ?? "sandbox");
  const [chave, setChave] = useState(""); const [email, setEmail] = useState(c.webhook_email ?? "");
  const [minutos, setMinutos] = useState(String(c.sync_auto_minutos ?? 30));
  const [msg, setMsg] = useState(""); const [err, setErr] = useState(""); const [ocupado, setOcupado] = useState(false);
  async function agir(fn: () => Promise<string>) {
    setErr(""); setMsg(""); setOcupado(true);
    try { setMsg(await fn()); await onMudou(); } catch (e) { setErr(e instanceof ApiError ? e.message : "Falha de conexão."); } finally { setOcupado(false); }
  }
  const salvar = (ev: FormEvent) => { ev.preventDefault(); void agir(async () => {
    await api("/api/asaas/conta", { method: "PUT", body: {
      ambiente, ...(chave.trim() ? { api_key: chave.trim() } : {}), webhook_email: email.trim() || undefined, sync_auto_minutos: Number(minutos) } });
    setChave("");   // a chave some do navegador assim que é enviada
    return chave.trim() ? "Chave conferida no Asaas e guardada com segurança." : "Configurações salvas.";
  }); };
  const testar = () => void agir(async () => { const r = await api<{ ok: boolean; mensagem: string }>("/api/asaas/conta/testar", { method: "POST" }); if (!r.ok) throw new ApiError(200, r.mensagem); return r.mensagem; });
  const aviso = () => void agir(async () => { await api("/api/asaas/webhook/registrar", { method: "POST" }); return "Aviso imediato ativado no Asaas."; });
  return (
    <div className="conta-asaas">
      <h3>Conta do Asaas</h3>
      <p className="muted">{c.configurada
        ? <>Chave cadastrada: <strong>termina em ••••{c.key_final}</strong> · Ambiente: <strong>{c.ambiente === "producao" ? "Valendo (cobranças reais)" : "Teste (não cobra de verdade)"}</strong>
          {c.ultima_validacao_em && <> · Última conferência: {dataBr(c.ultima_validacao_em)}</>}</>
        : "Ainda não há chave cadastrada. Sem ela, o sistema não consegue emitir cobranças."}</p>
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

export default function Configuracoes() {
  const [conta, setConta] = useState<Conta | null>(null); const [err, setErr] = useState("");
  const carregar = useCallback(async () => { try { setConta(await api<Conta>("/api/asaas/conta")); } catch (e) { setErr((e as Error).message); } }, []);
  useEffect(() => { void carregar(); }, [carregar]);
  return (
    <section>
      <h1>Configurações</h1>
      <p className="muted">Configurações gerais do sistema. Só o superadministrador vê esta tela.</p>
      {err && <p role="alert" className="error">{err}</p>}
      <article className="card">{conta ? <ContaAsaas c={conta} onMudou={carregar} /> : !err && <p className="muted">Carregando…</p>}</article>
    </section>
  );
}
