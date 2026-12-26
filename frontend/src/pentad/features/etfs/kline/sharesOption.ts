import type { EChartsOption } from 'echarts';
import type { SharesPoint } from '@pentad/api/types';

const LINE_COLOR = '#1677ff';
const SPLIT_COLOR = '#fa8c16';

export function buildSharesOption(points: SharesPoint[]): EChartsOption | null {
  if (points.length < 2) return null;
  const splits = points.filter((point) => point.event === 'split');

  return {
    animation: false,
    tooltip: {
      trigger: 'axis',
      formatter: (params: unknown) => {
        const item = (params as Array<{ dataIndex: number }>)[0];
        const point = item ? points[item.dataIndex] : undefined;
        if (!point) return '';
        const lines = [
          `<div style="font-weight:600;margin-bottom:2px">${point.date}</div>`,
          `份额：${Number(point.shares_yi).toFixed(2)} 亿份`,
        ];
        if (point.event === 'split') {
          lines.push(
            `<span style="color:${SPLIT_COLOR}">份额折算 ×${Number(point.ratio ?? 0).toFixed(2)}（口径变化，不是申购）</span>`,
          );
        }
        return lines.join('<br/>');
      },
    },
    grid: { left: 64, right: 24, top: 24, bottom: 48 },
    xAxis: {
      type: 'category',
      data: points.map((p) => p.date),
      boundaryGap: false,
      axisLabel: { color: '#8c8c8c' },
    },
    yAxis: {
      scale: true,
      axisLabel: { formatter: '{value} 亿' },
      splitLine: { lineStyle: { color: '#f0f0f0' } },
    },
    dataZoom: [{ type: 'inside' }, { type: 'slider', bottom: 8, height: 18 }],
    series: [
      {
        name: '份额',
        type: 'line',
        data: points.map((p) => p.shares_yi),
        showSymbol: false,
        lineStyle: { width: 1.5, color: LINE_COLOR },
        areaStyle: { color: 'rgba(22,119,255,0.08)' },
        markLine: {
          silent: true,
          symbol: 'none',
          lineStyle: { color: SPLIT_COLOR, type: 'dashed', width: 1.2 },
          data: splits.map((point) => ({
            xAxis: point.date,
            label: {
              formatter: `折算×${Number(point.ratio ?? 0).toFixed(2)}`,
              position: 'insideEndTop',
              color: SPLIT_COLOR,
              fontSize: 10,
            },
          })),
        },
      },
    ],
  };
}
