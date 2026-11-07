import { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import ReactECharts from 'echarts-for-react'
import {
  fetchBottomOverview, fetchBottomSeries, fetchBottomBacktest, fetchBottomScheduled, refreshBottom,
} from '../api/client'
import type { BottomMetrics } from '../api/types'

const RULE_LABEL: Record<string, string> = {
  tranche_exit_bond: '主规则: 区内每跌5%加仓+二级债基底仓(区结束清仓)',
  tranche_recross_v1_exit_bond: 'v1对照: 每次重新跌破加仓+债基底仓',
  tranche_exit_cash: '区内加仓+现金底仓(区结束清仓)',
  zone_exit_cash: '仅区首买入(区结束清仓)',
  tranche_hold250_cash: '区内加仓(持有250交易日)',
}

function StatCard({ label, value, sub, tone }: {
  label: string
  value: string
  sub?: string
  tone?: 'green' | 'red' | 'gray'
}) {
  const color = tone === 'green' ? 'text-green-400' : tone === 'red' ? 'text-red-400' : 'text-white'
  return (
    <div className="bg-gray-900 border border-gray-800 rounded-lg p-3">
      <div className="text-xs text-gray-500 mb-1">{label}</div>
      <div className={`text-lg font-bold ${color}`}>{value}</div>
      {sub && <div className="text-[11px] text-gray-500 mt-0.5">{sub}</div>}
    </div>
  )
}

const pct = (v: number, sign = true) => `${sign && v > 0 ? '+' : ''}${v.toFixed(2)}%`

export default function Bottom() {
  const [tab, setTab] = useState<'chart' | 'backtest' | 'episodes' | 'admin'>('chart')
  const [win, setWin] = useState<'10y' | 'full'>('10y')
  const [refreshing, setRefreshing] = useState(false)

  const ovQ = useQuery({ queryKey: ['bottomOverview'], queryFn: fetchBottomOverview, staleTime: 5 * 60_000, refetchOnWindowFocus: false })
  const seriesQ = useQuery({ queryKey: ['bottomSeries'], queryFn: fetchBottomSeries, staleTime: 5 * 60_000, refetchOnWindowFocus: false })
  const btQ = useQuery({ queryKey: ['bottomBacktest', win], queryFn: () => fetchBottomBacktest(win), staleTime: 5 * 60_000, refetchOnWindowFocus: false })
  const schQ = useQuery({ queryKey: ['bottomScheduled'], queryFn: fetchBottomScheduled, staleTime: 60_000 })

  const ov = ovQ.data
  const st = ov?.state
  const m: BottomMetrics | undefined = ov?.metrics.headline_win10

  const lineOption = useMemo(() => {
    const pts = seriesQ.data?.points ?? []
    const eps = seriesQ.data?.episodes ?? []
    return {
      backgroundColor: 'transparent',
      tooltip: { trigger: 'axis' },
      legend: { data: ['沪深300全收益(归一)', '二级债基(归一)'], textStyle: { color: '#9ca3af' } },
      grid: { left: 50, right: 20, top: 40, bottom: 60 },
      xAxis: { type: 'category', data: pts.map(p => p.d), axisLabel: { color: '#6b7280' } },
      yAxis: { type: 'value', axisLabel: { color: '#6b7280' }, splitLine: { lineStyle: { color: '#1f2937' } } },
      dataZoom: [{ type: 'inside' }, { type: 'slider', height: 18, bottom: 10 }],
      series: [
        {
          name: '沪深300全收益(归一)', type: 'line', showSymbol: false, lineStyle: { width: 1.2, color: '#e5e7eb' },
          data: pts.map(p => p.e),
          markArea: {
            silent: true, itemStyle: { color: 'rgba(74,222,128,0.10)' },
            data: eps.map(e => [{ xAxis: e.start }, { xAxis: e.end }]),
          },
        },
        { name: '二级债基(归一)', type: 'line', showSymbol: false, lineStyle: { width: 1.2, color: '#a78bfa' }, data: pts.map(p => p.b) },
      ],
    }
  }, [seriesQ.data])

  const curveOption = useMemo(() => {
    const c = btQ.data?.curve ?? []
    return {
      backgroundColor: 'transparent',
      tooltip: { trigger: 'axis' },
      grid: { left: 50, right: 20, top: 30, bottom: 50 },
      xAxis: { type: 'category', data: c.map(p => p.d), axisLabel: { color: '#6b7280' } },
      yAxis: { type: 'value', axisLabel: { color: '#6b7280' }, splitLine: { lineStyle: { color: '#1f2937' } } },
      dataZoom: [{ type: 'inside' }, { type: 'slider', height: 18, bottom: 10 }],
      series: [{ name: '策略净值', type: 'line', showSymbol: false, lineStyle: { width: 1.4, color: '#4ade80' }, areaStyle: { color: 'rgba(74,222,128,0.08)' }, data: c.map(p => p.v) }],
    }
  }, [btQ.data])

  const doRefresh = async () => {
    setRefreshing(true)
    try {
      await refreshBottom()
      await Promise.all([ovQ.refetch(), seriesQ.refetch(), btQ.refetch()])
    } finally {
      setRefreshing(false)
    }
  }

  const tabs = [
    { id: 'chart', label: '双线对照' },
    { id: 'backtest', label: '回测' },
    { id: 'episodes', label: '底部区' },
    { id: 'admin', label: '任务' },
  ] as const

  return (
    <div>
      <div className="flex flex-wrap items-center gap-3 mb-4">
        <h1 className="text-xl font-bold text-white">寻底 · 300全收益 vs 二级债基</h1>
        {st && (
          st.in_zone ? (
            <span className="px-2 py-0.5 rounded text-xs font-medium text-green-400 bg-green-400/10">
              底部区中 · 自 {st.zone_start} · 第 {st.zone_days} 天{st.tranche_today ? ' · 今日加仓信号' : ''}
            </span>
          ) : (
            <span className="px-2 py-0.5 rounded text-xs font-medium text-gray-400 bg-gray-400/10">
              非底部区 · 比率 {st.ratio.toFixed(3)}
            </span>
          )
        )}
        <span className="text-xs text-gray-500">
          数据截至 {ov?.last_date ?? '-'} · 基日 {ov?.base_date ?? '-'} · {ov?.rules_version}
        </span>
        <button
          onClick={doRefresh}
          disabled={refreshing}
          className="ml-auto px-2.5 py-1 rounded text-xs bg-gray-800 text-gray-300 hover:bg-gray-700 disabled:opacity-50"
        >
          {refreshing ? '刷新中…' : '刷新数据'}
        </button>
      </div>

      <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-3 mb-4">
        <StatCard label="策略累计(近10年)" value={m ? pct(m.total_pct) : '-'} tone="green" sub="区内跌5%加仓+债基底仓" />
        <StatCard label="策略年化(近10年)" value={m ? pct(m.cagr_pct, false) : '-'} tone="green"
          sub={`夏普 ${m?.sharpe.toFixed(2)} · 波动 ${m?.vol_pct.toFixed(1)}%`} />
        <StatCard label="最大回撤" value={m ? `${m.maxdd_pct.toFixed(1)}%` : '-'} tone="red"
          sub={`卡玛 ${m?.calmar.toFixed(2)}`} />
        <StatCard label="胜率" value={m ? `${m.win_pct.toFixed(0)}%` : '-'} sub={`${m?.rounds ?? 0} 往返`} />
        <StatCard label="300TR买入持有" value={ov ? pct(ov.metrics.baseline_eq_win10.cagr_pct, false) : '-'}
          sub={`年化 · 回撤 ${ov?.metrics.baseline_eq_win10.maxdd_pct.toFixed(1)}%`} />
        <StatCard label="二级债基持有" value={ov ? pct(ov.metrics.baseline_bond_win10.cagr_pct, false) : '-'}
          sub={`年化 · 回撤 ${ov?.metrics.baseline_bond_win10.maxdd_pct.toFixed(1)}%`} />
      </div>

      <div className="flex gap-1 mb-4">
        {tabs.map(t => (
          <button
            key={t.id}
            onClick={() => setTab(t.id)}
            className={`px-3 py-1.5 rounded text-sm ${tab === t.id ? 'bg-gray-800 text-white font-medium' : 'text-gray-400 hover:text-white'}`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {tab === 'chart' && (
        <div className="bg-gray-900 border border-gray-800 rounded-lg p-3">
          <div className="text-xs text-gray-500 mb-2">
            同基日({seriesQ.data?.base_date ?? '-'})归一化双线; 绿色阴影=底部区(跌破确认→区结束)。
            规则: 跌破持续 {ov?.params.confirm_days} 天入区, 区内每跌 {ov?.params.add_step_pct ?? 5}% 加仓 {((ov?.params.alloc_per_entry ?? 0) * 100).toFixed(0)}% 权益,
            连续 {ov?.params.gap_days} 天站回上方清仓(信号次日收盘成交)。
          </div>
          {seriesQ.data ? <ReactECharts option={lineOption} style={{ height: 460 }} notMerge /> : <div className="text-gray-500 text-sm p-8">加载中…</div>}
        </div>
      )}

      {tab === 'backtest' && btQ.data && (
        <div className="space-y-4">
          <div className="flex items-center gap-2">
            <span className="text-xs text-gray-500">窗口:</span>
            {(['10y', 'full'] as const).map(w => (
              <button key={w} onClick={() => setWin(w)}
                className={`px-2 py-1 rounded text-xs ${win === w ? 'bg-gray-800 text-white' : 'text-gray-400'}`}>
                {w === '10y' ? '近10年' : '全期'}
              </button>
            ))}
            <span className="text-xs text-gray-600">起 {btQ.data.start} · 未扣成本</span>
          </div>
          <div className="bg-gray-900 border border-gray-800 rounded-lg overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-gray-500 text-xs border-b border-gray-800">
                  <th className="text-left px-3 py-2">规则</th>
                  <th className="text-right px-3 py-2">累计</th>
                  <th className="text-right px-3 py-2">年化</th>
                  <th className="text-right px-3 py-2">夏普</th>
                  <th className="text-right px-3 py-2">最大回撤</th>
                  <th className="text-right px-3 py-2">往返</th>
                  <th className="text-right px-3 py-2">胜率</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(btQ.data.rules).map(([k, r]) => (
                  <tr key={k} className="border-b border-gray-800/60 text-gray-300">
                    <td className="px-3 py-2">{RULE_LABEL[k] ?? k}</td>
                    <td className={`px-3 py-2 text-right ${r.metrics.total_pct >= 0 ? 'text-red-400' : 'text-green-400'}`}>{pct(r.metrics.total_pct)}</td>
                    <td className="px-3 py-2 text-right">{pct(r.metrics.cagr_pct, false)}</td>
                    <td className="px-3 py-2 text-right">{r.metrics.sharpe.toFixed(2)}</td>
                    <td className="px-3 py-2 text-right">{r.metrics.maxdd_pct.toFixed(1)}%</td>
                    <td className="px-3 py-2 text-right">{r.metrics.rounds}</td>
                    <td className="px-3 py-2 text-right">{r.metrics.win_pct.toFixed(0)}%</td>
                  </tr>
                ))}
                <tr className="text-gray-500">
                  <td className="px-3 py-2">基线: 300TR买入持有</td>
                  <td className="px-3 py-2 text-right">{pct(btQ.data.baselines.eq.total_pct)}</td>
                  <td className="px-3 py-2 text-right">{pct(btQ.data.baselines.eq.cagr_pct, false)}</td>
                  <td className="px-3 py-2 text-right">{btQ.data.baselines.eq.sharpe.toFixed(2)}</td>
                  <td className="px-3 py-2 text-right">{btQ.data.baselines.eq.maxdd_pct.toFixed(1)}%</td>
                  <td className="px-3 py-2 text-right">-</td>
                  <td className="px-3 py-2 text-right">-</td>
                </tr>
              </tbody>
            </table>
          </div>
          <div className="bg-gray-900 border border-gray-800 rounded-lg p-3">
            <div className="text-xs text-gray-500 mb-2">主规则净值曲线</div>
            <ReactECharts option={curveOption} style={{ height: 300 }} notMerge />
          </div>
          <div className="bg-gray-900 border border-gray-800 rounded-lg overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-gray-500 text-xs border-b border-gray-800">
                  <th className="text-left px-3 py-2">信号日</th>
                  <th className="text-left px-3 py-2">入场</th>
                  <th className="text-left px-3 py-2">卖出</th>
                  <th className="text-right px-3 py-2">收益</th>
                </tr>
              </thead>
              <tbody>
                {(btQ.data.rules.tranche_exit_bond?.trades ?? []).slice().reverse().map((t, i) => (
                  <tr key={i} className="border-b border-gray-800/60 text-gray-300">
                    <td className="px-3 py-1.5">{t.sig_date}</td>
                    <td className="px-3 py-1.5">{t.entry_date}</td>
                    <td className="px-3 py-1.5">{t.sell_date}</td>
                    <td className={`px-3 py-1.5 text-right ${t.ret_pct >= 0 ? 'text-red-400' : 'text-green-400'}`}>{pct(t.ret_pct)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === 'episodes' && seriesQ.data && (
        <div className="bg-gray-900 border border-gray-800 rounded-lg overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-gray-500 text-xs border-b border-gray-800">
                <th className="text-left px-3 py-2">区起</th>
                <th className="text-left px-3 py-2">区终</th>
                <th className="text-right px-3 py-2">交易日</th>
                <th className="text-right px-3 py-2">加仓点</th>
                <th className="text-right px-3 py-2">区首比率</th>
                <th className="text-right px-3 py-2">f250%</th>
                <th className="text-right px-3 py-2">f500%</th>
                <th className="text-right px-3 py-2">250日内最大回撤%</th>
              </tr>
            </thead>
            <tbody>
              {seriesQ.data.episodes.slice().reverse().map(e => (
                <tr key={e.start} className="border-b border-gray-800/60 text-gray-300">
                  <td className="px-3 py-1.5">{e.start}</td>
                  <td className="px-3 py-1.5">{e.end}</td>
                  <td className="px-3 py-1.5 text-right">{e.days}</td>
                  <td className="px-3 py-1.5 text-right">{e.n_tranche}</td>
                  <td className="px-3 py-1.5 text-right">{e.ratio.toFixed(3)}</td>
                  <td className={`px-3 py-1.5 text-right ${e.f250 !== null && e.f250 >= 0 ? 'text-red-400' : 'text-green-400'}`}>{e.f250 ?? '-'}</td>
                  <td className={`px-3 py-1.5 text-right ${e.f500 !== null && e.f500 >= 0 ? 'text-red-400' : 'text-green-400'}`}>{e.f500 ?? '-'}</td>
                  <td className="px-3 py-1.5 text-right">{e.mdd250}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {tab === 'admin' && (
        <div className="space-y-3">
          <div className="text-xs text-gray-500">
            数据源: {ov?.sources.eq.name}({ov?.sources.eq.source}) + {ov?.sources.bond.name}({ov?.sources.bond.source}) ·
            最近更新 {ov?.updated_at ?? '-'}
          </div>
          {(schQ.data ?? []).map(t => (
            <div key={t.id} className="bg-gray-900 border border-gray-800 rounded-lg p-3">
              <div className="flex items-center gap-2">
                <span className="text-sm text-white font-medium">{t.label}</span>
                <span className="text-xs text-gray-500">{t.schedule}</span>
                <span className="ml-auto text-xs text-gray-600">下次 {t.next_run?.replace('T', ' ').slice(0, 16) ?? '-'}</span>
              </div>
              <div className="text-xs text-gray-500 mt-1">{t.purpose}</div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
