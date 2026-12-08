import type { QuadBacktest, QuadMetrics } from '../../api/types'

const pct = (v: number | null | undefined, d = 1) => (v == null ? '-' : `${v >= 0 ? '+' : ''}${(v * 100).toFixed(d)}%`)
const num = (v: number | null | undefined, d = 2) => (v == null ? '-' : v.toFixed(d))

function Card({ label, value, sub, tone, ret }: {
  label: string
  value: string
  sub?: string
  tone?: 'risk' | 'warn' | 'ret' | 'plain'
  ret?: number | null
}) {
  const c = tone === 'risk' ? 'text-red-400'
    : tone === 'warn' ? 'text-amber-400'
      : tone === 'ret' ? ((ret ?? 0) >= 0 ? 'text-red-400' : 'text-green-400')
        : 'text-white'
  return (
    <div className="bg-gray-900 border border-gray-800 rounded-lg p-2.5">
      <div className="text-[11px] text-gray-500 mb-0.5">{label}</div>
      <div className={`text-base font-bold ${c}`}>{value}</div>
      {sub && <div className="text-[10px] text-gray-600 mt-0.5 leading-tight">{sub}</div>}
    </div>
  )
}

/** 当前状态: 逐条条件打勾(差哪一条一目了然) + 持仓浮盈。 */
export function QuadStatePanel({ data }: { data: QuadBacktest }) {
  const s = data.state
  const m = data.metrics
  return (
    <div className="bg-gray-900 border border-gray-800 rounded-lg p-3">
      <div className="flex items-center gap-2 flex-wrap mb-2">
        <h3 className="text-sm font-semibold text-white">当前状态 · {s.as_of}</h3>
        <span className={`px-2 py-0.5 rounded text-[11px] ${s.in_pos ? 'bg-red-950/60 text-red-300 border border-red-900' : 'bg-gray-800 text-gray-300 border border-gray-700'}`}>
          {s.in_pos ? `持仓中 · 成本 ${s.entry_px} · 浮盈 ${pct(s.pnl, 2)} · 已持 ${s.hold_days} 日` : '空仓'}
        </span>
        <span className="text-[11px] text-gray-500">
          收盘 {s.close}(真实 {s.raw_close})
          {s.pb_pct != null && (
            <>
              {' '}· PB {s.pb} · 分位 {(s.pb_pct * 100).toFixed(1)}%
              <span className="text-gray-600">（月频值 {s.pb_asof}，{s.pb_effective_from}~{s.pb_effective_to} 有效）</span>
            </>
          )}
          {s.vol60 != null && <> · 近60日年化波动 {(s.vol60 * 100).toFixed(0)}%</>}
          {s.weight < 0.999 && <> · 仓位 {(s.weight * 100).toFixed(0)}%</>}
        </span>
        <span className="ml-auto text-[11px] text-gray-600">
          规则 {data.rules_version} · T+1 开盘成交 · 单边 {data.cost * 100}%
        </span>
      </div>
      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-1.5">
        {s.conditions.map(c => (
          <div key={c.key} className={`text-[11px] rounded px-2 py-1.5 border ${c.ok
            ? 'bg-green-950/30 border-green-900/50 text-green-200/90'
            : 'bg-gray-950/60 border-gray-800 text-gray-400'}`}>
            <div className="flex items-center gap-1.5">
              <span className={c.ok ? 'text-green-400' : 'text-gray-600'}>{c.ok ? '✓' : '○'}</span>
              <span>{c.label}</span>
            </div>
            <div className="text-[10px] text-gray-500 mt-0.5 pl-4">{c.value}</div>
          </div>
        ))}
      </div>
      {data.kind === 'valuation' && data.weight_hint < 1 && (
        <p className="text-[11px] text-amber-400/80 mt-2">
          仓位提示: 本标的建议仓位约 {data.weight_hint.toFixed(1)}× 沪深300(回测按单标的满仓展示, 便于横向比较)。
        </p>
      )}
      {data.params.weight_mode === 'vol_target' && (
        <p className="text-[11px] text-amber-400/80 mt-2">
          仓位口径: 入场按 min(100%, {(Number(data.params.vol_target) * 100).toFixed(0)}% ÷ 近{String(data.params.vol_window ?? 60)}日年化波动)
          缩放, 持仓期间不调仓; 因此收益/回撤不能与满仓标的直接比大小。
        </p>
      )}
      <p className="text-[10px] text-gray-600 mt-1.5">
        回测窗口 {m.start}~{m.end} · {m.years.toFixed(1)} 年 · 期末净值 {num(m.total_ret + 1, 3)} · 持有期占比 {(m.exposure * 100).toFixed(0)}%
      </p>
    </div>
  )
}

/** 指标卡: 回撤/水下期优先, 与买入持有逐项对照。 */
export function QuadMetricCards({ m, b }: { m: QuadMetrics; b: QuadMetrics }) {
  return (
    <>
      <div className="grid grid-cols-2 sm:grid-cols-4 xl:grid-cols-8 gap-2">
        <Card label="最大回撤 MDD" value={pct(m.mdd)} tone="risk"
          sub={`买持 ${pct(b.mdd)} · ${m.trough_date}`} />
        <Card label="单笔最深浮亏" value={pct(m.worst_trough)} tone="risk"
          sub={`最长锁定 ${m.max_hold_years.toFixed(1)}年 · 最长水下 ${m.longest_underwater_years.toFixed(1)}年`} />
        <Card label="年化 CAGR" value={pct(m.cagr, 2)} tone="ret" ret={m.cagr}
          sub={`买持 ${pct(b.cagr, 2)} · 超额 ${(m.excess_cagr * 100).toFixed(2)}pp`} />
        <Card label="总收益" value={pct(m.total_ret)} tone="ret" ret={m.total_ret}
          sub={`买持 ${pct(b.total_ret)}`} />
        <Card label="Sharpe / Sortino" value={`${num(m.sharpe)} / ${num(m.sortino)}`} tone="ret" ret={m.sharpe - b.sharpe}
          sub={`买持 ${num(b.sharpe)} · Calmar ${num(m.calmar)}`} />
        <Card label="年化波动" value={pct(m.vol, 1)} sub={`买持 ${pct(b.vol, 1)} · 暴露 ${(m.exposure * 100).toFixed(0)}%`} />
        <Card label="交易笔数 / 胜率" value={`${m.n_trades} / ${(m.win_rate * 100).toFixed(0)}%`}
          sub={`年均 ${m.trades_per_year.toFixed(1)} 笔 · 平均持仓 ${m.avg_hold_days.toFixed(0)} 日`} />
        <Card label="盈亏比 / 期望" value={`${m.profit_factor_inf ? '∞' : num(m.profit_factor)} / ${pct(m.expectancy, 2)}`}
          sub={`均盈 ${pct(m.avg_win)} · 均亏 ${pct(m.avg_loss)}`} />
      </div>
      {m.n_trades <= 8 && (
        <div className="text-[11px] text-amber-400/90 bg-amber-950/30 border border-amber-900/40 rounded px-2.5 py-1.5">
          ⚠ 样本量警告: 仅 {m.n_trades} 笔交易, 统计上无法区分"有效"与"运气"; 请结合下方随机对照与数据体检阅读。
        </div>
      )}
    </>
  )
}