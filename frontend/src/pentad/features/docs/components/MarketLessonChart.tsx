import { useMemo } from 'react';
import { Card, Col, Grid, Row, Space, Statistic, Typography } from 'antd';
import type { EChartsOption } from 'echarts';
import ThemedECharts from '@pentad/shared/charts/ThemedECharts';
import { returnColor } from '@pentad/shared/format';
import { MACRO_REGIMES, type MacroRegime } from '@pentad/features/macro/regime';
import lessonData from '../data/marketLessons.json';

const { Text } = Typography;

type SeriesDef = {
  key: string;
  name: string;
  color: string;
  dashed: boolean;
  values: (number | null)[];
};

type StatDef = { label: string; value: string; suffix?: string };

type ComparisonRow = {
  key: string;
  name: string;
  color: string;
  return_pct: number;
  max_drawdown_pct: number;
  max_drawdown_peak: string | null;
  max_drawdown_trough: string | null;
};

type MarkDef = {
  date: string;
  label: string;
  color: string;
  position?: 'top' | 'bottom';
};

type LongestEpisode = { start: string; end: string; days: number; label: string };

type BearEpisode = {
  start: string;
  end: string;
  start_index: number;
  end_index: number;
  days: number;
  danger_days: number;
  segments: number;
  hs300_drawdown_pct: number;
};

type BearLabelPlacement = {
  text: string;
  lane: number;
};

type BearLabelPlan = {
  placements: Map<string, BearLabelPlacement>;
  laneCount: number;
  laneStep: number;
};

type HoldingDef = [string, number, number | null, number | null];

type RegimeSwitch = { date: string; type: 'bear' | 'bull' };

type WindowData = {
  key: string;
  title: string;
  start: string;
  end: string;
  dates: string[];
  ohlc: number[][];
  close: number[];
  ma250: (number | null)[];
  breadth60: (number | null)[];
  threshold: number;
  states: (string | null)[];
  series: SeriesDef[];
  names: Record<string, string | null>;
  holdings: HoldingDef[][];
  cash_weight: (number | null)[];
  portfolio_state: (string | null)[];
  is_rebalance: boolean[];
  reason_text: (string | null)[];
  risk_condition: boolean[];
  regime_switches: RegimeSwitch[];
  marks: MarkDef[];
  longest_episode: LongestEpisode | null;
  bear_episodes?: BearEpisode[];
  comparison: ComparisonRow[];
  stats: StatDef[];
  caption: string;
  note: string;
};

const DATA = lessonData as unknown as { windows: Record<string, WindowData> };

const KEY_LONG = '2021-2024';

function asRegime(value: string | null): MacroRegime | null {
  if (!value || !(value in MACRO_REGIMES)) return null;
  return value as MacroRegime;
}

function regimeAreaData(dates: string[], states: (string | null)[]) {
  const data: [Record<string, unknown>, Record<string, unknown>][] = [];
  let current: MacroRegime | null = null;
  let start = '';
  for (let index = 0; index < states.length; index += 1) {
    const state = asRegime(states[index]);
    if (state === current) continue;
    if (current) {
      data.push([
        { xAxis: start, itemStyle: { color: MACRO_REGIMES[current].bg } },
        { xAxis: dates[index - 1] },
      ]);
    }
    current = state;
    start = dates[index];
  }
  if (current) {
    data.push([
      { xAxis: start, itemStyle: { color: MACRO_REGIMES[current].bg } },
      { xAxis: dates[dates.length - 1] },
    ]);
  }
  return data;
}

function longestAreaData(episode: LongestEpisode | null) {
  if (!episode) return [];
  return [
    [
      {
        xAxis: episode.start,
        itemStyle: {
          color: 'transparent',
          borderColor: '#cf1322',
          borderWidth: 1,
          borderType: 'dashed',
        },
        label: {
          show: true,
          formatter: episode.label,
          position: 'insideTop',
          color: '#cf1322',
          fontSize: 10,
        },
      },
      { xAxis: episode.end },
    ],
  ];
}

function bearEpisodeKey(episode: BearEpisode): string {
  return `${episode.start}-${episode.end}`;
}

function bearDurationLabel(episode: BearEpisode): string {
  const drop = Number.isFinite(episode.hs300_drawdown_pct)
    ? ` · ${episode.hs300_drawdown_pct.toFixed(1)}%`
    : '';
  return `${episode.days}日${drop}`;
}

function bearLabelBandHeight(plan: BearLabelPlan): number {
  return plan.laneCount ? plan.laneCount * plan.laneStep + 6 : 0;
}

/** 熊市时长标签按交易日区间做泳道排布，避免相邻红色蒙版标签互相遮挡。 */
function planBearLabels(win: WindowData, isMobile: boolean): BearLabelPlan {
  const episodes = win.bear_episodes ?? [];
  const laneStep = isMobile ? 14 : 17;
  if (!episodes.length) {
    return { placements: new Map(), laneCount: 0, laneStep };
  }
  const count = win.dates.length;
  const plotWidth = isMobile ? 214 : 720;
  const charWidth = isMobile ? 4.9 : 5.8;
  const occupied: Array<Array<{ start: number; end: number }>> = [];
  const placements = new Map<string, BearLabelPlacement>();
  for (const episode of episodes) {
    const text = bearDurationLabel(episode);
    const span = Math.max(
      1,
      Math.ceil(((text.length * charWidth) + 14) / plotWidth * count),
    );
    const center = Math.floor((episode.start_index + episode.end_index) / 2);
    const rectStart = Math.max(0, center - Math.floor(span / 2));
    const rectEnd = rectStart + span;
    let lane = 0;
    for (; lane < occupied.length; lane += 1) {
      if (occupied[lane].every((item) => rectEnd <= item.start || rectStart >= item.end)) break;
    }
    if (lane === occupied.length) occupied.push([]);
    occupied[lane].push({ start: rectStart, end: rectEnd });
    placements.set(bearEpisodeKey(episode), { text, lane });
  }
  return { placements, laneCount: occupied.length, laneStep };
}

function fmtPct(value: number | null): string {
  if (value == null || !Number.isFinite(value)) return '—';
  const sign = value > 0 ? '+' : '';
  return `${sign}${value.toFixed(1)}%`;
}

function stateLabel(value: string | null): string {
  if (value === 'attack') return '进攻';
  if (value === 'defense') return '防御';
  if (value === 'cash') return '空仓';
  return '—';
}

function fmtWeight(value: number | null): string {
  return value == null ? '—' : `${(value * 100).toFixed(1)}%`;
}

function fmtReturn(value: number | null): string {
  if (value == null || !Number.isFinite(value)) return '—';
  const pct = value * 100;
  const sign = pct > 0 ? '+' : '';
  return `${sign}${pct.toFixed(2)}%`;
}

function fmtContribution(value: number | null): string {
  if (value == null || !Number.isFinite(value)) return '—';
  const pp = value * 100;
  const sign = pp > 0 ? '+' : '';
  return `${sign}${pp.toFixed(2)}pp`;
}

function escapeHtml(value: string): string {
  return value.replace(/[&<>"']/g, (char) => {
    const map: Record<string, string> = {
      '&': '&amp;',
      '<': '&lt;',
      '>': '&gt;',
      '"': '&quot;',
      "'": '&#39;',
    };
    return map[char] ?? char;
  });
}

function holdingRows(win: WindowData, index: number): string {
  const holdings = win.holdings[index] ?? [];
  if (!holdings.length) return '<div class="market-lesson-tooltip__empty">空仓</div>';
  return holdings
    .map(([code, weight, dayReturn, contribution]) => {
      const name = win.names[code] ?? code;
      const color =
        dayReturn == null
          ? 'var(--pentad-text-secondary)'
          : dayReturn >= 0
            ? 'var(--pentad-up)'
            : 'var(--pentad-down)';
      return [
        '<div class="market-lesson-tooltip__holding">',
        `<span class="market-lesson-tooltip__holding-name">${escapeHtml(code)} ${escapeHtml(name)}</span>`,
        `<span class="market-lesson-tooltip__holding-weight">${fmtWeight(weight)}</span>`,
        `<span class="market-lesson-tooltip__holding-change" style="color:${color}">${fmtReturn(dayReturn)}</span>`,
        `<span class="market-lesson-tooltip__holding-contrib">${fmtContribution(contribution)}</span>`,
        '</div>',
      ].join('');
    })
    .join('');
}

function tooltipHtml(win: WindowData, index: number): string {
  const day = win.dates[index];
  const state = asRegime(win.states[index]);
  const meta = state ? MACRO_REGIMES[state] : null;
  const close = win.close[index];
  const ma = win.ma250[index];
  const breadth = win.breadth60[index];
  const risk = win.risk_condition[index];
  const portfolio = stateLabel(win.portfolio_state[index]);
  const cash = win.cash_weight[index];
  const reason = win.reason_text[index];
  const rows = win.series
    .filter((series) => series.key !== 'hs300')
    .map((series) => {
      const value = series.values[index];
      const change = value == null ? null : value - 100;
      return [
        '<div class="market-lesson-tooltip__row">',
        `<span class="market-lesson-tooltip__swatch" style="background:${series.color}"></span>`,
        `<span>${series.name}</span>`,
        `<span class="market-lesson-tooltip__value">${value == null ? '—' : value.toFixed(1)}</span>`,
        `<span class="market-lesson-tooltip__pct">${fmtPct(change)}</span>`,
        '</div>',
      ].join('');
    })
    .join('');
  const cashText = cash == null || cash < 0.0001 ? '' : ` · 现金 ${fmtWeight(cash)}`;
  return [
    '<div class="market-lesson-tooltip">',
    `<div class="market-lesson-tooltip__head"><span>${day}</span><span class="market-lesson-tooltip__state">${meta?.label ?? '—'}</span></div>`,
    `<div class="market-lesson-tooltip__row"><span>沪深300</span><span class="market-lesson-tooltip__value">${close.toFixed(2)}</span></div>`,
    `<div class="market-lesson-tooltip__row"><span>MA250</span><span class="market-lesson-tooltip__value">${ma == null ? '—' : ma.toFixed(2)}</span></div>`,
    `<div class="market-lesson-tooltip__row"><span>breadth60</span><span class="market-lesson-tooltip__value">${breadth == null ? '—' : `${(breadth * 100).toFixed(1)}%`} / ${(win.threshold * 100).toFixed(0)}%</span></div>`,
    `<div class="market-lesson-tooltip__row"><span>风险条件</span><span class="market-lesson-tooltip__value" style="color:${risk ? 'var(--pentad-amber)' : 'var(--pentad-text-secondary)'}">${risk ? '成立' : '不成立'}</span></div>`,
    `<div class="market-lesson-tooltip__row"><span>组合</span><span class="market-lesson-tooltip__value">${portfolio} · ${win.is_rebalance[index] ? '调仓日' : '持有'}${cashText}</span></div>`,
    reason ? `<div class="market-lesson-tooltip__reason">${escapeHtml(reason)}</div>` : '',
    rows,
    '<div class="market-lesson-tooltip__section">全天候持仓（收盘后）</div>',
    holdingRows(win, index),
    '</div>',
  ].join('');
}

function ComparisonTable({ rows }: { rows: ComparisonRow[] }) {
  return (
    <div className="market-lesson-compare">
      <div className="market-lesson-compare__head">
        <Text strong>区间对比</Text>
        <Text type="secondary" className="market-lesson-compare__hint">
          起点 = 100 · 区间收益与最大回撤
        </Text>
      </div>
      <div className="market-lesson-compare__scroll">
        <table className="market-lesson-table">
          <thead>
            <tr>
              <th>策略</th>
              <th className="is-num">区间收益</th>
              <th className="is-num">最大回撤</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.key}>
                <td>
                  <span className="market-lesson-table__name">
                    <span
                      className="market-lesson-table__swatch"
                      style={{ background: row.color }}
                    />
                    {row.name}
                  </span>
                </td>
                <td className="is-num">
                  <span
                    className="market-lesson-table__return"
                    style={{ color: returnColor(row.return_pct) }}
                  >
                    {fmtPct(row.return_pct)}
                  </span>
                </td>
                <td className="is-num">
                  <span className="market-lesson-table__drawdown">
                    {fmtPct(row.max_drawdown_pct)}
                  </span>
                  {row.max_drawdown_peak && row.max_drawdown_trough ? (
                    <span className="market-lesson-table__episode">
                      {row.max_drawdown_peak} → {row.max_drawdown_trough}
                    </span>
                  ) : null}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function buildOption(win: WindowData, isMobile: boolean, labelPlan: BearLabelPlan): EChartsOption {
  const hasZoom = win.key === KEY_LONG;
  const hasBearMasks = Boolean(win.bear_episodes?.length);
  const labelBandHeight = bearLabelBandHeight(labelPlan);
  const base = win.close[0] || 1;
  const ohlc = win.ohlc.map(([open, close, low, high]) => [
    (open / base) * 100,
    (close / base) * 100,
    (low / base) * 100,
    (high / base) * 100,
  ]);
  const ma250 = win.ma250.map((value) => (value == null ? null : (value / base) * 100));
  const lineSeries = win.series.filter((series) => series.key !== 'hs300');
  const maskedStates = win.bear_episodes?.length
    ? (() => {
        const states = [...win.states];
        for (const episode of win.bear_episodes ?? []) {
          for (let index = episode.start_index; index <= episode.end_index; index += 1) {
            states[index] = 'danger';
          }
        }
        return states;
      })()
    : win.states;
  const areaData = regimeAreaData(win.dates, maskedStates);
  const longestData = hasBearMasks ? [] : longestAreaData(win.longest_episode);
  const bearMaskData = (win.bear_episodes ?? []).map((episode) => {
    const areaEnd =
      win.dates[Math.min(episode.end_index + 1, win.dates.length - 1)] ?? episode.end;
    return [
      {
        xAxis: episode.start,
        itemStyle: {
          color: 'rgba(207,19,34,0.18)',
          borderColor: 'rgba(207,19,34,0.9)',
          borderWidth: 1,
          borderType: 'dashed' as const,
        },
      },
      { xAxis: areaEnd },
    ];
  });
  const bearLabelPoints = (win.bear_episodes ?? []).flatMap((episode) => {
    const placement = labelPlan.placements.get(bearEpisodeKey(episode));
    if (!placement || !labelBandHeight) return [];
    const centerIndex = Math.floor((episode.start_index + episode.end_index) / 2);
    const x = win.dates[Math.min(Math.max(centerIndex, 0), win.dates.length - 1)];
    const offset = 3 + labelPlan.laneStep / 2 + placement.lane * labelPlan.laneStep;
    const y = 1 - offset / labelBandHeight;
    return [
      {
        value: [x, y],
        label: {
          show: true,
          formatter: placement.text,
          position: 'inside' as const,
          align: 'center' as const,
          verticalAlign: 'middle' as const,
          color: '#fff',
          backgroundColor: 'rgba(207,19,34,0.9)',
          padding: isMobile ? [1, 4] : [2, 5],
          borderRadius: 3,
          fontSize: isMobile ? 9 : 10,
          fontWeight: 600,
        },
      },
    ];
  });
  const values: number[] = [
    ...ohlc.flat(),
    ...ma250.filter((value): value is number => value != null),
    ...lineSeries.flatMap((series) =>
      series.values.filter((value): value is number => value != null && Number.isFinite(value)),
    ),
  ];
  const low = Math.min(...values);
  const high = Math.max(...values);
  const padding = Math.max((high - low) * 0.06, 2);
  const yMin = Math.floor((low - padding) / 5) * 5;
  const yMax = Math.ceil((high + padding) / 5) * 5;
  const dateLabel = (value: string) => (hasZoom ? value.slice(0, 7) : value.slice(5));

  return {
    animation: false,
    legend: {
      top: 0,
      data: ['沪深300 K线', 'MA250', ...lineSeries.map((series) => series.name)],
      textStyle: { color: '#595959', fontSize: 11 },
      itemWidth: 12,
      itemHeight: 8,
    },
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'cross' },
      confine: true,
      backgroundColor: 'transparent',
      borderWidth: 0,
      padding: 0,
      extraCssText: 'box-shadow:none;',
      formatter: (params: unknown) => {
        const list = Array.isArray(params) ? params : [params];
        const first = list[0] as { dataIndex?: number } | undefined;
        return tooltipHtml(win, first?.dataIndex ?? 0);
      },
    },
    grid: hasBearMasks
      ? [
          {
            left: isMobile ? 46 : 56,
            right: isMobile ? 62 : 78,
            top: 26 + labelBandHeight + 6,
            bottom: hasZoom ? 64 : 48,
          },
          {
            left: isMobile ? 46 : 56,
            right: isMobile ? 62 : 78,
            top: 26,
            height: labelBandHeight,
          },
        ]
      : {
          left: isMobile ? 46 : 56,
          right: isMobile ? 62 : 78,
          top: 52,
          bottom: hasZoom ? 64 : 48,
        },
    xAxis: hasBearMasks
      ? [
          {
            type: 'category' as const,
            gridIndex: 0,
            data: win.dates,
            boundaryGap: true,
            axisLabel: {
              fontSize: 10,
              color: '#8c8c8c',
              hideOverlap: true,
              formatter: dateLabel,
            },
            axisTick: { show: false },
            axisLine: { lineStyle: { color: '#d9d9d9' } },
          },
          {
            type: 'category' as const,
            gridIndex: 1,
            data: win.dates,
            boundaryGap: true,
            axisLabel: { show: false },
            axisTick: { show: false },
            axisLine: { show: false },
            splitLine: { show: false },
          },
        ]
      : {
          type: 'category',
          data: win.dates,
          boundaryGap: true,
          axisLabel: {
            fontSize: 10,
            color: '#8c8c8c',
            hideOverlap: true,
            formatter: dateLabel,
          },
          axisTick: { show: false },
          axisLine: { lineStyle: { color: '#d9d9d9' } },
        },
    yAxis: hasBearMasks
      ? [
          {
            type: 'value' as const,
            gridIndex: 0,
            min: yMin,
            max: yMax,
            axisLabel: { fontSize: 10, color: '#8c8c8c' },
            splitLine: { lineStyle: { color: '#f0f0f0' } },
          },
          {
            type: 'value' as const,
            gridIndex: 1,
            min: 0,
            max: 1,
            show: false,
            splitLine: { show: false },
          },
        ]
      : {
          type: 'value',
          min: yMin,
          max: yMax,
          axisLabel: { fontSize: 10, color: '#8c8c8c' },
          splitLine: { lineStyle: { color: '#f0f0f0' } },
        },
    dataZoom: [
      { type: 'inside', xAxisIndex: hasBearMasks ? [0, 1] : [0] },
      ...(hasZoom
        ? [
            {
              type: 'slider' as const,
              xAxisIndex: hasBearMasks ? [0, 1] : [0],
              bottom: 8,
              height: 14,
              showDetail: false,
            },
          ]
        : []),
    ],
    series: ([
      {
        name: '沪深300 K线',
        type: 'candlestick',
        data: ohlc,
        itemStyle: {
          color: '#cf1322',
          color0: '#3f8600',
          borderColor: '#cf1322',
          borderColor0: '#3f8600',
        },
        markArea: {
          silent: true,
          data: [...areaData, ...longestData, ...bearMaskData],
        },
        markLine: {
          symbol: 'none',
          silent: true,
          data: [
            ...win.marks.map((mark) => ({
              name: mark.label,
              xAxis: mark.date,
              lineStyle: { color: mark.color, type: 'dashed' as const },
              label: {
                formatter: mark.label,
                position:
                  mark.position === 'bottom'
                    ? ('insideStartBottom' as const)
                    : ('insideEndTop' as const),
                rotate: 0,
                color: mark.color,
                fontSize: 10,
              },
            })),
            ...win.regime_switches
              .filter((item) => !win.marks.some((mark) => mark.date === item.date))
              .map((item) => ({
                name: item.type === 'bear' ? '转熊' : '转牛',
                xAxis: item.date,
                lineStyle: {
                  color: item.type === 'bear' ? '#cf1322' : '#1677ff',
                  type: 'dashed' as const,
                  width: 0.8,
                  opacity: 0.28,
                },
                label: { show: false },
                silent: true,
              })),
          ],
        },
      },
      {
        name: 'MA250',
        type: 'line',
        data: ma250,
        symbol: 'none',
        connectNulls: true,
        lineStyle: { width: 1, color: '#8c8c8c', type: 'dashed' },
        tooltip: {
          valueFormatter: (value: unknown) =>
            value == null ? '—' : Number(value).toFixed(1),
        },
      },
      ...lineSeries.map((series) => ({
        name: series.name,
        type: 'line' as const,
        data: series.values,
        symbol: 'none' as const,
        connectNulls: true,
        lineStyle: {
          width: series.key === 'hs300' ? 1.2 : 2.4,
          color: series.color,
          type: series.dashed ? ('dashed' as const) : ('solid' as const),
        },
        itemStyle: { color: series.color },
        endLabel: {
          show: true,
          distance: 6,
          formatter: () => {
            const last = series.values[series.values.length - 1];
            return last == null ? '' : fmtPct(last - 100);
          },
          color: series.color,
          fontSize: isMobile ? 11 : 12,
          fontWeight: 600,
        },
        labelLayout: { moveOverlap: 'shiftY' as const },
        tooltip: {
          valueFormatter: (value: unknown) => {
            if (value == null) return '—';
            const number = Number(value);
            return `${number.toFixed(1)}（${fmtPct(number - 100)}）`;
          },
        },
      })),
      ...(hasBearMasks
        ? [
            {
              name: '熊市时长标注',
              type: 'scatter' as const,
              xAxisIndex: 1,
              yAxisIndex: 1,
              data: bearLabelPoints,
              silent: true,
              symbolSize: 1,
              itemStyle: { color: 'transparent' },
              tooltip: { show: false },
              z: 10,
            },
          ]
        : []),
    ] as unknown) as EChartsOption['series'],
  };
}

export default function MarketLessonChart({ windowKey }: { windowKey: string }) {
  const win = DATA.windows[windowKey];
  const screens = Grid.useBreakpoint();
  const isMobile = !screens.md;
  const labelPlan = useMemo(() => planBearLabels(win, isMobile), [win, isMobile]);
  const option = useMemo(
    () => buildOption(win, isMobile, labelPlan),
    [win, isMobile, labelPlan],
  );
  const baseHeight = isMobile ? (win.key === KEY_LONG ? 460 : 420) : win.key === KEY_LONG ? 520 : 480;
  const height = baseHeight + bearLabelBandHeight(labelPlan);

  return (
    <Space direction="vertical" size={10} style={{ display: 'flex', width: '100%', marginBottom: 20 }}>
      <Text strong style={{ fontSize: 15 }}>
        {win.title}
      </Text>
      <Row gutter={[12, 12]}>
        {win.stats.map((stat) => (
          <Col xs={12} md={6} key={stat.label}>
            <Card size="small">
              <Statistic title={stat.label} value={stat.value} valueStyle={{ fontSize: 20 }} />
              {stat.suffix && (
                <Text type="secondary" style={{ fontSize: 11 }}>
                  {stat.suffix}
                </Text>
              )}
            </Card>
          </Col>
        ))}
      </Row>
      <Text strong style={{ fontSize: 13 }}>
        {win.note}
      </Text>
      <ThemedECharts option={option} style={{ height }} notMerge />
      <ComparisonTable rows={win.comparison} />
      <Text type="secondary" style={{ fontSize: 12 }}>
        {win.caption}
      </Text>
    </Space>
  );
}
