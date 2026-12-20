import type { ChartTooltip } from '../../api/types/chart'
import { useEffect, useMemo, useRef } from 'react'
import ReactECharts from 'echarts-for-react'
import * as echarts from 'echarts'
import type { MaBuySeries, MaBuyTrade } from '../../api/types'

const AXIS = { color: '#9ca3af', fontSize: 10 }
const SPLIT = { lineStyle: { color: '#1f2937' } }
const TOOLTIP = {
  backgroundColor: 'rgba(17,24,39,0.95)',
  borderColor: '#374151',
  textStyle: { color: '#e5e7eb', fontSize: 11 },
}

/** 按时间范围把 dataZoom 定位到对应百分比区间 */
function useRangeZoom(dates: string[], range?: { start?: string; end?: string }, defaultStart = 55) {
  const ref = useRef<ReactECharts>(null)
  useEffect(() => {
    const inst = ref.current?.getEchartsInstance?.()
    if (!inst || !dates.length) return
    if (!range?.start && !range?.end) {
      inst.dispatchAction({ type: 'dataZoom', start: defaultStart, end: 100 }, { silent: true })
      return
    }
    let s = 0
    let e = 100
    if (range.start) {
      const i = dates.findIndex(x => x >= range.start!)
      s = i < 0 ? 0 : Math.max(0, Math.min(100, (i / (dates.length - 1)) * 100))
    }
    if (range.end) {
      let i = -1
      for (let k = dates.length - 1; k >= 0; k--) if (dates[k] <= range.end!) { i = k; break }
      e = i < 0 ? 100 : Math.max(0, Math.min(100, (i / (dates.length - 1)) * 100))
    }
    inst.dispatchAction({ type: 'dataZoom', start: s, end: e }, { silent: true })
  }, [range?.start, range?.end, dates, defaultStart])
  return ref
}

/** K线 + 均线 + 买卖点 + 持仓期底色 */
export function MaBuyKline({ series, trades, ma, group, range, height = 380 }: {
  series: MaBuySeries
  trades: MaBuyTrade[]
  ma: number
  group?: string
  range?: { start?: string; end?: string }
  height?: number
}) {
  const chartRef = useRangeZoom(series.dates, range)
  const dates = series.dates

  const { option } = useMemo(() => {
    const byDate = new Map(dates.map((d, i) => [d, i]))
    const candles = dates.map((_, i) => [series.open[i], series.close[i], series.low[i] ?? series.close[i], series.high[i] ?? series.close[i]])

    // 买卖标记: 买=绿三角(下方), 卖=红 pin(上方); 标签带收益
    const marks = trades.flatMap(t => {
      const out = []
      const bi = byDate.get(t.entry_date)
      if (bi !== undefined) {
        out.push({
          coord: [t.entry_date, (series.low[bi] ?? series.close[bi] ?? 0) * 0.995],
          symbol: 'triangle', symbolSize: 15, itemStyle: { color: '#15803d' },
          label: { show: true, formatter: '买', fontSize: 9, color: '#fff', offset: [0, 4] as [number, number] },
        })
      }
      if (t.exit_date) {
        const si = byDate.get(t.exit_date)
        if (si !== undefined) {
          out.push({
            coord: [t.exit_date, (series.high[si] ?? series.close[si] ?? 0) * 1.005],
            symbol: 'pin', symbolSize: 17, symbolRotate: 180, itemStyle: { color: '#ef4444' },
            label: {
              show: true, fontSize: 9, color: '#fff', offset: [0, -4] as [number, number],
              formatter: t.ret != null ? `${t.ret >= 0 ? '+' : ''}${(t.ret * 100).toFixed(1)}%` : '平',
            },
          })
        }
      }
      return out
    })

    // 持仓期底色(暴露可视化)
    const areas = trades
      .filter(t => t.exit_date)
      .map(t => [{ xAxis: t.entry_date, itemStyle: { color: 'rgba(34,197,94,0.07)' } }, { xAxis: t.exit_date! }])

    const tooltipFmt = (params: ChartTooltip) => {
      const list = Array.isArray(params) ? params : [params]
      const p = list.find((x) => x.seriesName === 'K线') ?? list[0]
      if (!p) return ''
      const i = p.dataIndex
      const d = dates[i]
      let html = `<b>${d}</b><br/>开 ${series.open[i]} · 收 <b>${series.close[i]}</b> · 高 ${series.high[i]} · 低 ${series.low[i]}`
      if (series.raw_close[i] != null) html += `<br/>不复权收盘 ${series.raw_close[i]}`
      if (series.ma[i] != null) html += `<br/><span style="color:#f59e0b">MA${ma} ${series.ma[i]}</span>`
      if (series.ma[i] != null && series.close[i] != null) {
        const bias = (series.close[i]! / series.ma[i]! - 1) * 100
        html += ` <span style="color:${bias < 0 ? '#22c55e' : '#9ca3af'}">(乖离 ${bias >= 0 ? '+' : ''}${bias.toFixed(2)}%)</span>`
      }
      if (series.pe[i] != null) html += `<br/>指数PE ${Number(series.pe[i]).toFixed(2)}`
      for (const t of trades.filter(x => x.entry_date === d || x.exit_date === d)) {
        const isBuy = t.entry_date === d
        const color = isBuy ? '#22c55e' : '#ef4444'
        const px = isBuy ? t.entry_px : t.exit_px
        html += `<br/><span style="color:${color};font-weight:bold">◆ ${isBuy ? `买入(信号日 ${t.signal_date})` : `卖出·${t.reason}`}`
        html += ` @${px}${isBuy ? '' : ` 收益 ${t.ret != null ? (t.ret * 100).toFixed(2) + '%' : '-'}`}</span>`
        if (!isBuy && t.days != null) html += `<span style="color:#9ca3af"> 持仓${t.days}日 峰值${(t.peak * 100).toFixed(1)}% 谷值${(t.trough * 100).toFixed(1)}%</span>`
      }
      return html
    }

    return {
      option: {
        backgroundColor: 'transparent',
        animation: false,
        tooltip: { trigger: 'axis', axisPointer: { type: 'cross', lineStyle: { color: '#4b5563' } }, ...TOOLTIP, formatter: tooltipFmt },
        grid: { left: 62, right: 18, top: 22, bottom: 54 },
        xAxis: { type: 'category', data: dates, axisLine: { lineStyle: { color: '#374151' } }, axisLabel: AXIS },
        yAxis: { type: 'value', scale: true, splitLine: SPLIT, axisLabel: AXIS },
        dataZoom: [
          { type: 'inside', start: 55, end: 100 },
          { type: 'slider', height: 16, bottom: 8, borderColor: '#374151', textStyle: AXIS },
        ],
        series: [
          {
            name: 'K线', type: 'candlestick', data: candles,
            itemStyle: { color: '#ef4444', color0: '#22c55e', borderColor: '#ef4444', borderColor0: '#22c55e' },
            markPoint: { clip: false, data: marks },
            markArea: { silent: true, data: areas },
          },
          { name: `MA${ma}`, type: 'line', data: series.ma, showSymbol: false, lineStyle: { color: '#f59e0b', width: 1.2 } },
        ],
      },
    }
  }, [series, trades, ma, dates])

  const onReady = (inst: echarts.EChartsType) => { if (group) { inst.group = group; echarts.connect(group) } }
  return <ReactECharts ref={chartRef} option={option} style={{ height }} notMerge lazyUpdate onChartReady={onReady} />
}

/** 净值曲线(策略 vs 买入持有) + 回撤水下图 */
export function MaBuyEquity({ series, mddDate, group, range, height = 320 }: {
  series: MaBuySeries
  mddDate?: string
  group?: string
  range?: { start?: string; end?: string }
  height?: number
}) {
  const chartRef = useRangeZoom(series.dates, range, 0)
  const dates = series.dates

  const { option } = useMemo(() => {
    const mddIdx = mddDate ? dates.indexOf(mddDate) : -1
    return {
      option: {
        backgroundColor: 'transparent',
        animation: false,
        tooltip: {
          trigger: 'axis', axisPointer: { type: 'cross', lineStyle: { color: '#4b5563' } }, ...TOOLTIP,
          formatter: (ps: ChartTooltip) => {
            const list = Array.isArray(ps) ? ps : [ps]
            const i = list[0]?.dataIndex
            if (i == null) return ''
            let h = `<b>${dates[i]}</b>`
            for (const p of list) {
              const v = p.seriesName.includes('回撤') ? `${Number(p.value).toFixed(2)}%` : Number(p.value).toFixed(4)
              h += `<br/><span style="color:${p.color}">●</span> ${p.seriesName}: <b>${v}</b>`
            }
            return h
          },
        },
        legend: { data: ['策略净值', '买入持有', '策略回撤', '买持回撤'], textStyle: { color: '#9ca3af', fontSize: 10 }, top: 0, right: 8 },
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
            } : undefined,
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
  }, [series, dates, mddDate])

  const onReady = (inst: echarts.EChartsType) => { if (group) { inst.group = group; echarts.connect(group) } }
  return <ReactECharts ref={chartRef} option={option} style={{ height }} notMerge lazyUpdate onChartReady={onReady} />
}
