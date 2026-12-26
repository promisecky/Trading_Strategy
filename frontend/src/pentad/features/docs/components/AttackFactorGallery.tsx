import { useMemo, useState } from 'react';
import { Alert, Card, Col, Grid, Row, Segmented, Select, Space, Spin, Tag, Typography } from 'antd';
import type { EChartsOption } from 'echarts';
import type { KlineBar, SharesPoint } from '@pentad/api/types';
import { useEtfs, useKline, useShares } from '@pentad/features/etfs/useEtfs';
import ThemedECharts from '@pentad/shared/charts/ThemedECharts';
import {
  ATTACK_FACTORS,
  ATTACK_FACTOR_BY_KEY,
  type AttackFactorKey,
  type AttackFactorMeta,
  weightText,
} from '../data/attackFactors';

const { Paragraph, Text } = Typography;

const UP = '#f5222d';
const DOWN = '#52c41a';
const BLUE = '#1677ff';
const MUTED = '#8c8c8c';
const MARK = '#fa8c16';
const GRID = { left: 48, right: 14, top: 18, bottom: 24 };
const SPLIT_LINE = { lineStyle: { color: 'rgba(140,140,140,0.16)' } };
const HK_NAME_HINTS = ['港股', '恒生', '恒指', '香港', 'H股', '沪港深', '沪深港', 'AH'];

type ChartKind = 'price' | 'shares' | 'amount' | 'macd';

const CHART_KINDS: Record<AttackFactorKey, ChartKind> = {
  dd60: 'price',
  z20: 'price',
  r250: 'price',
  flow_z_60: 'shares',
  amount_z_60: 'amount',
  zero_cross_age: 'macd',
};

type ChartBar = {
  date: string;
  open: number;
  close: number;
  high: number;
  low: number;
  volume: number;
  amount: number;
  dif: number | null;
  dea: number | null;
  hist: number | null;
};

type MacdBar = ChartBar & { dif: number; dea: number; hist: number };

type ChartShare = {
  date: string;
  shares: number;
  event?: 'split' | 'flow' | null;
  ratio?: number | null;
};

type ChartCase = { bars: ChartBar[]; shares: ChartShare[] };
type FactorExample = { lines: string[]; note?: string };

function noise(index: number, seed: number): number {
  const x = Math.sin(index * 12.9898 + seed * 78.233) * 43758.5453;
  return (x - Math.floor(x)) * 2 - 1;
}

function businessDates(count: number): string[] {
  const out: string[] = [];
  const cursor = new Date(Date.UTC(2025, 0, 1));
  while (out.length < count) {
    const day = cursor.getUTCDay();
    if (day !== 0 && day !== 6) out.push(cursor.toISOString().slice(0, 10));
    cursor.setUTCDate(cursor.getUTCDate() + 1);
  }
  return out;
}

function ema(values: number[], span: number): number[] {
  const factor = 2 / (span + 1);
  const out: number[] = [];
  values.forEach((value, index) => {
    out.push(index === 0 ? value : value * factor + out[index - 1] * (1 - factor));
  });
  return out;
}

function attachMacd(bars: ChartBar[]): void {
  const closes = bars.map((bar) => bar.close);
  const fast = ema(closes, 12);
  const slow = ema(closes, 26);
  const dif = closes.map((_, index) => fast[index] - slow[index]);
  const dea = ema(dif, 9);
  bars.forEach((bar, index) => {
    bar.dif = dif[index];
    bar.dea = dea[index];
    bar.hist = 2 * (dif[index] - dea[index]);
  });
}

function basePath(meta: AttackFactorMeta, favorable: boolean): number[] {
  const count = 320;
  const out: number[] = [];
  for (let index = 0; index < count; index += 1) {
    let price: number;
    if (meta.key === 'dd60') {
      price = favorable
        ? 0.85 + 0.0007 * index + 0.004 * Math.sin(index / 7)
        : 1.3 - 0.0015 * index + 0.004 * Math.sin(index / 7);
    } else if (meta.key === 'z20') {
      const drift = index >= count - 20 ? (index - (count - 20)) * (favorable ? 0.0012 : -0.0012) : 0;
      price = 1 + 0.0002 * index + 0.003 * Math.sin(index / 6) + 0.006 * noise(index, 6) + drift;
    } else if (meta.key === 'r250') {
      price = favorable ? 0.75 + 0.0015 * index : 1.5 - 0.0018 * index;
    } else if (meta.key === 'flow_z_60') {
      const turn = index > count - 20 ? (index - (count - 20)) * (favorable ? 0.002 : -0.006) : 0;
      price = 1 + 0.0002 * index + 0.004 * Math.sin(index / 6) + 0.002 * noise(index, 2) + turn;
    } else if (meta.key === 'amount_z_60') {
      price = favorable
        ? 0.9 + 0.0005 * index + 0.003 * Math.sin(index / 6)
        : 0.9 + 0.0012 * index + 0.003 * Math.sin(index / 6);
    } else {
      price = favorable
        ? 0.9 + 0.0004 * index + 0.0000035 * index * index + 0.001 * Math.sin(index / 6)
        : 1 + 0.0001 * index + 0.03 * Math.sin(index / 3);
    }
    if (meta.key === 'dd60' && favorable && index >= count - 4) price *= 0.985;
    out.push(Math.max(0.2, price));
  }
  return out;
}

function buildCase(meta: AttackFactorMeta, favorable: boolean): ChartCase {
  const dates = businessDates(320);
  const closes = basePath(meta, favorable);
  const bars: ChartBar[] = closes.map((close, index) => {
    const previous = index === 0 ? close : closes[index - 1];
    const open = previous * (1 + 0.002 * noise(index, 3));
    const high = Math.max(open, close) * (1 + 0.004 * Math.abs(noise(index, 4)));
    const low = Math.min(open, close) * (1 - 0.004 * Math.abs(noise(index, 4)));
    const volume = 2e6 * (1 + 0.25 * Math.abs(noise(index, 5)));
    return { date: dates[index], open, close, high, low, volume, amount: 0, dif: 0, dea: 0, hist: 0 };
  });

  if (meta.key === 'amount_z_60') {
    for (let index = 0; index < bars.length; index += 1) {
      bars[index].volume = index >= bars.length - 5 ? 2e6 * (favorable ? 0.25 : 4) : 2e6;
    }
  }
  for (const bar of bars) {
    bar.amount = Number(((bar.volume * bar.close * 100) / 1e8).toFixed(4));
  }
  attachMacd(bars);

  let shares: ChartShare[] = dates.map((date, index) => ({
    date,
    shares: 10 * (1 + 0.03 * Math.sin(index / 30) + 0.01 * noise(index, 7)),
  }));
  if (meta.key === 'flow_z_60') {
    shares = [];
    for (let index = 0; index < 60; index += 1) {
      const trend = favorable ? 1 - 0.0006 * index : 1 + 0.0006 * index;
      const lastFive = index >= 55 ? (favorable ? 1 - 0.01 * (index - 54) : 1 + 0.01 * (index - 54)) : 1;
      shares.push({ date: dates[dates.length - 60 + index], shares: 10 * trend * lastFive });
    }
  }
  return { bars, shares };
}

function mean(values: number[]): number {
  return values.reduce((sum, value) => sum + value, 0) / values.length;
}

function pct(value: number): string {
  return `${value >= 0 ? '+' : ''}${(value * 100).toFixed(2)}%`;
}

function num(value: number): string {
  return `${value >= 0 ? '+' : ''}${value.toFixed(2)}`;
}

function isMacdBar(bar: ChartBar): bar is MacdBar {
  return bar.dif != null && bar.dea != null && bar.hist != null;
}

function findLastCross(bars: MacdBar[], window = 60): { date: string | null; age: number } {
  const shown = bars.slice(-window);
  if (shown.length < 2) return { date: null, age: window };
  for (let index = shown.length - 1; index > 0; index -= 1) {
    const now = shown[index].dif - shown[index].dea;
    const previous = shown[index - 1].dif - shown[index - 1].dea;
    if (now === 0 || previous === 0) continue;
    if (Math.sign(now) !== Math.sign(previous)) {
      return { date: shown[index].date, age: shown.length - 1 - index };
    }
  }
  return { date: null, age: window };
}

function buildExample(meta: AttackFactorMeta, bars: ChartBar[], shares: ChartShare[]): FactorExample {
  const closes = bars.map((bar) => bar.close);
  const last = closes[closes.length - 1];

  if (meta.key === 'dd60') {
    if (closes.length < 60) return { lines: [], note: '不足 60 根 K 线，因子缺失。' };
    const high = Math.max(...closes.slice(-60));
    return { lines: [`收盘 / 60日最高 − 1 = ${pct(last / high - 1)}`] };
  }
  if (meta.key === 'z20') {
    if (closes.length < 61) return { lines: [], note: '不足 61 根 K 线，因子缺失。' };
    const returns: number[] = [];
    for (let index = closes.length - 20; index < closes.length; index += 1) {
      returns.push(closes[index] / closes[index - 1] - 1);
    }
    const average = mean(returns);
    const variance = mean(returns.map((item) => (item - average) ** 2));
    const vol20 = Math.sqrt(variance) * Math.sqrt(252);
    const r20 = last / closes[closes.length - 21] - 1;
    const denominator = (vol20 / Math.sqrt(252)) * Math.sqrt(20);
    if (!denominator || !Number.isFinite(denominator)) {
      return { lines: [], note: '波动率无效，因子缺失。' };
    }
    const raw = r20 / denominator;
    if (!Number.isFinite(raw)) return { lines: [], note: 'z20 无法计算。' };
    return {
      lines: [`r20 = ${pct(r20)}，20日波动 ≈ ${pct(denominator)}`, `z20 = ${num(raw)}`],
    };
  }
  if (meta.key === 'r250') {
    if (closes.length < 251) return { lines: [], note: '不足 251 根 K 线，因子缺失。' };
    return { lines: [`收盘 / 250日前收盘 − 1 = ${pct(last / closes[closes.length - 251] - 1)}`] };
  }
  if (meta.key === 'flow_z_60') {
    const points = shares.slice(-60);
    if (points.length < 21) return { lines: [], note: '份额点不足，因子缺失。' };
    const flow5 = points[points.length - 1].shares / points[points.length - 6].shares - 1;
    const growths: number[] = [];
    for (let index = 5; index < points.length; index += 1) {
      growths.push(points[index].shares / points[index - 5].shares - 1);
    }
    const average = mean(growths);
    const variance = mean(growths.map((item) => (item - average) ** 2));
    const sd = Math.sqrt(variance);
    if (!sd || !Number.isFinite(sd)) return { lines: [], note: '份额波动无效，因子缺失。' };
    const raw = (flow5 - average) / sd;
    if (!Number.isFinite(raw)) return { lines: [], note: 'flow_z 无法计算。' };
    return {
      lines: [`5日份额变化 = ${pct(flow5)}`, `相对自身近60点分布 z = ${num(raw)}`],
    };
  }
  if (meta.key === 'amount_z_60') {
    const shown = bars.slice(-60);
    if (shown.length < 60) return { lines: [], note: '不足 60 根 K 线，因子缺失。' };
    const amounts = shown.map((bar) => bar.amount);
    const average = mean(amounts);
    const variance = mean(amounts.map((item) => (item - average) ** 2));
    const sd = Math.sqrt(variance);
    if (!sd || !Number.isFinite(sd)) return { lines: [], note: '成交额波动无效，因子缺失。' };
    const mean5 = mean(amounts.slice(-5));
    return {
      lines: [
        `近5日均额 ${mean5.toFixed(2)} 亿 / 近60日均额 ${average.toFixed(2)} 亿`,
        `amount_z = ${num((mean5 - average) / sd)}`,
      ],
    };
  }
  const valid = bars.slice(-60).filter(isMacdBar);
  if (valid.length < 60) return { lines: [], note: '不足 60 根 MACD，因子缺失。' };
  const cross = findLastCross(valid, 60);
  return {
    lines: [
      cross.date
        ? `最近穿轴 ${cross.date}，距今 ${cross.age} 根 K 线`
        : '60 根内未穿轴 → age = 60',
    ],
  };
}

function toChartBars(bars: KlineBar[]): ChartBar[] {
  return bars
    .filter((bar) => bar.open != null && bar.close != null && bar.high != null && bar.low != null)
    .map((bar) => {
      const volume = bar.volume ?? 0;
      const price = bar.raw_close ?? bar.close ?? 0;
      const amount = bar.amount_yi ?? (volume * price * 100) / 1e8;
      return {
        date: bar.date,
        open: bar.open as number,
        close: bar.close as number,
        high: bar.high as number,
        low: bar.low as number,
        volume,
        amount: Number(amount.toFixed(4)),
        dif: bar.dif,
        dea: bar.dea,
        hist: bar.hist,
      };
    });
}

function toChartShares(rows: SharesPoint[]): ChartShare[] {
  return rows.map((row) => ({
    date: row.date,
    shares: row.shares_yi,
    event: row.event,
    ratio: row.ratio,
  }));
}

function emptyOption(text = '数据不足'): EChartsOption {
  return {
    title: {
      text,
      left: 'center',
      top: 'middle',
      textStyle: { color: MUTED, fontSize: 12, fontWeight: 'normal' },
    },
  };
}

function klineOption(meta: AttackFactorMeta, bars: ChartBar[], real: boolean): EChartsOption {
  const isLong = meta.key === 'r250';
  const shown = bars.slice(-(isLong ? 320 : 120));
  if (shown.length < 2) return emptyOption();
  const dates = shown.map((bar) => bar.date);
  const candles = shown.map((bar) => [bar.open, bar.close, bar.low, bar.high]);
  const markLines: Record<string, unknown>[] = [];
  const markAreas: unknown[][] = [];

  if (meta.key === 'dd60' && shown.length >= 60) {
    const high = Math.max(...shown.slice(-60).map((bar) => bar.close));
    markLines.push({
      yAxis: Number(high.toFixed(3)),
      lineStyle: { color: MARK, type: 'dashed', width: 1 },
      label: { formatter: '60日最高', position: 'insideEndTop', color: MARK, fontSize: 9 },
    });
    markAreas.push([
      { xAxis: shown[shown.length - 60].date, itemStyle: { color: 'rgba(22,119,255,0.06)' } },
      {
        xAxis: shown[shown.length - 1].date,
        label: { show: true, formatter: '近60日', position: 'insideTop', color: BLUE, fontSize: 9 },
      },
    ]);
  }
  if (meta.key === 'z20' && shown.length >= 21) {
    const base = shown[shown.length - 21].close;
    markLines.push({
      yAxis: Number(base.toFixed(3)),
      lineStyle: { color: MARK, type: 'dashed', width: 1 },
      label: { formatter: '20日前', position: 'insideEndTop', color: MARK, fontSize: 9 },
    });
    markAreas.push([
      { xAxis: shown[shown.length - 20].date, itemStyle: { color: 'rgba(22,119,255,0.06)' } },
      {
        xAxis: shown[shown.length - 1].date,
        label: { show: true, formatter: '近20日', position: 'insideTop', color: BLUE, fontSize: 9 },
      },
    ]);
  }
  if (meta.key === 'r250' && shown.length >= 251) {
    const base = shown[shown.length - 251].close;
    markLines.push({
      yAxis: Number(base.toFixed(3)),
      lineStyle: { color: MARK, type: 'dashed', width: 1 },
      label: { formatter: '250日前', position: 'insideEndTop', color: MARK, fontSize: 9 },
    });
    markAreas.push([
      { xAxis: shown[shown.length - 251].date, itemStyle: { color: 'rgba(22,119,255,0.04)' } },
      {
        xAxis: shown[shown.length - 1].date,
        label: { show: true, formatter: '近251日', position: 'insideTop', color: BLUE, fontSize: 9 },
      },
    ]);
  }

  const series = [
    {
      type: 'candlestick',
      name: '日K',
      data: candles,
      itemStyle: { color: UP, color0: DOWN, borderColor: UP, borderColor0: DOWN },
      markLine: markLines.length ? { silent: true, symbol: 'none', data: markLines } : undefined,
      markArea: markAreas.length ? { silent: true, data: markAreas } : undefined,
    },
  ];

  return {
    animation: false,
    tooltip: { trigger: 'axis', axisPointer: { type: 'cross' } },
    grid: { ...GRID, bottom: real && isLong ? 50 : GRID.bottom },
    xAxis: {
      type: 'category',
      data: dates,
      boundaryGap: true,
      axisTick: { show: false },
      axisLabel: { fontSize: 9, hideOverlap: true },
    },
    yAxis: {
      type: 'value',
      scale: true,
      axisLabel: { fontSize: 9, formatter: (value: number) => Number(value).toFixed(2) },
      splitLine: SPLIT_LINE,
    },
    dataZoom: real
      ? [
          { type: 'inside', xAxisIndex: 0 },
          ...(isLong ? [{ type: 'slider', xAxisIndex: 0, height: 14, bottom: 4 }] : []),
        ]
      : undefined,
    series: (series as unknown) as EChartsOption['series'],
  };
}

function sharesOption(shares: ChartShare[]): EChartsOption {
  const shown = shares.slice(-60);
  if (shown.length < 5) return emptyOption('份额数据不足');
  const dates = shown.map((point) => point.date);
  const splits = shown.filter((point) => point.event === 'split');
  const series = [
    {
      type: 'line',
      name: '份额',
      data: shown.map((point) => Number(point.shares.toFixed(2))),
      showSymbol: false,
      lineStyle: { width: 2, color: BLUE },
      areaStyle: { color: 'rgba(22,119,255,0.08)' },
      markLine: splits.length
        ? {
            silent: true,
            symbol: 'none',
            data: splits.map((point) => ({
              xAxis: point.date,
              lineStyle: { color: MARK, type: 'dashed' },
              label: {
                formatter: `折算×${Number(point.ratio ?? 0).toFixed(2)}`,
                color: MARK,
                fontSize: 9,
              },
            })),
          }
        : undefined,
      markArea: {
        silent: true,
        data: [
          [
            { xAxis: dates[dates.length - 5], itemStyle: { color: 'rgba(250,140,22,0.12)' } },
            {
              xAxis: dates[dates.length - 1],
              label: { show: true, formatter: '近5日', position: 'insideTop', color: MARK, fontSize: 9 },
            },
          ],
        ],
      },
    },
  ];
  return {
    animation: false,
    tooltip: { trigger: 'axis' },
    grid: { ...GRID },
    xAxis: {
      type: 'category',
      data: dates,
      boundaryGap: false,
      axisTick: { show: false },
      axisLabel: { fontSize: 9, hideOverlap: true },
    },
    yAxis: {
      type: 'value',
      scale: true,
      axisLabel: { fontSize: 9, formatter: (value: number) => `${Number(value).toFixed(1)}` },
      splitLine: SPLIT_LINE,
    },
    series: (series as unknown) as EChartsOption['series'],
  };
}

function amountOption(bars: ChartBar[]): EChartsOption {
  const shown = bars.slice(-60);
  if (shown.length < 5) return emptyOption();
  const amounts = shown.map((bar) => Number(bar.amount.toFixed(2)));
  const average = mean(amounts);
  const mean5 = mean(amounts.slice(-5));
  const series = [
    {
      type: 'bar',
      name: '成交额',
      data: amounts.map((value) => ({
        value,
        itemStyle: { color: value >= average ? 'rgba(22,119,255,0.55)' : 'rgba(22,119,255,0.30)' },
      })),
      barWidth: '64%',
      markLine: {
        silent: true,
        symbol: 'none',
        data: [
          {
            yAxis: Number(average.toFixed(2)),
            lineStyle: { color: MUTED, type: 'dashed' },
            label: { formatter: '60日均额', position: 'insideEndTop', color: MUTED, fontSize: 9 },
          },
          {
            yAxis: Number(mean5.toFixed(2)),
            lineStyle: { color: MARK, type: 'solid' },
            label: { formatter: '5日均额', position: 'insideEndTop', color: MARK, fontSize: 9 },
          },
        ],
      },
    },
  ];
  return {
    animation: false,
    tooltip: { trigger: 'axis' },
    grid: { ...GRID },
    xAxis: {
      type: 'category',
      data: shown.map((bar) => bar.date),
      axisTick: { show: false },
      axisLabel: { fontSize: 9, hideOverlap: true },
    },
    yAxis: {
      type: 'value',
      scale: true,
      axisLabel: { fontSize: 9, formatter: (value: number) => `${Number(value).toFixed(1)}亿` },
      splitLine: SPLIT_LINE,
    },
    series: (series as unknown) as EChartsOption['series'],
  };
}

function macdOption(bars: ChartBar[], real: boolean): EChartsOption {
  const valid = bars.slice(-60).filter(isMacdBar);
  if (valid.length < 2) return emptyOption('MACD 数据不足');
  const dates = valid.map((bar) => bar.date);
  const cross = findLastCross(valid, 60);
  const topMarks: Record<string, unknown>[] = [
    { yAxis: 0, lineStyle: { color: '#bfbfbf', type: 'dashed' }, label: { show: false } },
  ];
  const bottomMarks: Record<string, unknown>[] = [
    { yAxis: 0, lineStyle: { color: '#bfbfbf', type: 'dashed' }, label: { show: false } },
  ];
  if (cross.date) {
    topMarks.push({
      xAxis: cross.date,
      lineStyle: { color: MARK, type: 'dashed' },
      label: { formatter: '最近穿轴', color: MARK, fontSize: 9 },
    });
    bottomMarks.push({
      xAxis: cross.date,
      lineStyle: { color: MARK, type: 'dashed' },
      label: { show: false },
    });
  }

  const series = [
    {
      type: 'line',
      name: 'DIF',
      xAxisIndex: 0,
      yAxisIndex: 0,
      data: valid.map((bar) => Number(bar.dif.toFixed(4))),
      showSymbol: false,
      lineStyle: { width: 1.6, color: BLUE },
      markLine: { silent: true, symbol: 'none', data: topMarks },
    },
    {
      type: 'line',
      name: 'DEA',
      xAxisIndex: 0,
      yAxisIndex: 0,
      data: valid.map((bar) => Number(bar.dea.toFixed(4))),
      showSymbol: false,
      lineStyle: { width: 1.6, color: MARK },
    },
    {
      type: 'bar',
      name: 'MACD',
      xAxisIndex: 1,
      yAxisIndex: 1,
      data: valid.map((bar) => ({
        value: Number(bar.hist.toFixed(4)),
        itemStyle: { color: bar.hist >= 0 ? UP : DOWN },
      })),
      barWidth: '62%',
      markLine: { silent: true, symbol: 'none', data: bottomMarks },
    },
  ];

  return {
    animation: false,
    tooltip: { trigger: 'axis' },
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
    legend: {
      data: ['DIF', 'DEA', 'MACD'],
      top: 0,
      left: 0,
      itemWidth: 10,
      itemHeight: 8,
      textStyle: { fontSize: 10 },
    },
    grid: [
      { left: 48, right: 14, top: 28, height: '40%' },
      { left: 48, right: 14, top: '60%', height: '22%' },
    ],
    xAxis: [
      {
        type: 'category',
        data: dates,
        gridIndex: 0,
        boundaryGap: false,
        axisTick: { show: false },
        axisLabel: { show: false },
      },
      {
        type: 'category',
        data: dates,
        gridIndex: 1,
        boundaryGap: false,
        axisTick: { show: false },
        axisLabel: { fontSize: 9, hideOverlap: true },
      },
    ],
    yAxis: [
      {
        type: 'value',
        gridIndex: 0,
        scale: true,
        axisLabel: { fontSize: 9, formatter: (value: number) => Number(value).toFixed(4) },
        splitLine: SPLIT_LINE,
      },
      {
        type: 'value',
        gridIndex: 1,
        scale: true,
        axisLabel: { show: false },
        splitLine: SPLIT_LINE,
      },
    ],
    dataZoom: real ? [{ type: 'inside', xAxisIndex: [0, 1] }] : undefined,
    series: (series as unknown) as EChartsOption['series'],
  };
}

function factorOption(
  meta: AttackFactorMeta,
  bars: ChartBar[],
  shares: ChartShare[],
  real: boolean,
): EChartsOption {
  const kind = CHART_KINDS[meta.key];
  if (kind === 'shares') return sharesOption(shares);
  if (kind === 'amount') return amountOption(bars);
  if (kind === 'macd') return macdOption(bars, real);
  return klineOption(meta, bars, real);
}

function CaseCard({
  meta,
  favorable,
  option,
  example,
}: {
  meta: AttackFactorMeta;
  favorable: boolean;
  option: EChartsOption;
  example: FactorExample;
}) {
  const z = meta.weight > 0 ? (favorable ? 0.9 : -0.9) : (favorable ? -0.9 : 0.9);
  const contribution = meta.weight * z;
  return (
    <Card
      size="small"
      style={{ height: '100%' }}
      title={
        <Space size={6} wrap>
          <Tag color={favorable ? 'blue' : 'default'}>{favorable ? '有利' : '不利'}</Tag>
          <Text>{favorable ? meta.favorable : meta.unfavorable}</Text>
        </Space>
      }
      extra={
        <Text type="secondary" style={{ fontSize: 11 }}>
          示意 z {z.toFixed(3)} · 贡献 {contribution.toFixed(3)}
        </Text>
      }
    >
      <ThemedECharts option={option} style={{ height: meta.key === 'zero_cross_age' ? 240 : 220 }} notMerge />
      <Space direction="vertical" size={2} style={{ marginTop: 8 }}>
        {example.lines.map((line) => (
          <Text key={line} type="secondary" style={{ fontSize: 12 }}>
            {line}
          </Text>
        ))}
        {example.note ? (
          <Text type="warning" style={{ fontSize: 12 }}>
            {example.note}
          </Text>
        ) : null}
      </Space>
    </Card>
  );
}

function RealFactorCard({
  meta,
  code,
  name,
  bars,
  shares,
  option,
  example,
  loading,
  error,
  sharesLoading,
  sharesError,
  lastDate,
}: {
  meta: AttackFactorMeta;
  code: string;
  name?: string | null;
  bars: ChartBar[];
  shares: ChartShare[];
  option: EChartsOption;
  example: FactorExample;
  loading: boolean;
  error: unknown;
  sharesLoading: boolean;
  sharesError: unknown;
  lastDate?: string | null;
}) {
  const isFlow = meta.key === 'flow_z_60';
  const busy = isFlow ? sharesLoading : loading;
  const failed = isFlow ? sharesError : error;
  const splitWarning = isFlow && shares.some((point) => point.event === 'split');

  return (
    <Card
      size="small"
      title={
        <Space wrap size={6}>
          <Text strong>{code ? `${code} · ${name ?? '—'}` : '真实 ETF'}</Text>
          <Tag color="blue">真实日线</Tag>
          <Tag color={meta.weight > 0 ? 'blue' : 'orange'}>{weightText(meta.weight)}</Tag>
          <Text type="secondary">
            {meta.label} · {meta.window}
          </Text>
        </Space>
      }
      extra={<Text type="secondary">截至 {lastDate ?? '—'}</Text>}
    >
      {!code ? (
        <Alert type="info" showIcon message="请选择一只 ETF" description="选择后，这里会显示该 ETF 在当前因子下的真实图表。" />
      ) : busy ? (
        <div style={{ height: 320, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
          <Spin />
        </div>
      ) : failed ? (
        <Alert
          type="warning"
          showIcon
          message={isFlow ? '该标的暂无份额数据' : '真实数据加载失败'}
          description={
            isFlow
              ? '无法绘制真实份额折线；下面的有利/不利模拟图仍可用于理解方向。'
              : '请稍后重试或换一只 ETF；下面的有利/不利模拟图仍可用于理解方向。'
          }
        />
      ) : isFlow && shares.length === 0 ? (
        <Alert type="warning" showIcon message="该标的暂无份额数据" />
      ) : !isFlow && bars.length === 0 ? (
        <Alert type="warning" showIcon message="该标的暂无 K 线数据" />
      ) : (
        <Space direction="vertical" size={8} style={{ width: '100%' }}>
          <ThemedECharts
            option={option}
            style={{ height: meta.key === 'zero_cross_age' || meta.key === 'r250' ? 340 : 300 }}
            notMerge
          />
          <Space direction="vertical" size={2}>
            {example.lines.map((line) => (
              <Text key={line} type="secondary" style={{ fontSize: 12 }}>
                {line}
              </Text>
            ))}
            {example.note ? (
              <Text type="warning" style={{ fontSize: 12 }}>
                {example.note}
              </Text>
            ) : null}
            {splitWarning ? (
              <Text type="warning" style={{ fontSize: 12 }}>
                该区间含份额折算；原始份额变化不可直接比较，图中已用橙色竖线标出。
              </Text>
            ) : null}
            <Text type="secondary" style={{ fontSize: 12 }}>
              按图表数据估算，正式评分以当日排名为准；真实图使用已落库日线，不追盘中实时。
            </Text>
          </Space>
        </Space>
      )}
    </Card>
  );
}

export default function AttackFactorGallery() {
  const screens = Grid.useBreakpoint();
  const { data: etfs, isLoading: etfsLoading, error: etfsError } = useEtfs();
  const [pickedCode, setPickedCode] = useState<string>();
  const [active, setActive] = useState<AttackFactorKey>('dd60');
  const meta = ATTACK_FACTOR_BY_KEY[active];

  const etfList = useMemo(
    () =>
      [...(etfs ?? [])]
        .filter(
          (etf) =>
            etf.status === 'active' &&
            etf.daily_rows > 0 &&
            etf.fund_type === '指数型-股票' &&
            !HK_NAME_HINTS.some((hint) => etf.name.includes(hint)),
        )
        .sort((a, b) => a.code.localeCompare(b.code)),
    [etfs],
  );
  const etfOptions = useMemo(
    () => etfList.map((etf) => ({ value: etf.code, label: `${etf.code} · ${etf.name}` })),
    [etfList],
  );
  const defaultCode = useMemo(() => {
    if (etfOptions.some((option) => option.value === '510300')) return '510300';
    return etfList.find((etf) => etf.daily_rows >= 260)?.code ?? etfList[0]?.code ?? '';
  }, [etfList, etfOptions]);
  const code = pickedCode && etfOptions.some((option) => option.value === pickedCode) ? pickedCode : defaultCode;
  const selected = useMemo(() => etfList.find((etf) => etf.code === code), [etfList, code]);

  const kline = useKline(meta.key === 'flow_z_60' ? '' : code, 'day', 320);
  const shares = useShares(meta.key === 'flow_z_60' ? code : '', 80);
  const realBars = useMemo(() => toChartBars(kline.data?.bars ?? []), [kline.data]);
  const realShares = useMemo(() => toChartShares(shares.data?.rows ?? []), [shares.data]);
  const realOption = useMemo(
    () => factorOption(meta, realBars, realShares, true),
    [meta, realBars, realShares],
  );
  const realExample = useMemo(
    () => buildExample(meta, realBars, realShares),
    [meta, realBars, realShares],
  );
  const lastDate =
    meta.key === 'flow_z_60'
      ? realShares[realShares.length - 1]?.date ?? null
      : kline.data?.bars.length
        ? kline.data.bars[kline.data.bars.length - 1].date
        : null;

  const favorableData = useMemo(() => buildCase(meta, true), [meta]);
  const unfavorableData = useMemo(() => buildCase(meta, false), [meta]);
  const favorableOption = useMemo(
    () => factorOption(meta, favorableData.bars, favorableData.shares, false),
    [meta, favorableData],
  );
  const unfavorableOption = useMemo(
    () => factorOption(meta, unfavorableData.bars, unfavorableData.shares, false),
    [meta, unfavorableData],
  );
  const favorableExample = useMemo(
    () => buildExample(meta, favorableData.bars, favorableData.shares),
    [meta, favorableData],
  );
  const unfavorableExample = useMemo(
    () => buildExample(meta, unfavorableData.bars, unfavorableData.shares),
    [meta, unfavorableData],
  );

  const factorOptions = ATTACK_FACTORS.map((factor) => ({ label: factor.label, value: factor.key }));
  const mockSpan = meta.key === 'r250' ? 24 : 12;

  return (
    <Space direction="vertical" size={12} style={{ width: '100%' }}>
      <Card size="small">
        <Space direction="vertical" size={6} style={{ width: '100%' }}>
          <Space wrap size={8}>
            <Text strong>选择 ETF</Text>
            <Text type="secondary">A 股指数型股票 ETF · 先看真实标的，再看典型形态</Text>
          </Space>
          <Select
            showSearch
            value={code || undefined}
            onChange={(value) => setPickedCode(value)}
            options={etfOptions}
            optionFilterProp="label"
            placeholder="搜索代码或名称"
            loading={etfsLoading}
            disabled={!etfOptions.length}
            style={{ width: '100%' }}
          />
          {etfsError ? (
            <Text type="warning" style={{ fontSize: 12 }}>
              ETF 清单加载失败：{String(etfsError)}
            </Text>
          ) : selected ? (
            <Text type="secondary" style={{ fontSize: 12 }}>
              {selected.fund_type ?? '—'} · 日线 {selected.daily_rows} 根 · 份额 {selected.shares_rows} 行
            </Text>
          ) : null}
        </Space>
      </Card>

      <Alert
        type="info"
        showIcon
        message="真实 ETF 图 + 模拟典型形态"
        description="真实图来自数据库最新日线；有利/不利图是模拟路径，只解释因子方向。价格因子看 K 线，份额看折线，成交额看柱状图，MACD 看 DIF/DEA 与量柱。"
      />

      {screens.lg ? (
        <Segmented
          block
          options={factorOptions}
          value={active}
          onChange={(value) => setActive(value as AttackFactorKey)}
        />
      ) : (
        <Select<AttackFactorKey>
          value={active}
          onChange={setActive}
          options={factorOptions}
          style={{ width: '100%' }}
        />
      )}

      <RealFactorCard
        meta={meta}
        code={code}
        name={selected?.name}
        bars={realBars}
        shares={realShares}
        option={realOption}
        example={realExample}
        loading={kline.isLoading}
        error={kline.error}
        sharesLoading={shares.isLoading}
        sharesError={shares.error}
        lastDate={lastDate}
      />

      <Space direction="vertical" size={4} style={{ width: '100%' }}>
        <Text strong>典型形态（模拟路径）</Text>
        <Text type="secondary" style={{ fontSize: 12 }}>
          下面两张图只改变因子的关键输入，帮助理解“有利 / 不利”长什么样；不是真实行情。
        </Text>
      </Space>

      <Row gutter={[12, 12]}>
        <Col xs={24} md={mockSpan}>
          <CaseCard meta={meta} favorable option={favorableOption} example={favorableExample} />
        </Col>
        <Col xs={24} md={mockSpan}>
          <CaseCard meta={meta} favorable={false} option={unfavorableOption} example={unfavorableExample} />
        </Col>
      </Row>

      <Row gutter={[16, 12]} style={{ marginTop: 4 }}>
        <Col xs={24} lg={12}>
          <Text strong>为什么这样设计</Text>
          <Paragraph style={{ margin: '4px 0 12px' }}>{meta.why}</Paragraph>
          <Text strong>怎么读</Text>
          <Space direction="vertical" size={4} style={{ marginTop: 4 }}>
            {meta.read.map((item) => (
              <Text key={item}>· {item}</Text>
            ))}
          </Space>
        </Col>
        <Col xs={24} lg={12}>
          <Text strong>容易误解的地方</Text>
          <Space direction="vertical" size={4} style={{ marginTop: 4 }}>
            {meta.caveat.map((item) => (
              <Text key={item}>· {item}</Text>
            ))}
          </Space>
          <Text strong style={{ display: 'block', marginTop: 12 }}>
            和其他因子的关系
          </Text>
          <Paragraph style={{ margin: '4px 0 0' }}>{meta.relation}</Paragraph>
        </Col>
      </Row>
    </Space>
  );
}
