import type { CoreFactor, DefenseCandidate } from '@pentad/api/types';

/** 防御五项因子 → 与进攻共用的因子拆解行；贡献 = 截面分 × 等权 0.2。 */
export function defenseFactors(row: DefenseCandidate): CoreFactor[] {
  const parts = row.score_parts;
  if (!parts) return [];
  return [
    {
      key: 'down_capture',
      label: '下跌捕获',
      kind: 'num',
      value: row.down_capture,
      z: parts.down_capture,
      weight: 0.2,
      contrib: Number((parts.down_capture * 0.2).toFixed(4)),
    },
    {
      key: 'down_excess',
      label: '下跌超额',
      kind: 'pct',
      value: row.down_excess,
      z: parts.down_excess,
      weight: 0.2,
      contrib: Number((parts.down_excess * 0.2).toFixed(4)),
    },
    {
      key: 'beta',
      label: 'Beta',
      kind: 'num',
      value: row.beta,
      z: parts.beta,
      weight: 0.2,
      contrib: Number((parts.beta * 0.2).toFixed(4)),
    },
    {
      key: 'vol',
      label: '60日波动',
      kind: 'pct',
      value: row.vol,
      z: parts.vol,
      weight: 0.2,
      contrib: Number((parts.vol * 0.2).toFixed(4)),
    },
    {
      key: 'dd120',
      label: '120日回撤',
      kind: 'pct',
      value: row.dd120,
      z: parts.dd120,
      weight: 0.2,
      contrib: Number((parts.dd120 * 0.2).toFixed(4)),
    },
  ];
}

