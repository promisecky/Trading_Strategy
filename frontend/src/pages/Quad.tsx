import { useMemo, useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { fetchQuadActions, fetchQuadBacktest, fetchQuadOverview, fetchQuadScheduled, refreshQuad } from '../api/client'
import { QuadControlPanel, QuadAuditPanel, QuadFindings } from '../components/quad/QuadAudit'
import { QuadEquity, QuadKline } from '../components/quad/QuadCharts'
import { QuadActionBar, QuadGuidanceCard } from '../components/quad/QuadGuidance'
import { QuadMetricCards, QuadStatePanel } from '../components/quad/QuadStatePanel'
import { QuadEvents, QuadTrades } from '../components/quad/QuadTrades'
import type { KlineCfg } from '../components/quad/quadOption'

const KIND_LABEL = { valuation: '估值回归', trend: '趋势确认' } as const

export default function Quad() {
  const [code, setCode] = useState('510300')
  const ov = useQuery({
    queryKey: ['quadOverview'],
    queryFn: fetchQuadOverview,
    staleTime: 60_000,
    refetchInterval: (q) => ((q.state.data as { refresh?: { running: boolean } } | undefined)?.refresh?.running ? 4000 : false),
  })
  const client = useQueryClient()
  const refresh = useMutation({
    mutationFn: refreshQuad,
    onSuccess: async () => {
      await client.invalidateQueries({ queryKey: ['quadOverview'] })
    },
  })
  const running = !!ov.data?.refresh.running || refresh.isPending
  const stamp = [ov.data?.last_refresh?.at, ov.data?.instruments.map(i => i.last)]
  const bt = useQuery({
    queryKey: ['quadBacktest', code, ...stamp],
    queryFn: () => fetchQuadBacktest(code),
    enabled: !!ov.data?.ready && !running,
    staleTime: 5 * 60_000,
    refetchOnWindowFocus: false,
  })
  const sched = useQuery({ queryKey: ['quadScheduled'], queryFn: fetchQuadScheduled, staleTime: 60_000 })
  const acts = useQuery({
    queryKey: ['quadActions', ...stamp],
    enabled: !!ov.data?.ready && !running,
    queryFn: fetchQuadActions,
    staleTime: 60_000,
    refetchInterval: ov.data?.refresh.running ? 6000 : false,
  })

  const inst = ov.data?.instruments.find(i => i.code === code)
  const d = bt.data
  const cfg: KlineCfg = useMemo(() => ({
    kind: inst?.kind ?? 'valuation',
    fast: inst?.kind === 'trend' ? Number(d?.params.fast_ma ?? 60) : Number(d?.params.ma ?? 250),
    slow: inst?.kind === 'trend' ? Number(d?.params.slow_ma ?? 200) : null,
    buyPct: d?.params.buy_pct as number | undefined,
    sellPct: d?.params.sell_pct as number | undefined,
    confirmDays: d?.params.confirm_days as number | undefined,
  }), [inst, d])

  const start = (full: boolean) => refresh.mutate(full)
  const failed = ov.isError || acts.isError || refresh.isError || !!ov.data?.refresh.error
  const partial = acts.data?.items.some(i => !i.ready || !i.action || i.error || !i.as_of
    || i.as_of !== ov.data?.instruments.find(x => x.code === i.code)?.last)
  const inconsistent = new Set(acts.data?.items.map(i => i.as_of)).size > 1
    || new Set(acts.data?.items.map(i => i.code)).size !== acts.data?.items.length
  const blocked = inconsistent || running || failed || !acts.data?.items.length || partial
    || acts.data?.items.length !== ov.data?.instruments.length
  if (ov.isLoading) return <p role="status">正在核对四只 ETF 的行情…</p>
  if (ov.isError) return <button onClick={() => void ov.refetch()}>行情读取失败，点击重试</button>

  return (
    <div className="space-y-3">
      <div className="flex items-start gap-3 flex-wrap">
        <div>
          <h2 className="text-lg font-bold text-white">四宽基 · 估值与趋势</h2>
          <p className="text-xs text-gray-500 mt-1">
            沪深300/中证500 = 估值回归(赚 PB 分位极端偏离后的均值回归); 创业板50/科创50 = 趋势确认(赚少数几段大趋势).
            先核对执行日期，点选标的查看触发原因。各标的独立计算，仓位请按各自预算核对。
          </p>
        </div>
        <div className="ml-auto flex gap-2 flex-wrap text-xs">
          <button onClick={() => start(false)} disabled={running}
            className="px-3 py-1.5 rounded bg-gray-800 text-gray-200 border border-gray-700 hover:border-gray-500 disabled:opacity-50">
            增量刷新(日更)
          </button>
          <button onClick={() => start(true)} disabled={running}
            className="px-3 py-1.5 rounded bg-sky-600/20 text-sky-200 border border-sky-600/50 hover:bg-sky-600/30 disabled:opacity-50">
            全量刷新 + 数据体检
          </button>
        </div>
      </div>

      {/* 首屏: 下一交易日操作指引(四标的汇总) */}
      {refresh.data?.reason && <p role="status">{refresh.data.reason}</p>}
      {blocked ? <p role="status" className="text-amber-300 text-sm">
        {failed ? '更新或操作指引读取失败' : running || acts.isFetching ? '正在更新' : '行情或信号未齐'}，暂停展示操作指引。
        {failed && <button className="underline" onClick={() => { refresh.reset(); void acts.refetch(); void ov.refetch() }}>重新读取</button>}
      </p> : <QuadActionBar data={acts.data} code={code} onSelect={setCode} />}

      {/* 状态条: 数据/调度 */}
      <div className="bg-gray-900 border border-gray-800 rounded-lg px-3 py-2 text-[11px] text-gray-500 flex items-center gap-3 flex-wrap">
        <span>数据截至: {(ov.data?.instruments ?? []).map(i => `${i.code} ${i.last ?? '-'}`).join(' · ') || '-'}</span>
        <span className="text-gray-700">|</span>
        <span>
          PB(实时预览，不参与信号): {Object.entries(ov.data?.pb ?? {}).map(([k, v]) => `${k} ${v.last ?? '-'} (PB ${v.pb ?? '-'}, 分位 ${v.pct_now != null ? (v.pct_now * 100).toFixed(1) + '%' : '-'})`).join(' · ') || '-'}
        </span>
        {ov.data?.refresh.running && <span className="text-amber-400">刷新中… {ov.data.refresh.started_at}</span>}
        {ov.data?.refresh.error && <span className="text-red-400">刷新失败: {ov.data.refresh.error}</span>}
        {ov.data?.last_refresh && (
          <span className="ml-auto">最近刷新 {ov.data.last_refresh.at} · {ov.data.last_refresh.full ? '全量(含体检)' : '增量'}</span>
        )}
        <span className="text-gray-700">|</span>
        <span>自动: {(sched.data ?? []).map(t => `${t.label.split('·').pop()} ${t.schedule.split('·')[0]}`).join(' / ') || '每日 16:20 增量 + 17-23 点巡检'}</span>
      </div>

      {/* 标的切换 */}
      <div className="flex gap-1 border-b border-gray-800 flex-wrap">
        {(ov.data?.instruments ?? []).map(i => (
          <button key={i.code} onClick={() => setCode(i.code)}
            className={`px-4 py-2 text-sm transition-colors ${code === i.code
              ? 'text-white border-b-2 border-sky-500' : 'text-gray-500 hover:text-gray-300'}`}>
            {i.code} {i.name}
            <span className="ml-1.5 text-[10px] text-gray-600">{KIND_LABEL[i.kind]}</span>
            {!i.ready && <span className="ml-1 text-[10px] text-amber-500">未建库</span>}
          </button>
        ))}
      </div>

      {!ov.data?.ready ? (
        <div className="bg-gray-900 border border-gray-800 rounded-lg p-8 text-center space-y-4">
          <p className="text-sm text-gray-400">
            四标的库内无数据 — 点「全量刷新 + 数据体检」首次建库(腾讯行情 + 中证/东财指数 + 乐咕月频 PB, 约 2~3 分钟)
          </p>
          <button onClick={() => start(true)} className="px-4 py-2 rounded bg-blue-600 hover:bg-blue-500 text-white text-sm">
            拉取数据
          </button>
        </div>
      ) : (
        <>
          {/* 第一性原理 + 规则 */}
          {inst && (
            <div className="bg-gray-900 border border-gray-800 rounded-lg p-3 space-y-1.5">
              <div className="text-xs text-gray-300 leading-relaxed">
                <span className="text-sky-400 font-semibold">{inst.code} {inst.name} · {KIND_LABEL[inst.kind]}</span>
                <span className="text-gray-600"> · 跟踪 {inst.index_name}</span>
                <p className="text-gray-400 mt-1">{inst.thesis}</p>
              </div>
              <div className="text-[11px] text-sky-200/90 bg-sky-950/30 border border-sky-900/50 rounded px-2.5 py-1.5">
                <b>规则</b>: {inst.rule_text}
              </div>
              <p className="text-[11px] text-gray-500">{inst.note}</p>
            </div>
          )}

          {bt.isLoading ? (
            <div className="text-gray-400 text-center py-16">回测计算中(含 300 次随机对照, 首次约 3~8 秒)…</div>
          ) : bt.error ? (
            <div className="text-red-400 text-center py-16">加载失败: {(bt.error as Error).message}</div>
          ) : !d?.ready ? (
            <div className="bg-gray-900 border border-gray-800 rounded-lg p-8 text-center text-sm text-gray-400">
              {d?.hint ?? '数据不足'}
            </div>
          ) : (
            <>
              {!blocked && d.state.as_of === inst?.last && <QuadGuidanceCard data={d} />}
              <QuadStatePanel data={d} />
              <QuadMetricCards m={d.metrics} b={d.benchmark} />

              <div className="bg-gray-900 border border-gray-800 rounded-lg p-3">
                <div className="flex items-center gap-2 mb-1 flex-wrap">
                  <h3 className="text-sm font-semibold text-white">
                    {d.code} {d.name} · K线与买卖点
                    <span className="text-sky-300 ml-1">
                      {d.kind === 'valuation'
                        ? `MA${cfg.fast} + PB 分位(${((d.params.buy_pct as number) * 100).toFixed(0)}/${((d.params.sell_pct as number) * 100).toFixed(0)})`
                          + (d.params.confirm_days ? ` + ${d.params.confirm_days}日确认` : '')
                        : `MA${cfg.fast} + MA${cfg.slow} 闸门 + ${d.params.confirm_days}日确认`}
                      {d.params.trail_arm ? ` + 浮盈保护(${(Number(d.params.trail_arm) * 100).toFixed(0)}%/${(Number(d.params.trail_draw) * 100).toFixed(0)}%)` : ''}
                      {d.params.atr_mult ? ` + ATR闸(${d.params.atr_mult}×ATR${d.params.atr_window ?? 14})` : ''}
                      {d.params.weight_mode === 'vol_target' ? ` + ${(Number(d.params.vol_target) * 100).toFixed(0)}%目标波动` : ''}
                    </span>
                  </h3>
                  <span className="text-[11px] text-gray-500">
                    青点「买」=次日开盘买入 · 品红点「卖 xx%」=次日开盘卖出 · 浅底=持仓期 · 副图: {d.kind === 'valuation' ? 'PB 分位' : 'MA200 斜率'}
                  </span>
                  <span className="ml-auto text-[11px] text-gray-600">价格为等比前复权(与今日市场价可比)</span>
                </div>
                <QuadKline series={d.series} trades={d.trades} cfg={cfg} />
                {d.kind === 'valuation' && (
                  <p className="text-[10px] text-gray-600 mt-1 leading-relaxed">
                    注：PB 分位为指数<b>月频</b>估值（乐咕，2005 起）：每个自然月只有月末一个值，且"上一完整月"的值在<b>次月</b>才生效（避免前视），
                    所以副图是"水平段 + 月末跳一格"，蓝点=月更点，不是数据停了。当月实时 PB 见顶部状态条，仅预览、不参与信号。
                  </p>
                )}
              </div>

              <div className="bg-gray-900 border border-gray-800 rounded-lg p-3">
                <div className="flex items-center gap-2 mb-1 flex-wrap">
                  <h3 className="text-sm font-semibold text-white">净值与回撤(水下图)</h3>
                  <span className="text-[11px] text-gray-500">与上方 K 线联动缩放 · 红色=策略回撤, 灰虚线=买持回撤</span>
                </div>
                <QuadEquity series={d.series} mddTrough={d.metrics.trough_date} />
              </div>

              <QuadTrades trades={d.trades} />
              <div className="grid grid-cols-1 xl:grid-cols-2 gap-3">
                <QuadEvents events={d.events} />
                <QuadControlPanel control={d.control} pbRank={d.pb_rank} />
              </div>
              <QuadAuditPanel audit={d.audit} indexName={d.index_name} />
              <QuadFindings findings={d.findings} />
            </>
          )}
        </>
      )}
    </div>
  )
}