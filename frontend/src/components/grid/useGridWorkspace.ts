import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  fetchGridInstrument, fetchGridKline, postGridPlan, fetchGridSaved, saveGridConfig, deleteGridConfig, fetchGridSearch,
} from '../../api/client'
import type { GridKlineResponse, GridPlan, GridPlanResponse, GridSaved, GridSearchItem } from '../../api/types'
import { DEFAULT_CAPITAL, EMPTY, keyOf, shiftDate, type Form } from './form'

export function useGridWorkspace() {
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
  const loadSeq = useRef(0)
  const planSeq = useRef(0)
  const searchSeq = useRef(0)          // 请求序号: 只让最新一次请求写状态
  const searchAbort = useRef<AbortController | null>(null)

  const patch = useCallback((p: Partial<Form>) => setForm(f => ({ ...f, ...p })), [])
  function editCode(code: string) {
    ++loadSeq.current
    ++planSeq.current
    setPlanning(false)
    setLoading(false)
    setNotice('')
    patch({ code })
  }
  const meta = kline?.meta
  const bars = useMemo(() => kline?.bars ?? [], [kline])
  const plan: GridPlan | null = resp?.plan ?? null
  const priceDec = (meta?.tick ?? 0.01) < 0.01 ? 3 : 2
  const fmtPrice = (x?: number | null) => (x == null ? '-' : x.toFixed(priceDec))
  const dirty = !!resp && computedKey !== keyOf(form)
  const mismatch = !!meta && meta.code !== form.code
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
    const seq = ++loadSeq.current
    ++planSeq.current
    setPlanning(false); setComputedCfg(null); setRangeStack([]); setKline(null); setNotice('')
    setLoading(true); setError(''); setResp(null); setComputedKey(null); setPlanError('')
    try {
      const inst = await fetchGridInstrument(code, refresh)
      const kl = await fetchGridKline(inst.meta.code)
      if (seq !== loadSeq.current) return false
      if (inst.meta.code !== kl.meta.code || !kl.bars.length) throw new Error('行情代码不符或无日线，请重新加载')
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
      return true
    } catch (e) {
      if (seq !== loadSeq.current) return false
      setError(e instanceof Error ? e.message : '加载失败')
      setKline(null)
      return null
    } finally {
      if (seq === loadSeq.current) setLoading(false)
    }
  }, [patch])

  const runPlan = useCallback(async (cfg: Form) => {
    if (!cfg.code || !cfg.selStart || !cfg.selEnd || !cfg.replayStart) return
    const seq = ++planSeq.current
    setPlanning(true); setPlanError('')
    try {
      const r = await postGridPlan({
        code: cfg.code, sel_start: cfg.selStart, sel_end: cfg.selEnd, replay_start: cfg.replayStart,
        capital: cfg.capital, commission_bp: cfg.commissionBp, min_commission: cfg.minCommission,
        slippage_bp: cfg.slippageBp, stamp_tax_bp: cfg.stampBp,
        stop_mode: cfg.stopMode, stop_pct: cfg.stopPct, keep_lots: cfg.keepLots,
      })
      if (seq !== planSeq.current) return
      if (r.meta.code !== cfg.code) throw new Error('回放代码不符，已丢弃结果')
      setResp(r)
      setComputedKey(keyOf(cfg))
      setComputedCfg(cfg)
    } catch (e) {
      if (seq !== planSeq.current) return
      setPlanError(e instanceof Error ? e.message : '计算失败')
      setResp(null)
      setComputedKey(null)
    } finally {
      if (seq === planSeq.current) setPlanning(false)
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
    if (!await loadCode(cfg.code)) return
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
    } catch (e) {
      setPlanError(e instanceof Error ? e.message : '保存失败')
    }
  }

  const removeSaved = async (item: GridSaved) => {
    if (!window.confirm(`确认删除方案「${item.title}」？`)) return
    try {
      await deleteGridConfig(item.id)
      void refreshSaved()
    } catch {
      setPlanError('删除失败，方案仍然保留')
    }
  }

  const btnReason = useMemo(() => {
    if (loading) return '正在加载行情'
    if (!Number.isFinite(form.capital) || form.capital <= 0) return '请输入有效本金'
    if (!meta) return '先加载代码'
    if (mismatch) return `输入框是 ${form.code || '空'}, 当前行情是 ${meta.code}; 先点「加载日K」`
    if (!form.selStart || !form.selEnd) return '请填写定价区间'
    if (form.selStart > form.selEnd) return '定价区间起点晚于终点'
    if (!form.replayStart) return '请填写回放开始日'
    if (form.replayStart <= form.selEnd) return '回放开始日必须严格晚于定价区间终点'
    return ''
  }, [meta, mismatch, form, loading])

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
  const showPlan = !dirty && !!plan && !!plan.grid && !!plan.grade && !mismatch

  return { form, setForm, loading, error, planning, resp, computedCfg, selectMode, setSelectMode, rangeStack,
    planError, saved, saveTitle, setSaveTitle, notice, openList, setOpenList, searching, activeIdx,
    setActiveIdx, editCode, patch, meta, bars, plan, priceDec, fmtPrice, dirty, mismatch, typed,
    visibleSuggests, loadCode, runPlan, pickSymbol, onSearchKey, applySaved, saveCurrent,
    removeSaved, btnReason, onSelectRange, undoRange, restoreComputed, lineRows, metrics, sizing,
    guide, showPlan }
}

export type GridWorkspace = ReturnType<typeof useGridWorkspace>
