import type { Format } from './types';

const nf0 = new Intl.NumberFormat('en-GB', { maximumFractionDigits: 0 });
const nf2 = new Intl.NumberFormat('en-GB', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const nfAuto = new Intl.NumberFormat('en-GB', { maximumFractionDigits: 2 });
const nfPct = new Intl.NumberFormat('en-GB', { style: 'percent', maximumFractionDigits: 0 });

export function toNumber(v: unknown): number | null {
  if (typeof v === 'number') return Number.isFinite(v) ? v : null;
  if (typeof v === 'string' && v.trim() !== '') {
    const n = Number(v);
    return Number.isFinite(n) ? n : null;
  }
  return null;
}

/**
 * Display text for a cell. Amounts keep two decimals. Fractions are shown as percentages, as in the spec
 * example (0.94 is "94%"). Missing values show as an empty string, not "null".
 */
export function formatValue(format: Format | undefined, v: unknown): string {
  if (v === null || v === undefined || v === '') return '';
  switch (format) {
    case 'integer': {
      const n = toNumber(v);
      return n === null ? String(v) : nf0.format(n);
    }
    case 'currency': {
      const n = toNumber(v);
      return n === null ? String(v) : nf2.format(n);
    }
    case 'number': {
      const n = toNumber(v);
      return n === null ? String(v) : nfAuto.format(n);
    }
    case 'percent': {
      const n = toNumber(v);
      return n === null ? String(v) : nfPct.format(n);
    }
    case 'date':
      return String(v).slice(0, 10);
    case 'datetime': {
      const s = String(v);
      return s.length >= 16 ? `${s.slice(0, 10)} ${s.slice(11, 16)}` : s;
    }
    default:
      return typeof v === 'number' ? nfAuto.format(v) : String(v);
  }
}

export function isNumericFormat(f: Format | undefined): boolean {
  return f === 'integer' || f === 'number' || f === 'currency' || f === 'percent';
}

export function humanise(field: string): string {
  const s = field.replace(/_/g, ' ');
  return s.charAt(0).toUpperCase() + s.slice(1);
}
