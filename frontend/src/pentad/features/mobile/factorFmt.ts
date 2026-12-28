import type { CoreFactor } from '@pentad/api/types/rankings';

/** 因子原始值按 kind 格式化（与小程序 utils/factorFmt 同口径）。 */
export function fmtKind(kind: string | undefined, v: number | null | undefined): string {
  if (v == null || !isFinite(v)) return '—';
  if (kind === 'pct') return `${(v * 100).toFixed(2)}%`;
  if (kind === 'days') return `${Math.round(v)} 日`;
  if (kind === 'count') return `${Math.round(v)} 只`;
  return v.toFixed(3);
}

export interface FactorRow {
  key: string;
  label: string;
  valText: string;
  zText: string;
  zTone: 'up' | 'down' | '';
  wText: string;
  cText: string;
  cTone: 'up' | 'down' | '';
  note: string;
  isPenalty: boolean;
}

/** core_factors → 展示行（惩罚行 weight 为空、note 全文）。 */
export function buildFactorRows(factors: CoreFactor[] | null | undefined): FactorRow[] {
  return (factors ?? []).map((f) => ({
    key: f.key,
    label: f.label,
    valText: fmtKind(f.kind, f.value),
    zText: f.z == null ? '' : f.z.toFixed(2),
    zTone: (f.z ?? 0) > 0 ? 'up' : (f.z ?? 0) < 0 ? 'down' : '',
    wText: f.weight == null ? '' : f.weight.toFixed(2),
    cText: f.contrib == null ? '' : `${f.contrib > 0 ? '+' : ''}${f.contrib.toFixed(3)}`,
    cTone: (f.contrib ?? 0) > 0 ? 'up' : (f.contrib ?? 0) < 0 ? 'down' : '',
    note: f.note ?? '',
    isPenalty: f.weight == null,
  }));
}
