import type { V10Bar, V10Day, V10Order } from '../../api/types'
import { num, pct, side, signed } from './format'

const red = '#fb7185', green = '#34d399', blue = '#60a5fa', teal = '#2dd4bf'
const axes = (dates: string[], start: number, end: number) => ({
  animation: false,
  axisPointer: { link: [{ xAxisIndex: 'all' }] },
  tooltip: { trigger: 'axis', confine: true, backgroundColor: '#101b2f', borderColor: '#344460',
    textStyle: { color: '#e1eaf7', fontSize: 12 }, axisPointer: { type: 'cross' } },
  grid: [{ left: 66, right: 20, top: 16, height: '53%' }, { left: 66, right: 20, top: '63%', bottom: 62 }],
  xAxis: [0, 1].map(gridIndex => ({ type: 'category', data: dates, gridIndex, axisLine: { show: false },
    axisLabel: { show: !!gridIndex, color: '#91a4be', hideOverlap: true }, axisTick: { show: false } })),
  yAxis: [0, 1].map(gridIndex => ({ type: 'value', scale: !gridIndex, gridIndex,
    splitNumber: gridIndex ? 2 : 4, axisLabel: { color: '#91a4be', hideOverlap: true },
    splitLine: { lineStyle: { color: '#202d41' } } })),
  dataZoom: ['inside', 'slider'].map(type => ({ type, xAxisIndex: [0, 1], startValue: start, endValue: end,
    height: 20, bottom: 6, borderColor: '#28394f', fillerColor: '#4389ee27', showDetail: false,
    minValueSpan: 5, brushSelect: false, textStyle: { color: '#94a3b8' } })),
})
const line = (name: string, data: (number | null)[], color: string, grid = 0, width = 1.4) => ({
  name, data, type: 'line', showSymbol: false, itemStyle: { color }, lineStyle: { width },
  xAxisIndex: grid, yAxisIndex: grid, markPoint: { data: [] }, markLine: { data: [] }, markArea: { data: [] },
})

export function performanceOption(days: V10Day[], exposure: boolean) {
  const dates = days.map(d => d.date)
  const root = axes(dates, 0, days.length - 1)
  const base = days[0].nav
  let peak = base
  const returns = days.map(d => (d.nav / base - 1) * 100)
  const dd = days.map(d => (d.nav / (peak = Math.max(peak, d.nav)) - 1) * 100)
  const option = {
    ...root,
    yAxis: root.yAxis.map(y => ({
      ...y,
      // 避免全期收益近 400% 时，轻微负值被自动扩展到 -100% 的刻度。
      ...(y.gridIndex ? {} : { min: ({ min }: { min: number }) => Math.floor(min) }),
      axisLabel: { ...y.axisLabel, formatter: '{value}%' },
    })),
    tooltip: { ...root.tooltip, formatter: (rows: { axisValue: string }[]) => {
      const i = dates.indexOf(rows[0]?.axisValue)
      const d = days[i]
      return !d ? '' : [d.date, '区间收益　' + pct(returns[i]), '区间回撤　' + pct(dd[i]),
        '组合净值　' + num(d.nav, 4), '总资产　' + num(d.value), '可用现金　' + num(d.cash),
        '应收分红　' + num(d.receivable), '总仓位　' + pct(d.exposure * 100)].join('<br/>')
    } },
    series: [
      { ...line('区间收益', returns, blue, 0, 2), areaStyle: { color: '#448ef523' } },
      { ...(exposure ? line('仓位', days.map(d => d.exposure * 100), teal, 1) : line('区间回撤', dd, green, 1)),
        areaStyle: { opacity: 0.23 } },
    ],
  }
  return { option, dates, total: returns[days.length - 1], worst: Math.min(...dd) }
}

// 将已生效分红和折算衔接后的均线换回当日交易价尺度，避免与未复权蜡烛错位。
function average(items: V10Bar[], period: number) {
  let sum = 0
  return items.map((b, i) => {
    sum += b.adj - (items[i - period]?.adj ?? 0)
    return i + 1 < period ? null : sum / period * b.close / b.adj
  })
}

export function candleOption(items: V10Bar[], orders: V10Order[], date: string, span: number) {
  const dates = items.map(d => d.date)
  const i = dates.indexOf(date)
  const end = i < 0 ? items.length - 1 : Math.min(items.length - 1, Math.max(span - 1, i + Math.floor(span / 3)))
  const root = axes(dates, Math.max(0, end - span + 1), end)
  const ma = [20, 60, 200].map(n => average(items, n))
  const points = orders.filter(t => t.price).map(t => ({
    name: side[t.action], coord: [t.date, t.price], value: t.action === 'BUY' ? '买' : '卖',
    symbolRotate: t.action === 'BUY' ? 180 : 0, itemStyle: { color: t.action === 'BUY' ? red : green },
  }))
  const option = {
    ...root,
    tooltip: { ...root.tooltip, formatter: (rows: { axisValue: string }[]) => {
      const j = dates.indexOf(rows[0]?.axisValue), x = items[j]
      if (!x) return ''
      return [x.date, '开 ' + num(x.open, 3) + '　收 ' + num(x.close, 3),
        '高 ' + num(x.high, 3) + '　低 ' + num(x.low, 3), '成交 ' + num(x.volume, 0) + ' 手',
        ...ma.map((m, n) => 'MA' + [20, 60, 200][n] + '　' + num(m[j], 3)),
        x.upper ? '黄金轨道 ' + num(x.lower == null ? null : x.lower * x.close / x.adj, 3) + ' – ' + num(x.upper * x.close / x.adj, 3) : '',
        x.dps ? '除息 ' + x.dps + ' 元/份' : '', x.split ? '折算比例 ' + x.split : '',
        ...orders.filter(t => t.date === x.date).map(t =>
          side[t.action] + ' ' + num(t.price ? t.quantity : t.ordered ?? t.quantity, 0) + ' 份 · '
          + (t.price ? num(t.price, 3) : '未成交')
          + (t.realized ? '<br/>本笔卖出盈亏 ' + signed(t.realized.profit) + ' 元 · ' + signed(t.realized.return_pct) + '%' : '')),
      ].filter(Boolean).join('<br/>')
    } },
    series: [
      { type: 'candlestick', name: '日 K', data: items.map(x => [x.open, x.close, x.low, x.high]),
        itemStyle: { color: red, borderColor: red, color0: green, borderColor0: green },
        markPoint: { data: points, symbolSize: 33, label: { color: '#071224', fontWeight: 'bold' } },
        markArea: { data: [] }, markLine: { symbol: 'none', data: i < 0 ? [] : [{ xAxis: date }],
          lineStyle: { color: '#c3d5ec' }, label: { show: false } } },
      ...ma.map((m, n) => line('MA' + [20, 60, 200][n], m, ['#fbbf24', blue, '#c4a1fb'][n])),
      ...(['upper', 'lower'] as const).map(k => line(k, items.map(x => x[k] ? x[k] * x.close / x.adj : null), teal, 0, 1)),
      { type: 'bar', name: '成交量（万手）', xAxisIndex: 1, yAxisIndex: 1, data: items.map(x => ({
        value: x.volume / 10000, itemStyle: { color: x.close >= x.open ? red : green, opacity: 0.6 },
      })) },
    ],
  }
  return { option, dates }
}
