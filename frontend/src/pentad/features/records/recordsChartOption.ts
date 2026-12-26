import type { EChartsOption } from 'echarts';
import type { RecordsOverview, RecordsOverviewRow, RecordsPnlRow } from '@pentad/api/types';
import { compareByName } from '@pentad/shared/format';
import { MACRO_REGIMES, type MacroRegime } from '@pentad/features/macro/regime';
import type { DangerEpisode } from './recordsDanger';

const STRATEGY_COLOR = '#fa8c16';
const PURE_ATTACK_COLOR = '#cf1322';
const PURE_DEFENSE_COLOR = '#13c2c2';
const ATTACK_CASH_COLOR = '#1677ff';
const BENCHMARK_COLOR = '#722ed1';
const MA_COLOR = '#ad6800';
const BREADTH_COLOR = '#13c2c2';
const UP_RATIO_COLOR = '#1677ff';
const DD_COLOR = '#faad14';

export type NavSeriesKey = 'allweather' | 'pure_attack' | 'pure_defense' | 'attack_cash' | 'hs300';
export type NavSeriesVisibility = Record<NavSeriesKey, boolean>;

/** 伴生策略按日期的盘前持仓/PnL；按需加载，缺失时 tooltip 不展示该策略持仓。 */
export type RecordsStrategyPnlMaps = Partial<
  Record<'pure_attack' | 'pure_defense' | 'attack_cash', Record<string, RecordsPnlRow[]>>
>;

export const NAV_SERIES_OPTIONS: Array<{
  key: NavSeriesKey;
  label: string;
  color: string;
}> = [
  { key: 'allweather', label: '全天候', color: STRATEGY_COLOR },
  { key: 'pure_attack', label: '纯进攻', color: PURE_ATTACK_COLOR },
  { key: 'pure_defense', label: '纯防守', color: PURE_DEFENSE_COLOR },
  { key: 'attack_cash', label: '牛攻熊空', color: ATTACK_CASH_COLOR },
  { key: 'hs300', label: '沪深300', color: BENCHMARK_COLOR },
];

export const DEFAULT_NAV_SERIES_VISIBILITY: NavSeriesVisibility = {
  allweather: true,
  pure_attack: false,
  pure_defense: false,
  attack_cash: false,
  hs300: false,
};

const STATE_LABEL: Record<string, string> = { attack: '进攻', defense: '防御', cash: '空仓' };

export type RecordsRegime = MacroRegime | 'panic';

export const RECORDS_REGIME_ORDER: RecordsRegime[] = [
  'danger',
  'panic',
  'sentiment',
  'recovery',
  'normal',
];

export const RECORDS_REGIMES: Record<
  RecordsRegime,
  { label: string; color: string; bg: string }
> = {
  ...MACRO_REGIMES,
  danger: { ...MACRO_REGIMES.danger, label: '危险/熊市' },
  panic: { label: '恐慌出清', color: '#6c757d', bg: 'rgba(108,117,125,0.22)' },
};

export function regimeOf(row: RecordsOverviewRow): MacroRegime | null {
  if (row.hs300_close == null || row.hs300_ma250 == null || row.breadth60 == null) return null;
  const threshold = row.breadth_threshold ?? 0.3;
  const above = row.hs300_close >= row.hs300_ma250;
  const breadthOk = row.breadth60 >= threshold;
  if (above) return breadthOk ? 'normal' : 'sentiment';
  return breadthOk ? 'recovery' : 'danger';
}

/** 记录页背景/标注按执行口径展示：只有引擎判熊的 danger 才标红，危险象限中的其余日子单列为恐慌出清。 */
export function chartRegimeOf(row: RecordsOverviewRow): RecordsRegime | null {
  if (row.regime === 'bear') return 'danger';
  const raw = regimeOf(row);
  if (raw === 'danger' && row.regime === 'bull') return 'panic';
  return raw;
}

function pctText(value: number | null | undefined, digits = 2): string {
  return value == null || !Number.isFinite(value) ? '—' : `${(value * 100).toFixed(digits)}%`;
}

function signedPctText(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return '—';
  return `${value > 0 ? '+' : ''}${(value * 100).toFixed(2)}%`;
}

function signedPpText(value: number | null | undefined): string {
  const text = signedPctText(value);
  return text === '—' ? text : text.replace('%', 'pp');
}

function toneClass(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value) || value === 0) return 'records-tooltip__muted';
  return value > 0 ? 'records-tooltip__up' : 'records-tooltip__down';
}

function escapeHtml(value: string): string {
  return value.replace(
    /[&<>"']/g,
    (char) =>
      ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char] ?? char,
  );
}

function metricHtml(label: string, value: string, tone = ''): string {
  return (
    `<div class="records-tooltip__metric">` +
    `<span class="records-tooltip__label">${label}</span>` +
    `<span class="records-tooltip__value ${tone}">${value}</span>` +
    `</div>`
  );
}

function contributionHtml(row: RecordsPnlRow): string {
  const name = escapeHtml(row.name ?? row.code);
  return (
    `<div class="records-tooltip__contrib">` +
    `<div class="records-tooltip__identity">` +
    `<span class="records-tooltip__name" title="${name}">${name}</span>` +
    `<span class="records-tooltip__code">${escapeHtml(row.code)}</span>` +
    `</div>` +
    `<span class="records-tooltip__num">${pctText(row.weight_start, 1)}</span>` +
    `<span class="records-tooltip__num ${toneClass(row.day_return)}">${signedPctText(row.day_return)}</span>` +
    `<span class="records-tooltip__num ${toneClass(row.contribution)}">${signedPpText(row.contribution)}</span>` +
    `</div>`
  );
}

type AreaRange = [{ xAxis: string; itemStyle: { color: string } }, { xAxis: string }];

function rangesFromFlags(dates: string[], flags: boolean[], color: string): AreaRange[] {
  const ranges: AreaRange[] = [];
  let index = 0;
  while (index < flags.length) {
    if (!flags[index]) {
      index += 1;
      continue;
    }
    let end = index;
    while (end + 1 < flags.length && flags[end + 1]) end += 1;
    const next = dates[Math.min(end + 1, dates.length - 1)];
    ranges.push([{ xAxis: dates[index], itemStyle: { color } }, { xAxis: next }]);
    index = end + 1;
  }
  return ranges;
}

function dangerEpisodeKey(episode: DangerEpisode): string {
  return `${episode.startDate}-${episode.endDate}`;
}

function dangerLabelText(episode: DangerEpisode): string {
  const drop =
    episode.hs300Drawdown == null
      ? '—'
      : `${Math.abs(episode.hs300Drawdown) < 0.0005 ? '0.0' : (episode.hs300Drawdown * 100).toFixed(1)}%`;
  return `${episode.partialStart ? '≥' : ''}${episode.days}日${episode.ongoing ? '+' : ''} · ${drop}`;
}

function estimateLabelSpan(text: string, rowCount: number, isMobile: boolean, plotWidth: number): number {
  const fontSize = isMobile ? 8 : 10;
  let width = 0;
  for (const char of text) {
    width += /[\u4e00-\u9fff]/.test(char) ? fontSize : fontSize * 0.62;
  }
  width = width * 1.08 + 14;
  return Math.max(1, Math.ceil((rowCount * width) / Math.max(120, plotWidth)));
}

interface DangerLabelPlacement {
  text: string;
  lane: number;
  anchor: 'left' | 'right';
}

interface DangerLabelPlan {
  placements: Map<string, DangerLabelPlacement>;
  laneCount: number;
  laneStep: number;
}

/** 给危险区间标签排布竖向车道：>10 日必须展示；较短区间有空间则尽量展示。 */
function buildDangerLabelPlan(
  episodes: DangerEpisode[],
  rowCount: number,
  isMobile: boolean,
  plotWidth: number,
): DangerLabelPlan {
  const laneStep = isMobile ? 13 : 15;
  const laneOccupied: Array<Array<{ start: number; end: number }>> = [];
  const placements = new Map<string, DangerLabelPlacement>();
  const place = (episode: DangerEpisode, maxLanes: number) => {
    const text = dangerLabelText(episode);
    const span = estimateLabelSpan(text, rowCount, isMobile, plotWidth);
    const anchor: 'left' | 'right' = episode.startIndex + span > rowCount - 1 ? 'right' : 'left';
    const rectStart = anchor === 'left' ? episode.startIndex : Math.max(0, episode.endIndex + 1 - span);
    const rectEnd = anchor === 'left' ? episode.startIndex + span : episode.endIndex + 1;
    let lane = 0;
    for (; lane < laneOccupied.length; lane += 1) {
      const free = laneOccupied[lane].every((item) => rectEnd <= item.start || rectStart >= item.end);
      if (free) break;
    }
    if (lane === laneOccupied.length) {
      if (laneOccupied.length >= maxLanes) return;
      laneOccupied.push([]);
    }
    laneOccupied[lane].push({ start: rectStart, end: rectEnd });
    placements.set(dangerEpisodeKey(episode), { text, lane, anchor });
  };

  const longEpisodes = episodes
    .filter((episode) => episode.days > 10)
    .sort((left, right) => left.startIndex - right.startIndex);
  const shortEpisodes = episodes
    .filter((episode) => episode.days <= 10)
    .sort((left, right) => left.startIndex - right.startIndex);

  for (const episode of longEpisodes) place(episode, Number.POSITIVE_INFINITY);
  const maxLanes = Math.max(isMobile ? 8 : 9, laneOccupied.length);
  for (const episode of shortEpisodes) place(episode, maxLanes);

  return { placements, laneCount: laneOccupied.length, laneStep };
}

interface RecordsChartLayout {
  topTop: number;
  topHeight: number;
  middleTop: number;
  middleHeight: number;
  drawdownTop: number;
  drawdownBottom: number;
  sliderTop: number;
  sliderHeight: number;
}

function layoutRecordsChart(height: number, isMobile: boolean): RecordsChartLayout {
  const topTop = 34;
  const topHeight = Math.round(height * 0.2);
  const gap = isMobile ? 12 : 16;
  const middleTop = topTop + topHeight + gap;
  const sliderHeight = isMobile ? 14 : 18;
  const sliderTop = height - 4 - sliderHeight;
  const drawdownBottom = sliderTop - (isMobile ? 22 : 26);
  const drawdownHeight = Math.max(54, Math.round(height * 0.12));
  const drawdownTop = drawdownBottom - drawdownHeight;
  const middleBottom = drawdownTop - gap;
  const middleHeight = Math.max(100, middleBottom - middleTop);
  return {
    topTop,
    topHeight,
    middleTop,
    middleHeight,
    drawdownTop,
    drawdownBottom,
    sliderTop,
    sliderHeight,
  };
}

/** 区间统计拖选覆盖层对应的纵向绘图区（从上格顶部到下格回撤底部）。 */
export function recordsPlotBand(height: number, isMobile: boolean): { top: number; height: number } {
  const layout = layoutRecordsChart(height, isMobile);
  return { top: layout.topTop, height: layout.drawdownBottom - layout.topTop };
}

/** 根据危险区间标签车道数计算记录图表高度，保证净值曲线区域仍有足够空间。 */
export function recordsChartHeight(
  isMobile: boolean,
  rowCount: number,
  dangerEpisodes: DangerEpisode[],
  chartWidth?: number,
): number {
  const baseHeight = isMobile ? 540 : 680;
  if (rowCount < 2 || dangerEpisodes.length === 0) return baseHeight;
  const left = isMobile ? 38 : 64;
  const right = isMobile ? 42 : 64;
  const plotWidth = Math.max(160, (chartWidth ?? (isMobile ? 332 : 1382)) - left - right);
  const plan = buildDangerLabelPlan(dangerEpisodes, rowCount, isMobile, plotWidth);
  const labelHeight = isMobile ? 12 : 14;
  const labelsBlock = plan.laneCount * plan.laneStep + labelHeight + 12;
  const requiredNav = labelsBlock + (isMobile ? 160 : 180);
  let height = baseHeight;
  const currentNav = layoutRecordsChart(height, isMobile).middleHeight;
  if (currentNav < requiredNav) {
    height += Math.ceil((requiredNav - currentNav) / 0.65) + 8;
    while (layoutRecordsChart(height, isMobile).middleHeight < requiredNav) height += 4;
  }
  return height;
}

function dangerTooltipHtml(
  episode: DangerEpisode | undefined,
  index: number,
  row: RecordsOverviewRow,
): string {
  if (!episode) return '';
  const merged = episode.segments > 1;
  const duration = `${episode.partialStart ? '≥' : ''}${episode.days} 个交易日${episode.ongoing ? '+' : ''}`;
  const currentDay = index - episode.startIndex + 1;
  const gapNote = row.regime === 'bear' ? '' : '（当日非熊市）';
  const rows = [
    `<div class="records-tooltip__danger-row">`,
    `<span>${merged ? '合并区间' : '本段熊市'}</span>`,
    `<span>${duration} · 当前第 ${currentDay} 天${gapNote}</span>`,
    `</div>`,
  ];
  if (merged) {
    rows.push(
      `<div class="records-tooltip__danger-row">`,
      `<span>实际熊市</span>`,
      `<span>${episode.bearDays} 个交易日 · ${episode.segments} 段</span>`,
      `</div>`,
    );
  }
  rows.push(
    `<div class="records-tooltip__danger-row">`,
    `<span>沪深300最大回撤</span>`,
    `<span>${signedPctText(episode.hs300Drawdown)}</span>`,
    `</div>`,
  );
  return [
    `<div class="records-tooltip__danger">`,
    `<div class="records-tooltip__danger-head">`,
    `<span>${merged ? '熊市区间 · 合并展示' : '熊市区间'}</span>`,
    `<span>${escapeHtml(episode.startDate)} → ${escapeHtml(episode.endDate)}</span>`,
    `</div>`,
    ...rows,
    `</div>`,
  ].join('');
}

function drawdownAt(
  rows: RecordsOverviewRow[],
  index: number,
  valueOf: (row: RecordsOverviewRow) => number | null | undefined,
): number | null {
  let peak: number | null = null;
  for (let i = 0; i <= index; i += 1) {
    const value = valueOf(rows[i]);
    if (value == null || !Number.isFinite(value) || value <= 0) continue;
    peak = peak == null ? value : Math.max(peak, value);
  }
  const current = valueOf(rows[index]);
  if (current == null || peak == null || peak <= 0) return null;
  return current / peak - 1;
}

function tooltipHtml(
  rows: RecordsOverviewRow[],
  index: number,
  dangerEpisodes: DangerEpisode[],
  visible: NavSeriesVisibility,
  strategyPnl?: RecordsStrategyPnlMaps,
): string {
  const row = rows[index];
  if (!row) return '';
  const previous = index > 0 ? rows[index - 1] : undefined;
  const dangerEpisode = dangerEpisodes.find(
    (episode) => index >= episode.startIndex && index <= episode.endIndex,
  );
  const regime = chartRegimeOf(row);
  const regimeMeta = regime ? RECORDS_REGIMES[regime] : null;
  const stateColor =
    row.state === 'defense'
      ? 'var(--pentad-amber)'
      : row.state === 'attack'
        ? 'var(--pentad-up)'
        : 'var(--pentad-muted)';
  const firstNav = rows.find((item) => item.nav != null)?.nav ?? null;
  const cumulative = firstNav != null && firstNav > 0 ? row.nav / firstNav - 1 : null;
  const firstPureAttack = rows.find((item) => item.pure_attack_nav != null)?.pure_attack_nav ?? null;
  const pureAttackCumulative =
    row.pure_attack_nav != null && firstPureAttack != null && firstPureAttack > 0
      ? row.pure_attack_nav / firstPureAttack - 1
      : null;
  const pureAttackDaily =
    row.pure_attack_nav != null &&
    previous?.pure_attack_nav != null &&
    previous.pure_attack_nav > 0
      ? row.pure_attack_nav / previous.pure_attack_nav - 1
      : null;
  const firstPureDefense = rows.find((item) => item.pure_defense_nav != null)?.pure_defense_nav ?? null;
  const pureDefenseCumulative =
    row.pure_defense_nav != null && firstPureDefense != null && firstPureDefense > 0
      ? row.pure_defense_nav / firstPureDefense - 1
      : null;
  const pureDefenseDaily =
    row.pure_defense_nav != null &&
    previous?.pure_defense_nav != null &&
    previous.pure_defense_nav > 0
      ? row.pure_defense_nav / previous.pure_defense_nav - 1
      : null;
  const firstAttackCash = rows.find((item) => item.attack_cash_nav != null)?.attack_cash_nav ?? null;
  const attackCashCumulative =
    row.attack_cash_nav != null && firstAttackCash != null && firstAttackCash > 0
      ? row.attack_cash_nav / firstAttackCash - 1
      : null;
  const attackCashDaily =
    row.attack_cash_nav != null &&
    previous?.attack_cash_nav != null &&
    previous.attack_cash_nav > 0
      ? row.attack_cash_nav / previous.attack_cash_nav - 1
      : null;
  const firstHs300Close = rows.find((item) => item.hs300_close != null)?.hs300_close ?? null;
  const hs300Cumulative =
    row.hs300_nav != null
      ? row.hs300_nav - 1
      : firstHs300Close != null && firstHs300Close > 0 && row.hs300_close != null
        ? row.hs300_close / firstHs300Close - 1
        : null;
  const hs300Daily =
    row.hs300_close != null &&
    previous?.hs300_close != null &&
    previous.hs300_close > 0
      ? row.hs300_close / previous.hs300_close - 1
      : null;

  const selectedSeries: Array<{
    key: NavSeriesKey;
    label: string;
    color: string;
    cumulative: number | null;
    daily: number | null;
  }> = [];
  if (visible.allweather) {
    selectedSeries.push({
      key: 'allweather',
      label: '全天候',
      color: STRATEGY_COLOR,
      cumulative,
      daily: row.day_return,
    });
  }
  if (visible.pure_attack) {
    selectedSeries.push({
      key: 'pure_attack',
      label: '纯进攻',
      color: PURE_ATTACK_COLOR,
      cumulative: pureAttackCumulative,
      daily: pureAttackDaily,
    });
  }
  if (visible.pure_defense) {
    selectedSeries.push({
      key: 'pure_defense',
      label: '纯防守',
      color: PURE_DEFENSE_COLOR,
      cumulative: pureDefenseCumulative,
      daily: pureDefenseDaily,
    });
  }
  if (visible.attack_cash) {
    selectedSeries.push({
      key: 'attack_cash',
      label: '牛攻熊空',
      color: ATTACK_CASH_COLOR,
      cumulative: attackCashCumulative,
      daily: attackCashDaily,
    });
  }
  if (visible.hs300) {
    selectedSeries.push({
      key: 'hs300',
      label: '沪深300',
      color: BENCHMARK_COLOR,
      cumulative: hs300Cumulative,
      daily: hs300Daily,
    });
  }

  const comparisonHtml = selectedSeries.length
    ? [
        '<div class="records-tooltip__compare">',
        '<div class="records-tooltip__compare-head"><span>已选曲线</span><span>区间累计</span><span>当日</span></div>',
        ...selectedSeries.map(
          (item) =>
            '<div class="records-tooltip__compare-row">' +
            `<span class="records-tooltip__compare-name"><i style="background:${item.color}"></i>${item.label}</span>` +
            `<span class="records-tooltip__num ${toneClass(item.cumulative)}">${signedPctText(item.cumulative)}</span>` +
            `<span class="records-tooltip__num ${toneClass(item.daily)}">${signedPctText(item.daily)}</span>` +
            '</div>',
        ),
        '</div>',
      ].join('')
    : '';

  const detailMetrics = visible.allweather
    ? [
        metricHtml('净值', row.nav.toFixed(4)),
        metricHtml('本段收益', signedPctText(row.segment_return), toneClass(row.segment_return)),
        ...(row.is_rebalance && row.closed_segment_return != null
          ? [metricHtml('上段收益', signedPctText(row.closed_segment_return), toneClass(row.closed_segment_return))]
          : []),
        metricHtml('收盘持仓', `${row.positions_count} 只`),
        metricHtml('现金', pctText(row.cash_weight, 2)),
        metricHtml('暴露路径信号', pctText(row.overlay_exposure, 2)),
        metricHtml('结构风控乘数', pctText(row.theme_risk_multiplier, 2)),
      ]
    : [];
  const detailMetricsHtml = visible.allweather
    ? `<div class="records-tooltip__metrics">${detailMetrics.join('')}</div>`
    : '';

  // 持仓区跟随已勾选曲线：全天候（当日防御或进攻）与各伴生策略的盘前持仓并列展示。
  const holdingSections: Array<{
    key: 'allweather' | 'pure_attack' | 'pure_defense' | 'attack_cash';
    label: string;
    color: string;
    daily: number | null;
    pnl: RecordsPnlRow[];
  }> = [];
  if (visible.allweather) {
    holdingSections.push({
      key: 'allweather',
      label: '全天候',
      color: STRATEGY_COLOR,
      daily: row.day_return,
      pnl: row.pnl ?? [],
    });
  }
  if (visible.pure_attack && strategyPnl?.pure_attack?.[row.date] !== undefined) {
    holdingSections.push({
      key: 'pure_attack',
      label: '纯进攻',
      color: PURE_ATTACK_COLOR,
      daily: pureAttackDaily,
      pnl: strategyPnl.pure_attack[row.date],
    });
  }
  if (visible.pure_defense && strategyPnl?.pure_defense?.[row.date] !== undefined) {
    holdingSections.push({
      key: 'pure_defense',
      label: '纯防守',
      color: PURE_DEFENSE_COLOR,
      daily: pureDefenseDaily,
      pnl: strategyPnl.pure_defense[row.date],
    });
  }
  if (visible.attack_cash && strategyPnl?.attack_cash?.[row.date] !== undefined) {
    holdingSections.push({
      key: 'attack_cash',
      label: '牛攻熊空',
      color: ATTACK_CASH_COLOR,
      daily: attackCashDaily,
      pnl: strategyPnl.attack_cash[row.date],
    });
  }
  const holdingsHtml = holdingSections
    .map((section) => {
      const pnl = [...section.pnl].sort(compareByName);
      return [
        '<div class="records-tooltip__section">',
        `<span class="records-tooltip__section-title"><i style="background:${section.color}"></i>${section.label} · 盘前持仓</span>`,
        `<span class="records-tooltip__section-total">合计 <span class="${toneClass(section.daily)}">${signedPctText(section.daily)}</span></span>`,
        '</div>',
        pnl.length
          ? '<div class="records-tooltip__columns"><span>标的</span><span>权重</span><span>涨跌</span><span>贡献</span></div>' +
            pnl.map(contributionHtml).join('')
          : '<div class="records-tooltip__empty">空仓，无 ETF 贡献</div>',
      ].join('');
    })
    .join('');

  const drawdownItems: Array<{ label: string; value: number | null; color?: string }> = [];
  if (visible.allweather) {
    drawdownItems.push({ label: '全天候回撤', value: row.drawdown, color: DD_COLOR });
  }
  if (visible.pure_attack) {
    drawdownItems.push({
      label: '纯进攻回撤',
      value: drawdownAt(rows, index, (item) => item.pure_attack_nav),
      color: PURE_ATTACK_COLOR,
    });
  }
  if (visible.pure_defense) {
    drawdownItems.push({
      label: '纯防守回撤',
      value: drawdownAt(rows, index, (item) => item.pure_defense_nav),
      color: PURE_DEFENSE_COLOR,
    });
  }
  if (visible.attack_cash) {
    drawdownItems.push({
      label: '牛攻熊空回撤',
      value: drawdownAt(rows, index, (item) => item.attack_cash_nav),
      color: ATTACK_CASH_COLOR,
    });
  }
  if (visible.hs300) {
    drawdownItems.push({ label: '沪深300回撤', value: row.hs300_drawdown, color: BENCHMARK_COLOR });
  }
  const drawdownHtml = drawdownItems.length
    ? [
        '<div class="records-tooltip__drawdown">',
        '<div class="records-tooltip__drawdown-title">当前回撤</div>',
        ...drawdownItems.map(
          (item) =>
            '<div class="records-tooltip__drawdown-row">' +
            `<span class="records-tooltip__drawdown-label"><i style="background:${item.color ?? '#8c8c8c'}"></i>${item.label}</span>` +
            `<span class="${toneClass(item.value)}">${signedPctText(item.value)}</span>` +
            '</div>',
        ),
        '</div>',
      ].join('')
    : '';

  return [
    '<div class="records-tooltip">',
    '<div class="records-tooltip__head">',
    '<div>' +
      `<span class="records-tooltip__date">${escapeHtml(row.date)}</span>` +
      (visible.allweather
        ? `<span class="records-tooltip__state" style="color:${stateColor}">${STATE_LABEL[row.state] ?? escapeHtml(row.state)}</span>`
        : '') +
      '</div>',
    regimeMeta
      ? `<span class="records-tooltip__regime" style="color:${regimeMeta.color}">${regimeMeta.label}</span>`
      : '',
    '</div>',
    dangerTooltipHtml(dangerEpisode, index, row),
    comparisonHtml,
    detailMetricsHtml,
    holdingsHtml,
    '<div class="records-tooltip__footer">',
    `广度 ${pctText(row.breadth60)} / 阈值 ${pctText(row.breadth_threshold)} · ` +
      `10日均上涨ETF ${pctText(row.up_ratio_ma10, 1)} · ` +
      `沪深300 ${row.hs300_close == null ? '—' : row.hs300_close.toFixed(2)} / MA250 ${row.hs300_ma250 == null ? '—' : row.hs300_ma250.toFixed(2)}`,
    '<div class="records-tooltip__hint">点击查看当日持仓、归因与成交</div>',
    drawdownHtml,
    '</div>',
    '</div>',
  ].join('');
}

/** 记录页走势：宏观四象限背景 + 全天候/沪深300 净值 + 回撤。 */
export function buildRecordsChartOption(
  data: RecordsOverview,
  isMobile = false,
  dangerEpisodes: DangerEpisode[] = [],
  chartHeight?: number,
  chartWidth?: number,
  visibleNavSeries: NavSeriesVisibility = DEFAULT_NAV_SERIES_VISIBILITY,
  strategyPnl?: RecordsStrategyPnlMaps,
): EChartsOption | null {
  const rows = data.rows;
  if (rows.length < 2) return null;
  const axisFont = isMobile ? 9 : 10;
  const height = chartHeight ?? (isMobile ? 540 : 680);
  const left = isMobile ? 38 : 64;
  const right = isMobile ? 42 : 64;
  const plotWidth = Math.max(160, (chartWidth ?? (isMobile ? 332 : 1382)) - left - right);
  const dangerPlan = buildDangerLabelPlan(dangerEpisodes, rows.length, isMobile, plotWidth);
  const {
    topTop,
    topHeight,
    middleTop,
    middleHeight,
    drawdownTop,
    drawdownBottom,
    sliderHeight,
  } = layoutRecordsChart(height, isMobile);
  const dates = rows.map((row) => row.date);
  const regimes = rows.map(chartRegimeOf);
  const firstNav = data.start_nav ?? rows[0].nav;
  const firstPureAttackNav = rows.find((row) => row.pure_attack_nav != null)?.pure_attack_nav ?? null;
  const firstPureDefenseNav = rows.find((row) => row.pure_defense_nav != null)?.pure_defense_nav ?? null;
  const firstAttackCashNav = rows.find((row) => row.attack_cash_nav != null)?.attack_cash_nav ?? null;
  const thresholdPct = (rows.find((row) => row.breadth_threshold != null)?.breadth_threshold ?? 0.3) * 100;

  const navPct = rows.map((row) => (firstNav ? Number(((row.nav / firstNav - 1) * 100).toFixed(2)) : null));
  const pureAttackPct = rows.map((row) =>
    row.pure_attack_nav != null && firstPureAttackNav
      ? Number(((row.pure_attack_nav / firstPureAttackNav - 1) * 100).toFixed(2))
      : null,
  );
  const pureDefensePct = rows.map((row) =>
    row.pure_defense_nav != null && firstPureDefenseNav
      ? Number(((row.pure_defense_nav / firstPureDefenseNav - 1) * 100).toFixed(2))
      : null,
  );
  const attackCashPct = rows.map((row) =>
    row.attack_cash_nav != null && firstAttackCashNav
      ? Number(((row.attack_cash_nav / firstAttackCashNav - 1) * 100).toFixed(2))
      : null,
  );
  const hs300Pct = rows.map((row) =>
    row.hs300_nav == null ? null : Number(((row.hs300_nav - 1) * 100).toFixed(2)),
  );
  const maGap = rows.map((row) =>
    row.hs300_close != null && row.hs300_ma250
      ? Number(((row.hs300_close / row.hs300_ma250 - 1) * 100).toFixed(2))
      : null,
  );
  const breadth = rows.map((row) =>
    row.breadth60 == null ? null : Number((row.breadth60 * 100).toFixed(2)),
  );
  const upRatioMa10 = rows.map((row) =>
    row.up_ratio_ma10 == null ? null : Number((row.up_ratio_ma10 * 100).toFixed(2)),
  );
  const strategyDrawdown = rows.map((row) =>
    row.drawdown == null ? null : Number((row.drawdown * 100).toFixed(2)),
  );
  const hs300Drawdown = rows.map((row) =>
    row.hs300_drawdown == null ? null : Number((row.hs300_drawdown * 100).toFixed(2)),
  );
  const pureDrawdown = (getter: (row: RecordsOverviewRow) => number | null | undefined) => {
    let peak: number | null = null;
    return rows.map((row) => {
      const value = getter(row);
      if (value == null || !Number.isFinite(value) || value <= 0) return null;
      peak = peak == null ? value : Math.max(peak, value);
      return Number(((value / peak - 1) * 100).toFixed(2));
    });
  };
  const pureAttackDrawdown = pureDrawdown((row) => row.pure_attack_nav);
  const pureDefenseDrawdown = pureDrawdown((row) => row.pure_defense_nav);
  const attackCashDrawdown = pureDrawdown((row) => row.attack_cash_nav);

  const areaByRegime: Record<RecordsRegime, AreaRange[]> = {
    danger: [],
    panic: [],
    sentiment: [],
    recovery: [],
    normal: [],
  };
  for (const key of RECORDS_REGIME_ORDER) {
    areaByRegime[key] = rangesFromFlags(
      dates,
      regimes.map((regime) => regime === key),
      RECORDS_REGIMES[key].bg,
    );
  }
  const backgroundAreas = RECORDS_REGIME_ORDER.flatMap((key) => areaByRegime[key]);

  const dangerAreas = dangerEpisodes.map((episode) => {
    const areaEnd = dates[Math.min(episode.endIndex + 1, dates.length - 1)] ?? episode.endDate;
    return [
      {
        xAxis: episode.startDate,
        itemStyle: {
          color: 'rgba(207,19,34,0.07)',
          borderColor: MACRO_REGIMES.danger.color,
          borderWidth: 1,
          borderType: 'dashed' as const,
        },
      },
      { xAxis: areaEnd },
    ];
  });

  const dangerLabelHeight = isMobile ? 12 : 14;
  const dangerLabelPoints: Array<Record<string, unknown>> = [];
  for (const episode of dangerEpisodes) {
    const placement = dangerPlan.placements.get(dangerEpisodeKey(episode));
    if (!placement) continue;
    const areaEnd = dates[Math.min(episode.endIndex + 1, dates.length - 1)] ?? episode.endDate;
    const x = placement.anchor === 'left' ? episode.startDate : areaEnd;
    const y =
      (2 + dangerLabelHeight / 2 + placement.lane * dangerPlan.laneStep) / middleHeight;
    dangerLabelPoints.push({
      value: [x, y],
      label: {
        show: true,
        formatter: placement.text,
        position: placement.anchor === 'left' ? 'right' : 'left',
        distance: 2,
        color: '#fff',
        backgroundColor: 'rgba(207,19,34,0.88)',
        padding: [2, 4],
        borderRadius: 3,
        fontSize: isMobile ? 8 : 10,
        fontWeight: 600,
      },
    });
  }

  const stateChanges: Array<Record<string, unknown>> = [];
  for (let i = 1; i < rows.length; i += 1) {
    if (rows[i].state === rows[i - 1].state) continue;
    const next = rows[i].state;
    const color = next === 'defense' ? '#fa8c16' : next === 'cash' ? '#cf1322' : '#389e0d';
    stateChanges.push({
      xAxis: rows[i].date,
      lineStyle: { color, type: 'dashed', width: 1 },
      label: { show: false },
      emphasis: {
        label: { show: true, formatter: STATE_LABEL[next] ?? next, color, fontSize: 10 },
      },
    });
  }
  const maxAbs = Math.max(
    10,
    Math.ceil(
      Math.max(...[...maGap, ...rows.map((row) => (row.breadth60 == null ? 0 : (row.breadth60 - (row.breadth_threshold ?? 0.3)) * 100))].map((value) => Math.abs(value ?? 0)), 0,
      10) / 10,
    ) * 10,
  );

  const backgroundSeries = [0, 1, 2].map((gridIndex) => ({
    name: `regime-${gridIndex}`,
    type: 'line' as const,
    xAxisIndex: gridIndex,
    yAxisIndex: gridIndex === 0 ? 0 : gridIndex === 1 ? 2 : 3,
    data: [],
    silent: true,
    z: 0,
    symbol: 'none',
    lineStyle: { width: 0 },
    markArea: { silent: true, data: backgroundAreas },
  }));

  return {
    animation: false,
    tooltip: {
      trigger: 'axis',
      confine: true,
      axisPointer: { type: 'line' },
      backgroundColor: 'transparent',
      borderWidth: 0,
      padding: 0,
      textStyle: { color: 'var(--pentad-text)', fontSize: 12 },
      extraCssText: 'box-shadow:none;',
      formatter: (params: unknown) => {
        const index = (params as Array<{ dataIndex?: number }>).find(
          (item) => typeof item.dataIndex === 'number',
        )?.dataIndex;
        return index == null
          ? ''
          : tooltipHtml(rows, index, dangerEpisodes, visibleNavSeries, strategyPnl);
      },
    },
    legend: {
      type: isMobile ? 'scroll' : 'plain',
      top: 0,
      left: 'center',
      itemGap: isMobile ? 6 : 10,
      itemWidth: isMobile ? 8 : 10,
      itemHeight: isMobile ? 7 : 8,
      textStyle: { fontSize: isMobile ? 9 : 10, color: '#8c8c8c' },
      data: ['MA250偏离', 'breadth60', '10日均上涨'],
    },
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
    grid: [
      { left, right, top: topTop, height: topHeight },
      { left, right, top: middleTop, height: middleHeight },
      { left, right, top: drawdownTop, height: drawdownBottom - drawdownTop },
    ],
    xAxis: [
      {
        type: 'category',
        data: dates,
        gridIndex: 0,
        boundaryGap: false,
        axisLabel: { show: false },
        axisLine: { lineStyle: { color: '#d9d9d9' } },
      },
      {
        type: 'category',
        data: dates,
        gridIndex: 1,
        boundaryGap: false,
        axisLabel: { show: false },
        axisLine: { lineStyle: { color: '#d9d9d9' } },
      },
      {
        type: 'category',
        data: dates,
        gridIndex: 2,
        boundaryGap: false,
        axisLabel: { fontSize: axisFont, color: '#8c8c8c', hideOverlap: true },
        axisLine: { lineStyle: { color: '#d9d9d9' } },
      },
    ],
    yAxis: [
      {
        gridIndex: 0,
        type: 'value',
        min: -maxAbs,
        max: maxAbs,
        axisLabel: { fontSize: axisFont, color: MA_COLOR, formatter: '{value}%' },
        splitLine: { lineStyle: { color: '#f0f0f0' } },
      },
      {
        gridIndex: 0,
        type: 'value',
        min: thresholdPct - 70,
        max: thresholdPct + 70,
        interval: 20,
        position: 'right',
        axisLabel: {
          fontSize: axisFont,
          color: '#8c8c8c',
          formatter: (value: number) => (value < 0 || value > 100 ? '' : `${value}%`),
        },
        splitLine: { show: false },
      },
      {
        gridIndex: 1,
        type: 'value',
        axisLabel: { fontSize: axisFont, color: '#8c8c8c', formatter: '{value}%' },
        splitLine: { lineStyle: { color: '#f0f0f0' } },
      },
      {
        gridIndex: 2,
        type: 'value',
        axisLabel: { fontSize: axisFont, color: '#8c8c8c', formatter: '{value}%' },
        splitLine: { lineStyle: { color: '#f5f5f5' } },
      },
      {
        gridIndex: 1,
        type: 'value',
        min: 0,
        max: 1,
        show: false,
        splitLine: { show: false },
      },
    ],
    dataZoom: [
      { type: 'inside', xAxisIndex: [0, 1, 2], start: 0, end: 100 },
      { type: 'slider', xAxisIndex: [0, 1, 2], bottom: 4, height: sliderHeight },
    ],
    series: [
      {
        name: 'MA250偏离',
        type: 'line',
        xAxisIndex: 0,
        yAxisIndex: 0,
        showSymbol: false,
        connectNulls: false,
        data: maGap,
        lineStyle: { width: 1.5, color: MA_COLOR },
        itemStyle: { color: MA_COLOR },
        z: 3,
        markLine: {
          silent: true,
          symbol: 'none',
          data: [
            {
              yAxis: 0,
              lineStyle: { color: '#8c8c8c', type: 'dashed', width: 1 },
              label: { show: false },
            },
          ],
        },
      },
      {
        name: 'breadth60',
        type: 'line',
        xAxisIndex: 0,
        yAxisIndex: 1,
        showSymbol: false,
        connectNulls: false,
        data: breadth,
        lineStyle: { width: 1.5, color: BREADTH_COLOR },
        itemStyle: { color: BREADTH_COLOR },
        z: 3,
        markLine: {
          silent: true,
          symbol: 'none',
          label: {
            position: 'end',
            formatter: `${thresholdPct.toFixed(0)}%`,
            color: BREADTH_COLOR,
            fontSize: 10,
          },
          lineStyle: { color: BREADTH_COLOR, type: 'dashed', width: 1 },
          data: [{ yAxis: thresholdPct }],
        },
      },
      {
        name: '10日均上涨',
        type: 'line',
        xAxisIndex: 0,
        yAxisIndex: 1,
        showSymbol: false,
        connectNulls: false,
        data: upRatioMa10,
        lineStyle: { width: 1.5, color: UP_RATIO_COLOR },
        itemStyle: { color: UP_RATIO_COLOR },
        z: 3,
        markLine: {
          silent: true,
          symbol: 'none',
          label: {
            position: 'start',
            formatter: '35%',
            color: UP_RATIO_COLOR,
            fontSize: 10,
          },
          lineStyle: { color: UP_RATIO_COLOR, type: 'dashed', width: 1, opacity: 0.7 },
          data: [{ yAxis: 35 }],
        },
      },
      ...(visibleNavSeries.allweather
        ? [
            {
              name: '全天候',
              type: 'line',
              xAxisIndex: 1,
              yAxisIndex: 2,
              showSymbol: false,
              connectNulls: false,
              data: navPct,
              lineStyle: { width: 2, color: STRATEGY_COLOR },
              itemStyle: { color: STRATEGY_COLOR },
              z: 4,
              markLine: { silent: true, symbol: 'none', data: stateChanges },
            },
          ]
        : []),
      ...(visibleNavSeries.pure_attack
        ? [
            {
              name: '纯进攻',
              type: 'line',
              xAxisIndex: 1,
              yAxisIndex: 2,
              showSymbol: false,
              connectNulls: false,
              data: pureAttackPct,
              lineStyle: { width: 2, color: PURE_ATTACK_COLOR },
              itemStyle: { color: PURE_ATTACK_COLOR },
              z: 4,
            },
          ]
        : []),
      ...(visibleNavSeries.pure_defense
        ? [
            {
              name: '纯防守',
              type: 'line',
              xAxisIndex: 1,
              yAxisIndex: 2,
              showSymbol: false,
              connectNulls: false,
              data: pureDefensePct,
              lineStyle: { width: 1.5, color: PURE_DEFENSE_COLOR },
              itemStyle: { color: PURE_DEFENSE_COLOR },
              z: 3,
            },
          ]
        : []),
      ...(visibleNavSeries.attack_cash
        ? [
            {
              name: '牛攻熊空',
              type: 'line',
              xAxisIndex: 1,
              yAxisIndex: 2,
              showSymbol: false,
              connectNulls: false,
              data: attackCashPct,
              lineStyle: { width: 2, color: ATTACK_CASH_COLOR },
              itemStyle: { color: ATTACK_CASH_COLOR },
              z: 4,
            },
          ]
        : []),
      ...(visibleNavSeries.hs300
        ? [
            {
              name: '沪深300',
              type: 'line',
              xAxisIndex: 1,
              yAxisIndex: 2,
              showSymbol: false,
              connectNulls: false,
              data: hs300Pct,
              lineStyle: { width: 1.5, color: BENCHMARK_COLOR },
              itemStyle: { color: BENCHMARK_COLOR },
              z: 3,
            },
          ]
        : []),
      ...(visibleNavSeries.allweather
        ? [
            {
              name: '全天候回撤',
              type: 'line',
              xAxisIndex: 2,
              yAxisIndex: 3,
              showSymbol: false,
              connectNulls: false,
              data: strategyDrawdown,
              lineStyle: { width: 1.5, color: DD_COLOR },
              itemStyle: { color: DD_COLOR },
              areaStyle: { color: 'rgba(250,173,20,0.12)' },
              z: 3,
            },
          ]
        : []),
      ...(visibleNavSeries.pure_attack
        ? [
            {
              name: '纯进攻回撤',
              type: 'line',
              xAxisIndex: 2,
              yAxisIndex: 3,
              showSymbol: false,
              connectNulls: false,
              data: pureAttackDrawdown,
              lineStyle: { width: 1.2, color: PURE_ATTACK_COLOR, type: 'dashed' },
              itemStyle: { color: PURE_ATTACK_COLOR },
              z: 2,
            },
          ]
        : []),
      ...(visibleNavSeries.pure_defense
        ? [
            {
              name: '纯防守回撤',
              type: 'line',
              xAxisIndex: 2,
              yAxisIndex: 3,
              showSymbol: false,
              connectNulls: false,
              data: pureDefenseDrawdown,
              lineStyle: { width: 1.2, color: PURE_DEFENSE_COLOR, type: 'dashed' },
              itemStyle: { color: PURE_DEFENSE_COLOR },
              z: 2,
            },
          ]
        : []),
      ...(visibleNavSeries.attack_cash
        ? [
            {
              name: '牛攻熊空回撤',
              type: 'line',
              xAxisIndex: 2,
              yAxisIndex: 3,
              showSymbol: false,
              connectNulls: false,
              data: attackCashDrawdown,
              lineStyle: { width: 1.2, color: ATTACK_CASH_COLOR, type: 'dashed' },
              itemStyle: { color: ATTACK_CASH_COLOR },
              z: 2,
            },
          ]
        : []),
      ...(visibleNavSeries.hs300
        ? [
            {
              name: '沪深300回撤',
              type: 'line',
              xAxisIndex: 2,
              yAxisIndex: 3,
              showSymbol: false,
              connectNulls: false,
              data: hs300Drawdown,
              lineStyle: { width: 1, color: '#8c8c8c', type: 'dashed' },
              itemStyle: { color: '#8c8c8c' },
              z: 2,
            },
          ]
        : []),
      ...backgroundSeries,
      {
        name: '危险区间标注',
        type: 'line',
        xAxisIndex: 1,
        yAxisIndex: 2,
        data: [],
        silent: true,
        symbol: 'none',
        z: 2,
        markArea: { silent: true, data: dangerAreas },
      },
      {
        name: '危险区间标签',
        type: 'scatter',
        xAxisIndex: 1,
        yAxisIndex: 4,
        data: dangerLabelPoints,
        silent: true,
        symbolSize: 1,
        itemStyle: { color: 'transparent' },
        z: 10,
      },
    ],
  } as EChartsOption;
}
