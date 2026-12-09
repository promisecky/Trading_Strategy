import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  fetchGridInstrument, fetchGridKline, postGridPlan, fetchGridSaved, saveGridConfig, deleteGridConfig, fetchGridSearch,
} from '../api/client'
import type { GridKlineResponse, GridPlan, GridPlanResponse, GridSaved, GridSearchItem } from '../api/types'
import GridKline from '../components/grid/GridKline'

const DEFAULT_CAPITAL = 100_000

interface Form {
  code: string
  selStart: string
  selEnd: string
  replayStart: string
  capital: number
  commissionBp: number
  minCommission: number
  slippageBp: number
  stampBp: number
  stopMode: 'none' | 'line' | 'capital'
  stopPct: number
  keepLots: number
}

const EMPTY: Form = {
  code: '', selStart: '', selEnd: '', replayStart: '', capital: DEFAULT_CAPITAL,
  commissionBp: 2.5, minCommission: 5, slippageBp: 3, stampBp: 5,
  stopMode: 'line', stopPct: 0.05, keepLots: 0,
}

const STOP_LABEL: Record<string, string> = {
  none: '不止损(越界不加档、不强平)',
  line: '跌破下沿线止损',
  capital: '本金浮亏止损',
}

function fmtPct(x?: number | null, digits = 2): string {
  if (x == null) return '-'
  return `${(x * 100).toFixed(digits)}%`
}

function fmtMoney(x?: number | null): string {
  if (x == null) return '-'
  return x.toLocaleString('zh-CN', { maximumFractionDigits: 2 })
}

function Stat({ label, value, sub, tone }: { label: string; value: string; sub?: string; tone?: 'green' | 'red' | 'gray' | 'amber' }) {
  const color = tone === 'green' ? 'text-green-400' : tone === 'red' ? 'text-red-400' : tone === 'amber' ? 'text-amber-400' : 'text-white'
  return (
    <div className="bg-gray-900 border border-gray-800 rounded-lg p-3">
      <div className="text-xs text-gray-500 mb-1">{label}</div>
      <div className={`text-base font-bold ${color}`}>{value}</div>
      {sub && <div className="text-[11px] text-gray-500 mt-0.5 leading-snug">{sub}</div>}
    </div>
  )
}

function Badge({ children, tone }: { children: React.ReactNode; tone: 'green' | 'amber' | 'gray' | 'red' | 'blue' }) {
  const cls = {
    green: 'bg-green-500/15 text-green-400 border-green-500/30',
    amber: 'bg-amber-500/15 text-amber-400 border-amber-500/30',
    red: 'bg-red-500/15 text-red-400 border-red-500/30',
    blue: 'bg-blue-500/15 text-blue-300 border-blue-500/30',
    gray: 'bg-gray-700/40 text-gray-400 border-gray-600/40',
  }[tone]
  return <span className={`inline-block px-2 py-0.5 rounded border text-[11px] ${cls}`}>{children}</span>
}

function shiftDate(d: string, days: number): string {
  const t = new Date(`${d}T00:00:00`)
  t.setDate(t.getDate() + days)
  return t.toISOString().slice(0, 10)
}

function keyOf(f: Form): string {
  return JSON.stringify([
    f.code, f.selStart, f.selEnd, f.replayStart, f.capital,
    f.commissionBp, f.minCommission, f.slippageBp, f.stampBp, f.stopMode, f.stopPct, f.keepLots,
  ])
}

export default function Grid() {
  const [form, setForm] = useState<Form>(EMPTY)
  const [kline, setKline] = useState<GridKlineResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [planning, setPlanning] = useState(false)
  const [resp, setResp] = useState<GridPlanResponse | null>(null)
  const [computedKey, setComputedKey] = useState<string | null>(null)
  const [computedCfg, setComputedCfg] = useState<Form | null>(null)
  const [selectMode, setSelectMode] = useState(false)
  const [rangeStack, setRangeStack] = useState<{ selStart: string; selEnd: string; replayStart: string }[]>([])
  const [planError, setPlanError] = useState('')
  const [saved, setSaved] = useState<GridSaved[]>([])
  const [saveTitle, setSaveTitle] = useState('')
  const [notice, setNotice] = useState('')
  // 模糊搜索: 代码 / 中文名 / 拼音首字母
  const [openList, setOpenList] = useState(false)
  const [searching, setSearching] = useState(false)
  const [suggests, setSuggests] = useState<GridSearchItem[]>([])
  const [suggestFor, setSuggestFor] = useState('')  // 候选对应的关键词, 防旧结果闪存
  const [activeIdx, setActiveIdx] = useState(0)
  const searchSeq = useRef(0)          // 请求序号: 只让最新一次请求写状态
  const searchAbort = useRef<AbortController | null>(null)

  const patch = useCallback((p: Partial<Form>) => setForm(f => ({ ...f, ...p })), [])
  const meta = kline?.meta
  const bars = kline?.bars ?? []
  const plan: GridPlan | null = resp?.plan ?? null
  const priceDec = (meta?.tick ?? 0.01) < 0.01 ? 3 : 2
  const fmtPrice = (x?: number | null) => (x == null ? '-' : x.toFixed(priceDec))
  const dirty = !!resp && computedKey !== keyOf(form)
  const mismatch = !!meta && !!form.code && meta.code !== form.code
  const typed = form.code.trim()
  const visibleSuggests = suggestFor === typed ? suggests : []  // 关键词一改就不再展示旧候选

  const refreshSaved = useCallback(async () => {
    try {
      const r = await fetchGridSaved()
      setSaved(r.items)
    } catch {
      /* 方案列表失败不影响主流程 */
    }
  }, [])

  const loadCode = useCallback(async (code: string, refresh = false) => {
    setLoading(true); setError(''); setResp(null); setComputedKey(null); setPlanError('')
    try {
      const inst = await fetchGridInstrument(code, refresh)
      const kl = await fetchGridKline(inst.meta.code)
      setKline(kl)
      const last = kl.bars[kl.bars.length - 1]?.date ?? ''
      const first = kl.bars[0]?.date ?? ''
      // 默认区间: 定价窗=最近一年(截至约半年前), 回放窗=其后半年 —— 开箱即有可回放段
      const nBar = kl.bars.length
      const endIdx = nBar > 140 ? nBar - 130 : Math.max(30, nBar - 1)
      const startIdx = Math.max(0, endIdx - 250)
      const selStart = kl.bars[startIdx]?.date ?? first
      const selEnd = kl.bars[endIdx]?.date ?? last
      const replayStart = kl.bars[Math.min(endIdx + 1, nBar - 1)]?.date ?? (last ? shiftDate(last, 1) : '')
      patch({
        code: kl.meta.code,
        selStart, selEnd,
        replayStart: replayStart > selEnd ? replayStart : (last ? shiftDate(last, 1) : ''),
        stampBp: kl.meta.kind === 'etf' ? 0 : 5,
      })
    } catch (e: any) {
      setError(e?.message ?? '加载失败')
      setKline(null)
      return null
    } finally {
      setLoading(false)
    }
  }, [patch])

  const runPlan = useCallback(async (cfg: Form) => {
    if (!cfg.code || !cfg.selStart || !cfg.selEnd || !cfg.replayStart) return
    setPlanning(true); setPlanError('')
    try {
      const r = await postGridPlan({
        code: cfg.code, sel_start: cfg.selStart, sel_end: cfg.selEnd, replay_start: cfg.replayStart,
        capital: cfg.capital, commission_bp: cfg.commissionBp, min_commission: cfg.minCommission,
        slippage_bp: cfg.slippageBp, stamp_tax_bp: cfg.stampBp,
        stop_mode: cfg.stopMode, stop_pct: cfg.stopPct, keep_lots: cfg.keepLots,
      })
      setResp(r)
      setComputedKey(keyOf(cfg))
      setComputedCfg(cfg)
    } catch (e: any) {
      setPlanError(e?.message ?? '计算失败')
      setResp(null)
      setComputedKey(null)
    } finally {
      setPlanning(false)
    }
  }, [])

  useEffect(() => {
    void loadCode('603009')
    void refreshSaved()
  }, [loadCode, refreshSaved])

  // 输入变化 → 防抖模糊搜索(本地索引优先, 拼音首字母/中文名/代码); 带请求序号防竞态
  useEffect(() => {
    const q = form.code.trim()
    if (!openList || q.length === 0) {
      searchSeq.current += 1  // 作废在飞请求
      searchAbort.current?.abort()
      setSuggests([])
      setSearching(false)
      return
    }
    setSearching(true)  // 防抖窗口内也保持"搜索中", 避免闪"无匹配"
    const timer = setTimeout(async () => {
      const seq = ++searchSeq.current
      searchAbort.current?.abort()
      const ctrl = new AbortController()
      searchAbort.current = ctrl
      try {
        const r = await fetchGridSearch(q, 10, ctrl.signal)
        if (seq !== searchSeq.current) return  // 旧响应直接丢弃
        setSuggests(r.items)
        setSuggestFor(q)
        setActiveIdx(0)
      } catch {
        if (seq === searchSeq.current) setSuggests([])
      } finally {
        if (seq === searchSeq.current) setSearching(false)
      }
    }, 220)
    return () => clearTimeout(timer)
  }, [form.code, openList])

  const pickSymbol = async (it: GridSearchItem) => {
    setOpenList(false)
    setSuggests([])
    if (!it.supported) {
      setError(`${it.name}(${it.code}) ${it.reason || '不在支持范围'}`)
      return
    }
    patch({ code: it.code })
    await loadCode(it.code)
  }

  const onSearchKey = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'ArrowDown') {
      e.preventDefault(); setOpenList(true)
      setActiveIdx(i => Math.min(i + 1, Math.max(visibleSuggests.length - 1, 0)))
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      setActiveIdx(i => Math.max(i - 1, 0))
    } else if (e.key === 'Escape') {
      setOpenList(false)
    } else if (e.key === 'Enter') {
      e.preventDefault()
      const hitItem = openList ? visibleSuggests[activeIdx] : undefined
      if (hitItem) void pickSymbol(hitItem)
      else void loadCode(form.code)
    }
  }

  const applySaved = async (item: GridSaved) => {
    const cfg: Form = {
      code: item.code, selStart: item.sel_start, selEnd: item.sel_end, replayStart: item.replay_start,
      capital: item.capital ?? DEFAULT_CAPITAL, commissionBp: item.commission_bp ?? 2.5,
      minCommission: item.min_commission ?? 5, slippageBp: item.slippage_bp ?? 3,
      stampBp: item.stamp_tax_bp ?? 5,
      stopMode: (item.stop_mode as Form['stopMode']) ?? 'line', stopPct: item.stop_pct ?? 0.05,
      keepLots: item.keep_lots ?? 0,
    }
    setForm(cfg)
    await loadCode(cfg.code)
    setForm(cfg)
    setNotice(`已切换: ${item.title}`)
    void runPlan(cfg)
  }

  const saveCurrent = async () => {
    if (!form.code || !form.selStart || !form.selEnd || !form.replayStart) return
    try {
      const r = await saveGridConfig({
        title: saveTitle.trim(), code: form.code, name: meta?.name ?? form.code,
        sel_start: form.selStart, sel_end: form.selEnd, replay_start: form.replayStart,
        capital: form.capital, commission_bp: form.commissionBp, min_commission: form.minCommission,
        slippage_bp: form.slippageBp, stamp_tax_bp: form.stampBp,
        stop_mode: form.stopMode, stop_pct: form.stopPct, keep_lots: form.keepLots,
      })
      setSaveTitle('')
      setNotice(`已保存: ${r.item.title}`)
      void refreshSaved()
    } catch (e: any) {
      setPlanError(e?.message ?? '保存失败')
    }
  }

  const removeSaved = async (item: GridSaved) => {
    try {
      await deleteGridConfig(item.id)
      void refreshSaved()
    } catch {
      /* 删除失败保持列表 */
    }
  }

  const btnReason = useMemo(() => {
    if (!meta) return '先加载代码'
    if (mismatch) return `输入框是 ${form.code || '空'}, 当前行情是 ${meta.code}; 先点「加载日K」`
    if (!form.selStart || !form.selEnd) return '请填写定价区间'
    if (form.selStart > form.selEnd) return '定价区间起点晚于终点'
    if (!form.replayStart) return '请填写回放开始日'
    if (form.replayStart <= form.selEnd) return '回放开始日必须严格晚于定价区间终点'
    return ''
  }, [meta, mismatch, form])

  const onSelectRange = useCallback((s: string, e: string) => {
    // 先快照当前区间(可撤销), 再应用框选
    setRangeStack(prev => [...prev.slice(-9), { selStart: form.selStart, selEnd: form.selEnd, replayStart: form.replayStart }])
    // 回放日直接顺延到区间止之后的第一个交易日(没有后续行情才退回自然日+1)
    const nextBar = bars.find(b => b.date > e)?.date
    patch({ selStart: s, selEnd: e, replayStart: nextBar ?? shiftDate(e, 1) })
    setSelectMode(false)  // 一次性框选: 选完即退出, 恢复拖拽平移
    setNotice(`已框选 ${s} ~ ${e}（${meta?.name ?? ''}）—— 确认后点「计算并回放」, 选错了可点「撤销」`)
  }, [patch, bars, meta, form.selStart, form.selEnd, form.replayStart])

  const undoRange = useCallback(() => {
    setRangeStack(prev => {
      if (prev.length === 0) return prev
      const last = prev[prev.length - 1]
      patch(last)
      setNotice(`已撤销框选, 区间恢复为 ${last.selStart} ~ ${last.selEnd}`)
      return prev.slice(0, -1)
    })
  }, [patch])

  const restoreComputed = useCallback(() => {
    if (!computedCfg) return
    setRangeStack(prev => [...prev.slice(-9), { selStart: form.selStart, selEnd: form.selEnd, replayStart: form.replayStart }])
    patch({ selStart: computedCfg.selStart, selEnd: computedCfg.selEnd, replayStart: computedCfg.replayStart })
    setNotice(`已恢复到上次计算的区间 ${computedCfg.selStart} ~ ${computedCfg.selEnd}`)
  }, [computedCfg, form.selStart, form.selEnd, form.replayStart, patch])

  // Esc: 先退出框选模式; 否则撤销上一次框选
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return
      if (selectMode) { setSelectMode(false); return }
      if (rangeStack.length > 0) undoRange()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [selectMode, rangeStack.length, undoRange])

  const lineRows = plan?.line_rows ?? []
  const metrics = plan?.replay?.metrics
  const sizing = plan?.sizing
  const guide = plan?.guidance
  const showPlan = !!plan && !!plan.grid && !!plan.grade && !mismatch

  return (
    <div className="max-w-[1500px] mx-auto space-y-4">
      <div>
        <h2 className="text-xl font-bold text-white">日K网格工作台</h2>
        <p className="mt-1 text-xs text-gray-500">
          人来选「哪段行情值得参考」, 程序只算「线画在哪里、每次买卖多少」, 再用后面的行情检验 ——
          不用回放期行情反推参数, 也不挑最赚钱的线。区间与参数可保存为多个方案, 随时切换。
        </p>
      </div>

      {/* 代码与行情 */}
      <div className="bg-gray-900 border border-gray-800 rounded-lg p-4">
        <div className="flex flex-wrap items-end gap-3">
          <div className="relative">
            <label className="block text-xs text-gray-500 mb-1">搜索标的(代码 / 名称 / 拼音首字母)</label>
            <input
              value={form.code}
              onChange={e => { patch({ code: e.target.value.trim() }); setOpenList(true) }}
              onFocus={() => setOpenList(true)}
              onBlur={() => window.setTimeout(() => setOpenList(false), 160)}
              onKeyDown={onSearchKey}
              className="bg-gray-950 border border-gray-700 rounded px-3 py-1.5 text-sm text-white w-56"
              placeholder="如 603009 / 北特 / btkj"
            />
            {openList && typed.length > 0 && (
              <div className="absolute z-30 mt-1 w-80 max-h-80 overflow-y-auto rounded border border-gray-700 bg-gray-900 shadow-2xl">
                {searching && visibleSuggests.length === 0 && (
                  <div className="px-3 py-2 text-xs text-gray-500">搜索中…</div>
                )}
                {visibleSuggests.map((it, i) => (
                  <button
                    key={it.code}
                    onMouseDown={e => e.preventDefault()}
                    onClick={() => void pickSymbol(it)}
                    onMouseEnter={() => setActiveIdx(i)}
                    className={`w-full flex items-center justify-between gap-3 px-3 py-1.5 text-left text-xs ${
                      i === activeIdx ? 'bg-gray-800' : 'hover:bg-gray-800/60'
                    } ${it.supported ? '' : 'opacity-60'}`}
                    title={it.supported ? `${it.name}(${it.code})` : it.reason}
                  >
                    <span className="truncate">
                      <span className="text-white">{it.name}</span>
                      <span className="text-gray-500 font-mono ml-2">{it.code}</span>
                    </span>
                    <span className="shrink-0 text-[10px] text-gray-500">
                      {it.supported ? it.kind_label : '不支持'}
                    </span>
                  </button>
                ))}
                {!searching && visibleSuggests.length === 0 && (
                  <div className="px-3 py-2 text-xs text-gray-500">
                    无匹配{/^\d{6}$/.test(typed) ? ` · 按 Enter 直接加载 ${typed}` : ' (可试 btkj / 北特 / 603009)'}
                  </div>
                )}
              </div>
            )}
          </div>
          <button
            onClick={() => void loadCode(form.code)}
            disabled={loading}
            className="px-3 py-1.5 rounded bg-cyan-600 hover:bg-cyan-500 disabled:opacity-50 text-sm text-white"
          >
            {loading ? '加载中…' : '加载日K'}
          </button>
          <button
            onClick={() => { const c = { ...form, code: '603009', selStart: '2024-12-19', selEnd: '2025-12-18', replayStart: '2025-12-30' }; setForm(c); void loadCode('603009').then(() => { setForm(c); void runPlan(c) }) }}
            className="px-3 py-1.5 rounded border border-gray-700 text-xs text-gray-400 hover:text-white"
            title="北特科技 603009 / 定价 2024-12-19~2025-12-18 / 回放 2025-12-30"
          >
            填入验收样例
          </button>
          {meta && (
            <div className="text-xs text-gray-400 ml-auto leading-relaxed">
              <div>
                <span className="text-white font-medium">{meta.name}</span>
                <span className="text-gray-500"> · {meta.code} · {meta.kind === 'etf' ? '场内ETF' : '沪深个股'}</span>
                <span className="text-gray-500"> · 最小报价 {meta.tick} 元 · 整手 {meta.lot}</span>
              </div>
              <div className="text-gray-500">
                行情来源: {meta.source} · 截止日 {meta.last_date} · 共 {meta.rows} 根不复权日K
              </div>
              {meta.notes && <div className="text-amber-500/80">{meta.notes}</div>}
            </div>
          )}
        </div>
        {error && <div className="mt-2 text-xs text-red-400">{error}</div>}
      </div>

      {/* 已保存方案 */}
      <div className="bg-gray-900 border border-gray-800 rounded-lg p-3">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs text-gray-500 shrink-0">已保存方案</span>
          {saved.length === 0 && <span className="text-xs text-gray-600">还没有保存的方案 —— 选好区间后点右侧「保存当前」, 之后可在这里一键切换</span>}
          {saved.map(s => (
            <span key={s.id}
              className={`group inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-xs cursor-pointer ${
                s.code === meta?.code && s.sel_start === form.selStart && s.sel_end === form.selEnd
                  ? 'border-cyan-500/60 bg-cyan-500/10 text-cyan-200'
                  : 'border-gray-700 text-gray-300 hover:border-gray-500'
              }`}
              onClick={() => void applySaved(s)}
              title={`${s.code} ${s.sel_start}~${s.sel_end} 回放 ${s.replay_start}`}
            >
              {s.title}
              <button
                onClick={e => { e.stopPropagation(); void removeSaved(s) }}
                className="text-gray-500 hover:text-red-400 leading-none px-0.5"
                title="删除该方案"
              >×</button>
            </span>
          ))}
          <div className="flex items-center gap-1 ml-auto">
            <input
              value={saveTitle}
              onChange={e => setSaveTitle(e.target.value)}
              placeholder={meta ? `${meta.name} ${form.selStart}~${form.selEnd}` : '方案名(可留空)'}
              className="bg-gray-950 border border-gray-700 rounded px-2 py-1 text-xs text-white w-56"
            />
            <button
              onClick={() => void saveCurrent()}
              disabled={!!btnReason}
              className="px-2.5 py-1 rounded bg-gray-800 border border-gray-700 text-xs text-gray-200 hover:bg-gray-700 disabled:opacity-40"
            >
              保存当前
            </button>
          </div>
        </div>
        {notice && <div className="mt-2 text-[11px] text-cyan-400">{notice}</div>}
      </div>

      {/* 图表 */}
      {meta && (
        <div className="bg-gray-900 border border-gray-800 rounded-lg p-3">
          <div className="flex items-center gap-2 mb-2 flex-wrap">
            <button
              onClick={() => setSelectMode(m => !m)}
              className={`px-3 py-1 rounded text-xs border transition-colors ${
                selectMode
                  ? 'bg-cyan-600 border-cyan-500 text-white'
                  : 'border-gray-700 text-gray-300 hover:text-white hover:border-gray-500'
              }`}
            >
              {selectMode ? '✓ 框选模式: 在图上横向拖动 (点此退出)' : '框选定价区间'}
            </button>
            {rangeStack.length > 0 && (
              <button onClick={undoRange} className="px-2.5 py-1 rounded text-xs border border-amber-500/40 text-amber-300 hover:bg-amber-500/10">
                撤销框选
              </button>
            )}
            {dirty && computedCfg && (
              <button onClick={restoreComputed} className="px-2.5 py-1 rounded text-xs border border-gray-700 text-gray-300 hover:text-white">
                恢复上次计算区间
              </button>
            )}
            <span className="text-xs text-gray-500">
              {selectMode
                ? '按住左键从区间起拖到区间止, 松开即写入日期; Esc 取消'
                : '按住拖动=平移时间轴 · 滚轮=缩放; 要选区间请先点「框选定价区间」'}
            </span>
            <span className="text-xs text-gray-600 w-full">
              黄实线=锚线(区间末收盘), 绿虚线=初始买线, 红虚线=初始卖线, 橙点线=止损线; 蓝圈=买入, 红圈=卖出(标注该笔盈亏, 盈绿亏红), 橙菱形=止损
            </span>
          </div>
          <GridKline
            bars={bars}
            lines={showPlan ? plan!.grid!.lines : undefined}
            priceDecimals={priceDec}
            selection={{ start: form.selStart, end: form.selEnd }}
            trades={showPlan ? (plan!.replay?.trades ?? []) : []}
            nextBuy={showPlan ? plan!.next_buy : null}
            nextSell={showPlan ? plan!.next_sell : null}
            stopLine={showPlan && plan!.stop?.mode === 'line'
              ? plan!.grid!.lines[0] * (1 - (plan!.stop?.pct ?? 0))
              : null}
            selectMode={selectMode}
            onSelect={onSelectRange}
          />
        </div>
      )}

      {/* 参数 */}
      <div className="bg-gray-900 border border-gray-800 rounded-lg p-4 space-y-3">
        <div className="flex flex-wrap items-end gap-3">
          <div>
            <label className="block text-xs text-gray-500 mb-1">定价区间起</label>
            <input type="date" value={form.selStart} onChange={e => patch({ selStart: e.target.value })}
              className="bg-gray-950 border border-gray-700 rounded px-2 py-1.5 text-sm text-white" />
          </div>
          <div>
            <label className="block text-xs text-gray-500 mb-1">定价区间止</label>
            <input type="date" value={form.selEnd} onChange={e => patch({ selEnd: e.target.value })}
              className="bg-gray-950 border border-gray-700 rounded px-2 py-1.5 text-sm text-white" />
          </div>
          <div>
            <label className="block text-xs text-gray-500 mb-1">回放开始日(严格晚于区间止)</label>
            <input type="date" value={form.replayStart} onChange={e => patch({ replayStart: e.target.value })}
              className="bg-gray-950 border border-gray-700 rounded px-2 py-1.5 text-sm text-white" />
          </div>
          <div>
            <label className="block text-xs text-gray-500 mb-1">本金(元)</label>
            <input type="number" value={form.capital} onChange={e => patch({ capital: Number(e.target.value) })}
              className="bg-gray-950 border border-gray-700 rounded px-2 py-1.5 text-sm text-white w-28" />
          </div>
          <div>
            <label className="block text-xs text-gray-500 mb-1">止损</label>
            <select
              value={form.stopMode}
              onChange={e => {
                const m = e.target.value as Form['stopMode']
                patch({ stopMode: m, stopPct: m === 'line' ? 0.05 : m === 'capital' ? 0.12 : 0 })
              }}
              className="bg-gray-950 border border-gray-700 rounded px-2 py-1.5 text-sm text-white w-48"
            >
              <option value="line">跌破下沿线止损</option>
              <option value="none">不止损(越界不加档)</option>
              <option value="capital">本金浮亏止损</option>
            </select>
          </div>
          {form.stopMode !== 'none' && (
            <div>
              <label className="block text-xs text-gray-500 mb-1">止损幅度</label>
              <div className="flex items-center gap-1">
                <input type="number" step="1" min="1" max="30"
                  value={Math.round(form.stopPct * 100)}
                  onChange={e => patch({ stopPct: Math.max(0.01, Math.min(0.3, Number(e.target.value) / 100)) })}
                  className="bg-gray-950 border border-gray-700 rounded px-2 py-1.5 text-sm text-white w-16" />
                <span className="text-xs text-gray-500">%</span>
              </div>
            </div>
          )}
          <div>
            <label className="block text-xs text-gray-500 mb-1">卖出保留</label>
            <select
              value={form.keepLots}
              onChange={e => patch({ keepLots: Number(e.target.value) })}
              className="bg-gray-950 border border-gray-700 rounded px-2 py-1.5 text-sm text-white w-40"
              title="保留 1 格底仓: 趋势上行时不被清光; 实测多数窗口无差异, 回撤尾部会略大"
            >
              <option value={0}>卖光(清仓等回补)</option>
              <option value={1}>保留 1 格底仓</option>
            </select>
          </div>
          <div>
            <label className="block text-xs text-gray-500 mb-1">佣金(万)</label>
            <input type="number" step="0.5" value={form.commissionBp} onChange={e => patch({ commissionBp: Number(e.target.value) })}
              className="bg-gray-950 border border-gray-700 rounded px-2 py-1.5 text-sm text-white w-20" />
          </div>
          <div>
            <label className="block text-xs text-gray-500 mb-1">每笔最低(元)</label>
            <input type="number" value={form.minCommission} onChange={e => patch({ minCommission: Number(e.target.value) })}
              className="bg-gray-950 border border-gray-700 rounded px-2 py-1.5 text-sm text-white w-20" />
          </div>
          <div>
            <label className="block text-xs text-gray-500 mb-1">滑点(万)</label>
            <input type="number" step="0.5" value={form.slippageBp} onChange={e => patch({ slippageBp: Number(e.target.value) })}
              className="bg-gray-950 border border-gray-700 rounded px-2 py-1.5 text-sm text-white w-20" />
          </div>
          <div>
            <label className="block text-xs text-gray-500 mb-1">卖出印花税(万)</label>
            <input type="number" step="0.5" value={form.stampBp} onChange={e => patch({ stampBp: Number(e.target.value) })}
              className="bg-gray-950 border border-gray-700 rounded px-2 py-1.5 text-sm text-white w-24" />
          </div>
          <div className="flex items-center gap-3">
            <button
              onClick={() => void runPlan(form)}
              disabled={!!btnReason || planning}
              className="px-4 py-1.5 rounded bg-emerald-600 hover:bg-emerald-500 disabled:opacity-40 text-sm text-white"
            >
              {planning ? '计算中…' : '计算并回放'}
            </button>
            {(btnReason || planError) && <span className="text-xs text-amber-400 max-w-xs">{btnReason || planError}</span>}
          </div>
        </div>
        <p className="text-[11px] text-gray-600">
          定价口径: 区间最低价 10 分位 L、最高价 90 分位 H(线性插值), 末收盘 A 为锚;
          格距 = (H−L)×宽度系数÷格数, 对齐最小报价单位; 少于 30 根不出线, 30~119 根只尝试 4 格×1.0 参考方案,
          ≥120 根才比较 4/6/8 格 × 0.8/1.1 六种组合。默认「跌破下沿线 5% 止损」来自 6 标的 64 个滚动窗口的对照:
          尾部亏损 −19.5%→−11.7%, 最差回撤 33.9%→14.6%, 均值收益 2.14%→2.53%。
        </p>
      </div>

      {resp && plan && mismatch && (
        <div className="bg-gray-900 border border-amber-500/30 rounded-lg p-4 text-sm text-amber-400">
          输入框是 {form.code || '空'}, 当前行情仍是 {meta?.code} {meta?.name} —— 先点「加载日K」再计算。
          为避免拿错线, 此处不展示旧结果。
        </div>
      )}

      {resp && plan && !mismatch && (
        <>
          <div className="flex flex-wrap items-center gap-2 text-xs text-gray-400 bg-gray-900/60 border border-gray-800 rounded-lg px-3 py-2">
            <span className="text-gray-500">本次结果对应</span>
            <span className="text-white font-medium">{resp.meta.name}({resp.meta.code})</span>
            <span className="text-gray-500">定价 {plan.selection.start} ~ {plan.selection.end}</span>
            <span className="text-gray-500">回放 {computedCfg?.replayStart ?? form.replayStart}</span>
            <span className="text-gray-500">止损 {STOP_LABEL[plan.stop?.mode ?? 'none']}{plan.stop?.mode !== 'none' ? ` ${((plan.stop?.pct ?? 0) * 100).toFixed(0)}%` : ''}{plan.stop?.keep_lots ? ' · 保留1格底仓' : ''}</span>
            {dirty && (
              <span className="flex items-center gap-2">
                <Badge tone="amber">参数已修改, 请重新计算</Badge>
                {rangeStack.length > 0 && (
                  <button onClick={undoRange} className="px-2 py-0.5 rounded border border-amber-500/40 text-amber-300 hover:bg-amber-500/10">
                    撤销框选
                  </button>
                )}
                {computedCfg && (
                  <button onClick={restoreComputed} className="px-2 py-0.5 rounded border border-gray-700 text-gray-300 hover:text-white">
                    恢复上次计算区间
                  </button>
                )}
              </span>
            )}
          </div>

          {!showPlan ? (
            <div className="bg-gray-900 border border-red-500/30 rounded-lg p-4 text-sm text-red-400">
              不出线: {plan.block_reason || '数据不足'}
            </div>
          ) : (
            <>
              {/* 当前买卖指引 */}
              {guide && (
                <div className="bg-gray-900 border border-cyan-500/30 rounded-lg p-4">
                  <div className="flex items-center gap-2 mb-2">
                    <span className="text-sm text-white font-medium">当前买卖指引</span>
                    <Badge tone="blue">行情截止 {guide.as_of} · 收盘 {fmtPrice(guide.close)}</Badge>
                    {guide.stop_triggered && <Badge tone="amber">已止损离场</Badge>}
                    {guide.above_top && <Badge tone="amber">价格已越上沿(空仓等回补)</Badge>}
                    {guide.below_bottom && !guide.stop_triggered && <Badge tone="amber">价格已越下沿(满仓不加档)</Badge>}
                  </div>
                  <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-6 gap-2">
                    <Stat label="当前模拟持仓" value={`${guide.shares} ${meta?.kind === 'etf' ? '份' : '股'}`}
                      sub={guide.avg_cost != null ? `均价 ${fmtPrice(guide.avg_cost)}` : '空仓'} />
                    <Stat label="可用现金" value={`${fmtMoney(guide.cash)} 元`} />
                    <Stat label={guide.next_buy != null ? `下一买 ${fmtPrice(guide.next_buy)}` : '下一买'}
                      value={guide.next_buy != null ? `${guide.buy_shares} ${meta?.kind === 'etf' ? '份' : '股'}` : '—'}
                      sub={guide.next_buy != null ? `需 ${fmtMoney(guide.buy_cash)} 元 · 距现价 ${fmtPct(guide.dist_buy_pct)}` : '已在最下档'}
                      tone="green" />
                    <Stat label={guide.next_sell != null ? `下一卖 ${fmtPrice(guide.next_sell)}` : '下一卖'}
                      value={guide.next_sell != null ? `${guide.sell_shares} ${meta?.kind === 'etf' ? '份' : '股'}` : '—'}
                      sub={guide.next_sell != null ? `距现价 ${fmtPct(guide.dist_sell_pct)}` : '已在最上档'}
                      tone="red" />
                    <Stat label="止损线" value={plan.stop?.mode === 'line' ? fmtPrice(plan.grid!.lines[0] * (1 - (plan.stop?.pct ?? 0))) : plan.stop?.mode === 'capital' ? fmtPct(plan.stop?.pct) : '不设'}
                      sub={plan.stop?.mode === 'line' ? '收盘跌破即清仓' : plan.stop?.mode === 'capital' ? '浮亏达本金该比例即清仓' : '越界不加档不强平'} />
                    <Stat label="重建方式" value="行情更新后重算" sub="同一区间+同一参数, 结果确定性; 保存的方案点一下即按最新行情重算" />
                  </div>
                  {guide.stopped && <div className="mt-2 text-xs text-amber-400">{guide.stop_reason}</div>}
                </div>
              )}

              {/* 定价 + 仓位 */}
              <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-7 gap-2">
                <Stat label="参考下沿 L(10分位)" value={String(plan.grid!.low_ref)} />
                <Stat label="参考上沿 H(90分位)" value={String(plan.grid!.high_ref)} />
                <Stat label="参考波幅 H−L" value={String(plan.grid!.amplitude)} />
                <Stat label="锚价 A(区间末收盘)" value={String(plan.grid!.anchor)} tone="amber" />
                <Stat label="格距 d" value={String(plan.grid!.d)} sub={`${plan.grid!.n_grid} 格 × 系数 ${plan.grid!.width_coef}`} />
                <Stat label="格距 ÷ 平均日波幅"
                  value={plan.grid!.d_atr != null ? plan.grid!.d_atr.toFixed(2) : '-'}
                  sub={plan.grid!.d_atr == null ? '样本不足'
                    : plan.grid!.d_atr < 0.8 ? '偏密: 来回多为噪声, 利润被手续费吃'
                    : plan.grid!.d_atr > 2.5 ? '偏疏: 一年穿不了几次线'
                    : '合理: 实测平台区(1~1.5 最优)'}
                  tone={plan.grid!.d_atr == null ? 'gray' : plan.grid!.d_atr < 0.8 || plan.grid!.d_atr > 2.5 ? 'amber' : 'green'} />
                <Stat label="每格数量" value={`${sizing?.qty ?? 0} ${meta?.kind === 'etf' ? '份' : '股'}`} tone="green" />
                <div className="bg-gray-900 border border-gray-800 rounded-lg p-3">
                  <div className="text-xs text-gray-500 mb-1">方案等级</div>
                  <div className="mt-1">
                    {plan.grade === '稳健筛选通过' ? <Badge tone="green">稳健筛选通过</Badge> : <Badge tone="amber">仅供参考</Badge>}
                  </div>
                  <div className="text-[11px] text-gray-500 mt-1 leading-snug">
                    {plan.robust?.status === 'pass' ? '分段历史验证全部通过' : (plan.robust?.reason || '未通过稳健验证')}
                  </div>
                </div>
              </div>

              <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-6 gap-2">
                <Stat label="初始底仓" value={`${sizing?.base_shares ?? 0} ${meta?.kind === 'etf' ? '份' : '股'}`}
                  sub={`成本约 ${fmtMoney(sizing?.base_cost)} 元`} />
                <Stat label="买满全部下档后现金" value={`${fmtMoney(sizing?.cash_left)} 元`}
                  sub={`预留 ${fmtPct(sizing?.reserve_ratio)} ≥ 5%`} />
                <Stat label="最弱相邻档扣费净利率" value={fmtPct(sizing?.weakest_round_net, 3)}
                  sub="要求 ≥0.25%" tone={(sizing?.weakest_round_net ?? 0) >= 0.0025 ? 'green' : 'red'} />
                <Stat label="压力损失(下沿×95%清仓)" value={fmtPct(sizing?.stress_loss_pct)}
                  sub={`${fmtMoney(sizing?.stress_loss)} 元 · 上限 12%`}
                  tone={(sizing?.stress_loss_pct ?? 0) <= 0.12 ? 'green' : 'red'} />
                <Stat label="买满总成本" value={`${fmtMoney(sizing?.total_cost)} 元`} sub={`满仓 ${sizing?.shares_full ?? 0} ${meta?.kind === 'etf' ? '份' : '股'}`} />
                <Stat label="定价区间" value={`${plan.selection.days} 根`} sub={`${plan.selection.first} ~ ${plan.selection.last}`} />
              </div>

              {/* 档价表 */}
              <div className="bg-gray-900 border border-gray-800 rounded-lg p-4">
                <div className="text-sm text-white font-medium mb-2">
                  冻结档价(初始买卖线)与按当前模拟持仓的下一买卖价
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full text-xs">
                    <thead className="text-gray-500">
                      <tr className="border-b border-gray-800">
                        <th className="text-left py-1.5">档位</th>
                        <th className="text-left py-1.5">类型</th>
                        <th className="text-right py-1.5">价格</th>
                        <th className="text-right py-1.5">与锚价差</th>
                        <th className="text-left py-1.5 pl-4">当前状态</th>
                      </tr>
                    </thead>
                    <tbody>
                      {lineRows.map(l => {
                        const isNextBuy = plan.next_buy != null && Math.abs(l.price - plan.next_buy) < 1e-9
                        const isNextSell = plan.next_sell != null && Math.abs(l.price - plan.next_sell) < 1e-9
                        return (
                          <tr key={l.index} className="border-b border-gray-800/50">
                            <td className="py-1.5 text-gray-400">#{l.index}</td>
                            <td className="py-1.5">
                              {l.kind === 'center' ? <span className="text-amber-400">锚线</span>
                                : l.kind === 'buy' ? <span className="text-green-400">初始买线</span>
                                : <span className="text-red-400">初始卖线</span>}
                            </td>
                            <td className="py-1.5 text-right text-white font-mono">{fmtPrice(l.price)}</td>
                            <td className="py-1.5 text-right text-gray-400 font-mono">
                              {(l.price - plan.grid!.anchor).toFixed(priceDec)}
                            </td>
                            <td className="py-1.5 pl-4">
                              {isNextBuy && <Badge tone="green">{l.kind === 'sell' ? '下一买·回补' : '下一买'}</Badge>}
                              {isNextSell && <Badge tone="red">{l.kind === 'buy' ? '下一卖·减仓' : '下一卖'}</Badge>}
                              {!isNextBuy && !isNextSell && <span className="text-gray-600">-</span>}
                            </td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </div>
                <p className="mt-2 text-[11px] text-gray-600">
                  成交后档位随之移动: 在 36.82 买一格后, 下一卖档是 40.61(锚线), 不必等初始卖线 44.40。
                  止损线为最下档线再下调所选比例(默认 5%), 只在收盘触发。
                </p>
              </div>

              {/* 稳健筛选 */}
              <div className="bg-gray-900 border border-gray-800 rounded-lg p-4 space-y-3">
                <div className="flex items-center gap-2 flex-wrap">
                  <span className="text-sm text-white font-medium">分段历史验证</span>
                  {plan.robust?.status === 'pass' ? <Badge tone="green">全部通过</Badge> : <Badge tone="amber">未通过 / 未执行</Badge>}
                  <span className="text-xs text-gray-500">{plan.robust?.reason}</span>
                </div>
                {!!plan.robust?.candidates?.length && (
                  <div className="overflow-x-auto">
                    <div className="text-xs text-gray-500 mb-1">前 25% 估线 → 次 25% 选模板(合格者取回撤最小, 平手取超额较高)</div>
                    <table className="w-full text-xs">
                      <thead className="text-gray-500">
                        <tr className="border-b border-gray-800">
                          <th className="text-left py-1.5">格数</th>
                          <th className="text-right py-1.5">宽度系数</th>
                          <th className="text-right py-1.5">格距</th>
                          <th className="text-right py-1.5">每格数量</th>
                          <th className="text-right py-1.5">选模板段净收益</th>
                          <th className="text-right py-1.5">超额</th>
                          <th className="text-right py-1.5">最大回撤</th>
                          <th className="text-left py-1.5 pl-4">判定</th>
                        </tr>
                      </thead>
                      <tbody>
                        {(plan.robust?.candidates ?? []).map((c, i) => (
                          <tr key={i} className="border-b border-gray-800/50">
                            <td className="py-1.5">{c.n_grid}</td>
                            <td className="py-1.5 text-right">{c.width_coef}</td>
                            <td className="py-1.5 text-right font-mono">{c.d ?? '-'}</td>
                            <td className="py-1.5 text-right">{c.qty ?? '-'}</td>
                            <td className="py-1.5 text-right">{fmtPct(c.metrics?.net_pct)}</td>
                            <td className="py-1.5 text-right">{fmtPct(c.metrics?.excess_pct)}</td>
                            <td className="py-1.5 text-right">{fmtPct(c.metrics?.maxdd_pct)}</td>
                            <td className="py-1.5 pl-4">
                              {c.ok ? <span className="text-green-400">合格</span> : <span className="text-gray-500">{c.reason}</span>}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
                {!!plan.robust?.segments?.length && (
                  <div className="overflow-x-auto">
                    <div className="text-xs text-gray-500 mb-1">后 50% 等分三段独立起账(每段只用段前数据重估线与仓位, 段内冻结)</div>
                    <table className="w-full text-xs">
                      <thead className="text-gray-500">
                        <tr className="border-b border-gray-800">
                          <th className="text-left py-1.5">验证段</th>
                          <th className="text-left py-1.5">区间</th>
                          <th className="text-right py-1.5">格距</th>
                          <th className="text-right py-1.5">每格</th>
                          <th className="text-right py-1.5">净收益</th>
                          <th className="text-right py-1.5">超额</th>
                          <th className="text-right py-1.5">回撤</th>
                          <th className="text-right py-1.5">往返</th>
                          <th className="text-left py-1.5 pl-4">判定</th>
                        </tr>
                      </thead>
                      <tbody>
                        {plan.robust.segments.map(s => (
                          <tr key={s.index} className="border-b border-gray-800/50">
                            <td className="py-1.5">#{s.index}</td>
                            <td className="py-1.5 text-gray-400">{s.first} ~ {s.last}</td>
                            <td className="py-1.5 text-right font-mono">{s.d ?? '-'}</td>
                            <td className="py-1.5 text-right">{s.qty ?? '-'}</td>
                            <td className="py-1.5 text-right">{fmtPct(s.metrics?.net_pct)}</td>
                            <td className="py-1.5 text-right">{fmtPct(s.metrics?.excess_pct)}</td>
                            <td className="py-1.5 text-right">{fmtPct(s.metrics?.maxdd_pct)}</td>
                            <td className="py-1.5 text-right">{s.metrics?.round_trips ?? '-'}</td>
                            <td className="py-1.5 pl-4">
                              {s.ok ? <span className="text-green-400">通过</span> : <span className="text-amber-400">{s.reason}</span>}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>

              {/* 回放 */}
              <div className="bg-gray-900 border border-gray-800 rounded-lg p-4 space-y-3">
                <div className="flex items-center gap-2 flex-wrap">
                  <span className="text-sm text-white font-medium">回放(自 {computedCfg?.replayStart ?? form.replayStart} 起, 档价冻结)</span>
                  {plan.replay?.ok
                    ? (plan.replay_verdict?.ok ? <Badge tone="green">段内判据全部满足</Badge> : <Badge tone="amber">段内判据未全满足</Badge>)
                    : <Badge tone="red">不能回放</Badge>}
                  {plan.replay?.stop_triggered && <Badge tone="amber">回放中触发止损</Badge>}
                  {!plan.replay?.ok && <span className="text-xs text-amber-400">{plan.block_reason}</span>}
                  {plan.replay?.stopped && <span className="text-xs text-amber-400">{plan.replay.reason}</span>}
                </div>
                {plan.replay?.ok && metrics && (
                  <>
                    <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-7 gap-2">
                      <Stat label="扣费净收益" value={fmtPct(metrics.net_pct)} tone={metrics.net_pct >= 0 ? 'green' : 'red'} />
                      <Stat label="同期底仓持有" value={fmtPct(metrics.bench_pct)} sub="同资金同底仓" />
                      <Stat label="超额" value={fmtPct(metrics.excess_pct)} tone={metrics.excess_pct >= 0 ? 'green' : 'red'} />
                      <Stat label="收盘最大回撤" value={fmtPct(metrics.maxdd_pct)} tone={metrics.maxdd_pct <= 0.08 ? 'green' : 'red'} />
                      <Stat label="完整往返" value={`${metrics.round_trips} 轮`} sub={`成交 ${metrics.trades} 笔`} />
                      <Stat label="可交易日占比" value={fmtPct(metrics.tradable_ratio, 0)} sub={`${metrics.tradable_days}/${metrics.calendar_days} 天`} />
                      <Stat label="双向穿线不明" value={`${metrics.ambiguous_days} 天`} sub={`上限 ${(metrics.tradable_days * 0.25).toFixed(0)} 天`} />
                    </div>
                    <div className="overflow-x-auto max-h-80 overflow-y-auto">
                      <table className="w-full text-xs">
                        <thead className="text-gray-500 sticky top-0 bg-gray-900">
                          <tr className="border-b border-gray-800">
                            <th className="text-left py-1.5">日期</th>
                            <th className="text-left py-1.5">方向</th>
                            <th className="text-right py-1.5">成交价</th>
                            <th className="text-right py-1.5">数量</th>
                            <th className="text-right py-1.5">档位</th>
                            <th className="text-right py-1.5">本笔盈亏</th>
                            <th className="text-right py-1.5">现金</th>
                            <th className="text-right py-1.5">持仓</th>
                            <th className="text-left py-1.5 pl-4">说明</th>
                          </tr>
                        </thead>
                        <tbody>
                          {plan.replay.trades.map((t, i) => (
                            <tr key={i} className="border-b border-gray-800/50">
                              <td className="py-1.5 text-gray-400">{t.date}</td>
                              <td className="py-1.5">
                                <span className={t.action === 'BUY' ? 'text-blue-400' : t.kind === 'stop' ? 'text-amber-400' : 'text-red-400'}>
                                  {t.action === 'BUY' ? '买入' : t.kind === 'stop' ? '止损' : '卖出'}
                                </span>
                                {t.kind === 'base' && <span className="text-gray-500"> · 建仓</span>}
                              </td>
                              <td className="py-1.5 text-right font-mono">{fmtPrice(t.price)}</td>
                              <td className="py-1.5 text-right">{t.shares}</td>
                              <td className="py-1.5 text-right text-gray-500">#{t.level}</td>
                              <td className={`py-1.5 text-right font-mono ${
                                t.pnl == null ? 'text-gray-600' : t.pnl >= 0 ? 'text-green-400' : 'text-red-400'}`}>
                                {t.pnl == null ? '—' : `${t.pnl >= 0 ? '+' : ''}${fmtMoney(t.pnl)}${t.pnl_pct != null ? ` (${(t.pnl_pct * 100).toFixed(2)}%)` : ''}`}
                              </td>
                              <td className="py-1.5 text-right font-mono text-gray-400">{fmtMoney(t.cash)}</td>
                              <td className="py-1.5 text-right">{t.shares_after}</td>
                              <td className="py-1.5 pl-4 text-gray-400">{t.note}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </>
                )}
                {!!plan.notes?.length && (
                  <ul className="text-[11px] text-gray-500 list-disc pl-5 space-y-0.5">
                    {plan.notes.map((n, i) => <li key={i}>{n}</li>)}
                  </ul>
                )}
                {!!plan.breaks?.blocks?.length && (
                  <div className="text-[11px] text-red-400">
                    前收断点无法核实: {plan.breaks.blocks.map(b => `${b.date}(${fmtPct(b.gap)})`).join(', ')}
                  </div>
                )}
              </div>
            </>
          )}
        </>
      )}
    </div>
  )
}