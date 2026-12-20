import type { ChartPointer, ChartTooltip } from '../../api/types/chart'
import { useEffect, useMemo, useRef, useState } from 'react'
import ReactECharts from 'echarts-for-react'
import * as echarts from 'echarts'
import type { GridBar, GridTrade } from '../../api/types'

/** 日K网格工作台图表: 不复权蜡烛图 + 冻结档价 + 定价区间底纹 + 回放买卖点。
 *  selectMode=true 时: 按住鼠标左键横向拖动框选定价区间(不做平移);
 *  selectMode=false 时(默认): 拖动平移时间轴, 与普通看盘习惯一致。 */
export default function GridKline({ bars, lines, priceDecimals = 2, selection, trades = [], nextBuy, nextSell, stopLine, selectMode = false, onSelect, height = 420 }: {
  bars: GridBar[]
  lines?: number[]
  priceDecimals?: number
  selection?: { start?: string; end?: string }
  trades?: GridTrade[]
  nextBuy?: number | null
  nextSell?: number | null
  stopLine?: number | null
  selectMode?: boolean
  onSelect?: (start: string, end: string) => void
  height?: number
}) {
  const chartRef = useRef<ReactECharts>(null)
  const [ready, setReady] = useState(0)
  const zoomRef = useRef<{ start: number; end: number } | null>(null)  // 记住用户当前的缩放窗口
  const dates = useMemo(() => bars.map(b => b.date), [bars])

  // 记录缩放窗口(平移/滚轮/滑块都会触发 datazoom)
  useEffect(() => {
    const e = chartRef.current?.getEchartsInstance?.()
    if (!e) return
    const handler = () => {
      const dz = (e.getOption() as { dataZoom?: { start: number; end: number }[] })?.dataZoom?.[0]
      if (dz && typeof dz.start === 'number') zoomRef.current = { start: dz.start, end: dz.end }
    }
    e.on('datazoom', handler)
    return () => { e.off('datazoom', handler) }
  }, [ready])

  // 拖拽框选(仅框选模式): 拖动画预览矩形, 松手取首尾日期; 非框选模式下不挂监听, 拖动照常平移
  useEffect(() => {
    if (!selectMode) return
    const e = chartRef.current?.getEchartsInstance?.()
    if (!e || dates.length === 0) return
    const zr = e.getZr()
    let startIdx: number | null = null
    let startX: number | null = null
    let rect: InstanceType<typeof echarts.graphic.Rect> | null = null

    const idxAt = (x: number): number | null => {
      // 类目轴: 标量 x 直接返回类目索引(数组入参在 5.x 会返回 null, 已验证)
      let v: unknown = null
      try {
        v = e.convertFromPixel({ xAxisIndex: 0 }, x)
      } catch {
        v = null
      }
      if (typeof v !== 'number' || !Number.isFinite(v)) {
        try {
          const arr = e.convertFromPixel({ seriesIndex: 0 }, [x, 0]) as number[] | null
          v = Array.isArray(arr) ? arr[0] : null
        } catch {
          v = null
        }
      }
      if (typeof v !== 'number' || !Number.isFinite(v)) return null
      return Math.max(0, Math.min(dates.length - 1, Math.round(v)))
    }
    const inGrid = (y: number) => y > 0 && y < (zr.getHeight() ?? 0) - 56 // 排除底部滑块区
    const clearRect = () => {
      if (rect) { zr.remove(rect); rect = null }
    }
    const onDown = (ev: ChartPointer) => {
      if (!inGrid(ev.offsetY)) return
      const i = idxAt(ev.offsetX)
      if (i == null) return
      startIdx = i
      startX = ev.offsetX
    }
    const onMove = (ev: ChartPointer) => {
      if (startX == null || startIdx == null || !inGrid(ev.offsetY)) return
      const x0 = Math.min(startX, ev.offsetX)
      const x1 = Math.max(startX, ev.offsetX)
      if (!rect) {
        rect = new echarts.graphic.Rect({
          shape: { x: x0, y: 0, width: x1 - x0, height: (zr.getHeight() ?? 0) },
          style: { fill: 'rgba(56,189,248,0.12)', stroke: 'rgba(56,189,248,0.85)', lineWidth: 1 },
          silent: true,
          z: 100,
        })
        zr.add(rect)
      } else {
        rect.attr({ shape: { x: x0, y: 0, width: x1 - x0, height: (zr.getHeight() ?? 0) } })
      }
      zr.refresh()
    }
    const finish = (ev: ChartPointer, commit: boolean) => {
      const s = startIdx
      const sx = startX
      startIdx = null
      startX = null
      clearRect()
      if (!commit || s == null || sx == null) return
      if (Math.abs(ev.offsetX - sx) < 6) return // 太小当成误点
      const endIdx = idxAt(ev.offsetX)
      if (endIdx == null || endIdx === s) return
      const a = Math.min(s, endIdx)
      const b = Math.max(s, endIdx)
      onSelect?.(dates[a], dates[b])
    }
    const onUp = (ev: ChartPointer) => finish(ev, true)
    const onOut = (ev: ChartPointer) => finish(ev, false)

    zr.on('mousedown', onDown)
    zr.on('mousemove', onMove)
    zr.on('mouseup', onUp)
    zr.on('globalout', onOut)
    return () => {
      zr.off('mousedown', onDown)
      zr.off('mousemove', onMove)
      zr.off('mouseup', onUp)
      zr.off('globalout', onOut)
      clearRect()
    }
  }, [ready, dates, onSelect, selectMode])

  const option = useMemo(() => {
    const moveOnDrag = true  // 默认拖动=平移; 框选模式下由下方副作用合并关闭
    const candles = bars.map(b => [b.open, b.close, b.low, b.high])
    const byDate = new Map(bars.map(b => [b.date, b]))

    const lineMarks = (lines ?? []).map((px, i) => {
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
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'cross', lineStyle: { color: '#4b5563' } },
        backgroundColor: 'rgba(17,24,39,0.95)',
        borderColor: '#374151',
        textStyle: { color: '#e5e7eb', fontSize: 11 },
        formatter: (params: ChartTooltip) => {
          const list = Array.isArray(params) ? params : [params]
          const p = list.find((x) => x.seriesName === 'K线') ?? list[0]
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
        // 框选模式下关掉 inside 拖动平移(避免和选区间抢手势); 默认模式下拖动=平移
        { type: 'inside', start: dates.length > 420 ? 100 - (420 / dates.length) * 100 : 0, end: 100,
          moveOnMouseMove: moveOnDrag, zoomOnMouseWheel: true, moveOnMouseWheel: false },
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
            : { data: [] },
          markPoint: { clip: false, data: tradeMarks },
        },
      ],
    }
  }, [bars, dates, lines, selection, trades, nextBuy, nextSell, stopLine, priceDecimals])

  // 框选模式切换只增量修改 dataZoom 行为, 不重建 option(不重置缩放)
  useEffect(() => {
    const e = chartRef.current?.getEchartsInstance?.()
    if (!e) return
    e.setOption({ dataZoom: [{ moveOnMouseMove: !selectMode }] })
  }, [ready, selectMode])

  // 新 option 应用后(重算/换标的)把用户当前视窗还原, 避免“每算一次就跳回尾部”
  useEffect(() => {
    const e = chartRef.current?.getEchartsInstance?.()
    const z = zoomRef.current
    if (!e || !z) return
    const t = window.setTimeout(() => {
      e.dispatchAction({ type: 'dataZoom', start: z.start, end: z.end })
    }, 10)
    return () => window.clearTimeout(t)
  }, [option])

  return (
    <ReactECharts
      ref={chartRef}
      option={option}
      style={{ height, cursor: selectMode ? 'crosshair' : 'default' }}
      notMerge
      lazyUpdate
      onChartReady={() => setReady(r => r + 1)}
    />
  )
}
