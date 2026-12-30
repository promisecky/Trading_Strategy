import type { V10Overview } from '../../api/types'
import { side } from './format'

const cell = (v: string | number | undefined) => {
  if (v == null) return ''
  if (typeof v === 'number') return String(v)
  const safe = /^[\s=+@-]/.test(v) ? "'" + v : v
  return '"' + safe.replace(/"/g, '""') + '"'
}

function download(name: string, rows: (string | number | undefined)[][]) {
  const csv = rows.map(row => row.map(cell).join(',')).join('\r\n')
  const url = URL.createObjectURL(new Blob(['\ufeff', csv], { type: 'text/csv;charset=utf-8' }))
  const link = document.createElement('a')
  link.href = url
  link.download = name + '.csv'
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

function filename(data: V10Overview, orders: boolean) {
  const strategy = data.version === 's10_plus_b30' ? 'V10' : data.version
  const mode = data.mode === 'confirmed' ? '成交账' : data.mode ? '同步模拟' : '历史回测'
  return [strategy, mode, orders ? '全部委托' : '每日账本', data.daily[0].date, data.plan.asof].join('-')
}

export function exportDays(data: V10Overview) {
  const codes = Object.keys(data.names)
  download(filename(data, false), [
    ['日期', '资产元', '可用元', '应收元', '净值', '累计收益%', '回撤%', '总仓位%', ...codes.map(c => c + '份数')],
    ...data.daily.map(d => [d.date, d.value, d.cash, d.receivable, d.nav, (d.nav - 1) * 100, d.drawdown,
      d.exposure * 100, ...codes.map(c => d.units[c] ?? 0)]),
  ])
}

export function exportOrders(data: V10Overview) {
  download(filename(data, true), [
    ['执行日期', '代码', '标的', '方向', '信号日期', '排单日', '保护价', '委托份数', '成交份数', '成交价', '状态', '费用元', '成交后现金元', '分摊买入成本元', '卖出净额元', '分摊分红元', '卖出盈亏元', '卖出收益率%', '原因', '触发依据', '排单计算', '执行结果'],
    ...data.orders.map(t => [t.date, t.code, data.names[t.code], side[t.action], t.signal, t.quote, t.limit || undefined,
      t.ordered ?? t.quantity, t.price ? t.quantity : 0, t.price, !t.price ? '未成交' : t.ordered && t.quantity < t.ordered ? '部分成交' : '成交', t.fee, t.cash,
      t.realized?.cost, t.realized?.net_proceeds, t.realized?.dividend, t.realized?.profit, t.realized?.return_pct,
      t.reason, ...t.details]),
  ])
}
