import { useEffect, useMemo, useRef } from 'react'
import ReactECharts from 'echarts-for-react'
import type { GridBar, GridTrade } from '../../api/types'

/** 日K网格工作台图表: 不复权蜡烛图 + 冻结档价 + 定价区间底纹 + 回放买卖点。
 *  拖选: 点击"框选区间"后由 ECharts brush(lineX) 取首尾索引换算成日期。 */
export default function GridKline({ bars, lines, priceDecimals = 2, selection, trades = [], nextBuy, nextSell, stopLine, selecting, onSelect, height = 420 }: {
  bars: GridBar[]
  lines?: number[]
  priceDecimals?: number
  selection?: { start?: string; end?: string }
  trades?: GridTrade[]
  nextBuy?: number | null
  nextSell?: number | null
  stopLine?: number | null
  selecting?: boolean
  onSelect?: (start: string, end: string) => void
  height?: number
}) {
  const chartRef = useRef<any>(null)
  const dates = useMemo(() => bars.map(b => b.date), [bars])

  const inst = () => chartRef.current?.getEchartsInstance?.()

  // 框选模式开关(全局 cursor)
  useEffect(() => {
    const e = inst()
    if (!e) return
    e.dispatchAction({
      type: 'takeGlobalCursor',
      key: 'brush',
      brushOption: { brushType: selecting ? 'lineX' : false, brushMode: 'single' },
    })
  }, [selecting])

  const onEvents = useMemo(() => ({
    brushselected: (ev: any) => {
      const sel = ev?.batch?.[0]?.selected?.[0]
      const idx: number[] = sel?.dataIndex || []
      if (idx.length < 2 || !onSelect) return
      const [i0, i1] = [Math.min(...idx), Math.max(...idx)]
      if (i0 === i1) return
      onSelect(dates[i0], dates[i1])
      inst()?.dispatchAction({ type: 'brush', command: 'clear', areas: [] })
    },
  }), [dates, onSelect])

  const option = useMemo(() => {
    const candles = bars.map(b => [b.open, b.close, b.low, b.high])
    const byDate = new Map(bars.map(b => [b.date, b]))

    const lineMarks: any[] = (lines ?? []).map((px, i) => {
      const n = (lines?.length ?? 1) - 1
      const isCenter = i === n / 2
      const isBuy = i < n / 2
      return {
        yAxis: px,
        lineStyle: { color: isCenter ? '#f59e0b' : isBuy ? '#22c55e' : '#ef4444', width: isCenter ? 1.6 : 1, type: isCenter ? 'solid' : 'dashed', opacity: 0.85 },
        label: { show: true, position: 'insideEndTop', formatter: `${isCenter ? '锚' : isBuy ? '买' : '卖'}${px.toFixed(priceDecimals)}`, color: '#d1d5db', fontSize: 9, backgroundColor: 'rgba(17,24,39,0.75)', padding: [1, 3] },
      }
    })
    if (nextBuy != null) {
      lineMarks.push({
        yAxis: nextBuy,
        lineStyle: { color: '#4ade80', width: 1.4, type: 'solid', opacity: 0.95 },
        label: { show: true, position: 'insideStartTop', formatter: `下一买 ${nextBuy.toFixed(priceDecimals)}`, color: '#4ade80', fontSize: 9, backgroundColor: 'rgba(17,24,39,0.75)', padding: [1, 3] },
      })
    }
    if (nextSell != null) {
      lineMarks.push({
        yAxis: nextSell,
        lineStyle: { color: '#fb7185', width: 1.4, type: 'solid', opacity: 0.95 },
        label: { show: true, position: 'insideStartTop', formatter: `下一卖 ${nextSell.toFixed(priceDecimals)}`, color: '#fb7185', fontSize: 9, backgroundColor: 'rgba(17,24,39,0.75)', padding: [1, 3] },
      })
    }
    if (stopLine != null && stopLine > 0) {
      lineMarks.push({
        yAxis: stopLine,
        lineStyle: { color: '#f59e0b', width: 1.2, type: 'dotted', opacity: 0.9 },
        label: {
          show: true, position: 'insideEndBottom', formatter: `止损 ${stopLine.toFixed(priceDecimals)}`,
          color: '#fbbf24', fontSize: 9, backgroundColor: 'rgba(17,24,39,0.8)', padding: [1, 3],
        },
      })
    }

    const tradeMarks = trades.filter(t => byDate.has(t.date)).map(t => {
      const b = byDate.get(t.date)!
      const isBuy = t.action === 'BUY'
      const isStop = t.kind === 'stop'
      // 盈亏色: 盈利绿 / 亏损红(金额取绝对值, 符号在标签里)
      const pnl = t.pnl
      const pnlColor = pnl == null ? '#e5e7eb' : pnl >= 0 ? '#22c55e' : '#f87171'
      const money = (v: number) => Math.abs(v) >= 10000
        ? `${(v / 10000).toFixed(2)}万`
        : v.toFixed(0)
      const label = isBuy ? '买' : isStop ? '止损' : pnl == null ? '卖' : `${pnl >= 0 ? '+' : '−'}${money(pnl)}`
      return {
        coord: [t.date, isBuy ? b.low * 0.994 : b.high * 1.006],
        value: label,
        symbol: isStop ? 'diamond' : 'circle',
        symbolSize: isStop ? 12 : 9,
        itemStyle: {
          color: isStop ? '#f59e0b' : isBuy ? '#3b82f6' : '#ef4444',
          borderColor: '#0b1220',
          borderWidth: 1,
        },
        label: {
          show: true,
          position: isBuy ? 'bottom' : 'top',
          distance: 4,
          formatter: label,
          color: isBuy ? '#93c5fd' : isStop ? '#fbbf24' : pnlColor,
          fontSize: 9,
          fontWeight: 'bold' as const,
          backgroundColor: 'rgba(11,18,32,0.72)',
          padding: [1, 2],
        },
        _t: t,
      }
    })

    return {
      backgroundColor: 'transparent',
      animation: false,
      toolbox: { show: false, feature: { brush: { type: ['lineX', 'clear'] } } },
      brush: {
        xAxisIndex: 0,
        brushType: 'lineX',
        brushMode: 'single',
        throttleType: 'debounce',
        throttleDelay: 250,
        outOfBrush: { colorAlpha: 0.15 },
      },
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'cross', lineStyle: { color: '#4b5563' } },
        backgroundColor: 'rgba(17,24,39,0.95)',
        borderColor: '#374151',
        textStyle: { color: '#e5e7eb', fontSize: 11 },
        formatter: (params: any) => {
          const list = Array.isArray(params) ? params : [params]
          const p = list.find((x: any) => x.seriesName === 'K线') ?? list[0]
          if (!p) return ''
          const d = dates[p.dataIndex]
          const b = byDate.get(d)
          if (!b) return ''
          let html = `<b>${d}</b><br/>开 ${b.open} · 收 <b>${b.close}</b><br/>高 ${b.high} · 低 ${b.low}`
          for (const t of trades.filter(x => x.date === d)) {
            const color = t.action === 'BUY' ? '#22c55e' : '#ef4444'
            html += `<br/><span style="color:${color};font-weight:bold">◆ ${t.note}</span>`
          }
          return html
        },
      },
      grid: { left: 58, right: 18, top: 22, bottom: 54 },
      xAxis: {
        type: 'category',
        data: dates,
        axisLine: { lineStyle: { color: '#374151' } },
        axisLabel: { color: '#9ca3af', fontSize: 10 },
      },
      yAxis: {
        type: 'value',
        scale: true,
        splitLine: { lineStyle: { color: '#1f2937' } },
        axisLabel: { color: '#9ca3af', fontSize: 10 },
      },
      dataZoom: [
        { type: 'inside', start: dates.length > 420 ? 100 - (420 / dates.length) * 100 : 0, end: 100 },
        { type: 'slider', height: 16, bottom: 8, borderColor: '#374151', textStyle: { color: '#9ca3af', fontSize: 10 } },
      ],
      series: [
        {
          name: 'K线',
          type: 'candlestick',
          data: candles,
          itemStyle: { color: '#ef4444', color0: '#22c55e', borderColor: '#ef4444', borderColor0: '#22c55e' },
          markLine: { symbol: 'none', silent: true, data: lineMarks },
          markArea: selection?.start && selection?.end
            ? {
                silent: true,
                itemStyle: { color: 'rgba(56,189,248,0.10)', borderColor: 'rgba(56,189,248,0.5)', borderWidth: 1 },
                data: [[{ xAxis: selection.start }, { xAxis: selection.end }]],
              }
            : undefined,
          markPoint: { clip: false, data: tradeMarks },
        },
      ],
    }
  }, [bars, dates, lines, selection?.start, selection?.end, trades, nextBuy, nextSell, stopLine, priceDecimals])

  return (
    <ReactECharts
      ref={chartRef}
      option={option}
      style={{ height }}
      notMerge
      lazyUpdate
      onEvents={onEvents}
    />
  )
}