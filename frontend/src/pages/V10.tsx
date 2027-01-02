import { useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import type { V10Overview, V10Profile, V10Save, V10Strategy } from '../api/types'
import { useFollowRefresh, useV10 } from '../hooks/useV10'
import Accounts from '../components/v10/Accounts'
import Positions from '../components/v10/Positions'
import SellResult from '../components/v10/SellResult'
import Receipts from '../components/v10/Receipts'
import { hasPreviousAccounts, useV10Follow } from '../hooks/useV10Follow'
import Plan from '../components/v10/Plan'
import Rules from '../components/v10/Rules'
import { Performance, Analysis } from '../components/v10/Performance'
import { Candles, History } from '../components/v10/History'
import { num, pct, rate, tone, wan } from '../components/v10/format'
import '../components/v10/workbench.css'
import '../components/v10/display.css'

const pages = ['次日计划', '回测分析', '标的 K 线', '交易明细', '策略说明']
function Summary({ data }: { data: V10Overview }) {
  const { daily, initial, summary: s } = data
  const last = daily[daily.length - 1]
  const cards = [
    [data.mode === 'confirmed' ? '记账总资产' : '模拟总资产', data.mode ? num(last.value) : wan(last.value),
      '初始 ' + (data.mode ? num(initial, 0) + ' 元' : wan(initial)), ''],
    ['累计收益', pct(s.total), '净收益 ' + (data.mode ? num(last.value - initial) + ' 元' : wan(last.value - initial)), tone(s.total)],
    [data.mode && data.daily.length < 243 ? '年化收益（短期折算）' : '年化收益', pct(s.cagr), '年化波动 ' + pct(s.volatility), tone(s.cagr ?? 0)],
    ['最大回撤', pct(s.drawdowns[0]?.mdd ?? 0), '当前回撤 ' + pct(last.drawdown), 'loss'],
    ['平仓胜率', rate(s.wins, s.closed), s.wins + ' 胜 / ' + s.closed + ' 轮 · 夏普 ' + num(s.sharpe), ''],
    [data.mode === 'confirmed' ? '记账仓位' : '模拟仓位', pct(last.exposure * 100), '平均仓位 ' + pct(s.avg), 'blue'],
  ]
  return <div className={data.mode ? "kpis personal" : "kpis"}>{cards.map(([title, value, more, color]) =>
    <div key={title}><span>{title}</span><b className={color}>{value}</b><span>{more}</span></div>)}</div>
}

function BookView({ data, unavailable, account, save, busy }: {
  data: V10Overview; unavailable: boolean; account?: V10Profile; save: V10Save; busy: boolean
}) {
  const [page, select] = useState(data.mode ? 0 : 1)
  const [savedDay, setSavedDay] = useState('')
  const [returnable, allowReturn] = useState(false)
  const nav = useRef<HTMLElement>(null)
  const origin = useRef<HTMLElement | null>(null)
  function openTab(next: number) {
    const back = next === 3 && returnable
    if (next !== 2) allowReturn(false)
    select(next)
    requestAnimationFrame(() => {
      const target = origin.current
      if (back && target?.isConnected) {
        target.scrollIntoView({ block: 'center', inline: 'nearest' })
        target.focus({ preventScroll: true })
      } else nav.current?.scrollIntoView({ block: 'start' })
    })
  }
  const [focus, set] = useState({ code: '512100', date: '' })
  function inspect(code: string, date = '') {
    set({ code, date })
    if (page === 3) {
      allowReturn(true)
    }
    openTab(2)
  }
  const last = data.daily[data.daily.length - 1]
  const previous = data.daily[data.daily.length - 2]
  const personal = data.mode === 'confirmed'
  const pending = data.awaiting?.length ?? 0
  const savedCount = savedDay && account ? account.receipts.filter(r => r.date === savedDay).length : 0
  async function confirm(profile: V10Profile) {
    setSavedDay('')
    await save(profile)
    setSavedDay(profile.receipts[profile.receipts.length - 1].date)
    openTab(0)
  }
  const change = last.value - (previous?.value ?? data.initial)
  return <>
    <nav ref={nav} aria-label="组合工作台">
      {data.mode && <div className="active-book">
        <b className={personal ? 'fresh' : 'warn'}>{personal ? '成交账' : '同步模拟'}</b>
        <span title={account?.name}>{account?.name}</span><time dateTime={last.date}>{personal ? '记账至' : '模拟至'} {last.date}</time>
      </div>}
      {pages.map((t, i) => <button key={t} aria-pressed={i === page} onClick={() => openTab(i)}>
      {i === 0 && pending ? '核对回单' : data.mode && i === 1 ? '账户分析' : t}</button>)}</nav>
    {pending > 0 && page !== 0 && <p className="notice">
      {data.awaiting?.[0].date} 有 {pending} 笔委托待核对，当前仅展示截至 {last.date} 的账本。
      <button className="link" onClick={() => openTab(0)}>继续核对</button>
    </p>}
    {page === 0 && !personal && <Summary data={data} />}
    {page === 0 && savedCount > 0 && <div className="saved-batch" role="status">
      <p>已保存 {savedDay} 的 {savedCount} 笔回单，账本已重算。</p>
      {data.orders.filter(x => x.date === savedDay && x.realized).map(x => x.realized &&
        <div className="v-row" key={x.sequence}>{data.names[x.code]} · 本笔卖出盈亏 <SellResult result={x.realized} /></div>)}
    </div>}
    {pending > 0 && account && data.awaiting ? <div hidden={page !== 0}>
      <Receipts key={account.id + account.revision + data.awaiting[0].date} data={data} profile={account}
        save={confirm} busy={busy} />
    </div> : page === 0 && <Plan data={data} inspect={inspect} unavailable={unavailable} />}
    {page <= 1 && data.mode && <div className="v-row interval">
      <strong>{data.mode === 'confirmed' ? '成交账' : '同步模拟'} · {data.daily[0].date} 至 {last.date}</strong>
      <span>{data.daily.length} 个交易日</span>
      <span>当日盈亏 <b className={tone(change)}>{num(change)} 元</b></span>
      <span>现金 {num(last.cash)}</span><span>应收 {num(last.receivable)}</span>
      <span>{new Set(Object.keys(last.units).map(c => c.slice(0, 6))).size} 只基金 · {Object.keys(last.units).length} 个批次</span>
    </div>}
    {(page === 1 || (page === 0 && personal)) && <Summary data={data} />}
    {page === 0 && <Positions data={data} inspect={inspect} />}
    {page === 0 && <Performance data={data} />}
    {page === 1 && <Analysis data={data} inspect={inspect} />}
    {page === 2 && <>
      {returnable && <button className="link return-row" onClick={() => openTab(3)}>← 返回交易明细</button>}
      <Candles {...focus} data={data} inspect={inspect} />
      <History key={focus.code} focus={focus.code} data={data} inspect={inspect} />
    </>}
    {(page === 3 || returnable) && <div hidden={page !== 3} onClickCapture={event => {
      if (event.target instanceof HTMLElement) origin.current = event.target.closest('tbody button')
    }}>
      <History data={data} inspect={inspect} />
    </div>}
    {page === 4 && <Rules data={data} />}
    <footer>模拟已扣交易费，未计市场冲击。成交账依据个人回单及模型分红规则估值，请与券商核对。系统不会自动下单。</footer>
  </>
}

function PreviousBooks({ compact = false }: { compact?: boolean }) {
  const r22 = hasPreviousAccounts('R22')
  const v10 = hasPreviousAccounts('V10')
  if (!r22 && !v10) return null
  return <div className={compact ? 'v-row old-books' : 'v-row notice'}>
    {!compact && <span>本机有旧跟投账本。持仓和回单仍在原账户，请勿按本页历史回测下单。</span>}
    {r22 && <Link className="link" to="/v10/accounts/r22">查看原 R22 跟投账本</Link>}
    {v10 && <Link className="link" to="/v10/accounts/v10">查看原 V10 跟投账本</Link>}
  </div>
}

export default function V10({ archive }: { archive?: 'R22' | 'V10' }) {
  const strategy = archive ?? 'R32-I'
  return <Workspace key={strategy} strategy={strategy} />
}

function Workspace({ strategy }: { strategy: V10Strategy }) {
  const archive = strategy !== 'R32-I'
  const { query, refresh } = useV10(strategy)
  const market = query.data
  const follow = useV10Follow(strategy, market)
  const { selected, busy, save } = follow
  const [adding, setAdding] = useState(false)
  const data = selected ? follow.query.data : archive || follow.error ? undefined : market
  const bad = query.isError || refresh.isError || !!market?.update?.failed
  useFollowRefresh(market?.plan, !!selected && !adding && !busy && !query.isError && !refresh.isPending, refresh.mutate)
  return <div className="v10">
    <header className="v-row">
      <h1>{archive ? '原跟投账本 · ' + strategy : '股金债组合 · R32-I 国债防守'}</h1>
      {archive && <Link className="link" to="/v10">返回 ETF 组合</Link>}
      {market && !archive && !selected && <span>模拟回测 {market.daily[0].date} — {market.plan.asof} · {num(market.daily.length, 0)} 个交易日</span>}
      <div className="v-row right">
        {market && <span className={bad || market.plan.blocked ? 'warn' : 'fresh'}>● 数据截至 {market.plan.asof}</span>}
        <button className="primary" disabled={busy || refresh.isPending || query.isFetching} onClick={() => refresh.mutate()}>
          {refresh.isPending ? '更新中…' : '更新行情'}</button>
      </div>
    </header>
    {market?.update?.failed && <p className="notice" role="alert">最近一次更新失败 · {market.update.message}</p>}
    {archive && <p className="notice">原跟投账本与 R32-I 分开保存，请勿合并委托。</p>}
    {!archive && !adding && !selected && !follow.error && <div className="v-row notice">
      <span>当前为历史模拟。跟投请从现金起步，选择成交账后按券商回单记账。</span>
      {follow.shelf.accounts.length > 0 && <button className="link" disabled={!market || busy || bad}
        onClick={() => follow.choose(follow.shelf.accounts[0].id)}>返回最近保存的账户 · {follow.shelf.accounts[0].name}</button>}
    </div>}
    <details className="desk-help">
      <summary>行情自动更新与分批核单说明</summary>
      <p>交易日自动更新 · 北京时间 08:50、16:50、19:50、21:50、23:50 · 服务启动补查</p>
      {market?.update?.at && <p>最近检查 {market.update.at.slice(5, 16).replace('T', ' ')} {market.update.message}</p>}
      {strategy !== 'V10' && <p>＋表示同一基金的追加批次，下单使用六位代码，按实际成交分别核对。</p>}
    </details>
    {!archive && !selected && !adding && !busy && <PreviousBooks />}
    {query.isPending && <p className="notes">核验行情、回放组合交易中…</p>}
    {(query.isError || refresh.isError) && <p role="alert" className="notice">{query.error?.message || refresh.error?.message}
      <button className="link" onClick={() => refresh.isError ? refresh.mutate() : void query.refetch()}>重试</button></p>}
    {refresh.isSuccess && <p role="status" className="fresh">{refresh.data.message}</p>}
    {market && <Accounts market={market} {...follow} adding={adding} toggle={setAdding}
      canActivate={!bad && !market.plan.blocked && !refresh.isPending && !query.isFetching && !follow.query.isFetching
        && !follow.error && data?.mode === 'confirmed' && !data.awaiting?.length && !data.plan.blocked} />}
    {!archive && !!selected && !adding && !busy && <PreviousBooks compact />}
    {follow.error && <p role="alert" className="notice">{follow.error}</p>}
    {!adding && selected && follow.query.isPending && <p className="notes">重放独立账户…</p>}
    {!adding && data && <BookView key={(selected?.id || 'base') + data.mode} data={data} account={selected}
      save={save} busy={busy || bad || refresh.isPending || follow.query.isError}
      unavailable={bad || busy || refresh.isPending || follow.query.isError || !!follow.error} />}
  </div>
}
