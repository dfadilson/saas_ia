function parseDate(value: Date | string | number | null | undefined): Date | null {
  if (value === null || value === undefined || value === "") return null;
  const parsed = value instanceof Date ? value : new Date(value);
  return Number.isNaN(parsed.getTime()) ? null : parsed;
}

function formatWithIntl(
  date: Date,
  options: Intl.DateTimeFormatOptions,
  timeZone?: string,
  locale = "pt-BR"
): string {
  const opts: Intl.DateTimeFormatOptions = {
    ...options,
    ...(timeZone ? { timeZone } : {}),
  };
  try {
    return new Intl.DateTimeFormat(locale, opts).format(date);
  } catch {
    return new Intl.DateTimeFormat(locale, options).format(date);
  }
}

export function localDateInputValue(date: Date | string = new Date(), timeZone?: string): string {
  const target = parseDate(date) ?? new Date();
  if (timeZone) {
    try {
      const parts = new Intl.DateTimeFormat("en-CA", {
        timeZone,
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
      }).formatToParts(target);
      const part = (type: string) => parts.find((item) => item.type === type)?.value ?? "";
      const year = part("year");
      const month = part("month");
      const day = part("day");
      if (year && month && day) return `${year}-${month}-${day}`;
    } catch {
      // cai no formato local se timeZone for inválido
    }
  }
  const year = target.getFullYear();
  const month = String(target.getMonth() + 1).padStart(2, "0");
  const day = String(target.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

export function formatTime(value: string | Date | null | undefined, timeZone?: string): string {
  const parsed = parseDate(value);
  if (!parsed) return "--:--";
  return formatWithIntl(parsed, { hour: "2-digit", minute: "2-digit" }, timeZone);
}

export function formatDateLong(value: Date | string = new Date(), timeZone?: string): string {
  const parsed = parseDate(value);
  if (!parsed) return "";
  return formatWithIntl(parsed, { weekday: "long", day: "numeric", month: "long" }, timeZone);
}

export function formatCurrency(cents: number): string {
  const safeCents = Number.isFinite(cents) ? cents : 0;
  return new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL" }).format(safeCents / 100);
}

export function formatDateTime(value: string | Date | null | undefined, timeZone?: string): string {
  const parsed = parseDate(value);
  if (!parsed) return "—";
  return formatWithIntl(
    parsed,
    { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" },
    timeZone
  );
}
