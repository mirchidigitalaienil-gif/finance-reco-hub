const inr = new Intl.NumberFormat("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const count = new Intl.NumberFormat("en-IN");

/** 28513949628 paise -> "₹28,51,39,496.28" (Indian grouping). */
export function rupees(paise: number | null | undefined, symbol = true): string {
  if (paise === null || paise === undefined) return "—";
  const sign = paise < 0 ? "−" : "";
  return sign + (symbol ? "₹" : "") + inr.format(Math.abs(paise) / 100);
}

/** Short form for cards: ₹28.51 Cr, ₹22.9 L. */
export function rupeesShort(paise: number): string {
  const abs = Math.abs(paise / 100);
  const sign = paise < 0 ? "−" : "";
  if (abs >= 1e7) return `${sign}₹${(abs / 1e7).toFixed(2)} Cr`;
  if (abs >= 1e5) return `${sign}₹${(abs / 1e5).toFixed(2)} L`;
  return rupees(paise);
}

export function hundredths(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return count.format(value / 100);
}

export const number = (n: number) => count.format(n);

export function monthLabel(yyyymm: string): string {
  const year = Number(yyyymm.slice(0, 4));
  const month = Number(yyyymm.slice(4, 6));
  return new Date(year, month - 1, 1).toLocaleString("en-IN", { month: "long", year: "numeric" });
}

export const dateTime = (iso: string | null) =>
  iso ? new Date(iso).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" }) : "—";

/** Upload months arrive as "202606" (sometimes "2026-06"); both read as "June 2026". */
export const uploadMonthLabel = (month: string) => monthLabel(`${month.slice(0, 4)}${month.slice(-2)}`);
