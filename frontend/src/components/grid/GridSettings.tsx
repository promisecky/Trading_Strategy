import type { GridWorkspace } from './useGridWorkspace'
import type { Form } from './form'
import GridKline from './GridKline'

export default function GridSettings(workspace: GridWorkspace) {
  const { form, planning, computedCfg, selectMode, setSelectMode, rangeStack, planError, patch, meta, bars,
    plan, priceDec, dirty, runPlan, btnReason, onSelectRange, undoRange, restoreComputed, showPlan } = workspace
  return (
    <>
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

    </>
  )
}
