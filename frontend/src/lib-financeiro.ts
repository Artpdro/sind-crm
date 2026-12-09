// Utilitários da integração Asaas (formatação, rótulos, código de barras, cópia).
export const brl = (centavos: number | null | undefined) => ((centavos ?? 0) / 100).toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
export const dataBr = (iso: string | null | undefined) => (iso ? iso.slice(0, 10).split("-").reverse().join("/") : "—");

export const STATUS_PT: Record<string, string> = {
  PENDING: "Aguardando pagamento", RECEIVED: "Recebida", CONFIRMED: "Confirmada", OVERDUE: "Vencida", REFUNDED: "Estornada",
  RECEIVED_IN_CASH: "Recebida em dinheiro", REFUND_REQUESTED: "Estorno solicitado", REFUND_IN_PROGRESS: "Estorno em andamento",
  CHARGEBACK_REQUESTED: "Chargeback solicitado", CHARGEBACK_DISPUTE: "Chargeback em disputa", AWAITING_CHARGEBACK_REVERSAL: "Aguardando reversão de chargeback",
  DUNNING_REQUESTED: "Negativação solicitada", DUNNING_RECEIVED: "Recebida (negativação)", AWAITING_RISK_ANALYSIS: "Em análise de risco",
};
export const GRUPO_PT: Record<string, string> = { pendente: "Pendente", vencida: "Vencida", paga: "Paga", estornada: "Estornada", cancelada: "Cancelada" };
export const GRUPO_COR: Record<string, string> = { pendente: "#84662f", vencida: "#a33b2d", paga: "#2f6b3f", estornada: "#5b5650", cancelada: "#77716a" };

export const EVENTO_PT: Record<string, string> = {
  CRIADA: "Cobrança criada", EDITADA: "Cobrança editada", REMOVIDA: "Cobrança cancelada", RESTAURADA: "Cobrança restaurada", SINCRONIZACAO: "Atualizada na sincronização",
  ATUALIZADA: "Atualizada", PAYMENT_CREATED: "Cobrança criada (Asaas)", PAYMENT_UPDATED: "Cobrança alterada (Asaas)", PAYMENT_CONFIRMED: "Pagamento confirmado",
  PAYMENT_RECEIVED: "Pagamento recebido", PAYMENT_OVERDUE: "Cobrança vencida", PAYMENT_DELETED: "Cobrança removida (Asaas)", PAYMENT_RESTORED: "Cobrança restaurada (Asaas)",
  PAYMENT_REFUNDED: "Pagamento estornado", PAYMENT_PARTIALLY_REFUNDED: "Estorno parcial",
};
export const ORIGEM_PT: Record<string, string> = { webhook: "Webhook", sincronizacao: "Sincronização", sistema: "Sistema" };

export function novaChave(): string {
  const c = globalThis.crypto;
  if (c?.randomUUID) return c.randomUUID();
  const b = c.getRandomValues(new Uint8Array(16));  // contexto sem HTTPS (acesso pela rede): randomUUID não existe
  return Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
}

export async function copiar(texto: string): Promise<boolean> {
  try { if (navigator.clipboard && window.isSecureContext) { await navigator.clipboard.writeText(texto); return true; } } catch { /* cai no plano B */ }
  const t = document.createElement("textarea");
  t.value = texto; t.style.position = "fixed"; t.style.opacity = "0"; document.body.appendChild(t); t.select();
  let ok = false; try { ok = document.execCommand("copy"); } catch { ok = false; }
  t.remove(); return ok;
}

/** Código de barras do boleto: Intercalado 2 de 5 (ITF), com 44 dígitos. Retorna as barras como [x, largura] em módulos. */
const ITF = ["00110", "10001", "01001", "11000", "00101", "10100", "01100", "00011", "10010", "01010"];
export function barrasITF(digitos: string): { barras: [number, number][]; largura: number } | null {
  if (!/^\d+$/.test(digitos) || digitos.length % 2) return null;
  const barras: [number, number][] = []; let x = 0;
  const add = (barra: boolean, larg: number) => { if (barra) barras.push([x, larg]); x += larg; };
  [1, 1, 1, 1].forEach((l, i) => add(i % 2 === 0, l));  // início: estreita/estreita/estreita/estreita (barra, espaço, barra, espaço)
  for (let i = 0; i < digitos.length; i += 2) {
    const a = ITF[+digitos[i]], b = ITF[+digitos[i + 1]];
    for (let k = 0; k < 5; k++) { add(true, a[k] === "1" ? 3 : 1); add(false, b[k] === "1" ? 3 : 1); }
  }
  add(true, 3); add(false, 1); add(true, 1);  // fim: larga/estreita/estreita
  return { barras, largura: x };
}
