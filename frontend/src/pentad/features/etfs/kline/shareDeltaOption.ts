import type { EChartsOption } from 'echarts';
import type { SharesPoint } from '@pentad/api/types';

/** 一级市场净申赎柱：正=净申购（蓝），负=净赎回（灰蓝）；份额折算日按 ratio 还原口径，不算申赎。 */
const UP_COLOR = '#1677ff';
const DOWN_COLOR = '#91a7c9';
const CUM_COLOR = '#faad14';
const SPLIT_COLOR = '#fa8c16';

export interface ShareDeltaPoint {
  date: string;
  /** 当日一级市场净申赎（亿份），折算日已还原口径 */
  delta: number | null;
  /** 近5个交易日净申赎累计（亿份） */
  cum5: number | null;
  shares_yi: number;
  split: boolean;
  ratio: number | null;
}

/** 由份额序列推导逐日净申赎：delta = T 份额 − T-1 份额；折算日按 T-1 × ratio 还原后再相减。 */
export function buildShareDeltaPoints(points: SharesPoint[]): ShareDeltaPoint[] {
  const out: ShareDeltaPoint[] = [];
  for (let i = 0; i < points.length; i += 1) {
    const cur = points[i];
    const prev = i > 0 ? points[i - 1] : null;
    const split = cur.event === 'split';
    let delta: number | null = null;
    if (prev) {
      const base = split ? prev.shares_yi * Number(cur.ratio ?? 1) : prev.shares_yi;
      delta = cur.shares_yi - base;
    }
    const window = out.slice(-4).map((p) => p.delta);
    const prevSum = window.reduce<number>((a, b) => a + (b ?? 0), 0);
    const cum5 = delta == null || window.some((v) => v == null) ? null : prevSum + delta;
    out.push({ date: cur.date, delta, cum5, shares_yi: cur.shares_yi, split, ratio: cur.ratio ?? null });
  }
  return out;
}

export function buildShareDeltaOption(points: SharesPoint[]): EChartsOption | null {
  const rows = buildShareDeltaPoints(points);
  if (rows.length < 2) return null;
  // 默认聚焦最近 120 个交易日，避免全周期柱子糊成一条线
  const zoomStart = Math.max(0, ((rows.length - 120) / rows.length) * 100);

  return {
    animation: false,
    tooltip: {
      trigger: 'axis',
      formatter: (params: unknown) => {
        const item = (params as Array<{ dataIndex: number }>)[0];
        const row = item ? rows[item.dataIndex] : undefined;
        if (!row) return '';
        const sign = (v: number) => `${v >= 0 ? '+' : ''}${v.toFixed(2)}`;
        const lines = [
          `<div style="font-weight:600;margin-bottom:2px">${row.date}</div>`,
          row.delta == null ? '净申赎：—' : `净申赎：${sign(row.delta)} 亿份`,
          row.cum5 == null ? '' : `近5日累计：${sign(row.cum5)} 亿份`,
          `份额存量：${row.shares_yi.toFixed(2)} 亿份`,
        ].filter(Boolean);
        if (row.split) {
          lines.push(
            `<span style="color:${SPLIT_COLOR}">份额折算 ×${Number(row.ratio ?? 0).toFixed(2)}（已还原口径，柱为折算后真实申赎）</span>`,
          );
        }
        return lines.join('<br/>');
      },
    },
    legend: {
      data: ['当日净申赎', '近5日累计'],
      top: 0,
      textStyle: { color: '#8c8c8c', fontSize: 11 },
      itemWidth: 14,
      itemHeight: 8,
    },
    grid: { left: 64, right: 24, top: 28, bottom: 48 },
    xAxis: {
      type: 'category',
      data: rows.map((p) => p.date),
      axisLabel: { color: '#8c8c8c' },
    },
    yAxis: {
      scale: true,
      axisLabel: { formatter: '{value} 亿份', color: '#8c8c8c' },
      splitLine: { lineStyle: { color: 'rgba(128,128,128,0.16)' } },
    },
    dataZoom: [
      { type: 'inside', start: zoomStart, end: 100 },
      { type: 'slider', bottom: 8, height: 18, start: zoomStart, end: 100 },
    ],
    series: [
      {
        name: '当日净申赎',
        type: 'bar',
        data: rows.map((p) => ({
          value: p.delta,
          itemStyle: { color: (p.delta ?? 0) >= 0 ? UP_COLOR : DOWN_COLOR },
        })),
        markLine: {
          silent: true,
          symbol: 'none',
          lineStyle: { color: 'rgba(128,128,128,0.5)', type: 'solid', width: 1 },
          label: { show: false },
          data: [{ yAxis: 0 }],
        },
      },
      {
        name: '近5日累计',
        type: 'line',
        data: rows.map((p) => p.cum5),
        showSymbol: false,
        lineStyle: { width: 1.5, color: CUM_COLOR },
      },
    ],
  };
}
