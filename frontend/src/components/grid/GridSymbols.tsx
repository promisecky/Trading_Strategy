import type { GridWorkspace } from './useGridWorkspace'

export default function GridSymbols(workspace: GridWorkspace) {
  const { form, setForm, loading, error, saved, saveTitle, setSaveTitle, notice, openList, setOpenList,
    searching, activeIdx, setActiveIdx, editCode, meta, typed, visibleSuggests, loadCode, runPlan,
    pickSymbol, onSearchKey, applySaved, saveCurrent, removeSaved, btnReason } = workspace
  return (
    <>
      {/* 代码与行情 */}
      <div className="bg-gray-900 border border-gray-800 rounded-lg p-4">
        <div className="flex flex-wrap items-end gap-3">
          <div className="relative">
            <label className="block text-xs text-gray-500 mb-1">搜索标的(代码 / 名称 / 拼音首字母)</label>
            <input
              value={form.code}
              onChange={e => { editCode(e.target.value.trim()); setOpenList(true) }}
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
            onClick={() => { const c = { ...form, code: '603009', selStart: '2024-12-19', selEnd: '2025-12-18', replayStart: '2025-12-30' }; setForm(c); void loadCode('603009').then(ok => { if (ok) { setForm(c); void runPlan(c) } }) }}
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

    </>
  )
}
