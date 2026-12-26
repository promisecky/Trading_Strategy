import { Empty, Grid } from 'antd';
import type { EChartsOption } from 'echarts';
import { useMemo } from 'react';
import type { MacroHistoryPoint } from '@pentad/api/types';
import ThemedECharts from '@pentad/shared/charts/ThemedECharts';
import { MACRO_REGIMES } from '@pentad/features/macro/regime';

const HS300_COLOR = '#722ed1';
const MA250_COLOR = '#ad6800';
const BREADTH_COLOR = '#13c2c2';
const UP_RATIO_COLOR = '#1677ff';
const VOL20_COLOR = '#faad14';
const THEME_GROWTH_COLOR = '#eb2f96';
const SPLIT_COLOR = '#2f54eb';
const MUTED = '#8c8c8c';

function pct(value: number | null | undefined, digits = 2): string {
  if (value == null || !Number.isFinite(value)) return '—';
  return `${(value * 100).toFixed(digits)}%`;
}

function signedPct(value: number | null | undefined, digits = 2): string {
  if (value == null || !Number.isFinite(value)) return '—';
  return `${value > 0 ? '+' : ''}${(value * 100).toFixed(digits)}%`;
}

function price(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return '—';
  return value.toFixed(2);
}

function count(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return '—';
  return `${value} 只`;
}

function ratio(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return '—';
  return `${value.toFixed(2)}×`;
}

/** 宏观事实日线走势：价格/广度/波动率/主题份额增长/20日拆分ETF，多面板共享时间轴。 */
export default function MacroHistoryChart({ rows }: { rows: MacroHistoryPoint[] }) {
  const screens = Grid.useBreakpoint();
  const isMobile = !screens.md;

  const option = useMemo<EChartsOption | null>(() => {
    if (!rows.length) return null;
    const dates = rows.map((row) => row.date);
    const byDate = new Map(rows.map((row) => [row.date, row]));
    const close = rows.map((row) => row.close);
    const ma250 = rows.map((row) => row.ma250);
    const breadth = rows.map((row) =>
      row.breadth60 == null ? null : Number((row.breadth60 * 100).toFixed(3)),
    );
    const upRatioMa10 = rows.map((row) =>
      row.up_ratio_ma10 == null ? null : Number((row.up_ratio_ma10 * 100).toFixed(3)),
    );
    const vol20 = rows.map((row) =>
      row.hs300_vol20 == null ? null : Number((row.hs300_vol20 * 100).toFixed(3)),
    );
    const growth = rows.map((row) =>
      row.theme_share_growth20 == null
        ? null
        : Number((row.theme_share_growth20 * 100).toFixed(3)),
    );
    const splitEtf20d = rows.map((row) => row.split_etf_count_20d ?? null);
    const thresholdPct = Number(((rows.find((row) => row.threshold != null)?.threshold ?? 0.3) * 100).toFixed(2));
    const left = isMobile ? 50 : 64;
    const right = isMobile ? 38 : 52;
    const labelSize = isMobile ? 9 : 10;
    const titleStyle = { fontSize: 11, fontWeight: 'normal' as const, color: MUTED };

    return {
      animation: false,
      legend: {
        top: 0,
        type: 'scroll',
        itemGap: isMobile ? 6 : 10,
        textStyle: { fontSize: labelSize, color: MUTED },
        data: ['沪深300', 'MA250', 'breadth60', '10日均上涨', 'HS300 Vol20', '主题份额增长20日', '20日拆分ETF'],
      },
      tooltip: {
        trigger: 'axis',
        confine: true,
        axisPointer: { type: 'cross' },
        formatter: (params: unknown) => {
          const list = Array.isArray(params) ? (params as Array<{ axisValue?: string }>) : [];
          const row = list[0]?.axisValue ? byDate.get(String(list[0].axisValue)) : undefined;
          if (!row) return '';
          const regime = row.regime ? MACRO_REGIMES[row.regime]?.label ?? row.regime : '—';
          return (
            `<div style="min-width:190px;font-size:12px;line-height:1.7">` +
            `<div style="font-weight:600;margin-bottom:4px">${row.date} · ${regime}</div>` +
            `<div><span style="opacity:.65">沪深300</span> ${price(row.close)}</div>` +
            `<div><span style="opacity:.65">MA250</span> ${price(row.ma250)}</div>` +
            `<div><span style="opacity:.65">breadth60</span> ${pct(row.breadth60)} / 阈值 ${pct(row.threshold, 0)}</div>` +
            `<div><span style="opacity:.65">HS300 Vol20</span> ${pct(row.hs300_vol20)}</div>` +
            `<div><span style="opacity:.65">主题份额增长20日</span> ${signedPct(row.theme_share_growth20)}</div>` +
            `<div><span style="opacity:.65">10日均上涨 / 当日上涨 / 中位涨跌</span> ${pct(row.up_ratio_ma10, 1)} / ${pct(row.ret1_up_ratio, 1)} / ${signedPct(row.median_ret1)}</div>` +
            `<div><span style="opacity:.65">20日拆分ETF</span> ${count(row.split_etf_count_20d)}（事件 ${
              row.split_event_count_20d == null ? '—' : `${row.split_event_count_20d} 次`
            }，当日 ${count(row.split_etf_count)}，最大比例 ${ratio(row.split_ratio_max_20d)}）</div>` +
            `</div>`
          );
        },
      },
      title: [
        { text: '沪深300 / MA250', top: 24, left: isMobile ? 4 : 8, textStyle: titleStyle },
        { text: 'breadth60 / 10日均上涨（threshold 虚线）', top: 162, left: isMobile ? 4 : 8, textStyle: titleStyle },
        { text: 'HS300 Vol20（20% / 35% 参考线）', top: 260, left: isMobile ? 4 : 8, textStyle: titleStyle },
        { text: '主题份额增长20日（原始事实）', top: 358, left: isMobile ? 4 : 8, textStyle: titleStyle },
        { text: '20日拆分ETF（滚动20交易日，只）', top: 474, left: isMobile ? 4 : 8, textStyle: titleStyle },
      ],
      grid: [
        { left, right, top: 46, height: 110 },
        { left, right, top: 184, height: 68 },
        { left, right, top: 282, height: 68 },
        { left, right, top: 380, height: 86 },
        { left, right, top: 496, height: 72 },
      ],
      axisPointer: { link: [{ xAxisIndex: 'all' }] },
      xAxis: [0, 1, 2, 3, 4].map((gridIndex) => ({
        type: 'category' as const,
        gridIndex,
        boundaryGap: false,
        data: dates,
        axisLabel: {
          show: gridIndex === 4,
          fontSize: labelSize,
          color: MUTED,
          hideOverlap: true,
        },
        axisTick: { show: gridIndex === 4 },
        axisLine: { lineStyle: { color: '#d9d9d9' } },
      })),
      yAxis: [
        {
          type: 'value',
          gridIndex: 0,
          scale: true,
          splitNumber: 3,
          axisLabel: { fontSize: labelSize, color: MUTED },
          splitLine: { lineStyle: { color: '#f0f0f0' } },
        },
        {
          type: 'value',
          gridIndex: 1,
          min: 0,
          max: 100,
          splitNumber: 2,
          axisLabel: { formatter: '{value}%', fontSize: labelSize, color: BREADTH_COLOR },
          splitLine: { lineStyle: { color: '#f0f0f0' } },
        },
        {
          type: 'value',
          gridIndex: 2,
          min: 0,
          splitNumber: 3,
          axisLabel: { formatter: '{value}%', fontSize: labelSize, color: VOL20_COLOR },
          splitLine: { lineStyle: { color: '#f0f0f0' } },
        },
        {
          type: 'value',
          gridIndex: 3,
          scale: true,
          splitNumber: 2,
          axisLabel: { formatter: '{value}%', fontSize: labelSize, color: THEME_GROWTH_COLOR },
          splitLine: { lineStyle: { color: '#f0f0f0' } },
        },
        {
          type: 'value',
          gridIndex: 4,
          min: 0,
          minInterval: 1,
          splitNumber: 3,
          axisLabel: { fontSize: labelSize, color: SPLIT_COLOR },
          splitLine: { lineStyle: { color: '#f0f0f0' } },
        },
      ],
      dataZoom: [
        { type: 'inside', xAxisIndex: [0, 1, 2, 3, 4] },
        { type: 'slider', xAxisIndex: [0, 1, 2, 3, 4], bottom: 6, height: 16, showDetail: false },
      ],
      series: [
        {
          name: '沪深300',
          type: 'line',
          xAxisIndex: 0,
          yAxisIndex: 0,
          showSymbol: false,
          data: close,
          lineStyle: { width: 1.6, color: HS300_COLOR },
          itemStyle: { color: HS300_COLOR },
        },
        {
          name: 'MA250',
          type: 'line',
          xAxisIndex: 0,
          yAxisIndex: 0,
          showSymbol: false,
          data: ma250,
          lineStyle: { width: 1.2, color: MA250_COLOR },
          itemStyle: { color: MA250_COLOR },
        },
        {
          name: 'breadth60',
          type: 'line',
          xAxisIndex: 1,
          yAxisIndex: 1,
          showSymbol: false,
          data: breadth,
          lineStyle: { width: 1.6, color: BREADTH_COLOR },
          itemStyle: { color: BREADTH_COLOR },
          markLine: {
            silent: true,
            symbol: 'none',
            lineStyle: { color: BREADTH_COLOR, type: 'dashed', width: 1, opacity: 0.7 },
            label: { formatter: `${thresholdPct}%`, position: 'insideEndTop', fontSize: labelSize, color: BREADTH_COLOR },
            data: [{ yAxis: thresholdPct }],
          },
        },
        {
          name: '10日均上涨',
          type: 'line',
          xAxisIndex: 1,
          yAxisIndex: 1,
          showSymbol: false,
          data: upRatioMa10,
          lineStyle: { width: 1.4, color: UP_RATIO_COLOR },
          itemStyle: { color: UP_RATIO_COLOR },
        },
        {
          name: 'HS300 Vol20',
          type: 'line',
          xAxisIndex: 2,
          yAxisIndex: 2,
          showSymbol: false,
          data: vol20,
          lineStyle: { width: 1.6, color: VOL20_COLOR },
          itemStyle: { color: VOL20_COLOR },
          markLine: {
            silent: true,
            symbol: 'none',
            lineStyle: { color: VOL20_COLOR, type: 'dashed', width: 1, opacity: 0.7 },
            label: { position: 'insideEndTop', fontSize: labelSize, color: VOL20_COLOR },
            data: [{ yAxis: 20, label: { formatter: '20%' } }, { yAxis: 35, label: { formatter: '35%' } }],
          },
        },
        {
          name: '主题份额增长20日',
          type: 'line',
          xAxisIndex: 3,
          yAxisIndex: 3,
          showSymbol: false,
          data: growth,
          lineStyle: { width: 1.6, color: THEME_GROWTH_COLOR },
          itemStyle: { color: THEME_GROWTH_COLOR },
          markLine: {
            silent: true,
            symbol: 'none',
            lineStyle: { color: MUTED, type: 'dashed', width: 1, opacity: 0.5 },
            label: { show: false },
            data: [{ yAxis: 0 }],
          },
        },
        {
          name: '20日拆分ETF',
          type: 'line',
          xAxisIndex: 4,
          yAxisIndex: 4,
          showSymbol: false,
          data: splitEtf20d,
          lineStyle: { width: 1.6, color: SPLIT_COLOR },
          itemStyle: { color: SPLIT_COLOR },
          areaStyle: { color: 'rgba(47,84,235,0.08)' },
        },
      ],
    };
  }, [isMobile, rows]);

  if (!option) {
    return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="该区间没有可绘制的宏观事实" />;
  }
  return <ThemedECharts option={option} style={{ height: 660 }} notMerge />;
}
