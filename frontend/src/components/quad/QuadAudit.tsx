import type { QuadAudit, QuadControl, QuadFinding, QuadPbRank } from '../../api/types'

const pct = (v: number | null | undefined, d = 1) => (v == null ? '-' : `${v >= 0 ? '+' : ''}${(v * 100).toFixed(d)}%`)

function Row({ label, value, sub, tone }: { label: string; value: string; sub?: string; tone?: 'ok' | 'warn' | 'bad' }) {
  const color = tone === 'bad' ? 'text-red-400' : tone === 'warn' ? 'text-amber-400' : 'text-gray-200'
  return (
    <div className="flex items-start justify-between gap-3 py-1 border-b border-gray-800/60 last:border-0">
      <span className="text-gray-500 shrink-0">{label}</span>
      <span className={`text-right ${color}`}>
        {value}
        {sub && <span className="block text-[10px] text-gray-600">{sub}</span>}
      </span>
    </div>
  )
}

/** 随机对照 + PB 分位前向收益检验(回答"这套买点是不是只是运气")。 */
export function QuadControlPanel({ control, pbRank }: { control: QuadControl; pbRank?: QuadPbRank }) {
  const u = control.unconditional
  const g = control.gate
  return (
    <div className="bg-gray-900 border border-gray-800 rounded-lg p-3 space-y-2">
      <div className="flex items-center gap-2 flex-wrap">
        <h3 className="text-sm font-semibold text-white">随机对照(买入时点置换检验)</h3>
        <span className="text-[11px] text-gray-500">
          保持笔数与每笔持仓天数不变, 只把买入日随机重抽 {control.design?.runs ?? 300} 次
        </span>
      </div>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-2 text-[11px]">
        {[{ k: 'A 无条件', d: u }, { k: 'B 闸门内(主口径)', d: g }].map(({ k, d }) => (
          d && (
            <div key={k} className="bg-gray-950/60 border border-gray-800 rounded p-2">
              <div className="flex items-baseline justify-between">
                <span className="text-gray-400">{k}</span>
                <span className="text-gray-200 font-semibold">
                  策略 {pct(d.strategy, 2)} → 百分位 <span className={d.percentile >= 0.9 ? 'text-green-400' : d.percentile >= 0.7 ? 'text-amber-400' : 'text-red-400'}>{(d.percentile * 100).toFixed(0)}%</span>
                </span>
              </div>
              <div className="text-gray-600 mt-1 font-mono">
                随机中位 {pct(d.median, 2)} · p10 {pct(d.p10, 2)} · p90 {pct(d.p90, 2)} · 上界 {pct(d.best, 2)}
              </div>
            </div>
          )
        ))}
      </div>
      <p className="text-[10px] text-gray-600 leading-relaxed">
        百分位 &lt;70% = 买入条件相对"随便哪天买"没有明显优势; ≥90% = 买点确实提供了择时信息。
        两套零假设同时看, 避免只挑一个好看的口径。{control.design?.note}
      </p>
      {pbRank && (
        <div className="text-[11px] text-gray-400 border-t border-gray-800 pt-2 leading-relaxed">
          <span className="text-gray-500">PB 分位 vs 未来收益(月频, Spearman 秩相关):</span>{' '}
          12 个月 {pbRank.h12 ?? '-'} · 36 个月 {pbRank.h36 ?? '-'}
          <span className="text-gray-600"> (负值=越便宜未来越好; 样本 n12={pbRank.n_12m ?? '-'} / n36={pbRank.n_36m ?? '-'})</span>
          <br />
          <span className="text-gray-500">分档均值:</span> 分位≤20% 的未来 12/36 月 {pct(pbRank.cheap_12m)} / {pct(pbRank.cheap_36m)}
          {' '}· 分位≥80% 的 {pct(pbRank.rich_12m)} / {pct(pbRank.rich_36m)}
        </div>
      )}
    </div>
  )
}

/** 价格体检: 双源比价 / 指数一致性 / 日历缺口 / 事件核对 / 全收益对照。 */
export function QuadAuditPanel({ audit, indexName }: { audit: QuadAudit; indexName: string }) {
  if (!audit || !audit.audit_at) {
    return (
      <div className="bg-gray-900 border border-gray-800 rounded-lg p-3 text-[11px] text-amber-400/80">
        尚无体检快照 — 点「全量刷新(含体检)」后会比对腾讯 vs 东财逐日收盘、ETF vs {indexName} 日收益、
        交易日历缺口, 并与天天基金公告核对分红/折算事件。
      </div>
    )
  }
  const fund = audit.events_vs_fund
  const tr = audit.tr_vs_index
  return (
    <div className="bg-gray-900 border border-gray-800 rounded-lg p-3">
      <div className="flex items-center gap-2 mb-2 flex-wrap">
        <h3 className="text-sm font-semibold text-white">数据体检</h3>
        <span className="text-[11px] text-gray-500">体检时间 {audit.audit_at} · 只做披露与告警, 不静默删数据</span>
      </div>
      <div className="text-[11px]">
        <Row label={`双源比价(腾讯 vs ${audit.alt_source ?? '东财'})`}
          value={audit.em_compared === 0 ? '未取到第二价格源' : `${audit.em_compared} 日比对 · 偏差>0.5% 共 ${audit.em_mismatch} 日`}
          sub={audit.em_mismatch > 0 ? `最大偏差 ${audit.em_max_diff_pct}% · 例 ${audit.em_examples.map(e => `${e[0]}:${e[1]}%`).join(', ')}` : '逐日收盘价一致'}
          tone={audit.em_mismatch > 0 ? 'warn' : 'ok'} />
        <Row label={`ETF vs ${indexName} 日收益`}
          value={`${audit.idx_days} 日比对 · 偏离>3pp 共 ${audit.idx_big_days} 日`}
          sub={audit.idx_big_days > 0 ? `最大 ${audit.idx_max_dev_pp}pp · 例 ${audit.idx_examples.map(e => `${e[0]}:${e[1]}pp`).join(', ')} (溢价/折价波动, 除权日已剔除) · 指数源 ${audit.idx_source ?? '-'}` : `全部在 3pp 内 · 指数源 ${audit.idx_source ?? '-'}`}
          tone={audit.idx_big_days > 5 ? 'warn' : 'ok'} />
        <Row label="交易日历缺口"
          value={`应有 ${audit.calendar_days} 日 · 缺 ${audit.gap_days} 日`}
          sub={[
            audit.gap_days > 0 ? `缺口例: ${audit.gap_examples.join(', ')}` : '无缺口',
            audit.halt_gap_days > 0 ? `折算停牌 ${audit.halt_gap_days} 日(${audit.halt_gap_examples.join(', ')})` : '',
          ].filter(Boolean).join(' · ')}
          tone={audit.gap_days > 0 ? 'warn' : 'ok'} />
        <Row label="除权事件 vs 基金公告"
          value={fund?.available
            ? `匹配 ${fund.matched_n ?? 0} 条 · 公告多 ${fund.missing_n ?? 0} · 本模块多 ${fund.extra_n ?? 0}`
            : '未取到天天基金数据'}
          sub={fund?.available
            ? [
              fund.missing && fund.missing.length ? `公告有而本模块缺: ${fund.missing.join(', ')}` : '',
              fund.extra && fund.extra.length ? `本模块有而公告无: ${fund.extra.join(', ')}` : '',
              fund.prelisting && fund.prelisting.length ? `上市前记录(不计): ${fund.prelisting.join(', ')}` : '',
            ].filter(Boolean).join(' · ') || '完全对齐'
            : undefined}
          tone={fund?.available && ((fund.missing_n ?? 0) > 0 || (fund.extra_n ?? 0) > 0) ? 'warn' : 'ok'} />
        <Row label="自建全收益 vs 官方全收益指数"
          value={tr ? `${pct(tr.etf_tr_cagr, 2)} vs ${pct(tr.index_tr_cagr, 2)} · 差 ${tr.excess_pp > 0 ? '+' : ''}${tr.excess_pp}pp/年` : '无对照指数'}
          sub={tr ? `${tr.window} · ETF 与指数全收益的差应≈(管理费+跟踪误差)±转融通出借收益` : undefined}
          tone={tr && Math.abs(tr.excess_pp) > 1.5 ? 'warn' : 'ok'} />
        <Row label="分红 / 份额折算"
          value={`分红 ${audit.div_days.length} 次 · 折算 ${audit.split_days.length} 次`}
          sub={audit.split_days.length ? `折算日: ${audit.split_days.join(', ')}` : '无折算'} />
      </div>
    </div>
  )
}

/** 结论披露(风险与边界), 与结论区同等醒目。 */
export function QuadFindings({ findings }: { findings: QuadFinding[] }) {
  const style = (lv: string) => lv === 'danger'
    ? 'bg-red-950/40 border-red-900/50 text-red-200/90'
    : lv === 'warn' ? 'bg-amber-950/30 border-amber-900/40 text-amber-200/85'
      : 'bg-gray-900/60 border-gray-800 text-gray-400'
  return (
    <div className="bg-gray-900 border border-gray-800 rounded-lg p-3">
      <h3 className="text-sm font-semibold text-white mb-2">结论与边界(必须与买卖点一起阅读)</h3>
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-1.5">
        {findings.map((f, i) => (
          <div key={i} className={`text-[11px] leading-relaxed rounded px-2 py-1.5 border ${style(f.level)}`}>
            <b>{f.title}</b><span className="text-gray-500"> · </span>{f.detail}
          </div>
        ))}
      </div>
    </div>
  )
}