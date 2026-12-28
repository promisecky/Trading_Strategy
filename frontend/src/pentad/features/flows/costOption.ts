import type { EChartsOption } from 'echarts';
import type { FlowChipBucket, FlowCostPoint, FlowIndexChip, FlowIndexPoint } from '@pentad/api/types';

export const COST_PRICE_COLOR = '#8c8c8c';
export const COST_LINE_COLOR = '#faad14';
export const CHIP_COLOR = '#1677ff';
export const CHIP_HOT_COLOR = '#f5222d';

/** 价格 vs 移动加权估算成本双线图。 */
export function buildCostOption(series: FlowCostPoint[]): EChartsOption | null {
  if (series.length < 2) return null;
  const sign = (v: number) => `${v >= 0 ? '+' : ''}${(v * 100).toFixed(1)}%`;
  return {
    animation: false,
    tooltip: {
      trigger: 'axis',
      confine: true,
      formatter: (params: unknown) => {
        const idx = (params as Array<{ dataIndex: number }>)[0]?.dataIndex;
        const p = idx == null ? undefined : series[idx];
        if (!p) return '';
        const pl = p.avg_cost ? p.price / p.avg_cost - 1 : null;
        return [
          `<div style="font-weight:600;margin-bottom:4px">${p.date}</div>`,
          `<div>价格 ${p.price.toFixed(3)}</div>`,
          `<div style="color:${COST_LINE_COLOR}">估算成本 ${p.avg_cost?.toFixed(3) ?? '—'}</div>`,
          `<div style="color:${(pl ?? 0) >= 0 ? CHIP_HOT_COLOR : COST_PRICE_COLOR}">浮盈 ${pl == null ? '—' : sign(pl)}</div>`,
          `<div style="color:var(--pentad-muted)">存量 ${p.shares.toFixed(0)} 亿份</div>`,
        ].join('');
      },
    },
    legend: {
      data: ['价格', '估算成本'],
      top: 0,
      left: 64,
      textStyle: { color: '#8c8c8c', fontSize: 11 },
      itemWidth: 14,
      itemHeight: 8,
    },
    grid: { left: 56, right: 20, top: 28, bottom: 44 },
    xAxis: {
      type: 'category',
      data: series.map((p) => p.date),
      axisLabel: { color: '#8c8c8c' },
    },
    yAxis: {
      scale: true,
      axisLabel: { color: '#8c8c8c' },
      splitLine: { lineStyle: { color: 'rgba(128,128,128,0.16)' } },
    },
    dataZoom: [{ type: 'inside' }, { type: 'slider', bottom: 6, height: 16 }],
    series: [
      {
        name: '价格',
        type: 'line',
        data: series.map((p) => p.price),
        showSymbol: false,
        lineStyle: { width: 1.4, color: COST_PRICE_COLOR },
      },
      {
        name: '估算成本',
        type: 'line',
        data: series.map((p) => p.avg_cost),
        showSymbol: false,
        lineStyle: { width: 1.8, color: COST_LINE_COLOR },
      },
    ],
  };
}

/** 指数级：指数点位 vs 移动加权估算成本（成本以指数点位表达，与指数走势同轴可比）。 */
export function buildIndexCostOption(series: FlowIndexPoint[]): EChartsOption | null {
  if (series.length < 2) return null;
  const sign = (v: number) => `${v >= 0 ? '+' : ''}${(v * 100).toFixed(1)}%`;
  return {
    animation: false,
    tooltip: {
      trigger: 'axis',
      confine: true,
      formatter: (params: unknown) => {
        const idx = (params as Array<{ dataIndex: number }>)[0]?.dataIndex;
        const p = idx == null ? undefined : series[idx];
        if (!p) return '';
        const pl = p.avg_cost ? p.level / p.avg_cost - 1 : null;
        return [
          `<div style="font-weight:600;margin-bottom:4px">${p.date}</div>`,
          `<div>指数点位 ${p.level.toFixed(1)}</div>`,
          `<div style="color:${COST_LINE_COLOR}">估算成本 ${p.avg_cost?.toFixed(1) ?? '—'}</div>`,
          `<div style="color:${(pl ?? 0) >= 0 ? CHIP_HOT_COLOR : COST_PRICE_COLOR}">浮盈 ${pl == null ? '—' : sign(pl)}</div>`,
          `<div style="color:var(--pentad-muted)">当日净申赎 ${p.money >= 0 ? '+' : ''}${p.money.toFixed(0)} 亿</div>`,
        ].join('');
      },
    },
    legend: {
      data: ['指数点位', '估算成本'],
      top: 0,
      left: 64,
      textStyle: { color: '#8c8c8c', fontSize: 11 },
      itemWidth: 14,
      itemHeight: 8,
    },
    grid: { left: 60, right: 20, top: 28, bottom: 44 },
    xAxis: { type: 'category', data: series.map((p) => p.date), axisLabel: { color: '#8c8c8c' } },
    yAxis: {
      scale: true,
      axisLabel: { color: '#8c8c8c' },
      splitLine: { lineStyle: { color: 'rgba(128,128,128,0.16)' } },
    },
    dataZoom: [{ type: 'inside' }, { type: 'slider', bottom: 6, height: 16 }],
    series: [
      { name: '指数点位', type: 'line', data: series.map((p) => p.level), showSymbol: false, lineStyle: { width: 1.4, color: COST_PRICE_COLOR } },
      { name: '估算成本', type: 'line', data: series.map((p) => p.avg_cost), showSymbol: false, lineStyle: { width: 1.8, color: COST_LINE_COLOR } },
    ],
  };
}

/** 指数级筹码：x=指数点位桶，y=该点位累计净申购金额（亿元）；标红当前点位所在桶。 */
export function buildIndexChipOption(chips: FlowIndexChip[], latestLevel: number | null): EChartsOption | null {
  if (chips.length < 2) return null;
  const maxMoney = Math.max(...chips.map((c) => c.money));
  const mid = (c: FlowIndexChip) => (c.level_low + c.level_high) / 2;
  return {
    animation: false,
    tooltip: {
      trigger: 'axis',
      confine: true,
      formatter: (params: unknown) => {
        const idx = (params as Array<{ dataIndex: number }>)[0]?.dataIndex;
        const c = idx == null ? undefined : chips[idx];
        if (!c) return '';
        const pct = maxMoney > 0 ? (c.money / maxMoney) * 100 : 0;
        return [
          `<div style="font-weight:600">${c.level_low.toFixed(0)} ~ ${c.level_high.toFixed(0)} 点</div>`,
          `<div>该点位沉淀 ${c.money.toFixed(0)} 亿</div>`,
          `<div style="color:var(--pentad-muted)">相对最厚档 ${pct.toFixed(0)}%</div>`,
        ].join('');
      },
    },
    grid: { left: 56, right: 20, top: 16, bottom: 44 },
    xAxis: {
      type: 'category',
      data: chips.map((c) => mid(c).toFixed(0)),
      name: '点位',
      axisLabel: { color: '#8c8c8c', fontSize: 10, interval: Math.ceil(chips.length / 12) },
    },
    yAxis: { type: 'value', name: '亿', axisLabel: { color: '#8c8c8c' }, splitLine: { lineStyle: { color: 'rgba(128,128,128,0.16)' } } },
    series: [
      {
        name: '筹码',
        type: 'bar',
        data: chips.map((c) => ({
          value: Number(c.money.toFixed(1)),
          itemStyle: { color: latestLevel != null && mid(c) >= c.level_low && latestLevel < c.level_high ? CHIP_HOT_COLOR : CHIP_COLOR },
        })),
      },
    ],
  };
}

/** 全宽基资金水位：累计净申赎金额线（国家队总弹药）。 */
export function buildWaterfallOption(cum: Array<{ date: string; cum_yi: number }>): EChartsOption | null {
  if (cum.length < 2) return null;
  return {
    animation: false,
    tooltip: {
      trigger: 'axis',
      confine: true,
      formatter: (params: unknown) => {
        const idx = (params as Array<{ dataIndex: number }>)[0]?.dataIndex;
        const p = idx == null ? undefined : cum[idx];
        if (!p) return '';
        return `<div style="font-weight:600">${p.date}</div><div>累计净申赎 ${p.cum_yi >= 0 ? '+' : ''}${p.cum_yi.toFixed(0)} 亿</div>`;
      },
    },
    grid: { left: 64, right: 20, top: 16, bottom: 36 },
    xAxis: { type: 'category', data: cum.map((p) => p.date), axisLabel: { color: '#8c8c8c' } },
    yAxis: { scale: true, axisLabel: { formatter: '{value} 亿', color: '#8c8c8c' }, splitLine: { lineStyle: { color: 'rgba(128,128,128,0.16)' } } },
    series: [
      {
        name: '累计水位',
        type: 'line',
        data: cum.map((p) => p.cum_yi),
        showSymbol: false,
        lineStyle: { width: 1.8, color: CHIP_COLOR },
        areaStyle: { color: 'rgba(22,119,255,0.10)' },
      },
    ],
  };
}

/** 建仓筹码成本分布：x=价位桶，y=该价位累计净申购份额；标出当前价所在桶。 */
export function buildChipOption(chips: FlowChipBucket[], latestPrice: number | null): EChartsOption | null {
  if (chips.length < 2) return null;
  const maxShares = Math.max(...chips.map((c) => c.shares));
  const mid = (c: FlowChipBucket) => (c.price_low + c.price_high) / 2;
  return {
    animation: false,
    tooltip: {
      trigger: 'axis',
      confine: true,
      formatter: (params: unknown) => {
        const idx = (params as Array<{ dataIndex: number }>)[0]?.dataIndex;
        const c = idx == null ? undefined : chips[idx];
        if (!c) return '';
        const pct = maxShares > 0 ? (c.shares / maxShares) * 100 : 0;
        return [
          `<div style="font-weight:600">${c.price_low.toFixed(3)} ~ ${c.price_high.toFixed(3)} 元</div>`,
          `<div>该价位沉淀 ${c.shares.toFixed(1)} 亿份</div>`,
          `<div style="color:var(--pentad-muted)">相对最厚档 ${pct.toFixed(0)}%</div>`,
        ].join('');
      },
    },
    grid: { left: 56, right: 20, top: 16, bottom: 44 },
    xAxis: {
      type: 'category',
      data: chips.map((c) => mid(c).toFixed(2)),
      name: '价格',
      nameLocation: 'end',
      axisLabel: { color: '#8c8c8c', fontSize: 10, interval: Math.ceil(chips.length / 12) },
    },
    yAxis: {
      type: 'value',
      name: '亿份',
      axisLabel: { color: '#8c8c8c' },
      splitLine: { lineStyle: { color: 'rgba(128,128,128,0.16)' } },
    },
    series: [
      {
        name: '筹码',
        type: 'bar',
        data: chips.map((c) => ({
          value: Number(c.shares.toFixed(2)),
          itemStyle: {
            color: latestPrice != null && mid(c) >= c.price_low && latestPrice < c.price_high ? CHIP_HOT_COLOR : CHIP_COLOR,
          },
        })),
      },
    ],
  };
}
