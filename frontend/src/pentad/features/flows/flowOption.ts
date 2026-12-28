import type { EChartsOption } from 'echarts';
import type { FlowDailyRow } from '@pentad/api/types';

export const FLOW_IN_COLOR = '#1677ff';
export const FLOW_OUT_COLOR = '#91a7c9';
export const FLOW_CUM_COLOR = '#faad14';

export interface FlowDayPoint {
  date: string;
  total: number;
  cum20: number | null;
}

/** 按日宽基净申赎序列，附 20 日滚动累计。 */
export function pivotDaily(rows: FlowDailyRow[]): FlowDayPoint[] {
  const points: FlowDayPoint[] = rows
    .map((r) => ({ date: r.date, total: r.amt_yi, cum20: null as number | null }))
    .sort((a, b) => a.date.localeCompare(b.date));
  let acc = 0;
  const window: number[] = [];
  for (const point of points) {
    window.push(point.total);
    acc += point.total;
    if (window.length > 20) acc -= window.shift() ?? 0;
    point.cum20 = window.length >= 5 ? acc : null;
  }
  return points;
}

export function buildFlowOption(points: FlowDayPoint[]): EChartsOption | null {
  if (points.length < 2) return null;
  const zoomStart = Math.max(0, ((points.length - 160) / points.length) * 100);
  const sign = (v: number) => `${v >= 0 ? '+' : ''}${v.toFixed(0)}`;
  return {
    animation: false,
    tooltip: {
      trigger: 'axis',
      confine: true,
      formatter: (params: unknown) => {
        const idx = (params as Array<{ dataIndex: number }>)[0]?.dataIndex;
        const point = idx == null ? undefined : points[idx];
        if (!point) return '';
        const lines = [
          `<div style="font-weight:600;margin-bottom:4px">${point.date}</div>`,
          `<div>宽基净申赎 <b style="color:${point.total >= 0 ? FLOW_IN_COLOR : FLOW_OUT_COLOR}">${sign(point.total)} 亿</b></div>`,
          point.cum20 == null ? '' : `<div style="color:${FLOW_CUM_COLOR}">20日累计 ${sign(point.cum20)} 亿</div>`,
        ].filter(Boolean);
        return lines.join('');
      },
    },
    legend: {
      data: ['当日净申赎', '20日累计'],
      top: 0,
      left: 64,
      textStyle: { color: '#8c8c8c', fontSize: 11 },
      itemWidth: 14,
      itemHeight: 8,
    },
    grid: { left: 72, right: 24, top: 28, bottom: 48 },
    xAxis: {
      type: 'category',
      data: points.map((p) => p.date),
      axisLabel: { color: '#8c8c8c' },
    },
    yAxis: {
      scale: true,
      axisLabel: { formatter: '{value} 亿', color: '#8c8c8c' },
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
        data: points.map((p) => ({
          value: Number(p.total.toFixed(1)),
          itemStyle: { color: p.total >= 0 ? FLOW_IN_COLOR : FLOW_OUT_COLOR },
        })),
        markLine: {
          silent: true,
          symbol: 'none',
          label: { show: false },
          lineStyle: { color: 'rgba(128,128,128,0.5)', width: 1 },
          data: [{ yAxis: 0 }],
        },
      },
      {
        name: '20日累计',
        type: 'line',
        data: points.map((p) => (p.cum20 == null ? null : Number(p.cum20.toFixed(1)))),
        showSymbol: false,
        lineStyle: { width: 1.6, color: FLOW_CUM_COLOR },
      },
    ],
  };
}
