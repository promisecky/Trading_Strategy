import type {
  AllweatherPnlRow,
  TodayAllweatherPreview,
  TodayOfficial,
  TodayPreviewTrade,
} from '@pentad/api/types/today';

export const STATE_LABEL: Record<string, string> = {
  attack: '进攻',
  defense: '防御',
  cash: '空仓',
};

export const REGIME_LABEL: Record<string, string> = {
  bull: '牛市',
  bear: '熊市',
};

export function stateText(value: string | null | undefined): string {
  return value ? (STATE_LABEL[value] ?? value) : '—';
}

export function regimeText(value: string | null | undefined): string {
  return value ? (REGIME_LABEL[value] ?? value) : '—';
}

/** 策略状态：进攻=红（风险偏好），防御=橙（谨慎），空仓=灰。 */
export function stateColor(value: string | null | undefined): string | undefined {
  if (value === 'attack') return 'var(--pentad-up)';
  if (value === 'defense') return 'var(--pentad-amber)';
  if (value === 'cash') return 'var(--pentad-muted)';
  return undefined;
}

/** 宏观 regime 跟随 A 股涨跌语义：牛=红，熊=绿。 */
export function regimeColor(value: string | null | undefined): string | undefined {
  if (value === 'bull') return 'var(--pentad-up)';
  if (value === 'bear') return 'var(--pentad-down)';
  return undefined;
}

/** Antd Tag 版状态色，和 stateColor 保持同一语义。 */
export function stateTagColor(value: string | null | undefined): string {
  if (value === 'attack') return 'red';
  if (value === 'defense') return 'orange';
  return 'default';
}

export function statusMeta(status: string | null | undefined): {
  color: string;
  text: string;
} {
  if (status === 'ok') return { color: 'green', text: '正常' };
  if (status === 'degraded') return { color: 'orange', text: '降级' };
  if (status === 'blocked') return { color: 'red', text: '阻断' };
  return { color: 'default', text: status ?? '未生成' };
}

export function priceModeText(mode: string | null | undefined): string {
  if (mode === 'intraday') return '盘中实时';
  if (mode === 'close') return '收盘价';
  if (mode === 'mixed') return '部分陈旧';
  if (mode === 'carried_close') return '沿用最近收盘';
  return '—';
}

export function dataSourceText(value: string | null | undefined): string {
  if (value === 'intraday' || value === 'intraday_projected') return '盘中';
  if (value === 'settled') return '正式';
  if (value === 'carried' || value === 'settled_carried') return '沿用';
  if (value === 'missing') return '缺失';
  return value ?? '—';
}

export function previewVerdict(preview: TodayAllweatherPreview): {
  tone: 'success' | 'info' | 'warning';
  title: string;
  detail: string;
} {
  const status = preview.data_status ?? preview.status;
  if (status === 'blocked' || (status && status !== 'ok' && status !== 'degraded')) {
    return { tone: 'warning', title: '数据不足，暂不操作', detail: '等待下一轮盘中采样或正式事实。' };
  }
  if (preview.is_rebalance && (preview.trade_count ?? preview.trades?.length ?? 0) > 0) {
    return { tone: 'info', title: '建议收盘调仓', detail: '今日收盘前按操作清单成交。' };
  }
  if (preview.is_rebalance) {
    return { tone: 'success', title: '无需操作，继续持有', detail: '调仓日目标与当前权重一致，无成交。' };
  }
  return { tone: 'success', title: '无需操作，继续持有', detail: '今日无需交易。' };
}

export function officialVerdict(official: TodayOfficial): {
  tone: 'success' | 'info' | 'warning';
  title: string;
  detail: string;
} {
  if (official.data_status === 'blocked') {
    return { tone: 'warning', title: '当日未调仓（数据阻断）', detail: '该日正式记录不完整，请结合数据提示查看。' };
  }
  if (official.is_rebalance) {
    return { tone: 'info', title: '已在收盘执行调仓', detail: `调仓日 ${official.date}，按当日收盘价成交。` };
  }
  return { tone: 'success', title: '当日未调仓', detail: '继续持有上一交易日组合。' };
}

export function reasonLabel(
  payload: TodayAllweatherPreview | TodayOfficial,
): string {
  return payload.reason_text ?? payload.reason ?? '—';
}

/** 小幅权重回归（不是新增配置）。只有买卖两侧都已存在时才叫再平衡。 */
export function classifyTrade(trade: TodayPreviewTrade): {
  label: string;
  smallRebalance: boolean;
} {
  const small = 0.005;
  const smallRebalance =
    trade.prev_weight > small &&
    trade.target_weight > small &&
    Math.abs(trade.delta_weight) < small;
  return {
    label: smallRebalance ? '再平衡' : trade.action === 'buy' ? '买入' : '卖出',
    smallRebalance,
  };
}

export function pnlUnavailable(
  rows: AllweatherPnlRow[] | undefined,
  priceMode: string | null | undefined,
): boolean {
  if (priceMode === 'carried_close') return true;
  return Boolean(rows?.length) && rows!.every((row) => row.stale);
}
