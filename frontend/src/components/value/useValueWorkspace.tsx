import { useMemo, useState } from 'react'
import { useQuery, useQueries } from '@tanstack/react-query'
import {
  fetchValueOverview, fetchValueBacktest, fetchValuePool, fetchValueActivePool, fetchValueKline, fetchValueIndicators,
  fetchValueScheduled, fetchValueStockTrades, fetchDataJobs, startDataJob,
} from '../../api/client'

export function useValueWorkspace() {
  const [tab, setTab] = useState<'pool' | 'backtest' | 'kline' | 'mabuy' | 'admin'>('pool')
  const [poolView, setPoolView] = useState<'preview' | 'active'>('preview')
  const [klineCodes, setKlineCodes] = useState<string[]>([])
  const [range, setRange] = useState<{ start?: string; end?: string }>({})
  const btStart = range.start && range.start >= '2018-01-01' ? range.start : '2018-01-01'
  const overview = useQuery({ queryKey: ['valueOverview'], queryFn: fetchValueOverview, staleTime: 5 * 60_000, refetchOnWindowFocus: false })
  const backtest = useQuery({
    queryKey: ['valueBacktest', btStart, range.end ?? ''],
    queryFn: () => fetchValueBacktest(btStart, range.end),
    staleTime: 5 * 60_000,
    refetchOnWindowFocus: false,
  })
  const poolQ = useQuery({ queryKey: ['valuePool'], queryFn: fetchValuePool, staleTime: 5 * 60_000, refetchOnWindowFocus: false })
  const activePoolQ = useQuery({ queryKey: ['valueActivePool'], queryFn: fetchValueActivePool, staleTime: 5 * 60_000, refetchOnWindowFocus: false })
  const jobsQ = useQuery({ queryKey: ['dataJobs'], queryFn: fetchDataJobs, refetchInterval: tab === 'admin' ? 5000 : false })
  const scheduledQ = useQuery({
    queryKey: ['valueScheduled'],
    queryFn: fetchValueScheduled,
    staleTime: 60_000,
    refetchInterval: tab === 'admin' ? 30_000 : false,
  })

  // 时间范围预设: 近 N 年(以今日为终点基准)
  const applyPreset = (years: number | null) => {
    if (!years) { setRange({}); return }
    const end = new Date()
    const start = new Date()
    start.setFullYear(end.getFullYear() - years)
    setRange({ start: start.toISOString().slice(0, 10), end: end.toISOString().slice(0, 10) })
  }

  const ov = overview.data
  const runJob = (task: string) => startDataJob({ task })

  const cards = poolQ.data?.cards ?? []
  const activeCards = activePoolQ.data?.cards ?? []
  const activeRebuild = activePoolQ.data?.rebuild_date ?? ov?.last_rebuild?.date ?? '-'
  const shownCards = poolView === 'preview' ? cards : activeCards
  const heldCodes = Object.keys(ov?.positions ?? {})
  // 代码→名称映射(池卡片 + 持仓增强), 供勾选栏/持仓条展示
  const nameOf = (code: string) =>
    cards.find(c => c.code === code)?.name ?? activeCards.find(c => c.code === code)?.name
    ?? (ov?.positions ?? {})[code]?.name ?? ''
  // 信号日净值映射: 交易仓位占比 = 归一金额 ÷ 信号日净值
  const equityByDate = useMemo(() => {
    const m = new Map<string, number>()
    for (const h of backtest.data?.history ?? []) m.set(h.date, h.equity)
    return m
  }, [backtest.data])
  // K线栏候选 = 股票池(预览∪活跃) ∪ 当前持仓
  const klineCandidates = [...new Set([...cards.map(c => c.code), ...activeCards.map(c => c.code), ...heldCodes])]

  const klineResults = useQueries({
    queries: klineCodes.map(code => ({
      queryKey: ['valueKline', code],
      queryFn: async () => {
        const [kline, ind, st] = await Promise.all([
          fetchValueKline(code),
          fetchValueIndicators(code),
          fetchValueStockTrades(code),
        ])
        return { kline, ind, st }
      },
      staleTime: 5 * 60_000,
      refetchOnWindowFocus: false,
    })),
  })

  const showKline = (code: string) => {
    setKlineCodes(prev => (prev.includes(code) ? prev : [...prev, code]))
    setTab('kline')
  }
  const toggleKline = (code: string) => {
    setKlineCodes(prev => (prev.includes(code) ? prev.filter(c => c !== code) : [...prev, code]))
  }



  // 标题与 tab 栏对所有分支复用(包括价值回归数据未就绪时仍可查看破线策略)
  const sig = ov?.signals
  // 收盘信号 → 次一交易日开盘执行: 代码→信号映射(卡片高亮 + 顶部提醒条)
  const buyByCode = new Map((sig?.buys ?? []).map(b => [b.code, b]))
  const sellByCode = new Map((sig?.sells ?? []).map(s => [s.code, s]))
  const pageTitle = (
    <div className="flex items-center gap-3 flex-wrap">
      <div>
        <h2 className="text-lg font-bold text-white">价值回归 · 白马恐慌折扣店</h2>
        <p className="text-xs text-gray-500 mt-1">
          独立个股策略, 与 ETF 体系完全隔离{ov?.ready ? ` · 数据截至 ${ov.last_date} · 池重建 ${ov.last_rebuild?.date ?? '-'}` : ''}
        </p>
      </div>
      <div className="ml-auto flex gap-2">
        <button onClick={() => runJob('value_fetch_data')}
          className="px-3 py-1.5 rounded text-sm bg-gray-800 text-gray-200 border border-gray-700 hover:border-gray-500">
          拉取数据
        </button>
        <button onClick={() => runJob('value_rebuild_pool')}
          className="px-3 py-1.5 rounded text-sm bg-gray-800 text-gray-200 border border-gray-700 hover:border-gray-500">
          重建池
        </button>
      </div>
    </div>
  )
  const tabBar = (
    <div className="flex gap-1 border-b border-gray-800 flex-wrap">
      {(
        [
          ['pool', `股票池 (${shownCards.length || ov?.pool_size || 0})`],
          ['backtest', '组合回测'],
          ['kline', `个股K线${klineCodes.length ? ` (${klineCodes.length})` : ''}`],
          ['mabuy', '破线买入(实验)'],
          ['admin', '数据管理与定时'],
        ] as const
      ).map(([k, label]) => (
        <button key={k} onClick={() => setTab(k)}
          className={`px-4 py-2 text-sm transition-colors ${
            tab === k ? 'text-white border-b-2 border-sky-500' : 'text-gray-500 hover:text-gray-300'
          }`}>
          {label}
        </button>
      ))}
      {sig && ov && (
        <div className="ml-auto self-center text-[11px] text-gray-600 pr-1">
          今日买 {sig.buys.length} · 卖 {sig.sells.length} · 槽位 {ov.slots_used}/{ov.max_slots}
        </div>
      )}
    </div>
  )

  return { tab, poolView, setPoolView, klineCodes, setKlineCodes, range, setRange, btStart, overview, backtest,
    poolQ, activePoolQ, jobsQ, scheduledQ, applyPreset, ov, runJob, cards, activeCards,
    activeRebuild, shownCards, heldCodes, nameOf, equityByDate, klineCandidates, klineResults,
    showKline, toggleKline, sig, buyByCode, sellByCode, pageTitle, tabBar }
}

export type ValueWorkspace = ReturnType<typeof useValueWorkspace>
