/** 操作动作配色: 青色=买入, 品红=卖出(与 K 线红绿、均线橙紫全部错开, 图上用同一套色)。 */
export const ACTION_STYLE: Record<string, { badge: string; border: string; text: string; dot: string }> = {
  BUY: { badge: 'bg-cyan-500/20 text-cyan-200', border: 'border-cyan-500/60', text: 'text-cyan-200', dot: 'bg-cyan-400' },
  SELL: { badge: 'bg-fuchsia-500/20 text-fuchsia-200', border: 'border-fuchsia-500/60', text: 'text-fuchsia-200', dot: 'bg-fuchsia-400' },
  HOLD: { badge: 'bg-slate-500/20 text-slate-200', border: 'border-slate-600/60', text: 'text-slate-200', dot: 'bg-slate-400' },
  WAIT: { badge: 'bg-gray-800 text-gray-400', border: 'border-gray-700', text: 'text-gray-400', dot: 'bg-gray-600' },
}

export const ACTION_LABEL: Record<string, string> = { BUY: '买入', SELL: '卖出', HOLD: '持仓', WAIT: '空仓' }