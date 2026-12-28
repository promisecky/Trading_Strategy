import { useQueryClient } from '@tanstack/react-query';
import {
  Alert,
  App as AntdApp,
  Button,
  Card,
  Checkbox,
  DatePicker,
  Empty,
  Grid,
  Segmented,
  Space,
  Tag,
  Tooltip,
  Typography,
} from 'antd';
import dayjs from 'dayjs';
import type { ECharts } from 'echarts';
import { useCallback, useEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react';
import ThemedECharts from '@pentad/shared/charts/ThemedECharts';
import { fmtSignedPct, returnColor } from '@pentad/shared/format';
import RecordDayModal from './RecordDayModal';
import RecordsDangerPanel from './RecordsDangerPanel';
import RecordsRangePanel from './RecordsRangePanel';
import RecordsSegmentsCard from './RecordsSegmentsCard';
import {
  DEFAULT_NAV_SERIES_VISIBILITY,
  NAV_SERIES_OPTIONS,
  RECORDS_REGIMES,
  RECORDS_REGIME_ORDER,
  buildRecordsChartOption,
  recordsChartHeight,
  recordsPlotBand,
  type NavSeriesKey,
  type NavSeriesVisibility,
  type RecordsStrategyPnlMaps,
} from './recordsChartOption';
import { clearRecordsCache } from './recordsCache';
import { DANGER_MERGE_GAP_DAYS, findDangerEpisodes } from './recordsDanger';
import { computeVisibleNavMetrics } from './recordsMetrics';
import { computeRangeStats, type RangeSelection } from './recordsRange';
import type { RecordsOverviewRow, RecordsPnlRow, RecordsStrategy } from '@pentad/api/types';
import { useRecordsOverview, useRecordsStrategy } from './useRecords';

type Range = '1y' | '3y' | 'all' | 'custom' | `saved:${string}`;

interface SavedRange {
  id: string;
  label: string;
  start: string;
}

const RANGE_OPTIONS = [
  { label: '近1年', value: '1y' },
  { label: '近3年', value: '3y' },
  { label: '全部', value: 'all' },
];

const SAVED_RANGES_KEY = 'pentad.records.savedRanges.v1';
const STATE_LABEL: Record<string, string> = { attack: '进攻', defense: '防御', cash: '空仓' };

function startForRange(range: Range, customStart: string | null, savedRanges: SavedRange[]): string | undefined {
  if (range === 'all') return undefined;
  if (range === 'custom') return customStart ?? undefined;
  if (range.startsWith('saved:')) {
    return savedRanges.find((item) => `saved:${item.id}` === range)?.start;
  }
  return dayjs().subtract(range === '1y' ? 1 : 3, 'year').format('YYYY-MM-DD');
}

function savedRangeLabel(start: string, existing: SavedRange[]): string {
  const date = dayjs(start);
  const short = date.month() === 0 && date.date() === 1 ? `${date.year()}起` : date.format('YYYY-MM');
  return existing.some((item) => item.label === short) ? date.format('YYYY-MM-DD') : short;
}

function loadSavedRanges(): SavedRange[] {
  if (typeof window === 'undefined') return [];
  try {
    const raw = window.localStorage.getItem(SAVED_RANGES_KEY);
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    const seen = new Set<string>();
    return parsed
      .flatMap((item): SavedRange[] => {
        if (!item || typeof item !== 'object') return [];
        const value = item as Partial<SavedRange>;
        if (typeof value.start !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value.start)) return [];
        if (seen.has(value.start)) return [];
        seen.add(value.start);
        const label =
          typeof value.label === 'string' && value.label.trim() ? value.label.trim() : value.start;
        return [{ id: value.start, label, start: value.start }];
      })
      .sort((a, b) => a.start.localeCompare(b.start));
  } catch {
    return [];
  }
}

function fmtRatio(value: number | null): string {
  return value == null || !Number.isFinite(value) ? '—' : value.toFixed(2);
}

function seriesStatus(
  key: NavSeriesKey,
  last: RecordsOverviewRow | undefined,
): { text: string; suffix: string; color?: string } {
  if (key === 'allweather') {
    if (!last) return { text: '—', suffix: '' };
    return {
      text: STATE_LABEL[last.state] ?? last.state,
      suffix: last.regime === 'bear' ? '熊市' : last.regime === 'bull' ? '牛市' : '',
      color:
        last.state === 'defense'
          ? 'var(--pentad-amber)'
          : last.state === 'attack'
            ? 'var(--pentad-up)'
            : undefined,
    };
  }
  if (key === 'pure_attack') return { text: '始终进攻', suffix: '', color: 'var(--pentad-up)' };
  if (key === 'pure_defense') return { text: '始终防御', suffix: '', color: 'var(--pentad-amber)' };
  if (key === 'attack_cash') return { text: '牛市进攻·熊市空仓', suffix: '', color: 'var(--pentad-up)' };
  return { text: '基准', suffix: '', color: 'var(--pentad-muted)' };
}

/** 把某个交易日的 x 轴坐标换算成图表容器内的像素横坐标。 */
function datePixel(chart: ECharts, date: string): number | null {
  const pixel = chart.convertToPixel({ xAxisIndex: 1 }, date);
  const value = Array.isArray(pixel) ? pixel[0] : pixel;
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

/** 记录：全天候历史走势 + 换仓区间 + 日度明细。 */
export default function RecordsPage() {
  const screens = Grid.useBreakpoint();
  const isMobile = !screens.md;
  const chartResizeObserver = useRef<ResizeObserver | null>(null);
  const chartRef = useRef<ECharts | null>(null);
  const chartElementRef = useRef<HTMLDivElement | null>(null);
  const rangeBandRef = useRef<HTMLDivElement | null>(null);
  const rangeGuideRef = useRef<HTMLDivElement | null>(null);
  const rangeDateTagRef = useRef<HTMLDivElement | null>(null);
  const rangeModeRef = useRef(false);
  const rangeSelectionRef = useRef<RangeSelection | null>(null);
  const rangeDragRef = useRef<{ anchorIndex: number; currentIndex: number } | null>(null);
  const [chartWidth, setChartWidth] = useState<number | null>(null);
  const chartContainerRef = useCallback((node: HTMLDivElement | null) => {
    chartElementRef.current = node;
    chartResizeObserver.current?.disconnect();
    chartResizeObserver.current = null;
    if (!node) return;
    setChartWidth(Math.round(node.clientWidth));
    const observer = new ResizeObserver((entries) => {
      const width = entries[0]?.contentRect.width;
      if (width) setChartWidth(Math.round(width));
    });
    observer.observe(node);
    chartResizeObserver.current = observer;
  }, []);
  useEffect(() => () => chartResizeObserver.current?.disconnect(), []);
  const queryClient = useQueryClient();
  const { message } = AntdApp.useApp();
  const [clearingCache, setClearingCache] = useState(false);
  const [range, setRange] = useState<Range>('3y');
  const [customStart, setCustomStart] = useState<string | null>(null);
  const [savedRanges, setSavedRanges] = useState<SavedRange[]>(loadSavedRanges);
  const [selectedDate, setSelectedDate] = useState<string | null>(null);
  const [rangeMode, setRangeMode] = useState(false);
  const [rangeSelection, setRangeSelection] = useState<RangeSelection | null>(null);
  /** 底部滑块/滚轮缩放后的可见行区间 [s, e]，带数据签名；签名不符自动失效。 */
  const [zoomIdx, setZoomIdx] = useState<{ s: number; e: number; sig: string; rk: string } | null>(null);
  const rangeKeyRef = useRef('');
  const [segmentStrategy, setSegmentStrategy] = useState<RecordsStrategy>('allweather');
  const [navVisibility, setNavVisibility] = useState<NavSeriesVisibility>(
    DEFAULT_NAV_SERIES_VISIBILITY,
  );

  useEffect(() => {
    try {
      window.localStorage.setItem(SAVED_RANGES_KEY, JSON.stringify(savedRanges));
    } catch {
      // 隐私模式下 localStorage 可能不可用，快捷区间仍可在本次会话中使用。
    }
  }, [savedRanges]);

  useEffect(() => {
    const container = document.querySelector<HTMLElement>('.records-toolbar .ant-segmented');
    const selected = container?.querySelector<HTMLElement>('.ant-segmented-item-selected');
    if (!container || !selected) return;
    const bounds = container.getBoundingClientRect();
    const item = selected.getBoundingClientRect();
    if (item.left < bounds.left) container.scrollLeft -= bounds.left - item.left + 8;
    else if (item.right > bounds.right) container.scrollLeft += item.right - bounds.right + 8;
  }, [range, savedRanges.length]);

  const activeSavedRange =
    range.startsWith('saved:')
      ? savedRanges.find((item) => `saved:${item.id}` === range)
      : undefined;
  const customIsSaved = customStart
    ? savedRanges.some((item) => item.start === customStart)
    : false;
  const start = startForRange(range, customStart, savedRanges);
  const rangeOptions = [
    ...RANGE_OPTIONS,
    ...savedRanges.map((item) => ({
      value: `saved:${item.id}`,
      label: (
        <span className="records-saved-range" title={`${item.start} 起，截止最新交易日`}>
          {item.label}
        </span>
      ),
    })),
  ];

  const saveCurrentRange = () => {
    if (!customStart) return;
    const existing = savedRanges.find((item) => item.start === customStart);
    if (existing) {
      setZoomIdx(null);
      setRange(`saved:${existing.id}`);
      return;
    }
    const saved: SavedRange = {
      id: customStart,
      label: savedRangeLabel(customStart, savedRanges),
      start: customStart,
    };
    setSavedRanges((previous) =>
      [...previous, saved].sort((a, b) => a.start.localeCompare(b.start)),
    );
    setZoomIdx(null);
    setRange(`saved:${saved.id}`);
  };

  const deleteActiveRange = () => {
    if (!activeSavedRange) return;
    const fallbackStart = activeSavedRange.start;
    setSavedRanges((previous) => previous.filter((item) => item.id !== activeSavedRange.id));
    setZoomIdx(null);
    setCustomStart(fallbackStart);
    setRange('custom');
  };

  const overview = useRecordsOverview(start);
  const data = overview.data;
  const rows = useMemo(() => data?.rows ?? [], [data]);
  // 伴生策略曲线勾选或换仓区间 Tab 需要时加载完整行（含每日 pnl），按同一 queryKey 复用。
  const pureAttackStrategy = useRecordsStrategy(
    navVisibility.pure_attack || segmentStrategy === 'pure_attack' ? 'pure_attack' : null,
    start,
  );
  const pureDefenseStrategy = useRecordsStrategy(
    navVisibility.pure_defense || segmentStrategy === 'pure_defense' ? 'pure_defense' : null,
    start,
  );
  const attackCashStrategy = useRecordsStrategy(
    navVisibility.attack_cash || segmentStrategy === 'attack_cash' ? 'attack_cash' : null,
    start,
  );
  const activeSegmentStrategy =
    segmentStrategy === 'pure_attack'
      ? pureAttackStrategy
      : segmentStrategy === 'pure_defense'
        ? pureDefenseStrategy
        : segmentStrategy === 'attack_cash'
          ? attackCashStrategy
          : null;
  const activeSegmentRows = useMemo(
    () =>
      segmentStrategy === 'allweather'
        ? rows
        : activeSegmentStrategy?.data?.rows ?? [],
    [segmentStrategy, rows, activeSegmentStrategy?.data],
  );
  const dangerEpisodes = useMemo(() => findDangerEpisodes(rows), [rows]);
  const baseChartHeight = screens.md ? 680 : 540;
  const chartHeight = useMemo(
    () =>
      rows.length
        ? recordsChartHeight(isMobile, rows.length, dangerEpisodes, chartWidth ?? undefined)
        : baseChartHeight,
    [isMobile, rows.length, dangerEpisodes, chartWidth, baseChartHeight],
  );
  const rowsRef = useRef(rows);
  useEffect(() => {
    rowsRef.current = rows;
  }, [rows]);
  const plotBand = useMemo(() => recordsPlotBand(chartHeight, isMobile), [chartHeight, isMobile]);
  const rangeStats = useMemo(() => computeRangeStats(rows, rangeSelection), [rows, rangeSelection]);
  // 数据签名（区间+行数）变化即视为重载；区间键变化（切预设/起始日）则旧缩放作废——
  // rows 是 React Query 缓存引用，切回旧区间时签名不变，必须靠区间键区分
  useEffect(() => {
    rangeKeyRef.current = `${range}|${customStart ?? ''}`;
  }, [range, customStart]);
  const zoomSig = `${rows.length}:${rows[0]?.date ?? ''}:${rows[rows.length - 1]?.date ?? ''}`;
  const rangeKey = `${range}|${customStart ?? ''}`;
  const activeZoom = zoomIdx && zoomIdx.sig === zoomSig && zoomIdx.rk === rangeKey ? zoomIdx : null;
  /** 缩放窗口内的行切片；未缩放时即全量 rows。指标表与“当前状态”都以它为准。 */
  const windowRows = useMemo(
    () => (activeZoom && rows.length ? rows.slice(activeZoom.s, activeZoom.e + 1) : rows),
    [rows, activeZoom],
  );
  const visibleNavMetrics = useMemo(
    () => computeVisibleNavMetrics(windowRows, navVisibility),
    [windowRows, navVisibility],
  );
  const strategyPnl = useMemo<RecordsStrategyPnlMaps>(() => {
    const map: RecordsStrategyPnlMaps = {};
    const toPnlMap = (sourceRows?: RecordsOverviewRow[]) => {
      const byDate: Record<string, RecordsPnlRow[]> = {};
      for (const row of sourceRows ?? []) byDate[row.date] = row.pnl ?? [];
      return byDate;
    };
    if (navVisibility.pure_attack && pureAttackStrategy.data) {
      map.pure_attack = toPnlMap(pureAttackStrategy.data.rows);
    }
    if (navVisibility.pure_defense && pureDefenseStrategy.data) {
      map.pure_defense = toPnlMap(pureDefenseStrategy.data.rows);
    }
    if (navVisibility.attack_cash && attackCashStrategy.data) {
      map.attack_cash = toPnlMap(attackCashStrategy.data.rows);
    }
    return map;
  }, [
    navVisibility.pure_attack,
    navVisibility.pure_defense,
    navVisibility.attack_cash,
    pureAttackStrategy.data,
    pureDefenseStrategy.data,
    attackCashStrategy.data,
  ]);

  const hideRangeBand = useCallback(() => {
    if (rangeBandRef.current) rangeBandRef.current.style.display = 'none';
  }, []);

  const hideRangeCursor = useCallback(() => {
    if (rangeGuideRef.current) rangeGuideRef.current.style.display = 'none';
    if (rangeDateTagRef.current) rangeDateTagRef.current.style.display = 'none';
  }, []);

  /** 鼠标悬停显示对应当前交易日；拖动时同时显示规范后的起止日期。 */
  const syncRangeCursor = useCallback(
    (index: number, anchorIndex: number | null = null) => {
      const chart = chartRef.current;
      const guide = rangeGuideRef.current;
      const tag = rangeDateTagRef.current;
      const currentRows = rowsRef.current;
      const date = currentRows[index]?.date;
      if (!chart || !guide || !tag || !date) {
        hideRangeCursor();
        return;
      }
      const x = datePixel(chart, date);
      if (x == null) {
        hideRangeCursor();
        return;
      }
      const width = chart.getWidth() || chartElementRef.current?.clientWidth || 0;
      guide.style.display = 'block';
      guide.style.left = `${Math.max(0, Math.min(width, x))}px`;

      const startIndex = anchorIndex == null ? index : Math.min(anchorIndex, index);
      const endIndex = anchorIndex == null ? index : Math.max(anchorIndex, index);
      const startDate = currentRows[startIndex]?.date ?? date;
      const endDate = currentRows[endIndex]?.date ?? date;
      tag.textContent = startDate === endDate ? startDate : `${startDate} → ${endDate}`;
      tag.style.display = 'block';
      const tagWidth = tag.offsetWidth || 120;
      const half = tagWidth / 2;
      const tagLeft = width > tagWidth ? Math.max(half, Math.min(width - half, x)) : width / 2;
      tag.style.left = `${tagLeft}px`;
    },
    [hideRangeCursor],
  );

  const syncBandPixels = useCallback((startIndex: number, endIndex: number) => {
    const chart = chartRef.current;
    const band = rangeBandRef.current;
    const currentRows = rowsRef.current;
    if (!chart || !band || !currentRows.length) {
      if (band) band.style.display = 'none';
      return;
    }
    const start = Math.max(0, Math.min(startIndex, endIndex));
    const end = Math.min(currentRows.length - 1, Math.max(startIndex, endIndex));
    const x1 = datePixel(chart, currentRows[start].date);
    if (x1 == null) {
      band.style.display = 'none';
      return;
    }
    let x2: number | null = null;
    if (end < currentRows.length - 1) x2 = datePixel(chart, currentRows[end + 1].date);
    if (x2 == null) {
      const xEnd = datePixel(chart, currentRows[end].date);
      if (xEnd == null) {
        band.style.display = 'none';
        return;
      }
      const previous = end > 0 ? datePixel(chart, currentRows[end - 1].date) : null;
      const step = previous != null ? Math.abs(xEnd - previous) : 2;
      x2 = xEnd + Math.max(step, 2);
    }
    const width = chart.getWidth() || chartElementRef.current?.clientWidth || 0;
    const left = Math.max(0, Math.min(width, Math.min(x1, x2)));
    const right = Math.max(0, Math.min(width, Math.max(x1, x2)));
    if (right - left < 0.5) {
      band.style.display = 'none';
      return;
    }
    band.style.display = 'block';
    band.style.left = `${left}px`;
    band.style.width = `${right - left}px`;
  }, []);

  const syncSelectionBand = useCallback(() => {
    if (!rangeModeRef.current) {
      hideRangeBand();
      return;
    }
    const selection = rangeSelectionRef.current;
    if (!selection) {
      hideRangeBand();
      return;
    }
    const currentRows = rowsRef.current;
    const startIndex = currentRows.findIndex((row) => row.date === selection.startDate);
    const endIndex = currentRows.findIndex((row) => row.date === selection.endDate);
    if (startIndex < 0 || endIndex < 0) {
      hideRangeBand();
      return;
    }
    syncBandPixels(startIndex, endIndex);
  }, [hideRangeBand, syncBandPixels]);

  useEffect(() => {
    if (!rangeMode || !rangeSelection) {
      hideRangeBand();
      return;
    }
    const hasStart = rows.some((row) => row.date === rangeSelection.startDate);
    const hasEnd = rows.some((row) => row.date === rangeSelection.endDate);
    if (!hasStart || !hasEnd) {
      hideRangeBand();
      return;
    }
    const frame = window.requestAnimationFrame(() => syncSelectionBand());
    return () => window.cancelAnimationFrame(frame);
  }, [
    rangeMode,
    rangeSelection,
    rows,
    chartHeight,
    chartWidth,
    isMobile,
    hideRangeBand,
    syncSelectionBand,
  ]);

  const option = useMemo(
    () =>
      data
        ? buildRecordsChartOption(
            data,
            isMobile,
            dangerEpisodes,
            chartHeight,
            chartWidth ?? undefined,
            navVisibility,
            strategyPnl,
          )
        : null,
    [data, isMobile, dangerEpisodes, chartHeight, chartWidth, navVisibility, strategyPnl],
  );

  const lastRow = rows[rows.length - 1];
  const windowLastRow = windowRows[windowRows.length - 1] ?? lastRow;
  const selectedRow = selectedDate
    ? activeSegmentRows.find((row) => row.date === selectedDate)
    : undefined;

  const toggleNavSeries = (key: NavSeriesKey, checked: boolean) => {
    setNavVisibility((previous) => ({ ...previous, [key]: checked }));
  };

  const handleClearCache = async () => {
    if (clearingCache) return;
    setClearingCache(true);
    try {
      await clearRecordsCache();
      await queryClient.invalidateQueries({ queryKey: ['records'] });
      message.success('本地记录缓存已清理，正在重新拉取当前区间');
    } catch (error) {
      message.error(`清理缓存失败：${String(error)}`);
    } finally {
      setClearingCache(false);
    }
  };

  const toggleRangeMode = () => {
    const next = !rangeMode;
    rangeModeRef.current = next;
    setRangeMode(next);
    if (next) {
      chartRef.current?.dispatchAction({ type: 'hideTip' });
      return;
    }
    rangeDragRef.current = null;
    rangeSelectionRef.current = null;
    setRangeSelection(null);
    hideRangeBand();
    hideRangeCursor();
  };

  const clearRangeSelection = () => {
    rangeDragRef.current = null;
    rangeSelectionRef.current = null;
    setRangeSelection(null);
    hideRangeBand();
    hideRangeCursor();
  };

  const indexFromClientX = (clientX: number): number | null => {
    const chart = chartRef.current;
    const container = chartElementRef.current;
    const currentRows = rowsRef.current;
    if (!chart || !container || !currentRows.length) return null;
    const bounds = container.getBoundingClientRect();
    const converted: unknown = chart.convertFromPixel({ xAxisIndex: 1 }, clientX - bounds.left);
    const raw = Array.isArray(converted) ? converted[0] : converted;
    if (typeof raw === 'string') {
      const index = currentRows.findIndex((row) => row.date === raw);
      return index >= 0 ? index : null;
    }
    if (typeof raw === 'number' && Number.isFinite(raw)) {
      return Math.max(0, Math.min(currentRows.length - 1, Math.round(raw)));
    }
    return null;
  };

  const handleRangePointerDown = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (!rangeModeRef.current || event.button !== 0) return;
    const index = indexFromClientX(event.clientX);
    if (index == null) return;
    event.preventDefault();
    event.currentTarget.setPointerCapture(event.pointerId);
    chartRef.current?.dispatchAction({ type: 'hideTip' });
    rangeDragRef.current = { anchorIndex: index, currentIndex: index };
    syncBandPixels(index, index);
    syncRangeCursor(index, index);
  };

  const handleRangePointerMove = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (!rangeModeRef.current) return;
    const index = indexFromClientX(event.clientX);
    if (index == null) {
      hideRangeCursor();
      return;
    }
    const drag = rangeDragRef.current;
    if (!drag) {
      syncRangeCursor(index);
      return;
    }
    drag.currentIndex = index;
    syncBandPixels(drag.anchorIndex, index);
    syncRangeCursor(index, drag.anchorIndex);
  };

  const handleRangePointerUp = (event: ReactPointerEvent<HTMLDivElement>) => {
    const drag = rangeDragRef.current;
    if (!drag) return;
    rangeDragRef.current = null;
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
    const index = indexFromClientX(event.clientX) ?? drag.currentIndex;
    const startIndex = Math.min(drag.anchorIndex, index);
    const endIndex = Math.max(drag.anchorIndex, index);
    const currentRows = rowsRef.current;
    const startDate = currentRows[startIndex]?.date;
    const endDate = currentRows[endIndex]?.date;
    if (!startDate || !endDate) {
      syncSelectionBand();
      return;
    }
    const selection = { startDate, endDate };
    rangeSelectionRef.current = selection;
    setRangeSelection(selection);
    syncBandPixels(startIndex, endIndex);
    syncRangeCursor(index, drag.anchorIndex);
  };

  const handleRangePointerCancel = () => {
    rangeDragRef.current = null;
    hideRangeCursor();
    syncSelectionBand();
  };

  const handleRangePointerLeave = () => {
    if (rangeDragRef.current) return;
    hideRangeCursor();
  };

  /** 读取滑块起止百分比 → 行下标区间，驱动指标表动态重算；接近全区间时归零。 */
  const syncZoomMetrics = (chart: ECharts) => {
    const n = rowsRef.current.length;
    if (n < 2) return;
    const dz = (chart.getOption().dataZoom as Array<{ start?: number; end?: number }> | undefined)?.[0];
    const start = dz?.start ?? 0;
    const end = dz?.end ?? 100;
    if (start <= 0.5 && end >= 99.5) {
      setZoomIdx((prev) => (prev === null ? prev : null));
      return;
    }
    const sig = `${n}:${rowsRef.current[0]?.date ?? ''}:${rowsRef.current[n - 1]?.date ?? ''}`;
    const s = Math.max(0, Math.round((start / 100) * (n - 1)));
    const e = Math.min(n - 1, Math.round((end / 100) * (n - 1)));
    if (e - s < 1) return;
    setZoomIdx((prev) =>
        prev && prev.s === s && prev.e === e && prev.sig === sig && prev.rk === rangeKeyRef.current
          ? prev
          : { s, e, sig, rk: rangeKeyRef.current },
      );
  };

  /** 折线本身很难点中；用 zrender 把任意网格内的点击换算成日期。 */
  const onChartReady = (chart: ECharts) => {
    chartRef.current = chart;
    chart.on('datazoom', () => {
      hideRangeCursor();
      syncSelectionBand();
      syncZoomMetrics(chart);
    });
    chart.getZr().on('click', (event) => {
      if (rangeModeRef.current) return;
      const point = [event.offsetX, event.offsetY];
      for (const gridIndex of [0, 1, 2]) {
        if (!chart.containPixel({ gridIndex }, point)) continue;
        const converted = chart.convertFromPixel({ gridIndex }, point)?.[0];
        const index = typeof converted === 'number' ? Math.round(converted) : null;
        const date =
          typeof converted === 'string'
            ? converted
            : index == null
              ? undefined
              : rowsRef.current[index]?.date;
        if (date) setSelectedDate(date);
        break;
      }
    });
    syncSelectionBand();
  };

  return (
    <Space direction="vertical" size={12} style={{ width: '100%' }}>
      <Card size="small">
        <Typography.Title level={4} style={{ margin: 0 }}>
          策略记录
        </Typography.Title>
        <Typography.Text type="secondary">
          全天候、纯进攻、纯防守、牛攻熊空四策略净值对比；换仓区间可切换策略 Tab，悬停查看 ETF 贡献，点击查看完整归因与成交。
        </Typography.Text>
      </Card>

      <Card
        size="small"
        title="策略净值走势"
        extra={
          <div className="records-toolbar">
            <Segmented
              size="small"
              value={range}
              options={rangeOptions}
              onChange={(value) => {
                setZoomIdx(null);
                setRange(String(value) as Range);
                setCustomStart(null);
                clearRangeSelection();
              }}
            />
            <div className="records-toolbar__start">
              <Typography.Text type="secondary" style={{ fontSize: 11 }}>
                启动
              </Typography.Text>
              <DatePicker
                size="small"
                allowClear
                value={customStart ? dayjs(customStart) : start ? dayjs(start) : null}
                placeholder="选择启动日期"
                format="YYYY-MM-DD"
                disabledDate={(current) => Boolean(current && current > dayjs().endOf('day'))}
                onChange={(value) => {
                  if (value) {
                    const formatted = value.format('YYYY-MM-DD');
                    const existing = savedRanges.find((item) => item.start === formatted);
                    setZoomIdx(null);
                    setCustomStart(formatted);
                    setRange(existing ? `saved:${existing.id}` : 'custom');
                  } else {
                    setZoomIdx(null);
                    setCustomStart(null);
                    setRange('3y');
                  }
                  clearRangeSelection();
                }}
              />
              {range === 'custom' && customStart && !customIsSaved ? (
                <Typography.Link
                  style={{ fontSize: 11, whiteSpace: 'nowrap' }}
                  title="保存当前起始日为本地快捷区间（仅当前浏览器），截止始终为最新交易日"
                  onClick={saveCurrentRange}
                >
                  保存
                </Typography.Link>
              ) : null}
              {activeSavedRange ? (
                <Typography.Link
                  style={{ fontSize: 11, whiteSpace: 'nowrap' }}
                  title={`删除快捷区间 ${activeSavedRange.label}`}
                  onClick={deleteActiveRange}
                >
                  删除
                </Typography.Link>
              ) : null}
              <Typography.Text type="secondary" style={{ fontSize: 11, whiteSpace: 'nowrap' }}>
                截止 {data?.end ?? '最新'}
              </Typography.Text>
              {overview.isFetching && data ? (
                <Typography.Text type="secondary" style={{ fontSize: 11, whiteSpace: 'nowrap' }}>
                  更新中…
                </Typography.Text>
              ) : null}
              <Tooltip title="清空浏览器 IndexedDB 中的记录缓存，并重新拉取当前区间（全量重建/发布后使用）">
                <Button
                  size="small"
                  loading={clearingCache}
                  onClick={() => void handleClearCache()}
                  style={{ fontSize: 11, whiteSpace: 'nowrap' }}
                >
                  清理缓存
                </Button>
              </Tooltip>
            </div>
          </div>
        }
      >
        {overview.error ? (
          <Alert type="error" showIcon message="记录走势加载失败" description={String(overview.error)} />
        ) : overview.isLoading ? (
          <Card size="small" loading />
        ) : !data || rows.length < 2 ? (
          <Empty description="该区间暂无策略记录" />
        ) : (
          <Space direction="vertical" size={12} style={{ width: '100%' }}>
            {visibleNavMetrics.length > 0 ? (
              <>
                {activeZoom && windowRows.length > 1 ? (
                  <div className="records-metrics__zoom">
                    指标跟随缩放窗口：{windowRows[0].date} → {windowLastRow?.date} · {windowRows.length} 个交易日（恢复滑块到两端即回到全区间）
                  </div>
                ) : null}
              <div className="records-metrics" role="table" aria-label="已勾选曲线区间指标">
                <div className="records-metrics__row records-metrics__row--head" role="row">
                  <span role="columnheader">曲线</span>
                  <span role="columnheader" className="records-metrics__head-num">
                    区间累计
                  </span>
                  <span role="columnheader" className="records-metrics__head-num">
                    最大回撤
                  </span>
                  <Tooltip title="按日收益年化：日收益均值 ÷ 日收益标准差 × √252，无风险利率按 0。">
                    <span role="columnheader" className="records-metrics__head-num">
                      夏普比率
                    </span>
                  </Tooltip>
                  <Tooltip title="区间年化收益 ÷ 最大回撤绝对值；最大回撤为 0 时不展示。">
                    <span role="columnheader" className="records-metrics__head-num">
                      卡玛比率
                    </span>
                  </Tooltip>
                  <Tooltip title="当前曲线区间累计收益 − 沪深300 区间累计收益；沪深300 自身为基准。">
                    <span role="columnheader" className="records-metrics__head-num">
                      相对沪深300
                    </span>
                  </Tooltip>
                  <span role="columnheader">当前状态</span>
                </div>
                {visibleNavMetrics.map((series) => {
                  const status = seriesStatus(series.key, windowLastRow);
                  return (
                    <div key={series.key} className="records-metrics__row" role="row">
                      <span className="records-metrics__name" role="cell">
                        <i style={{ backgroundColor: series.color }} />
                        {series.label}
                      </span>
                      <div
                        className="records-metrics__cell records-metrics__cell--num"
                        role="cell"
                      >
                        <span className="records-metrics__cell-label">区间累计</span>
                        <span
                          className="records-metrics__value"
                          style={{ color: returnColor(series.cumulative) }}
                        >
                          {fmtSignedPct(series.cumulative)}
                        </span>
                      </div>
                      <div
                        className="records-metrics__cell records-metrics__cell--num"
                        role="cell"
                      >
                        <span className="records-metrics__cell-label">最大回撤</span>
                        <span
                          className="records-metrics__value"
                          style={{ color: returnColor(series.maxDrawdown) }}
                        >
                          {fmtSignedPct(series.maxDrawdown)}
                        </span>
                      </div>
                      <div
                        className="records-metrics__cell records-metrics__cell--num"
                        role="cell"
                      >
                        <span className="records-metrics__cell-label">夏普比率</span>
                        <span className="records-metrics__value">{fmtRatio(series.sharpe)}</span>
                      </div>
                      <div
                        className="records-metrics__cell records-metrics__cell--num"
                        role="cell"
                      >
                        <span className="records-metrics__cell-label">卡玛比率</span>
                        <span className="records-metrics__value">{fmtRatio(series.calmar)}</span>
                      </div>
                      <div
                        className="records-metrics__cell records-metrics__cell--num"
                        role="cell"
                      >
                        <span className="records-metrics__cell-label">相对沪深300</span>
                        <span
                          className="records-metrics__value"
                          style={{ color: returnColor(series.excess) }}
                          title={series.key === 'hs300' ? '沪深300 自身为基准' : undefined}
                        >
                          {fmtSignedPct(series.excess)}
                        </span>
                      </div>
                      <div className="records-metrics__cell" role="cell">
                        <span className="records-metrics__cell-label">当前状态</span>
                        <span
                          className="records-metrics__state"
                          style={{ color: status.color }}
                        >
                          {status.text}
                          {status.suffix ? (
                            <span className="records-metrics__state-suffix">{status.suffix}</span>
                          ) : null}
                        </span>
                      </div>
                    </div>
                  );
                })}
              </div>
              </>
            ) : (
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                未勾选净值曲线，勾选上方开关后显示对应区间指标。
              </Typography.Text>
            )}
            <Space wrap size={8} style={{ fontSize: 12 }}>
              <Typography.Text type="secondary">
                {data.start} → {data.end} · {data.count} 个交易日
              </Typography.Text>
              <Button
                size="small"
                type={rangeMode ? 'primary' : 'default'}
                onClick={toggleRangeMode}
                title="进入后可在图表上按住鼠标拖动，选择起止日期统计区间表现"
              >
                {rangeMode ? '退出区间统计' : '区间统计'}
              </Button>
              {RECORDS_REGIME_ORDER.map((key) => (
                <Tag key={key} color={RECORDS_REGIMES[key].color} style={{ marginInlineEnd: 0 }}>
                  {RECORDS_REGIMES[key].label}
                </Tag>
              ))}
              <Typography.Text type="secondary">背景 = 执行口径（熊市 / 恐慌出清 / 其余宏观象限）；竖线 = 状态切换</Typography.Text>
            </Space>
            <div className="records-series-toggles">
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                净值曲线
              </Typography.Text>
              {NAV_SERIES_OPTIONS.map((item) => (
                <Checkbox
                  key={item.key}
                  checked={navVisibility[item.key]}
                  onChange={(event) => toggleNavSeries(item.key, event.target.checked)}
                >
                  <span className="records-series-toggle-label">
                    <span
                      className="records-series-toggle-swatch"
                      style={{
                        backgroundColor: item.color,
                        opacity: navVisibility[item.key] ? 1 : 0.3,
                      }}
                    />
                    {item.label}
                  </span>
                </Checkbox>
              ))}
            </div>
            <RecordsRangePanel active={rangeMode} stats={rangeStats} onClear={clearRangeSelection} />
            {option ? (
              <div ref={chartContainerRef} className="records-chart-wrap">
                <ThemedECharts
                  option={option}
                  style={{ height: chartHeight }}
                  notMerge
                  onChartReady={onChartReady}
                />
                <div
                  className="records-range-layer"
                  style={{ top: plotBand.top, height: plotBand.height }}
                >
                  <div ref={rangeBandRef} className="records-range-band" />
                  {rangeMode ? (
                    <>
                      <div ref={rangeGuideRef} className="records-range-guide" />
                      <div ref={rangeDateTagRef} className="records-range-date-tag" />
                      <div
                        className="records-range-capture"
                        onPointerDown={handleRangePointerDown}
                        onPointerMove={handleRangePointerMove}
                        onPointerUp={handleRangePointerUp}
                        onPointerCancel={handleRangePointerCancel}
                        onPointerLeave={handleRangePointerLeave}
                      />
                    </>
                  ) : null}
                </div>
              </div>
            ) : (
              <Empty description="该区间暂无足够的净值数据" />
            )}
            <RecordsDangerPanel episodes={dangerEpisodes} />
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              上格：沪深300 / MA250 偏离、breadth60 与 10日均上涨ETF占比（蓝虚线 35% 为恐慌出清线）；中格：按上方开关显示的净值曲线（红框 = 熊市区间，相邻间隔 ≤{DANGER_MERGE_GAP_DAYS} 个交易日的熊市合并为一段）；下格：回撤。
              超过 10 个交易日的区间必标时长与沪深300最大回撤，较短区间尽量标注；
              悬停红色区间可看本段熊市时长、实际熊市天数与沪深300最大回撤，全部区间见上方明细。
              悬停查看已勾选策略的当日持仓与 ETF 贡献，点击任意日期查看完整持仓、归因与成交。
            </Typography.Text>
          </Space>
        )}
      </Card>

      {data && rows.length > 0 && (
        <RecordsSegmentsCard
          rows={activeSegmentRows}
          strategy={segmentStrategy}
          loading={
            segmentStrategy !== 'allweather' &&
            Boolean(activeSegmentStrategy?.isLoading || activeSegmentStrategy?.isFetching)
          }
          onStrategyChange={(next) => {
            setSegmentStrategy(next);
            setSelectedDate(null);
          }}
          onDayClick={setSelectedDate}
        />
      )}

      <RecordDayModal
        date={selectedDate}
        strategy={segmentStrategy}
        overviewRow={selectedRow}
        onClose={() => setSelectedDate(null)}
      />
    </Space>
  );
}
