import type { MacroHistoryPoint, MacroRegime } from '@pentad/api/types';

export type { MacroRegime };

export const MACRO_REGIME_ORDER: MacroRegime[] = ['danger', 'sentiment', 'recovery', 'normal'];

export const MACRO_REGIMES: Record<
  MacroRegime,
  { label: string; color: string; bg: string; description: string }
> = {
  danger: {
    label: '危险',
    color: '#cf1322',
    bg: 'rgba(207,19,34,0.12)',
    description: '沪深300 低于 MA250，且 breadth60 < 阈值',
  },
  sentiment: {
    label: '短期情绪扰动',
    color: '#1677ff',
    bg: 'rgba(22,119,255,0.10)',
    description: '沪深300 高于 MA250，但 breadth60 < 阈值',
  },
  recovery: {
    label: '尝试复苏',
    color: '#d46b08',
    bg: 'rgba(250,140,22,0.12)',
    description: '沪深300 低于 MA250，但 breadth60 ≥ 阈值',
  },
  normal: {
    label: '市场正常博弈',
    color: '#389e0d',
    bg: 'rgba(82,196,26,0.10)',
    description: '沪深300 高于 MA250，且 breadth60 ≥ 阈值',
  },
};

/** 优先用后端返回的 regime；旧 payload 才按两个条件回退，保证口径一致。 */
export function macroRegime(row: MacroHistoryPoint | null | undefined): MacroRegime | null {
  if (!row) return null;
  if (row.regime) return row.regime;
  if (row.close == null || row.ma250 == null || row.breadth60 == null) return null;
  const above = row.close >= row.ma250;
  const breadthOk = row.breadth60 >= row.threshold;
  if (above) return breadthOk ? 'normal' : 'sentiment';
  return breadthOk ? 'recovery' : 'danger';
}
