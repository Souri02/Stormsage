export function formatMoney(n: number) {
  return Intl.NumberFormat("en-US", { style: "currency", currency: "USD", notation: "compact" }).format(n);
}

export function formatPct(n: number) {
  return `${Math.round(n * 100)}%`;
}
