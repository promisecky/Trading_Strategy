import { useState } from 'react'
import type { V10Controls, V10Profile } from '../../api/types'
import { num } from './format'

const MAX_BUDGET = 1_000_000_000
const id = () => Date.now().toString(36) + Math.random().toString(36).slice(2, 8)

function Setup({ market, save, busy, close }: V10Controls & { close: () => void }) {
  const [date, setDate] = useState(market.plan.asof)
  const [cash, setCash] = useState(String(market.initial))
  const [title, setTitle] = useState('')
  const { daily, plan } = market
  const budget = Number(cash)
  const end = market.today && market.today > plan.asof && plan.next && market.today < plan.next
    ? market.today : plan.asof
  const i = daily.findIndex(day => day.date > date)
  const start = daily[(i < 0 ? daily.length : i) - 1]?.date
  const first = (i >= 0 ? daily[i]?.date : plan.next) || '待更新交易日历'
  const valid = date >= daily[0].date && date <= end && !!start && /^\d+$/.test(cash) && budget >= 1 && budget <= MAX_BUDGET
  async function create() {
    if (!valid) return
    try {
      await save({ id: id(), revision: 0, name: title.trim() || '跟投 ' + date, start_date: start,
        expiry_after: start, budget, receipts: [], mode: start === plan.asof ? 'confirmed' : 'simulation' })
      close()
    } catch { /* 由统一错误栏显示，保留输入 */ }
  }
  return <form className="setup" onSubmit={e => { e.preventDefault(); void create() }}>
    <div className="v-row setup-fields">
      <label>账户名（选填）<input maxLength={24} value={title} onChange={e => setTitle(e.target.value)} placeholder="我的基金账户" /></label>
      <label>从哪天晚上开始<input type="date" value={date} min={daily[0].date} max={end} onChange={e => setDate(e.target.value)} /></label>
      <label>现金预算（整数元）<input inputMode="numeric" value={cash} onChange={e => setCash(e.target.value)} /></label>
      <button type="button" className="link" onClick={() => setDate(plan.asof)}>最近收盘</button>
    </div>
    {valid ? <p role="status" className="fresh setup-status">
      <strong>{start === plan.asof ? '成交账' : '同步模拟'}</strong>
      <span>初始现金 {num(budget)} 元 · 空仓</span>
      <span>{start} 收盘起算</span>
      <span>最早可执行日 {first}</span>
    </p>
      : <p className="warn setup-status">请选择有效日期，预算须在 1 元至 10 亿元之间。</p>}
    <div className="v-row setup-actions">
      <button className="primary" disabled={!valid || busy}>{busy ? '正在核对…' : '确认建账'}</button>
      <button type="button" onClick={close} disabled={busy}>取消</button>
    </div>
    <p>休市日取最近一次已收盘行情。开账前的交易不计入持仓。选历史日期会先展示同步模拟，选最近收盘会先展示成交账。</p>
    <p>预算和回单只保存在当前浏览器，计算时会发往本系统。清理浏览器或换设备前请备份。新建不会覆盖已有账户。跟投页可见时会自动尝试补齐收盘行情。</p>
    <Restore market={market} save={save} busy={busy} close={close} />
  </form>
}

function Restore({ market, save, busy, close }: Pick<V10Controls, 'market' | 'save' | 'busy'> & { close?: () => void }) {
  const [error, show] = useState('')
  async function restore(file?: File) {
    if (!file) return
    show('')
    try {
      const a: V10Profile = JSON.parse(await file.text())
      if (!!a.candidate !== (market.version === 'R32-I') || !!a.leader !== (market.version === 'R22') || typeof a.name !== 'string' || !Array.isArray(a.receipts) || !a.start_date) throw new Error()
      await save({ id: id(), revision: 0, mode: 'confirmed', expiry_after: a.expiry_after, budget: a.budget, start_date: a.start_date,
        name: a.name.slice(0, 18) + ' · 恢复', receipts: a.receipts })
      close?.()
    } catch { show('备份未导入，请检查策略版本、文件和行情覆盖范围。原账户已保留。') }
  }
  return <>
    <label className="link restore">导入跟投备份<input type="file" className="sr-only" accept=".json" disabled={busy}
      onChange={e => { void restore(e.target.files?.[0]); e.target.value = '' }} /></label>
    {error && <p role="alert" className="warn">{error}</p>}
  </>
}

function ExpiryUpdate({ account, save, asof, disabled }: {
  account: V10Profile; save: V10Controls['save']; asof: string; disabled: boolean
}) {
  if (account.expiry_after) return account.expiry_after === account.start_date ? null
    : <p className="expiry">已启用续单修正 · 保留 {account.expiry_after} 收盘及以前的计划</p>
  function activate() {
    if (window.confirm('保留截至 ' + asof + ' 收盘已生成的计划，从下个交易日收盘开始清理过期续单。建议先备份，确认启用？')) {
      void save({ ...account, expiry_after: asof }).catch(() => {})
    }
  }
  return <p className="v-row expiry">
    <span>原账户沿用原排单顺序。修正后，过期主仓余量不再阻止当晚追加。请在行情齐全、成交账核对完成后启用。</span>
    <button disabled={disabled} onClick={activate}>启用续单修正</button>
  </p>
}

function backup(a: V10Profile) {
  const link = document.createElement('a')
  link.href = URL.createObjectURL(new Blob([JSON.stringify(a)], { type: 'application/json' }))
  link.download = (a.candidate ? 'R32-I' : a.leader ? 'R22' : 'V10') + '-跟投备份-' + a.start_date + '-' + a.revision + '.json'
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(link.href), 1000)
}

export default function Accounts(props: V10Controls & { canActivate: boolean; adding: boolean; toggle: (show: boolean) => void }) {
  const { adding, toggle } = props
  const { selected: a, shelf, busy, choose, save } = props
  const archive = props.market.version !== 'R32-I'
  const recent = a?.receipts[a.receipts.length - 1]?.date
  function undo() {
    if (a && recent && window.confirm('撤回 ' + recent + ' 当天的全部回单并重新核对？其他日期不受影响。')) {
      void save({ ...a, receipts: a.receipts.filter(r => r.date !== recent) }).catch(() => {})
    }
  }
  return <section className="accounts">
    <div className="head v-row">
      {!archive && <div className="seg">
        <button disabled={busy} aria-pressed={!a && !adding} onClick={() => { toggle(false); choose('') }}>历史回测</button>
        <button disabled={busy} aria-pressed={!!a || adding} onClick={() => {
          if (a) toggle(false)
          else if (shelf.accounts.length) { toggle(false); choose(shelf.accounts[0].id) }
          else toggle(true)
        }}>我的跟投</button>
      </div>}
      {adding ? <strong>新建独立账户</strong> : a ? <>
        <select aria-label="切换跟投账户" value={a.id} disabled={busy} onChange={e => choose(e.target.value)}>
          {shelf.accounts.map(x => <option key={x.id} value={x.id}>{x.name} · {num(x.budget, 0)} 元</option>)}
        </select>
        <span>起算 {a.start_date} · 初始空仓</span>
        <div className="seg right">
          {(['confirmed', 'simulation'] as const).map(mode => <button key={mode} disabled={busy}
            aria-pressed={a.mode === mode} onClick={() => { if (mode !== a.mode) void save({ ...a, mode }).catch(() => {}) }}>
            {mode === 'confirmed' ? '成交账' : '同步模拟'}</button>)}
        </div>
        <button className="link" disabled={busy} onClick={() => backup(a)}>备份</button>
      </> : archive ? <span>本机没有可用的原账本，请导入同版本备份。</span> : <span>历史账户从 {props.market.daily[0].date} 起连续运行。跟投从自选日期和现金预算开始。</span>}
      {!adding && (archive ? <Restore market={props.market} save={save} busy={busy} /> : <button className={'primary' + (a ? '' : ' right')} disabled={busy} onClick={() => toggle(!adding)}>
        {a || shelf.accounts.length ? '新建跟投' : '从现金开始跟投'}</button>)}
    </div>
    {!archive && a && !adding && <ExpiryUpdate account={a} save={save} asof={props.market.plan.asof}
      disabled={!props.canActivate || busy} />}
    {!archive && adding && <Setup {...props} close={() => toggle(false)} />}
    {a && !adding && <div className="v-row caption">
      {a.mode === 'confirmed' ? <>
        <span>仅按已确认回单记账 · 已核对 {a.receipts.length} 笔 · 保存在本机浏览器 · 页面打开时自动补行情</span>
        {recent && <button className="link right" disabled={busy} onClick={undo}>撤回 {recent} 回单</button>}
      </> : <span>页面打开时自动补行情并按策略模拟成交，未使用个人回单。实际下单前请切回成交账核对仓位。</span>}
    </div>}
  </section>
}
