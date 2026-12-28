import type { EChartsOption } from 'echarts';
import type { KlineBar } from '@pentad/api/types';

const UP_COLOR = '#f5222d';
const DOWN_COLOR = '#52c41a';
const DIF_COLOR = '#1677ff';
const DEA_COLOR = '#fa8c16';
const AMOUNT_COLOR = '#722ed1';
const MUTED_COLOR = '#8c8c8c';
const SELL_COLOR = '#1677ff';
const SHARE_UP_COLOR = '#1677ff';
const SHARE_DOWN_COLOR = '#91a7c9';

function fmtPrice(value: number | null | undefined): string {
  return value == null ? '—' : value.toFixed(3);
}

function fmtValue(value: number | null | undefined, digits: number): string {
  return value == null ? '—' : value.toFixed(digits);
}

function tooltipRow(label: string, value: string, color = 'var(--pentad-text)'): string {
  return (
    `<div style="display:flex;justify-content:space-between;gap:20px;line-height:20px">` +
    `<span style="color:var(--pentad-muted)">${label}</span><span style="color:${color}">${value}</span></div>`
  );
}

interface RangeMark {
  date: string;
  label: string;
  color: string;
  position: 'insideStartTop' | 'insideEndTop' | 'insideEndBottom';
  dashed?: boolean;
}

/** 竖线标记: 换仓灰虚线 / 买入红实线 / 卖出蓝实线; 标签自带日期, 悬停不依赖图例。 */
function markItem(mark: RangeMark): Record<string, unknown> {
  return {
    xAxis: mark.date,
    lineStyle: { color: mark.color, type: mark.dashed ? 'dashed' : 'solid', width: 1.2 },
    label: {
      formatter: `${mark.label} ${mark.date.slice(5)}`,
      position: mark.position,
      color: mark.color,
      fontSize: 10,
    },
  };
}

function rangeMarks(
  nodeDate?: string | null,
  entryDate?: string | null,
  exitDate?: string | null,
): Record<string, unknown>[] {
  const marks: RangeMark[] = [];
  if (nodeDate) marks.push({ date: nodeDate, label: '换仓', color: MUTED_COLOR, position: 'insideEndTop', dashed: true });
  if (entryDate) marks.push({ date: entryDate, label: '买入', color: UP_COLOR, position: 'insideStartTop' });
  if (exitDate) marks.push({ date: exitDate, label: '卖出', color: SELL_COLOR, position: 'insideEndBottom' });
  return marks.map(markItem);
}

/** 蜡烛图 + 成交量 + MACD 三联图; 不足 2 根返回 null 由组件降级展示。 */
export function buildCandleOption(
  bars: KlineBar[],
  nodeDate?: string | null,
  entryDate?: string | null,
  exitDate?: string | null,
): EChartsOption | null {
  const valid = bars.filter((b) => b.open != null && b.close != null && b.high != null && b.low != null);
  if (valid.length < 2) return null;

  const dates = valid.map((b) => b.date);
  const candles = valid.map((b) => [b.open, b.close, b.low, b.high]);
  const volumes = valid.map((b) => b.volume ?? 0);
  const amounts = valid.map((b) => b.amount_yi ?? null);
  const dif = valid.map((b) => b.dif);
  const dea = valid.map((b) => b.dea);
  const hist = valid.map((b) => b.hist);
  const pct = valid.map((bar, i) => {
    const prev = i > 0 ? valid[i - 1].close : null;
    return prev != null && prev !== 0 && bar.close != null ? bar.close / prev - 1 : null;
  });
  // 一级市场净申赎: T 份额 − T-1 份额; 折算日先按 ratio 还原 T-1 口径再相减, 避免把折算当成申购。
  const shareDeltas = valid.map((bar, i) => {
    if (i === 0 || bar.shares_yi == null) return null;
    const prev = valid[i - 1];
    if (prev.shares_yi == null) return null;
    const base = bar.share_event === 'split' ? prev.shares_yi * Number(bar.share_ratio ?? 1) : prev.shares_yi;
    return bar.shares_yi - base;
  });

  return {
    animation: false,
    // confine: 嵌套在表格滚动容器里时, 溢出容器的 tooltip 会被裁剪。
    tooltip: {
      trigger: 'axis',
      confine: true,
      axisPointer: { type: 'cross' },
      formatter: (params: unknown) => {
        const idx = (params as Array<{ dataIndex: number }>)[0]?.dataIndex;
        const bar = idx == null ? undefined : valid[idx];
        if (!bar || idx == null) return '';
        const chg = pct[idx];
        const chgColor = chg == null ? 'var(--pentad-muted)' : chg >= 0 ? 'var(--pentad-up)' : 'var(--pentad-down)';
        return [
          `<div style="font-weight:600;margin-bottom:4px">${bar.date}</div>`,
          tooltipRow('涨跌幅', chg == null ? '—' : `${chg >= 0 ? '+' : ''}${(chg * 100).toFixed(2)}%`, chgColor),
          tooltipRow('开盘', fmtPrice(bar.open)),
          tooltipRow('收盘', fmtPrice(bar.close)),
          tooltipRow('最高', fmtPrice(bar.high)),
          tooltipRow('最低', fmtPrice(bar.low)),
          tooltipRow('成交量', bar.volume == null ? '—' : `${bar.volume.toLocaleString()} 手`),
          tooltipRow('成交额', bar.amount_yi == null ? '—' : `${bar.amount_yi.toFixed(2)} 亿`),
          tooltipRow('未复权收盘', fmtPrice(bar.raw_close)),
          tooltipRow('份额', bar.shares_yi == null ? '—' : `${bar.shares_yi.toFixed(2)} 亿份`),
          tooltipRow(
            '净申赎',
            shareDeltas[idx] == null
              ? '—'
              : `${shareDeltas[idx]! >= 0 ? '+' : ''}${shareDeltas[idx]!.toFixed(2)} 亿份` +
                  (bar.share_event === 'split' ? `（折算×${Number(bar.share_ratio ?? 0).toFixed(2)}已还原）` : ''),
            SHARE_UP_COLOR,
          ),
          tooltipRow('AUM', bar.aum_yi == null ? '—' : `${bar.aum_yi.toFixed(2)} 亿`),
          tooltipRow('DIF', fmtValue(bar.dif, 4)),
          tooltipRow('DEA', fmtValue(bar.dea, 4)),
          tooltipRow('MACD', fmtValue(bar.hist, 4)),
        ].join('');
      },
    },
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
    legend: {
      top: 0,
      left: 64,
      itemWidth: 12,
      itemHeight: 8,
      textStyle: { fontSize: 11, color: '#8c8c8c' },
      data: ['成交额', 'DIF', 'DEA', 'MACD'],
    },
    grid: [
      { left: 64, right: 24, top: 28, height: '34%' },
      { left: 64, right: 24, top: '44%', height: '10%' },
      { left: 64, right: 24, top: '56.5%', height: '15%' },
      { left: 64, right: 24, top: '74%', height: '15%' },
    ],
    xAxis: [
      {
        type: 'category',
        data: dates,
        gridIndex: 0,
        boundaryGap: false,
        axisLabel: { show: false },
        axisLine: { lineStyle: { color: '#d9d9d9' } },
      },
      {
        type: 'category',
        data: dates,
        gridIndex: 1,
        boundaryGap: false,
        axisLabel: { show: false },
        axisLine: { lineStyle: { color: '#d9d9d9' } },
      },
      {
        type: 'category',
        data: dates,
        gridIndex: 2,
        boundaryGap: false,
        axisLabel: { show: false },
        axisLine: { lineStyle: { color: '#d9d9d9' } },
      },
      {
        type: 'category',
        data: dates,
        gridIndex: 3,
        boundaryGap: false,
        axisLabel: { color: '#8c8c8c', fontSize: 10 },
        axisLine: { lineStyle: { color: '#d9d9d9' } },
      },
    ],
    yAxis: [
      { scale: true, gridIndex: 0, splitLine: { lineStyle: { color: '#f0f0f0' } } },
      { gridIndex: 1, axisLabel: { show: false }, splitLine: { show: false } },
      {
        gridIndex: 1,
        position: 'right',
        scale: true,
        splitNumber: 2,
        axisLabel: { fontSize: 9, color: '#8c8c8c', formatter: '{value} 亿' },
        splitLine: { show: false },
      },
      {
        gridIndex: 2,
        scale: true,
        axisLabel: { fontSize: 10, color: '#8c8c8c' },
        splitLine: { lineStyle: { color: '#f5f5f5' } },
      },
      {
        gridIndex: 3,
        scale: true,
        splitNumber: 2,
        axisLabel: { fontSize: 9, color: '#8c8c8c', formatter: '{value}亿' },
        splitLine: { show: false },
      },
    ],
    dataZoom: [
      { type: 'inside', xAxisIndex: [0, 1, 2, 3], start: 0, end: 100 },
      { type: 'slider', xAxisIndex: [0, 1, 2, 3], bottom: 6, height: 18 },
    ],
    series: [
      {
        name: 'K线',
        type: 'candlestick',
        data: candles,
        itemStyle: {
          color: UP_COLOR,
          color0: DOWN_COLOR,
          borderColor: UP_COLOR,
          borderColor0: DOWN_COLOR,
        },
        // 换仓节点/买卖点竖线: 始终定义为对象, 无标记时空数组即清除(merge 模式防残留)。
        markLine: {
          silent: true,
          symbol: 'none',
          label: { show: true },
          data: rangeMarks(nodeDate, entryDate, exitDate),
        },
      },
      {
        name: '成交量',
        type: 'bar',
        xAxisIndex: 1,
        yAxisIndex: 1,
        data: volumes,
        itemStyle: {
          color: (params) => {
            const bar = valid[params.dataIndex];
            return (bar.close ?? 0) >= (bar.open ?? 0) ? UP_COLOR : DOWN_COLOR;
          },
        },
      },
      {
        name: '成交额',
        type: 'line',
        xAxisIndex: 1,
        yAxisIndex: 2,
        data: amounts,
        symbol: 'none',
        lineStyle: { width: 1.2, color: AMOUNT_COLOR },
      },
      {
        name: 'MACD',
        type: 'bar',
        xAxisIndex: 2,
        yAxisIndex: 3,
        data: hist,
        itemStyle: {
          color: (params) => ((params.value as number | null) ?? 0) >= 0 ? UP_COLOR : DOWN_COLOR,
        },
        markLine: {
          silent: true,
          symbol: 'none',
          label: { show: false },
          lineStyle: { color: '#bfbfbf', type: 'dashed', width: 1 },
          data: [{ yAxis: 0 }],
        },
      },
      {
        name: 'DIF',
        type: 'line',
        xAxisIndex: 2,
        yAxisIndex: 3,
        data: dif,
        symbol: 'none',
        lineStyle: { width: 1.2, color: DIF_COLOR },
      },
      {
        name: 'DEA',
        type: 'line',
        xAxisIndex: 2,
        yAxisIndex: 3,
        data: dea,
        symbol: 'none',
        lineStyle: { width: 1.2, color: DEA_COLOR },
      },
      {
        name: '净申赎',
        type: 'bar',
        xAxisIndex: 3,
        yAxisIndex: 4,
        data: shareDeltas,
        itemStyle: {
          color: (params) => ((params.value as number | null) ?? 0) >= 0 ? SHARE_UP_COLOR : SHARE_DOWN_COLOR,
        },
        markLine: {
          silent: true,
          symbol: 'none',
          label: { show: false },
          lineStyle: { color: '#bfbfbf', type: 'solid', width: 1 },
          data: [{ yAxis: 0 }],
        },
      },
    ],
  };
}
