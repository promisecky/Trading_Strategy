import { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { fetchMaBuyBacktest, fetchMaBuyMatrix, fetchMaBuyOverview, refreshMaBuy } from '../../api/client'
import type { MaBuyExitRule, MaBuyMetrics, MaBuySignal } from '../../api/types'
import { MaBuyEquity, MaBuyKline } from './MaBuyCharts'

const pct = (v: number | null | undefined, d = 1) => (v == null ? '-' : `${v >= 0 ? '+' : ''}${(v * 100).toFixed(d)}%`)
const pp = (v: number | null | undefined, d = 2) => (v == null ? '-' : `${v >= 0 ? '+' : ''}${(v * 100).toFixed(d)}pp`)
const num = (v: number | null | undefined, d = 2) => (v == null ? '-' : v.toFixed(d))

/** 指标卡。配色语义与全站一致: A股红涨绿跌(收益类按正负着色), 风险类用琥珀/红警示 */
function Card({ label, value, sub, tone, retValue }: {
  label: string
  value: string
  sub?: string
  tone?: 'risk' | 'warn' | 'ret' | 'plain'
  retValue?: number | null
}) {
  const c = tone === 'risk' ? 'text-red-400'
    : tone === 'warn' ? 'text-amber-400'
      : tone === 'ret' ? ((retValue ?? 0) >= 0 ? 'text-red-400' : 'text-green-400')
        : 'text-white'
  return (
    <div className="bg-gray-900 border border-gray-800 rounded-lg p-2.5">
      <div className="text-[11px] text-gray-500 mb-0.5">{label}</div>
      <div className={`text-base font-bold ${c}`}>{value}</div>
      {sub && <div className="text-[10px] text-gray-600 mt-0.5 leading-tight">{sub}</div>}
    </div>
  )
}

function Btn({ active, onClick, children, title }: { active?: boolean; onClick: () => void; children: React.ReactNode; title?: string }) {
  return (
    <button onClick={onClick} title={title}
      className={`px-2 py-1 rounded border text-[11px] transition-colors ${active
        ? 'bg-sky-600/25 border-sky-500/60 text-sky-200'
        : 'bg-gray-800 border-gray-700 text-gray-400 hover:border-gray-500 hover:text-gray-200'}`}>
      {children}
    </button>
  )
}

const KIND_LABEL: Record<string, string> = { etf: '实盘ETF', index_tr: '全收益指数', index_px: '价格指数' }
const MATRIX_CODES = ['510720', 'H00151', '510880', 'H00015', 'H00922', 'H00300']

export default function MaBuyPanel() {
  const ov = useQuery({ queryKey: ['mabuyOverview'], queryFn: fetchMaBuyOverview, staleTime: 5 * 60_000 })

  const [code, setCode] = useState('510720')
  const [ma, setMa] = useState(250)
  const [exitRule, setExitRule] = useState<MaBuyExitRule>('target')
  const [target, setTarget] = useState(10)
  const [stop, setStop] = useState<number | null>(null)
  const [trail, setTrail] = useState<number | null>(10)
  const [hold, setHold] = useState<number | null>(250)
  const [signal, setSignal] = useState<MaBuySignal>('tr')
  const [years, setYears] = useState<number | null>(null)

  const range = useMemo(() => {
    if (!years) return { start: undefined, end: undefined }
    const e = new Date()
    const s = new Date()
    s.setFullYear(e.getFullYear() - years)
    return { start: s.toISOString().slice(0, 10), end: e.toISOString().slice(0, 10) }
  }, [years])

  const bt = useQuery({
    queryKey: ['mabuyBt', code, ma, exitRule, target, stop, trail, hold, signal, range.start, range.end],
    queryFn: () => fetchMaBuyBacktest({
      code, ma, exit_rule: exitRule, target, stop,
      trail: exitRule === 'trail' ? trail : null,
      hold: exitRule === 'time' ? hold : null,
      exit_ma: ma, signal, start: range.start, end: range.end,
    }),
    enabled: ov.data?.ready ?? false,
    staleTime: 5 * 60_000,
  })

  const mx = useQuery({
    queryKey: ['mabuyMatrix', range.start, range.end],
    queryFn: () => fetchMaBuyMatrix(MATRIX_CODES, [125, 250], [5, 10, 15], null, range.start, range.end),
    enabled: ov.data?.ready ?? false,
    staleTime: 10 * 60_000,
  })

  const [showFindings, setShowFindings] = useState(true)
  const instruments = ov.data?.instruments ?? []
  const opts = ov.data?.options
  const cur = instruments.find(i => i.code === code)
  const d = bt.data
  const m: MaBuyMetrics | undefined = d?.metrics
  const bm: MaBuyMetrics | undefined = d?.benchmark

  // 当前配置横幅: 防止切换标的后参数保留导致口径误读(结论默认指年线)
  const exitLabel = ((opts?.exit_rules ?? []).find(r => r.key === exitRule)?.label ?? exitRule).split('(')[0]
  const cfgBanner = `${code} ${cur?.name ?? ''} · MA${ma}${ma === 250 ? '(年线)' : ma === 125 ? '(半年线)' : ''} · 卖点: ${exitLabel}` +
    (exitRule === 'target' ? `+${target}%` : '') +
    (stop != null ? ` · 硬止损-${stop}%` : '') +
    (exitRule === 'trail' && trail != null ? ` 回撤-${trail}%` : '') +
    (exitRule === 'time' && hold != null ? ` 持仓≤${hold}日` : '') +
    ` · 信号口径: ${signal === 'tr' ? '全收益(前复权)' : '不复权(看图)'} · T+1开盘成交 · 单边0.03%` +
    (years ? ` · 近${years}年` : ' · 全部历史')

  if (ov.isLoading) return <div className="text-gray-400 text-center py-20">破线策略数据加载中...</div>
  if (ov.error) return <div className="text-red-400 text-center py-20">加载失败: {(ov.error as Error).message}</div>
  if (!ov.data?.ready) {
    return (
      <div className="bg-gray-900 border border-gray-800 rounded-lg p-8 text-center space-y-4">
        <p className="text-sm text-gray-400">破线策略库内无数据 — 点击下方按钮从数据源拉取(腾讯行情 + 中证官网, 约 1~3 分钟)</p>
        <button onClick={() => refreshMaBuy('full')} className="px-4 py-2 rounded bg-blue-600 hover:bg-blue-500 text-white text-sm">拉取数据</button>
      </div>
    )
  }

  return (
    <div className="space-y-3">
      {/* ---------------- 结论披露(不可折叠隐藏风险) ---------------- */}
      <div className="bg-red-950/30 border border-red-900/50 rounded-lg p-3">
        <div className="flex items-center gap-2">
          <span className="text-red-400 text-sm font-bold">⚠ 验证结论(六轮对抗性测试, 21.8年 × 12标的)</span>
          <button onClick={() => setShowFindings(v => !v)} className="ml-auto text-[11px] text-gray-500 hover:text-gray-300">
            {showFindings ? '收起' : '展开全部 10 条'}
          </button>
        </div>
        <p className="text-[11px] text-red-300/80 mt-1 leading-relaxed">
          长历史上本策略<b>全部卖点均跑输买入持有</b>(H00151 买持 CAGR 12.64%, 最优卖点仅 6.79%);
          "跌破年线"事件本身<b>无统计显著预测力</b>(块自助法 p=0.24~0.67);
          510720 上看到的优异表现<b>样本外 0/9 成立</b>, 属小样本运气。近4年好看是因为没有真熊市。
        </p>
        {showFindings && (
          <div className="mt-2 grid grid-cols-1 lg:grid-cols-2 gap-1.5">
            {ov.data.findings.map((f, i) => (
              <div key={i} className={`text-[11px] leading-relaxed rounded px-2 py-1.5 border ${f.level === 'danger'
                ? 'bg-red-950/40 border-red-900/50 text-red-200/90'
                : f.level === 'warn'
                  ? 'bg-amber-950/30 border-amber-900/40 text-amber-200/85'
                  : 'bg-gray-900/60 border-gray-800 text-gray-400'}`}>
                <b className={f.level === 'danger' ? 'text-red-300' : f.level === 'warn' ? 'text-amber-300' : 'text-gray-300'}>{f.title}</b>
                <span className="text-gray-500"> · </span>{f.detail}
              </div>
            ))}
          </div>
        )}
      </div>

      {/* ---------------- 参数条 ---------------- */}
      <div className="bg-gray-900 border border-gray-800 rounded-lg px-3 py-2 space-y-2 text-xs">
        <div className="flex items-center gap-2 flex-wrap">
          <span className="text-gray-500">标的:</span>
          <select value={code} onChange={e => setCode(e.target.value)}
            className="bg-gray-800 border border-gray-700 rounded px-2 py-1 text-gray-200 text-[11px]">
            {(['etf', 'index_tr', 'index_px'] as const).map(k => (
              <optgroup key={k} label={KIND_LABEL[k]}>
                {instruments.filter(i => i.kind === k && i.ready).map(i => (
                  <option key={i.code} value={i.code}>{i.code} {i.name}</option>
                ))}
              </optgroup>
            ))}
          </select>
          {cur && (
            <span className="text-[11px] text-gray-500">
              {cur.first}~{cur.last} · {cur.rows}根 · {cur.years}年
              {cur.dividends > 0 && <> · 分红{cur.dividends}次/{cur.dps_total}元 · <span className="text-amber-400/80">分红贡献{cur.dividend_contrib_pp}pp</span></>}
              {cur.ma250_from && <> · MA250起算 {cur.ma250_from}</>}
            </span>
          )}
          <span className="text-gray-600">|</span>
          <span className="text-gray-500">均线:</span>
          {(opts?.ma_windows ?? [125, 250]).map(w => (
            <Btn key={w} active={ma === w} onClick={() => setMa(w)} title={w === 250 ? '年线' : '半年线'}>
              MA{w}{w === 250 ? '(年线)' : '(半年线)'}
            </Btn>
          ))}
          <span className="text-gray-600">|</span>
          <span className="text-gray-500">信号口径:</span>
          <Btn active={signal === 'tr'} onClick={() => setSignal('tr')} title="等价软件前复权, 收益口径正确">全收益/前复权</Btn>
          <Btn active={signal === 'raw'} onClick={() => setSignal('raw')} title="不复权看图口径 — 分红会造成假跌破">不复权(看图)</Btn>
        </div>

        <div className="flex items-center gap-2 flex-wrap">
          <span className="text-gray-500">卖点:</span>
          {(opts?.exit_rules ?? []).map(r => (
            <Btn key={r.key} active={exitRule === r.key} onClick={() => setExitRule(r.key)} title={r.label}>{r.label}</Btn>
          ))}
          {exitRule === 'target' && (
            <>
              <span className="text-gray-600">|</span><span className="text-gray-500">止盈档:</span>
              {(opts?.targets ?? [5, 8, 10, 12, 15, 20, 30]).map(t => (
                <Btn key={t} active={target === t} onClick={() => setTarget(t)}>+{t}%</Btn>
              ))}
            </>
          )}
          {exitRule === 'trail' && (
            <>
              <span className="text-gray-600">|</span><span className="text-gray-500">回撤:</span>
              {(opts?.trails ?? [5, 8, 10, 15, 20]).map(t => (
                <Btn key={t} active={trail === t} onClick={() => setTrail(t)}>-{t}%</Btn>
              ))}
            </>
          )}
          {exitRule === 'time' && (
            <>
              <span className="text-gray-600">|</span><span className="text-gray-500">持仓上限:</span>
              {(opts?.holds ?? [20, 60, 120, 250]).map(t => (
                <Btn key={t} active={hold === t} onClick={() => setHold(t)}>{t}日</Btn>
              ))}
            </>
          )}
          {exitRule !== 'never' && exitRule !== 'time' && (
            <>
              <span className="text-gray-600">|</span><span className="text-gray-500">硬止损:</span>
              <Btn active={stop === null} onClick={() => setStop(null)}>无</Btn>
              {(opts?.hard_stops ?? []).filter((x): x is number => x != null).map(s => (
                <Btn key={s} active={stop === s} onClick={() => setStop(s)}>-{s}%</Btn>
              ))}
            </>
          )}
          <span className="text-gray-600">|</span>
          <span className="text-gray-500">区间:</span>
          {[['2年', 2], ['4年', 4], ['10年', 10]].map(([l, y]) => (
            <Btn key={l as string} active={years === (y as number)} onClick={() => setYears(y as number)}>近{l}</Btn>
          ))}
          <Btn active={years === null} onClick={() => setYears(null)}>全部</Btn>
          <span className="ml-auto text-[10px] text-gray-600">
            规则 {ov.data.rules_version} · 成交 T+1开盘 · 单边成本0.03% · T+1不可当日卖
          </span>
        </div>
        {cur?.note && <div className="text-[11px] text-gray-500 border-t border-gray-800 pt-1.5">{cur.note}</div>}
      </div>

      {/* ---------------- 回测结果 ---------------- */}
      {bt.isLoading ? (
        <div className="text-gray-500 text-center py-16">回测计算中...</div>
      ) : !d?.ready ? (
        <div className="bg-gray-900 border border-gray-800 rounded-lg p-8 text-center text-sm text-gray-400">{d?.hint ?? '数据不足'}</div>
      ) : (
        <>
          <div className="text-[11px] text-sky-300/90 bg-sky-950/30 border border-sky-900/50 rounded px-2.5 py-1.5 font-mono">
            当前配置: {cfgBanner}
          </div>
          {/* 指标卡片: 回撤优先 */}
          <div className="grid grid-cols-2 sm:grid-cols-4 xl:grid-cols-8 gap-2">
            <Card label="最大回撤 MDD" value={pct(m?.mdd)} tone="risk"
              sub={`买持 ${pct(bm?.mdd)} · ${m?.peak_date} → ${m?.trough_date}${m?.recover_date ? ` → ${m.recover_date} 恢复` : ' → 未恢复'}`} />
            <Card label="最长水下期" value={`${num(m?.longest_underwater_years, 1)}年`} tone={(m?.longest_underwater_years ?? 0) > 3 ? 'risk' : 'warn'}
              sub={`水下时间占比 ${((m?.underwater_pct ?? 0) * 100).toFixed(0)}% · 回本耗时 ${num(m?.mdd_years, 1)}年`} />
            <Card label="单笔最深浮亏" value={pct(m?.worst_trough)} tone="risk" sub={`最长锁定 ${num(m?.max_lock_years, 1)}年(不认输就出不来)`} />
            <Card label="总收益" value={pct(m?.total_ret)} tone="ret" retValue={m?.total_ret}
              sub={`买持 ${pct(bm?.total_ret)} · ${m && bm && m.total_ret >= bm.total_ret ? '▲跑赢' : '▼跑输'} ${pp(m?.excess_total)}`} />
            <Card label="年化 CAGR" value={pct(m?.cagr, 2)} tone="ret" retValue={m?.cagr}
              sub={`买持 ${pct(bm?.cagr, 2)} · ${pp(m?.excess_cagr)}`} />
            <Card label="Sharpe" value={num(m?.sharpe)} tone="ret" retValue={(m?.sharpe ?? 0) - (bm?.sharpe ?? 0)}
              sub={`买持 ${num(bm?.sharpe)} ${m && bm ? (m.sharpe >= bm.sharpe ? '▲' : '▼') : ''} · Calmar ${num(m?.calmar, 3)}`} />
            <Card label="交易笔数 / 胜率" value={`${m?.n_trades ?? 0} / ${((m?.win_rate ?? 0) * 100).toFixed(0)}%`}
              sub={`盈亏比 ${m?.profit_factor_inf ? '∞' : num(m?.profit_factor)} · 年均 ${num(m?.trades_per_year, 1)} 笔`} />
            <Card label="仓位暴露" value={`${((m?.exposure ?? 0) * 100).toFixed(0)}%`}
              sub={`平均持仓 ${num(m?.avg_hold_days, 0)}日 · 窗口 ${m?.years.toFixed(1)}年`} />
          </div>
          {m && m.n_trades != null && m.n_trades <= 6 && (
            <div className="text-[11px] text-amber-400/90 bg-amber-950/30 border border-amber-900/40 rounded px-2.5 py-1.5">
              ⚠ 样本量警告: 本窗口只有 {m.n_trades} 笔交易, 统计上无法区分"有效"与"运气"。
              实验已证: 510720 上跑赢的卖点搬到 9 个长历史标的后 0/9~1/9 仍成立。请把标的切到 H00151/510880 看 20 年级结论。
            </div>
          )}

          {/* K线 + 买卖点 */}
          <div className="bg-gray-900 border border-gray-800 rounded-lg p-3">
            <div className="flex items-center gap-2 mb-1 flex-wrap">
              <h3 className="text-sm font-semibold text-white">{d.code} {d.name} · K线与买卖点 · <span className="text-sky-300">MA{ma}{ma === 250 ? '年线' : ma === 125 ? '半年线' : ''} + {exitLabel}{exitRule === 'target' ? `+${target}%` : ''}</span></h3>
              <span className="text-[11px] text-gray-500">
                绿三角=买入(信号日收盘跌破 MA{ma}, 次日开盘成交) · 红 pin=卖出(标注该笔收益) · 浅绿底=持仓期
              </span>
              <span className="ml-auto text-[11px] text-gray-600">价格为等比前复权口径(与今日市场价可比)</span>
            </div>
            {d.series && <MaBuyKline series={d.series} trades={d.trades ?? []} ma={ma} group={`mabuy-${code}`} range={range} />}
          </div>

          {/* 净值 + 回撤 */}
          <div className="bg-gray-900 border border-gray-800 rounded-lg p-3">
            <div className="flex items-center gap-2 mb-1 flex-wrap">
              <h3 className="text-sm font-semibold text-white">净值曲线与回撤(水下图)</h3>
              <span className="text-[11px] text-gray-500">与上方K线联动缩放 · 红色实心=策略回撤, 灰虚线=买持回撤</span>
            </div>
            {d.series && <MaBuyEquity series={d.series} mddDate={m?.trough_date} group={`mabuy-${code}`} range={range} />}
          </div>

          {/* 逐笔交易 */}
          <div className="bg-gray-900 border border-gray-800 rounded-lg p-3 overflow-x-auto">
            <h3 className="text-sm font-semibold text-white mb-2">逐笔交易与归因 ({d.trades?.length ?? 0} 笔)</h3>
            <table className="w-full text-[11px] whitespace-nowrap">
              <thead>
                <tr className="text-gray-500 border-b border-gray-800">
                  {['信号日', '入场日', '入场价', '出场日', '出场价', '收益', '持仓', '锁定', '期间峰值', '期间谷值', '卖后20日', '卖后60日', '出场原因'].map(h => (
                    <th key={h} className="px-2 py-1 text-right font-normal">{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {(d.trades ?? []).map((t, i) => (
                  <tr key={i} className={`border-b border-gray-800/60 ${(t.ret ?? 0) < 0 ? 'text-red-300/90' : 'text-gray-300'}`}>
                    <td className="px-2 py-1 text-right text-gray-500">{t.signal_date}</td>
                    <td className="px-2 py-1 text-right">{t.entry_date}</td>
                    <td className="px-2 py-1 text-right">{num(t.entry_px, 3)}</td>
                    <td className="px-2 py-1 text-right">{t.exit_date ?? '—'}</td>
                    <td className="px-2 py-1 text-right">{t.exit_px != null ? num(t.exit_px, 3) : '—'}</td>
                    <td className={`px-2 py-1 text-right font-semibold ${(t.ret ?? 0) >= 0 ? 'text-red-400' : 'text-green-400'}`}>{pct(t.ret, 2)}</td>
                    <td className="px-2 py-1 text-right">{t.days ?? '—'}日</td>
                    <td className="px-2 py-1 text-right">{t.lock_years != null ? `${t.lock_years}年` : '—'}</td>
                    <td className="px-2 py-1 text-right">{pct(t.peak)}</td>
                    <td className="px-2 py-1 text-right text-green-400/80">{pct(t.trough)}</td>
                    <td className="px-2 py-1 text-right text-gray-500">{pct(t.drift20)}</td>
                    <td className="px-2 py-1 text-right text-gray-500">{pct(t.drift60)}</td>
                    <td className="px-2 py-1 text-right text-gray-400">{t.reason}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="text-[10px] text-gray-600 mt-1.5">
              "卖后20/60日"= 出场后标的继续涨跌(正值说明卖早了) · "期间峰值/谷值"= 持仓期内最高/最低收盘相对入场价 ·
              期末未触发出场的持仓按最新收盘价强平(原因标"数据末端强平")
            </p>
          </div>

          {/* 参数 × 标的 矩阵 */}
          <div className="bg-gray-900 border border-gray-800 rounded-lg p-3 overflow-x-auto">
            <div className="flex items-center gap-2 mb-2 flex-wrap">
              <h3 className="text-sm font-semibold text-white">回撤对比矩阵 · MA125/MA250 × 止盈5/10/15%</h3>
              <span className="text-[11px] text-gray-500">同区间跨标的横向对比(红色=劣于买持)</span>
              <span className="ml-auto text-[11px] text-gray-600">区间 {range.start ?? '全部'} → {range.end ?? '最新'}</span>
            </div>
            {mx.isLoading ? (
              <div className="text-gray-500 text-sm py-6 text-center">矩阵计算中...</div>
            ) : (
              <table className="w-full text-[11px] whitespace-nowrap">
                <thead>
                  <tr className="text-gray-500 border-b border-gray-800">
                    {['标的', 'MA', '止盈', '笔数', '胜率', '总收益', '年化', '买持年化', '超额', 'MDD', '买持MDD', '最长水下', '最长锁定', '单笔最深浮亏', 'Sharpe', '买持Sharpe', '暴露'].map(h => (
                      <th key={h} className="px-2 py-1 text-right font-normal">{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {(mx.data?.rows ?? []).map((r, i) => (
                    <tr key={i} className="border-b border-gray-800/60 text-gray-300 hover:bg-gray-800/40">
                      <td className="px-2 py-1 text-right text-gray-400">{r.code} {mx.data?.names[r.code]}</td>
                      <td className="px-2 py-1 text-right">{r.ma}</td>
                      <td className="px-2 py-1 text-right">+{r.target_pct}%</td>
                      <td className="px-2 py-1 text-right">{r.n_trades}</td>
                      <td className="px-2 py-1 text-right">{(r.win_rate * 100).toFixed(0)}%</td>
                      <td className="px-2 py-1 text-right">{pct(r.total_ret)}</td>
                      <td className="px-2 py-1 text-right">{pct(r.cagr, 2)}</td>
                      <td className="px-2 py-1 text-right text-gray-500">{pct(r.bh_cagr, 2)}</td>
                      <td className={`px-2 py-1 text-right font-semibold ${r.excess_cagr >= 0 ? 'text-red-400' : 'text-green-400'}`}>{pp(r.excess_cagr)}</td>
                      <td className="px-2 py-1 text-right text-red-300">{pct(r.mdd)}</td>
                      <td className="px-2 py-1 text-right text-gray-500">{pct(r.bh_mdd)}</td>
                      <td className={`px-2 py-1 text-right ${r.longest_underwater_years > 3 ? 'text-red-400' : 'text-amber-400/80'}`}>{num(r.longest_underwater_years, 1)}年</td>
                      <td className="px-2 py-1 text-right">{num(r.max_lock_years, 1)}年</td>
                      <td className="px-2 py-1 text-right text-green-400/80">{pct(r.worst_trough)}</td>
                      <td className={`px-2 py-1 text-right ${r.sharpe >= r.bh_sharpe ? 'text-red-400' : 'text-gray-500'}`}>{num(r.sharpe)}</td>
                      <td className="px-2 py-1 text-right text-gray-500">{num(r.bh_sharpe)}</td>
                      <td className="px-2 py-1 text-right">{(r.exposure * 100).toFixed(0)}%</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>

          {/* 数据体检 */}
          <div className="bg-gray-900 border border-gray-800 rounded-lg p-3 overflow-x-auto">
            <div className="flex items-center gap-2 mb-2">
              <h3 className="text-sm font-semibold text-white">数据源与口径体检</h3>
              <span className="text-[11px] text-gray-500">收益一律用自建等比全收益(分红按除息日前收盘再投资), 已双源交叉验证</span>
              <button onClick={() => refreshMaBuy('full')}
                className="ml-auto px-2.5 py-1 rounded text-[11px] bg-gray-800 text-gray-300 border border-gray-700 hover:border-gray-500">
                从数据源刷新
              </button>
            </div>
            <table className="w-full text-[11px] whitespace-nowrap">
              <thead>
                <tr className="text-gray-500 border-b border-gray-800">
                  {['代码', '名称', '类型', '数据源', '区间', '根数', '年数', '全收益', '价格口径', '分红贡献', '分红次数', '累计dps', 'MA250起算'].map(h => (
                    <th key={h} className="px-2 py-1 text-right font-normal">{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {instruments.map(i => (
                  <tr key={i.code} className="border-b border-gray-800/60 text-gray-300">
                    <td className="px-2 py-1 text-right">{i.code}</td>
                    <td className="px-2 py-1 text-right text-gray-400">{i.name}</td>
                    <td className="px-2 py-1 text-right">{KIND_LABEL[i.kind]}</td>
                    <td className="px-2 py-1 text-right text-gray-500">{i.source}</td>
                    <td className="px-2 py-1 text-right text-gray-500">{i.first}~{i.last}</td>
                    <td className="px-2 py-1 text-right">{i.rows}</td>
                    <td className="px-2 py-1 text-right">{i.years ?? '-'}</td>
                    <td className="px-2 py-1 text-right text-red-400">{pct(i.tr_total_ret)}</td>
                    <td className="px-2 py-1 text-right text-gray-500">{pct(i.price_total_ret)}</td>
                    <td className="px-2 py-1 text-right text-amber-400/80">{i.dividend_contrib_pp != null ? `${i.dividend_contrib_pp}pp` : '-'}</td>
                    <td className="px-2 py-1 text-right">{i.dividends || '-'}</td>
                    <td className="px-2 py-1 text-right">{i.dps_total || '-'}</td>
                    <td className="px-2 py-1 text-right text-gray-500">{i.ma250_from ?? '不足250根'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="text-[10px] text-gray-600 mt-1.5 space-y-0.5">
              <p>· 腾讯 qfq 对多数 ETF 是<b>减法复权</b>, 直接用其百分比收益会系统性夸大(510880 的 19.7 年真实 +144% 会被算成 +686%), 故本模块自建等比全收益序列。</p>
              <p>· 分红由腾讯 (raw−qfq) 阶梯差反推, 并用天天基金"累计净值−单位净值"跳变交叉验证(510720 30/30、510880 19/19 完全对齐)。</p>
              <p>· 指数取中证官网(权威); 腾讯指数序列不可信(000824 在 2018-08 有大段冻结)。全收益指数只给收盘价, OHLC 由同日价格指数日内形态等比重建。</p>
              <p>· 脏数据判据 = 原始价日涨跌与跟踪指数同区间偏离 &gt;15pp(510880 的 2008-01-02 已剔除); 不用"qfq≤0"判脏(减法复权在深跌期产生合法负值)。</p>
              {ov.data.last_refresh && <p>· 最近刷新: {ov.data.last_refresh.refreshed_at} · 成功 {(ov.data.last_refresh.ok ?? []).length} 个 · 失败 {(ov.data.last_refresh.errors ?? []).length} 个</p>}
              {ov.data.seeded_at && <p>· 首次建库(已验证缓存种子): {ov.data.seeded_at}</p>}
            </div>
          </div>
        </>
      )}
    </div>
  )
}
