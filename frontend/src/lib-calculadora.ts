// Cálculo da calculadora de juros e multa. Juros simples, proporcional aos dias (mês comercial de 30 dias).
export type TipoJuros = "mes" | "dia" | "valor";
export type TipoMulta = "percentual" | "valor";

/** Número digitado em formato brasileiro ou com ponto decimal. Vazio = 0; texto inválido ou negativo = NaN. */
export function lerNumero(texto: string, dinheiro = false): number {
  let s = texto.replace(/R\$|%|\s/g, "");
  if (!s) return 0;
  if (s.includes(",")) s = s.replace(/\./g, "").replace(",", ".");
  else if (dinheiro && /^\d{1,3}(\.\d{3})+$/.test(s)) s = s.replace(/\./g, "");  // 1.250 = mil duzentos e cinquenta
  return /^(\d+\.?\d*|\.\d+)$/.test(s) ? Number(s) : NaN;
}

/** Dias corridos entre duas datas AAAA-MM-DD; null se faltar alguma. */
export function diasEntre(inicio: string, fim: string): number | null {
  if (!inicio || !fim) return null;
  return Math.round((Date.parse(fim) - Date.parse(inicio)) / 86_400_000);
}

export function calcular(c: { valor: string; inicio: string; fim: string; juros: string; tipoJuros: TipoJuros; multa: string; tipoMulta: TipoMulta }) {
  const valor = lerNumero(c.valor, true);
  const juros = lerNumero(c.juros, c.tipoJuros === "valor");
  const multa = lerNumero(c.multa, c.tipoMulta === "valor");
  const dias = diasEntre(c.inicio, c.fim);
  const avisos: string[] = [];
  if ([valor, juros, multa].some(Number.isNaN)) avisos.push("Há um campo com número inválido.");
  if (dias !== null && dias < 0) avisos.push("A data final é anterior à data inicial.");
  if (juros > 0 && c.tipoJuros !== "valor") {
    if (!(valor > 0)) avisos.push("Informe o valor original para calcular os juros em %.");
    if (dias === null) avisos.push("Informe as duas datas para calcular os juros em %.");
  }
  if (multa > 0 && c.tipoMulta === "percentual" && !(valor > 0)) avisos.push("Informe o valor original para calcular a multa em %.");

  // Tudo em centavos; o que não puder ser calculado fica em zero (e o aviso explica).
  const centavos = (n: number) => (Number.isFinite(n) && n > 0 ? Math.round(n + 1e-7) : 0);
  const base = centavos(valor * 100);
  const d = Math.max(dias ?? 0, 0);
  const vJuros = centavos(c.tipoJuros === "valor" ? juros * 100 : base * (juros / 100) * (c.tipoJuros === "mes" ? d / 30 : d));
  const vMulta = centavos(c.tipoMulta === "valor" ? multa * 100 : base * (multa / 100));
  return { dias, avisos, base, juros: vJuros, multa: vMulta, encargos: vJuros + vMulta, total: base + vJuros + vMulta };
}
