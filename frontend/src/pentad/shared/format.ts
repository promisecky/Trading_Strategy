export function fmtPct(value: number | null | undefined, digits = 2): string {
  if (value == null || !Number.isFinite(value)) return '—';
  const rounded = Number((value * 100).toFixed(digits));
  return `${rounded.toFixed(digits)}%`;
}

export function fmtSignedPct(value: number | null | undefined, digits = 2): string {
  if (value == null || !Number.isFinite(value)) return '—';
  const rounded = Number((value * 100).toFixed(digits));
  const sign = rounded > 0 ? '+' : '';
  return `${sign}${rounded.toFixed(digits)}%`;
}

/** 贡献/权重变动用百分点，避免和收益率混淆。 */
export function fmtSignedPp(value: number | null | undefined, digits = 2): string {
  const text = fmtSignedPct(value, digits);
  return text === '—' ? text : text.replace('%', 'pp');
}

export function fmtNum(value: number | null | undefined, digits = 2): string {
  if (value == null || !Number.isFinite(value)) return '—';
  return value.toFixed(digits);
}

export function fmtSignedNum(value: number | null | undefined, digits = 2): string {
  if (value == null || !Number.isFinite(value)) return '—';
  const sign = value > 0 ? '+' : '';
  return `${sign}${value.toFixed(digits)}`;
}

const NAME_COLLATOR = new Intl.Collator('zh-CN', { numeric: true, sensitivity: 'base' });

/** 持仓/归因列表按名称稳定排序，避免 hover/切换日期时行位置跳来跳去。 */
export function compareByName(
  left: { code: string; name?: string | null },
  right: { code: string; name?: string | null },
): number {
  return (
    NAME_COLLATOR.compare(left.name ?? left.code, right.name ?? right.code) ||
    left.code.localeCompare(right.code)
  );
}

/** 本地时区的今天(YYYY-MM-DD), 与后端交易日口径一致。 */
export function todayStr(): string {
  const now = new Date();
  const month = `${now.getMonth() + 1}`.padStart(2, '0');
  const day = `${now.getDate()}`.padStart(2, '0');
  return `${now.getFullYear()}-${month}-${day}`;
}

/** A 股习惯: 红涨绿跌。 */
export function returnColor(value: number | null | undefined): string | undefined {
  if (value == null || !Number.isFinite(value) || value === 0) return undefined;
  return value > 0 ? 'var(--pentad-up)' : 'var(--pentad-down)';
}

/** 份额/权重等“数量变动”使用独立色，避免被误读成收益率。 */
export const QUANTITY_COLOR = 'var(--pentad-blue)';
