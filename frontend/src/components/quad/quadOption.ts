import type { QuadSeries, QuadTrade } from '../../api/types'

const AXIS = { color: '#9ca3af', fontSize: 10 }
const SPLIT = { lineStyle: { color: '#1f2937' } }
export const TOOLTIP = {
  backgroundColor: 'rgba(17,24,39,0.95)',
  borderColor: '#374151',
  textStyle: { color: '#e5e7eb', fontSize: 11 },
}

const pct = (v: number | null | undefined, d = 1) => (v == null ? '-' : `${v >= 0 ? '+' : ''}${(v * 100).toFixed(d)}%`)

export interface KlineCfg {
  kind: 'valuation' | 'trend'
  fast: number
  slow: number | null
  buyPct?: number
  sellPct?: number
  breakConfirm?: number
  confirmDays?: number
}

/** K线主图 + 副图(估值型=PB 分位, 趋势型=MA200 斜率) 的 ECharts option(纯函数)。 */
export function quadKlineOption(series: QuadSeries, trades: QuadTrade[], cfg: KlineCfg) {
  const dates = series.dates
  const byDate = new Map(dates.map((d, i) => [d, i]))
  const candles = dates.map((_, i) => [series.open[i], series.close[i], series.low[i], series.high[i]])

  // 买卖标记配色: 青=买、品红=卖, 与 K 线红绿/均线橙紫全部错开
  const BUY = '#22d3ee'
  const SELL = '#f472b6'
  const marks = trades.flatMap(t => {
    const out: Record<string, unknown>[] = []
    const bi = byDate.get(t.entry_date)
    if (bi !== undefined) {
      out.push({
        coord: [t.entry_date, (series.low[bi] ?? series.close[bi] ?? 0) * 0.985],
        symbol: 'circle', symbolSize: 11,
        itemStyle: { color: BUY, borderColor: '#ecfeff', borderWidth: 2, shadowBlur: 6, shadowColor: 'rgba(34,211,238,0.8)' },
        label: {
          show: true, formatter: '买', position: 'bottom', distance: 5,
          backgroundColor: '#0e7490', color: '#fff', fontSize: 10, fontWeight: 'bold',
          padding: [2, 4], borderRadius: 3,
        },
      })
    }
    if (t.exit_date) {
      const si = byDate.get(t.exit_date)
      if (si !== undefined) {
        out.push({
          coord: [t.exit_date, (series.high[si] ?? series.close[si] ?? 0) * 1.015],
          symbol: 'circle', symbolSize: 11,
          itemStyle: { color: SELL, borderColor: '#fdf2f8', borderWidth: 2, shadowBlur: 6, shadowColor: 'rgba(244,114,182,0.8)' },
          label: {
            show: true, position: 'top', distance: 5,
            formatter: t.ret != null ? `卖 ${t.ret >= 0 ? '+' : ''}${(t.ret * 100).toFixed(1)}%` : '卖',
            backgroundColor: '#9d174d', color: '#fff', fontSize: 10, fontWeight: 'bold',
            padding: [2, 4], borderRadius: 3,
          },
        })
      }
    }
    return out
  })

  const areas = trades
    .filter(t => t.exit_date)
    .map(t => [{ xAxis: t.entry_date, itemStyle: { color: 'rgba(34,211,238,0.05)' } }, { xAxis: t.exit_date! }])

  const tooltipFmt = (params: unknown) => {
    const list = (Array.isArray(params) ? params : [params]) as { dataIndex?: number }[]
    const i = list[0]?.dataIndex
    if (i == null) return ''
    const d = dates[i]
    let html = `<b>${d}</b><br/>开 ${series.open[i]} · 收 <b>${series.close[i]}</b> · 高 ${series.high[i]} · 低 ${series.low[i]}`
    if (series.raw_close[i] != null) html += `<br/><span style="color:#6b7280">不复权收盘 ${series.raw_close[i]}</span>`
    if (series.ma_fast[i] != null) html += `<br/><span style="color:#f59e0b">MA${cfg.fast} ${series.ma_fast[i]}</span>`
    if (cfg.slow != null && series.ma_slow[i] != null) html += ` <span style="color:#a78bfa">MA${cfg.slow} ${series.ma_slow[i]}</span>`
    if (series.pb_pct[i] != null) {
      html += `<br/><span style="color:#38bdf8">PB ${series.pb[i]} · 分位 ${((series.pb_pct[i] ?? 0) * 100).toFixed(1)}%</span>`
      html += `<span style="color:#6b7280"> (月频值 ${series.pb_asof[i]}, 次月生效)</span>`
    }
    if (series.slope[i] != null) {
      html += `<br/><span style="color:#a78bfa">MA200 20日斜率 ${(series.slope[i] ?? 0).toFixed(3)}</span>`
    }
    if (series.atr[i] != null) {
      html += `<br/><span style="color:#f472b6">ATR14 ${(series.atr[i] ?? 0).toFixed(4)}</span>`
      if (series.ma_fast[i] != null && cfg.kind === 'trend') {
        html += `<span style="color:#6b7280"> (追高闸上限 ${((series.ma_fast[i] ?? 0) + 1.5 * (series.atr[i] ?? 0)).toFixed(3)})</span>`
      }
    }
    if (series.vol60[i] != null) {
      html += `<br/><span style="color:#fbbf24">近60日年化波动 ${((series.vol60[i] ?? 0) * 100).toFixed(1)}%</span>`
    }
    if (cfg.kind === 'valuation') html += `<br/><span style="color:#9ca3af">破线连续 ${series.below_run[i]} 天</span>`
    else html += `<br/><span style="color:#9ca3af">确认进度 ${series.armed_count[i]}/${cfg.confirmDays ?? 10} 日</span>`
    for (const t of trades.filter(x => x.entry_date === d || x.exit_date === d)) {
      const isBuy = t.entry_date === d
      const color = isBuy ? '#22d3ee' : '#f472b6'
      html += `<br/><span style="color:${color};font-weight:bold">◆ ${isBuy ? `买入(信号 ${t.signal_date})` : `卖出·${t.reason}`}`
      html += ` @${isBuy ? t.entry_px : t.exit_px}`
      if (!isBuy && t.ret != null) html += ` 收益 ${pct(t.ret, 2)}`
      html += '</span>'
      if (!isBuy && t.days != null) html += `<span style="color:#9ca3af"> 持仓${t.days}日 峰值${pct(t.peak)} 谷值${pct(t.trough)}</span>`
    }
    return html
  }

  // 月更点: PB 为月频, 每逢月末值切换处打一个小圆点, 避免把"水平段"误认成卡死
  const pbDots: [string, number][] = []
  series.dates.forEach((d, i) => {
    const v = series.pb_pct[i]
    if (v == null) return
    if (i > 0 && series.pb_asof[i] === series.pb_asof[i - 1]) return
    pbDots.push([d, +(v * 100).toFixed(2)])
  })

  const subSeries =
    cfg.kind === 'valuation'
      ? [{
        name: 'PB 分位', type: 'line', data: series.pb_pct.map(v => (v == null ? null : +(v * 100).toFixed(2))),
        showSymbol: false, step: 'end' as const, lineStyle: { color: '#38bdf8', width: 1.2 },
        markLine: {
          silent: true, symbol: 'none',
          label: { fontSize: 9, color: '#9ca3af' },
          data: [
            { yAxis: (cfg.buyPct ?? 0.2) * 100, name: '买入线', lineStyle: { color: '#22c55e', type: 'dashed' } },
            { yAxis: (cfg.sellPct ?? 0.5) * 100, name: '卖出线', lineStyle: { color: '#ef4444', type: 'dashed' } },
          ],
        },
      }, {
        name: 'PB 月更', type: 'scatter', data: pbDots,
        symbolSize: 4, itemStyle: { color: '#7dd3fc' }, tooltip: { show: false },
      }]
      : [{
        name: 'MA200 斜率', type: 'line', data: series.slope, showSymbol: false,
        lineStyle: { color: '#a78bfa', width: 1.2 },
        markLine: { silent: true, symbol: 'none', label: { fontSize: 9, color: '#9ca3af' }, data: [{ yAxis: 0 }] },
        areaStyle: { color: 'rgba(167,139,250,0.08)' },
      }]

  return {
    option: {
      backgroundColor: 'transparent',
      animation: false,
      legend: { top: 0, right: 8, textStyle: { color: '#9ca3af', fontSize: 10 }, data: [`MA${cfg.fast}`, cfg.slow != null ? `MA${cfg.slow}` : ''] },
      tooltip: { trigger: 'axis', axisPointer: { type: 'cross', lineStyle: { color: '#4b5563' } }, ...TOOLTIP, formatter: tooltipFmt },
      axisPointer: { link: [{ xAxisIndex: 'all' }] },
      grid: [
        { left: 62, right: 18, top: 26, height: '56%' },
        { left: 62, right: 18, top: '72%', height: '17%' },
      ],
      xAxis: [
        { type: 'category', data: dates, gridIndex: 0, axisLabel: { show: false }, axisLine: { lineStyle: { color: '#374151' } } },
        { type: 'category', data: dates, gridIndex: 1, axisLabel: AXIS, axisLine: { lineStyle: { color: '#374151' } } },
      ],
      yAxis: [
        { type: 'value', scale: true, gridIndex: 0, splitLine: SPLIT, axisLabel: AXIS },
        {
          type: 'value', gridIndex: 1, scale: true, splitLine: SPLIT,
          axisLabel: { ...AXIS, formatter: cfg.kind === 'valuation' ? '{value}%' : '{value}' },
          name: cfg.kind === 'valuation' ? 'PB 分位(%)' : 'MA200斜率',
          nameTextStyle: { color: '#6b7280', fontSize: 9 },
        },
      ],
      dataZoom: [
        { type: 'inside', xAxisIndex: [0, 1], start: 55, end: 100 },
        { type: 'slider', xAxisIndex: [0, 1], height: 15, bottom: 4, borderColor: '#374151', textStyle: AXIS },
      ],
      series: [
        {
          name: 'K线', type: 'candlestick', data: candles, xAxisIndex: 0, yAxisIndex: 0,
          itemStyle: { color: '#ef4444', color0: '#22c55e', borderColor: '#ef4444', borderColor0: '#22c55e' },
          markPoint: { clip: false, data: marks },
          markArea: { silent: true, data: areas },
        },
        {
          name: `MA${cfg.fast}`, type: 'line', data: series.ma_fast, showSymbol: false, xAxisIndex: 0, yAxisIndex: 0,
          lineStyle: { color: '#f59e0b', width: 1.2 },
        },
        ...(cfg.slow != null
          ? [{
            name: `MA${cfg.slow}`, type: 'line', data: series.ma_slow, showSymbol: false, xAxisIndex: 0, yAxisIndex: 0,
            lineStyle: { color: '#a78bfa', width: 1.1, type: 'dashed' as const },
          }]
          : []),
        ...subSeries.map(s => ({ ...s, xAxisIndex: 1, yAxisIndex: 1 })),
      ],
    },
  }
}

/** 净值 + 回撤水下图(策略 vs 买入持有)。 */
export function quadEquityOption(series: QuadSeries, mddTrough?: string) {
  const dates = series.dates
  const mddIdx = mddTrough ? dates.indexOf(mddTrough) : -1
  return {
    option: {
      backgroundColor: 'transparent',
      animation: false,
      tooltip: {
        trigger: 'axis', axisPointer: { type: 'cross', lineStyle: { color: '#4b5563' } }, ...TOOLTIP,
        formatter: (ps: unknown) => {
          const list = (Array.isArray(ps) ? ps : [ps]) as { dataIndex?: number; seriesName?: string; value?: number; color?: string }[]
          const i = list[0]?.dataIndex
          if (i == null) return ''
          let h = `<b>${dates[i]}</b>`
          for (const p of list) {
            const v = String(p.seriesName ?? '').includes('回撤')
              ? `${Number(p.value).toFixed(2)}%` : Number(p.value).toFixed(4)
            h += `<br/><span style="color:${p.color}">●</span> ${p.seriesName}: <b>${v}</b>`
          }
          return h
        },
      },
      legend: { top: 0, right: 8, textStyle: { color: '#9ca3af', fontSize: 10 }, data: ['策略净值', '买入持有', '策略回撤', '买持回撤'] },
      axisPointer: { link: [{ xAxisIndex: 'all' }] },
      grid: [
        { left: 62, right: 18, top: 26, height: '52%' },
        { left: 62, right: 18, top: '72%', height: '18%' },
      ],
      xAxis: [
        { type: 'category', data: dates, gridIndex: 0, axisLabel: { show: false }, axisLine: { lineStyle: { color: '#374151' } } },
        { type: 'category', data: dates, gridIndex: 1, axisLabel: AXIS, axisLine: { lineStyle: { color: '#374151' } } },
      ],
      yAxis: [
        { type: 'value', gridIndex: 0, scale: true, splitLine: SPLIT, axisLabel: AXIS, name: '净值(期初=1)', nameTextStyle: { color: '#6b7280', fontSize: 10 } },
        { type: 'value', gridIndex: 1, max: 0, splitLine: SPLIT, axisLabel: { ...AXIS, formatter: '{value}%' } },
      ],
      dataZoom: [
        { type: 'inside', xAxisIndex: [0, 1], start: 0, end: 100 },
        { type: 'slider', xAxisIndex: [0, 1], height: 14, bottom: 2, borderColor: '#374151', textStyle: AXIS },
      ],
      series: [
        {
          name: '策略净值', type: 'line', data: series.equity, showSymbol: false, xAxisIndex: 0, yAxisIndex: 0,
          lineStyle: { color: '#38bdf8', width: 1.4 },
          markPoint: mddIdx >= 0 ? {
            data: [{ coord: [mddIdx, series.equity[mddIdx]], value: '最大回撤', symbolSize: 40, itemStyle: { color: '#b91c1c' }, label: { fontSize: 9, color: '#fff' } }],
          } : { data: [] },
        },
        { name: '买入持有', type: 'line', data: series.bh, showSymbol: false, xAxisIndex: 0, yAxisIndex: 0, lineStyle: { color: '#a78bfa', width: 1.2, type: 'dashed' } },
        {
          name: '策略回撤', type: 'line', data: series.drawdown, showSymbol: false, xAxisIndex: 1, yAxisIndex: 1,
          lineStyle: { color: '#ef4444', width: 1 }, areaStyle: { color: 'rgba(239,68,68,0.28)' },
        },
        { name: '买持回撤', type: 'line', data: series.bh_drawdown, showSymbol: false, xAxisIndex: 1, yAxisIndex: 1, lineStyle: { color: '#6b7280', width: 0.8, type: 'dotted' } },
      ],
    },
  }
}