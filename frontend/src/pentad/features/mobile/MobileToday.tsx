import { useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { etfDetailPath } from '@pentad/app/routes';
import type {
  TodayOverview,
  TodayContext,
  TodayAllweatherPreview,
  TodayOfficial,
  TodayPreviewPosition,
  TodaySegment,
} from '@pentad/api/types/today';

type TodayAllweatherPreviewLike = TodayAllweatherPreview & TodayOfficial;
import type { RebalanceEvent } from '@pentad/api/types/allweather';
import { useTodayOverview, useTodayContext } from '@pentad/features/today/useToday';
import { usePositionAmount } from '@pentad/features/today/usePositionAmount';
import {
  LOT_SHARES,
  positionTodayPnl,
  sizePosition,
  summarizeSizing,
  type SizingSummary,
} from '@pentad/features/today/positionSizing';
import { fmtMoney, fmtSignedMoney } from '@pentad/shared/money';
import { useCalendarMonth } from '@pentad/features/calendar/useCalendar';
import { useRebalanceEvents, useAllWeatherDay } from '@pentad/features/allweather/useAllWeather';

const MODE_LABEL: Record<string, string> = { settled: '已结算', intraday: '盘中', pending_settlement: '待结算', carried: '沿用上一日' };
const SESSION_LABEL: Record<string, string> = { pre_open: '盘前', open: '交易中', lunch: '午间休市', closed: '已收盘', non_trading: '非交易日' };
const STATE_META: Record<string, { label: string; cls: string }> = {
  attack: { label: '进攻', cls: 'red' },
  defense: { label: '防御', cls: 'amber' },
  cash: { label: '现金', cls: '' },
};
const LANE_STEPS: Record<string, { no: string; cond: string; action: string; reasons: string[] }[]> = {
  attack: [
    { no: '①', cond: '判熊？', action: '⚡ 当天切防御（不看日历）', reasons: ['defense_enter'] },
    { no: '②', cond: '换仓日 i%6==4？', action: '🔁 换票：重选 TOP5', reasons: ['attack_rotate'] },
    { no: '③', cond: '拆分 T+1 打到持仓？', action: '⚠️ 插队强换', reasons: ['split_clean'] },
    { no: '④', cond: '以上都不是', action: '⏸ 持有不动（持仓漂移）', reasons: ['attack_hold'] },
  ],
  defense: [
    { no: '①', cond: '判熊？', action: '🛡️ 守：换仓日再平衡，否则持有不动', reasons: ['defense_rebalance', 'defense_hold'] },
    { no: '②', cond: '非熊 且 偶数日？', action: '🏃 切进攻', reasons: ['defense_exit'] },
    { no: '③', cond: '非熊 但 奇数日', action: '⏸ 持有不动（等偶数日）', reasons: ['defense_hold_bull'] },
  ],
  cash: [
    { no: '①', cond: '偶数日？', action: '🏗️ 建仓（按牛熊进攻/防）', reasons: ['initial_buy'] },
    { no: '②', cond: '奇数日', action: '💤 持币等待', reasons: ['initial_hold', 'bear_cash_hold'] },
  ],
};
const KIND_TEXT: Record<string, string> = { scheduled: '轮动调仓', entry: '建仓·转攻', defense_switch: '防御切换', immediate: '即时换仓' };
const MODE_TITLE: Record<string, string> = {
  simulated_today: '今日模拟换仓 · 盘中计算，不落库',
  official_today: '今日正式换仓 · 已落库',
  planned_today: '今日轮动日 · 快照未生成',
};
const WEEK = ['一', '二', '三', '四', '五', '六', '日'];

const pct = (v: number | null | undefined, d = 2) => (v == null || !isFinite(v) ? '—' : `${(v * 100).toFixed(d)}%`);
const spct = (v: number | null | undefined, d = 2) => (v == null || !isFinite(v) ? '—' : `${v > 0 ? '+' : ''}${(v * 100).toFixed(d)}%`);
const pp = (v: number | null | undefined) => (v == null || !isFinite(v) ? '—' : `${v > 0 ? '+' : ''}${(v * 100).toFixed(2)}pp`);
const tone = (v: number | null | undefined) => (v == null || v === 0 ? '' : v > 0 ? 'up' : 'down');
const stateLabel = (s?: string | null) => (s ? (STATE_META[s] || STATE_META.cash).label : '—');

/** 单只持仓本段涨跌：按当前价与区间起点收盘重算，避免盘中沿用已落库的静态区间收益。 */
function currentSegmentReturn(
  segment: TodaySegment | undefined,
  code: string,
  price: number | null | undefined,
  hasLive: boolean,
): number | null {
  if (!segment?.start_date || price == null || price === 0) return null;
  if (segment.mode === 'closed' && !hasLive) return null;
  const point = segment.by_code[code];
  const base =
    segment.mode === 'closed'
      ? point?.close_end
      : segment.mode === 'current'
        ? point?.close_start
        : null;
  if (base == null || base === 0) return null;
  return price / base - 1;
}

/**
 * 盘中当前实际持仓：换仓日 preview.positions 是模拟目标，当前真实持仓取
 * held_positions（旧快照兼容：用换仓前 pnl 行按当日收益漂移拼出）。
 */
function heldPositionsFromPreview(
  preview: TodayAllweatherPreview,
  official: TodayOfficial,
): TodayPreviewPosition[] | undefined {
  if (Array.isArray(preview.held_positions)) return preview.held_positions;
  if (!preview.is_rebalance) return preview.positions;
  const pnl = preview.pnl ?? [];
  if (!pnl.length) return undefined;
  const officialByCode = new Map(
    (official.positions ?? []).map((position) => [position.code, position]),
  );
  const dayReturn = pnl.reduce((sum, row) => sum + (row.contribution ?? 0), 0);
  const denominator = 1 + dayReturn;
  return pnl.map((row) => {
    const base = officialByCode.get(row.code);
    const returnValue = row.day_return ?? 0;
    return {
      code: row.code,
      name: row.name ?? base?.name,
      sleeve: row.sleeve ?? preview.state_before ?? null,
      weight:
        denominator > 0
          ? (row.weight_start * (1 + returnValue)) / denominator
          : row.weight_start,
      close: row.close_end ?? null,
      price_date: row.stale ? null : (preview.date ?? null),
      entry_date: base?.entry_date,
      day_return: returnValue,
      stale: Boolean(row.stale),
    };
  });
}

function shiftMonth(month: string, delta: number): string {
  const [y, m] = month.split('-').map(Number);
  const d = new Date(y, m - 1 + delta, 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
}

/** 月历（数据日所在月，可翻月；金"换"格点开 Sheet） */
function CalCard({ dataDate }: { dataDate: string }) {
  const [month, setMonth] = useState(dataDate ? dataDate.slice(0, 7) : '');
  const cal = useCalendarMonth(month, Boolean(month));
  const evs = useRebalanceEvents(month, Boolean(month));
  const [sheetDate, setSheetDate] = useState<string | null>(null);
  const day = useAllWeatherDay(sheetDate);

  const cells = useMemo(() => {
    const d = cal.data;
    if (!d) return [];
    const evMap: Record<string, RebalanceEvent> = {};
    ((evs.data as { events?: RebalanceEvent[] } | undefined)?.events ?? []).forEach((e) => { evMap[e.date] = e; });
    interface CalCell { k: string; day?: number; blank?: boolean; trading?: boolean; rebal?: boolean; entry?: boolean; hasEvent?: boolean; isToday?: boolean; isData?: boolean; future?: boolean; ev?: RebalanceEvent | null }
    const out: CalCell[] = [];
    const first = (d.days ?? [])[0];
    for (let i = 0; i < (first ? first.weekday : 0); i++) out.push({ blank: true, k: `b${i}` });
    (d.days ?? []).forEach((x) => out.push({
      k: x.date, day: Number(x.date.slice(8, 10)),
      trading: !!x.trading_day, rebal: !!x.is_rebalance, entry: !!x.is_entry,
      hasEvent: !!evMap[x.date], isToday: x.date === d.today, isData: x.date === dataDate, future: !!x.future,
      ev: evMap[x.date] || null,
    }));
    return out;
  }, [cal.data, evs.data, dataDate]);

  // 弹层打开时：←/→ 在本月换仓日之间切换（升序，到头停止）
  useEffect(() => {
    if (!sheetDate) return;
    const dates = (((evs.data as { events?: RebalanceEvent[] } | undefined)?.events ?? [])
      .map((e) => e.date) as string[]).sort();
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
      const t = e.target as HTMLElement | null;
      if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.isContentEditable)) return;
      const i = dates.indexOf(sheetDate);
      if (i < 0) return;
      const n = dates[i + (e.key === 'ArrowRight' ? 1 : -1)];
      if (n) setSheetDate(n);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [sheetDate, evs.data]);

  if (!month) return null;
  const shEv = sheetDate ? cells.find((c) => c.k === sheetDate)?.ev ?? null : null;
  const st = (day.data as { state?: Record<string, unknown> } | undefined)?.state;
  return (
    <div className="m-card">
      <div className="m-card-title">
        <span>
          <button type="button" className="m-cal-nav" onClick={() => setMonth(shiftMonth(month, -1))}>‹</button>
          <b>{month}</b>
          <button type="button" className="m-cal-nav" onClick={() => setMonth(shiftMonth(month, 1))}>›</button>
        </span>
        <span className="m-sub">{((evs.data as { count?: number } | undefined)?.count ?? 0)} 个实际换仓</span>
      </div>
      <div className="m-cal-week">{WEEK.map((w) => <span key={w}>{w}</span>)}</div>
      <div className="m-cal-grid">
        {cells.map((c) => c.blank ? <span key={String(c.k)} className="m-cal-day blank" /> : (
          <span
            key={String(c.k)}
            className={`m-cal-day ${!c.trading ? 'off' : ''} ${c.isToday ? 'today' : ''} ${c.isData ? 'data' : ''} ${c.future ? 'fut' : ''} ${c.hasEvent ? 'ev' : ''}`}
            onClick={() => c.hasEvent && setSheetDate(String(c.k))}
          >
            {c.day}
            {c.hasEvent ? <i>换</i> : c.rebal ? <i className="dot gold" /> : c.entry ? <i className="dot blue" /> : null}
          </span>
        ))}
      </div>
      <div className="m-note" style={{ marginTop: 6 }}>
        <span className="m-chip gold">换</span>过去·实际换仓（点看） <span className="m-chip">🔁</span>未来·轮动日资格 <span className="m-chip">●</span>未来·偶数准入
      </div>
      <div className="m-note">过去只画事实，未来只画资格，不预测宏观；突发转熊/拆分插队会产生网格外换仓。</div>

      {sheetDate ? <div className="m-mask" onClick={() => setSheetDate(null)} /> : null}
      {sheetDate ? (
        <div className="m-sheet">
          <div className="m-sheet-head">
            <span className="m-sheet-title">
              {sheetDate}
              {shEv ? <span className={`m-chip ${shEv.regime === 'bear' ? 'green' : 'red'}`} style={{ marginLeft: 8 }}>{shEv.regime === 'bear' ? '熊' : '牛'}</span> : null}
              {shEv && shEv.state_before && shEv.state_before !== shEv.state ? (
                <span className="m-chip gold">{stateLabel(shEv.state_before)} → {stateLabel(shEv.state)}</span>
              ) : null}
            </span>
            <button type="button" className="m-sheet-x" onClick={() => setSheetDate(null)}>×</button>
          </div>
          <div className="m-sheet-body">
            <div className="m-note">{shEv?.reason_text || shEv?.reason || (day.isLoading ? '加载中…' : '')}</div>
            {st ? (
              <div className="m-note" style={{ marginTop: 4 }}>
                该段收益：<span className={tone(st.closed_segment_return as number)}>{spct(st.closed_segment_return as number)}</span>
                {' · '}期末净值 {st.nav != null ? Number(st.nav).toFixed(4) : '—'}
              </div>
            ) : null}
            <div className="m-sheet-sec">新进标的</div>
            <div className="m-tags">
              {(shEv?.added ?? []).map((x) => <span key={x.code} className="m-chip red">+ {x.name || x.code} {x.code}</span>)}
              {shEv && !shEv.added.length ? <span className="m-chip">无（仅调权重或清仓）</span> : null}
            </div>
            <div className="m-sheet-sec">清仓标的</div>
            <div className="m-tags">
              {(shEv?.removed ?? []).map((x) => <span key={x.code} className="m-chip green">- {x.name || x.code} {x.code}</span>)}
              {shEv && !shEv.removed.length ? <span className="m-chip">无</span> : null}
            </div>
            <div className="m-sheet-sec">换仓后持仓</div>
            <div className="m-tags">
              {(((day.data as { positions?: Array<{ code: string; name?: string; weight: number }> })?.positions) ?? []).map((p) => (
                <span key={p.code} className="m-chip">{p.name || p.code} {p.code} <b className="m-blue">{pct(p.weight, 1)}</b></span>
              ))}
              {st && Number(st.cash_weight ?? 0) > 0.0001 ? <span className="m-chip">现金 {pct(st.cash_weight as number, 1)}</span> : null}
            </div>
            <div className="m-note" style={{ marginTop: 10 }}>最多展示各 6 条；更早换仓请到记录页按区间查看。</div>
          </div>
        </div>
      ) : null}
    </div>
  );
}

export default function MobileToday() {
  const overview = useTodayOverview();
  const ctx = useTodayContext();
  const navigate = useNavigate();
  const [peerOpen, setPeerOpen] = useState<Record<string, boolean>>({});
  const [positionAmount, setPositionAmount] = usePositionAmount();
  const d = overview.data as TodayOverview | undefined;

  const v = useMemo(() => {
    if (!d) return null;
    const c = ctx.data as TodayContext | undefined;
    const st = d.status || ({} as TodayOverview['status']);
    const macro = (d.macro || {}).data || ({} as TodayOverview['macro']['data']);
    const cal = d.calendar || ({} as TodayOverview['calendar']);
    const strat = d.strategy;
    const official = (d.official?.data ?? {}) as NonNullable<TodayOverview['official']['data']>;
    const preview = strat.mode === 'preview' && strat.preview ? strat.preview : null;
    const src = (preview ?? official) as NonNullable<TodayAllweatherPreviewLike>;
    const heldPositions = preview ? heldPositionsFromPreview(preview, official) : undefined;
    const live = preview && preview.nav != null && heldPositions !== undefined ? preview : null;
    const portfolio = live ?? official;
    const cashWeight = live
      ? (live.held_cash_weight ?? (live.is_rebalance ? live.cash_weight_start : live.cash_weight))
      : official.cash_weight;
    const state = src.state || official.state || 'cash';
    const sm = STATE_META[state] || STATE_META.cash;

    const risk = src.macro_risk_condition != null ? src.macro_risk_condition : macro.risk_condition;
    const regime = src.regime != null ? src.regime : official.regime;
    const reason = src.reason || official.reason || '';
    let verdict = { label: '—', cls: '' };
    if (regime === 'bear') verdict = { label: '判熊', cls: 'green' };
    else if (risk === true) verdict = { label: '恐慌出清', cls: '' };
    else if (risk === false) verdict = { label: '安全区', cls: 'red' };

    const steps = (LANE_STEPS[state] || LANE_STEPS.cash).map((s) => ({ ...s, cls: '', badge: '' }));
    const fired = steps.findIndex((s) => s.reasons.includes(reason));
    steps.forEach((s, i) => {
      s.cls = i === fired ? 'fired' : fired >= 0 && i < fired ? 'missed' : fired >= 0 ? 'unreached' : '';
      s.badge = i === fired ? '命中' : fired >= 0 && i < fired ? '未命中' : fired >= 0 ? '未走到' : '';
    });

    const up10 = macro.up_ratio_ma10;
    const line = state === 'defense' ? 30 : 35;
    const other = state === 'defense' ? 35 : 30;
    let judgeLine = '';
    if (up10 != null) {
      judgeLine = `判熊 = 危险象限 ${risk ? '✓' : '✗'} 且 up10 > 本侧线；up10 ${pct(up10, 1)} vs ${state === 'defense' ? '防御' : '进攻'}线 ${line}%`;
      if (risk === true) judgeLine += `（另一侧线 ${other}% 会判${state === 'defense' ? '非熊' : '熊'}——滞回灰区即两侧不同判）`;
    } else if (risk === true) {
      judgeLine = '判熊 = 危险象限 ✓ 且 up10 > 本侧线；up10 缺失 → 按判熊处理（引擎口径）';
    }

    // 信息精简：判定行已含 up10/滞回数字，不再重复三态 tag；拆分无事不报；观察句与泳道重复已删
    const v_dueNote = cal.is_rebalance_day ? '换仓日：今天 ✓' : cal.next_rebalance_date ? `下次换仓 ${cal.next_rebalance_date}` : '—';
    const v_entryNote = cal.is_entry_day ? '偶数日：今天 ✓' : cal.next_entry_date ? `下次偶数日 ${cal.next_entry_date}` : '—';
    // 信息精简：判定行已含 up10/滞回数字，不再重复三态 tag；拆分无事不报；观察句与泳道重复已删
    const watchTags: { text: string; cls: string }[] = [];
    if (src.split_trigger === true) {
      const hits = src.split_hit_codes || [];
      if (hits.length) watchTags.push({ text: `⚠️ 拆分 T+1 命中持仓：${hits.join('、')}`, cls: 'amber' });
      else watchTags.push({ text: '拆分 T+1 有事件但未命中持仓', cls: '' });
    }
    const calendarNote = [
      state !== 'cash' ? v_dueNote : '',
      state !== 'attack' ? v_entryNote : '',
    ].filter(Boolean).join(' · ');

    const seg = c?.segment;
    let segmentLine: { label: string; text: string; tone: string } | null = null;
    if (seg && seg.start_date) {
      const liveStartNav =
        live && seg.mode === 'closed'
          ? seg.portfolio_nav_end
          : live && seg.mode === 'current'
            ? seg.portfolio_nav_start
            : null;
      const liveSegReturn =
        live && live.nav != null && liveStartNav ? live.nav / liveStartNav - 1 : null;
      const segReturn = liveSegReturn ?? seg.portfolio_return;
      if (segReturn != null) {
        const notStarted = (
          !live &&
          seg.mode === 'current' &&
          (seg.trading_days ?? 0) <= 1 &&
          official.is_rebalance
        );
        const segStart = seg.mode === 'closed' && live ? seg.end_date : seg.start_date;
        const segEnd = live?.date ?? seg.end_date;
        const segStartNav = seg.mode === 'closed' && live ? seg.portfolio_nav_end : seg.portfolio_nav_start;
        const segEndNav = liveSegReturn != null ? live?.nav : seg.portfolio_nav_end;
        segmentLine = notStarted
          ? { label: '本段', text: '本段尚未开始：最新正式日为换仓日', tone: '' }
          : {
              label: seg.mode === 'closed' && !live ? '上一段' : '本段',
              text: `${segStart} → ${segEnd} · ${seg.trading_days} 个交易日 · 收益 ${spct(segReturn)} · 净值 ${(segStartNav ?? 0).toFixed(2)} → ${(segEndNav ?? 0).toFixed(2)}`,
              tone: tone(segReturn),
            };
      }
    }

    const pnlMap: Record<string, { name?: string | null; contribution?: number | null; day_return?: number | null; stale?: boolean | null }> = {};
    (portfolio.pnl ?? []).forEach((r) => { pnlMap[r.code] = r; });
    const segLabel = seg?.mode === 'closed' && !live ? '上段' : '本段';
    const heldList = live ? (heldPositions ?? []) : (official.positions ?? []);
    const rawPositions = heldList.map((p) => {
      const r = pnlMap[p.code] || {};
      const stale = Boolean(p.stale || r.stale);
      const dayReturn = r.day_return ?? p.day_return ?? null;
      return { p, r, stale, dayReturn };
    });
    const positions = [...rawPositions]
      .sort((a, b) => b.p.weight - a.p.weight || a.p.code.localeCompare(b.p.code))
      .map(({ p, r, stale, dayReturn }) => {
      const segRet = seg?.start_date
        ? currentSegmentReturn(seg, p.code, p.close, Boolean(live))
        : null;
      const sized = positionAmount ? sizePosition(p.weight, p.close, positionAmount) : null;
      const pnl = sized ? positionTodayPnl(sized.actualAmount, dayReturn, stale) : null;
      return {
        code: p.code, name: p.name || r.name || p.code,
        weight: pct(p.weight, 1),
        ret: stale ? '—' : spct(dayReturn), t1: stale ? '' : tone(dayReturn),
        segRet: segRet == null ? '—' : spct(segRet), t2: segRet == null ? '' : tone(segRet),
        contrib: stale ? '—' : pp(r.contribution), t3: stale ? '' : tone(r.contribution),
        stale,
        sizing: sized ? {
          lotsText: sized.lots == null ? '—' : `${sized.lots.toLocaleString('zh-CN')} 手`,
          actualText: fmtMoney(sized.actualAmount),
          targetText: fmtMoney(sized.targetAmount),
          weightText: pct(sized.actualWeight, 2),
          pnlText: pnl == null ? null : fmtSignedMoney(pnl),
          pnlTone: tone(pnl),
        } : null,
      };
    });
    const holdingsSummary: SizingSummary | null = positionAmount
      ? summarizeSizing(
          rawPositions.map(({ p, stale, dayReturn }) => ({
            weight: p.weight,
            price: p.close,
            stale,
            dayReturn,
          })),
          positionAmount,
          cashWeight,
          true,
        )
      : null;

    const rb = (d.rebalance || {}).data;
    let rebalance: null | {
      title: string; isSim: boolean; kind: string; transition: string; reason: string;
      turnover: string; cashText: string;
      trades: Array<{ code: string; name: string; buy: boolean; actText: string; moveText: string; deltaText: string }>;
      targets: Array<{
        code: string; name: string; weight: string;
        sizing: { lotsText: string; actualText: string; weightText: string } | null;
      }>;
      sizingSummary: SizingSummary | null;
    } = null;
    if (rb && rb.mode && rb.mode !== 'empty' && (rb.trades ?? []).length) {
      rebalance = {
        title: MODE_TITLE[rb.mode] || `最近一次换仓 · ${rb.date || ''}`,
        isSim: rb.mode === 'simulated_today',
        kind: KIND_TEXT[rb.rebalance_kind ?? ''] || '',
        transition: rb.state_before && rb.state_before !== rb.state ? `${stateLabel(rb.state_before)} → ${stateLabel(rb.state)}` : '',
        reason: rb.reason_text || rb.reason || '',
        turnover: rb.turnover != null ? pct(rb.turnover, 1) : '',
        cashText: `现金 ${pct(rb.cash_weight_start, 1)} → ${pct(rb.cash_weight, 1)}`,
        trades: (rb.trades ?? []).map((t) => ({
          code: t.code, name: t.name || t.code, buy: t.action === 'buy', actText: t.action === 'buy' ? '买' : '卖',
          moveText: `${((t.prev_weight ?? 0) * 100).toFixed(1)}% → ${((t.target_weight ?? 0) * 100).toFixed(1)}%`,
          deltaText: `${(t.delta_weight ?? 0) > 0 ? '+' : ''}${((t.delta_weight ?? 0) * 100).toFixed(1)}pp`,
        })),
        targets: (rb.positions ?? []).map((x) => {
          const sized = positionAmount ? sizePosition(x.weight, x.close, positionAmount) : null;
          return {
            code: x.code, name: x.name || x.code, weight: pct(x.weight, 1),
            sizing: sized ? {
              lotsText: sized.lots == null ? '—' : `${sized.lots.toLocaleString('zh-CN')} 手`,
              actualText: fmtMoney(sized.actualAmount),
              weightText: pct(sized.actualWeight, 2),
            } : null,
          };
        }),
        sizingSummary: positionAmount
          ? summarizeSizing(
              (rb.positions ?? []).map((x) => ({ weight: x.weight, price: x.close, stale: x.stale })),
              positionAmount,
              rb.cash_weight,
            )
          : null,
      };
    }

    const rk = c?.rankings;
    const atkSel = ((rk?.attack?.payload?.rows ?? []).filter((x) => x.selected)).slice(0, 5);
    const defSel = ((rk?.defense?.payload?.rows ?? []).filter((x) => x.selected)).slice(0, 3);
    const mapPick = (x: (typeof atkSel)[number]) => ({
      code: x.code, name: x.name || x.code, rank: x.attack_rank ?? x.rank ?? 0,
      scoreText: x.score != null ? x.score.toFixed(3) : '—',
      pctText: spct(x.last_pct), pctTone: tone(x.last_pct), held: !!x.held,
    });
    const picks = atkSel.length || defSel.length ? {
      source: rk?.source === 'intraday' || rk?.attack?.payload?.live ? '盘中' : '结算',
      attack: atkSel.map(mapPick), defense: defSel.map(mapPick),
      dueDay: !!cal.is_rebalance_day, nextDue: cal.next_rebalance_date || '',
    } : null;

    const buildPeer = (key: 'pure_attack' | 'pure_defense' | 'attack_cash') => {
      const ps = d[key];
      const po = ps?.official?.data ?? null;
      if (!po) return null;
      const peerPreview = ps?.strategy?.mode === 'preview' && ps.strategy.preview ? ps.strategy.preview : null;
      const peerHeld = peerPreview ? heldPositionsFromPreview(peerPreview, po) : undefined;
      const peerLive = peerPreview && peerPreview.nav != null && peerHeld !== undefined ? peerPreview : null;
      const payload = peerLive ?? po;
      const peerPnl = new Map((payload.pnl ?? []).map((row) => [row.code, row]));
      const peerPositions = peerLive ? (peerHeld ?? []) : (po.positions ?? []);
      return {
        stateLabel: stateLabel(payload.state || po.state),
        regimeText: payload.regime === 'bear' ? '实际宏观 熊' : '实际宏观 牛',
        regimeCls: payload.regime === 'bear' ? 'green' : 'red',
        nav: payload.nav != null ? payload.nav.toFixed(4) : '—',
        dayReturn: spct(payload.day_return), dayTone: tone(payload.day_return),
        action: payload.reason_text || po.reason_text || '—',
        top: peerPositions.map((x) => {
          const row = peerPnl.get(x.code);
          const dayRet = row?.day_return ?? x.day_return ?? null;
          return {
            code: x.code,
            name: x.name || row?.name || x.code,
            weight: pct(x.weight, 1),
            ret: spct(dayRet),
            t: tone(dayRet),
          };
        }),
      };
    };
    const peers = [
      { key: 'pure_attack', title: '纯进攻对照', tag: '强制牛市', tagCls: 'red', note: '强制牛市假设下的对照策略，保留波动率/主题/拆分风控；仅对照进攻端持仓，不代表当前信号。', data: buildPeer('pure_attack') },
    ].filter((x) => x.data);
    const flip = strat.flips && strat.flips.state_flips > 0
      ? `⚡ 今日判定已跳变 ${strat.flips.state_flips} 次（盘中模拟，以收盘结算为准）` : '';

    return {
      modeLabel: MODE_LABEL[st.mode] || st.mode || '—',
      sessionLabel: SESSION_LABEL[st.session] || '',
      dataDate: st.data_date || st.official_date || '',
      isTrading: st.is_trading_day,
      officialDate: official.date || '',
      liveDate: live?.date || '',
      quoteAt: live?.quote_as_of || live?.generated_at || '',
      generatedAt: official.created_at || '',
      isLive: Boolean(live),
      isRebalanceLive: Boolean(live?.is_rebalance),
      hs300: macro.hs300 ? { price: macro.hs300.price != null ? macro.hs300.price.toFixed(2) : '—', pctText: spct(macro.hs300.pct), t: tone(macro.hs300.pct) } : null,
      breadth60: pct(macro.breadth60, 1),
      breadthDanger: macro.breadth60 != null && macro.threshold != null && macro.breadth60 < macro.threshold,
      up10: pct(up10, 1),
      regimeText: regime === 'bear' ? '熊' : regime === 'bull' ? '牛' : '—',
      regimeCls: regime === 'bear' ? 'green' : 'red',
      stateLabel: sm.label, stateCls: sm.cls, verdict, steps, judgeLine, watchTags,
      segmentLine, segLabel,
      dueNote: v_dueNote,
      entryNote: v_entryNote,
      calendarNote,
      action: src.reason_text || official.reason_text || reason || '—',
      nav: portfolio.nav != null ? portfolio.nav.toFixed(4) : '—',
      dayReturn: spct(portfolio.day_return), dayTone: tone(portfolio.day_return),
      cash: pct(cashWeight, 1),
      positions, holdingsSummary, rebalance, picks, flip,
      peers,
    };
  }, [d, ctx.data, positionAmount]);

  if (overview.isLoading) return <div className="m-loading">今日数据加载中…</div>;
  if (!v) return <div className="m-loading">{overview.isError ? '加载失败：确认后端可达' : '暂无数据'}</div>;

  const goEtf = (code: string, name: string) => navigate(`${etfDetailPath(code)}?name=${encodeURIComponent(name)}`);

  return (
    <div>
      {/* 状态条 + 结论 */}
      <div className="m-card m-hero">
        <div className="m-hero-top">
          <div>
            <div className="m-hero-title">Pentad · 全天候</div>
            <div className="m-note">{MODE_LABEL[v.modeLabel] ?? v.modeLabel} · {v.isTrading ? '交易日' : '非交易日'} · 数据日 {v.dataDate || '—'}{v.isLive ? ` · 行情 ${v.quoteAt || '—'}` : ''}</div>
          </div>
          <div style={{ textAlign: 'right' }}>
            <span className={`m-chip ${v.stateCls}`}>持仓 {v.stateLabel}</span>
            <span className={`m-chip ${v.verdict.cls}`}>{v.verdict.label}</span>
            <span className={`m-chip ${v.regimeCls}`}>宏观 {v.regimeText}</span>
          </div>
        </div>
      </div>

      {/* 宏观卡 */}
      <div className="m-card">
        <div className="m-card-title">今日宏观</div>
        <div className="m-macro3">
          <div><span className="k">沪深300</span><span className="v">{v.hs300 ? v.hs300.price : '—'}</span><span className={`s ${v.hs300?.t ?? ''}`}>{v.hs300 ? v.hs300.pctText : ''}</span></div>
          <div><span className="k">breadth60</span><span className={`v ${v.breadthDanger ? 'amber' : ''}`}>{v.breadth60}</span><span className="s">低于阈值 30%</span></div>
          <div><span className="k">10日均上涨</span><span className="v">{v.up10}</span><span className="s">出清线 35% / 30%</span></div>
        </div>
      </div>

      {/* 决策流水线 */}
      <div className="m-card">
        <div className="m-card-title">决策流水线<span className="m-sub">{v.calendarNote}</span></div>
        {v.judgeLine ? <div className="m-judge">{v.judgeLine}</div> : null}
        {v.steps.map((s) => (
          <div key={s.no} className={`m-lane ${s.cls}`}>
            <span className="no">{s.no}</span>
            <span className="body"><b>{s.cond}</b><br /><span className="act">{s.action}</span></span>
            {s.badge ? <span className={`badge ${s.cls}`}>{s.badge}</span> : null}
          </div>
        ))}
        <div className="m-action-line">今日动作 <b>{v.action}</b></div>
        {v.segmentLine ? <div className="m-note"><span className="m-chip gold">{v.segmentLine.label}</span><span className={v.segmentLine.tone}>{v.segmentLine.text}</span></div> : null}
        {v.flip ? <div className="m-flip">{v.flip}</div> : null}
        {v.watchTags.length ? <div className="m-tags" style={{ marginTop: 8 }}>{v.watchTags.map((t, i) => <span key={i} className={`m-chip ${t.cls}`}>{t.text}</span>)}</div> : null}
        <div className="m-note" style={{ marginTop: 8 }}>净值 {v.nav} · 今日 <span className={v.dayTone}>{v.dayReturn}</span> · 现金 {v.cash}</div>
      </div>

      {/* 月历 */}
      <CalCard dataDate={v.dataDate} />

      {/* 仓位金额测算 */}
      <div className="m-card">
        <div className="m-card-title">仓位金额测算<span className="m-sub">仅保存在当前浏览器</span></div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <span style={{ color: 'var(--m-text-3)', fontSize: 13 }}>¥</span>
          <input
            aria-label="仓位金额"
            type="number"
            inputMode="numeric"
            min={0}
            step={10000}
            value={positionAmount ?? ''}
            placeholder="输入总金额"
            onChange={(e) => {
              const value = e.target.value === '' ? null : Number(e.target.value);
              setPositionAmount(value != null && Number.isFinite(value) && value > 0 ? value : null);
            }}
            style={{
              flex: 1,
              minWidth: 0,
              border: '1px solid var(--m-line)',
              borderRadius: 8,
              padding: '8px 10px',
              fontSize: 14,
              background: 'var(--m-chip)',
              color: 'var(--m-text)',
              fontVariantNumeric: 'tabular-nums',
            }}
          />
          {positionAmount ? (
            <button
              type="button"
              onClick={() => setPositionAmount(null)}
              style={{ border: 'none', background: 'transparent', color: 'var(--m-blue)', fontSize: 13, padding: '4px 2px' }}
            >
              清空
            </button>
          ) : null}
        </div>
        <div className="m-note" style={{ marginTop: 6 }}>
          按整手测算（1 手 = {LOT_SHARES} 份），向下取整，不足 1 手计入余留现金
        </div>
      </div>

      {/* 持仓 */}
      {v.positions.length ? (
        <div className="m-card">
          <div className="m-card-title">当前持仓<span className="m-sub">净值 {v.nav} · 今日 <span className={v.dayTone}>{v.dayReturn}</span> · 现金 {v.cash}</span></div>
          <div className="m-note" style={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: 6, marginBottom: 8 }}>
            <span className="m-chip">持仓截至 {v.officialDate || '—'}</span>
            {v.isLive
              ? <span className="m-chip blue">盘中实时 · {v.liveDate || '今日'}</span>
              : <span className="m-chip green">已落库</span>}
            {v.isLive && v.isRebalanceLive ? <span className="m-chip amber">换仓前实际持仓</span> : null}
            <span>{v.isLive ? `行情 ${v.quoteAt || '—'}` : `生成于 ${v.generatedAt || '—'}`}</span>
          </div>
          {v.holdingsSummary ? (
            <div
              className="m-note"
              style={{
                marginBottom: 8,
                padding: '8px 10px',
                borderRadius: 8,
                background: 'var(--m-chip)',
                lineHeight: 1.7,
                fontVariantNumeric: 'tabular-nums',
              }}
            >
              <div>
                仓位金额 <b style={{ color: 'var(--m-text)' }}>{fmtMoney(v.holdingsSummary.totalAmount)}</b>
                {' · '}持仓实际{' '}
                <b style={{ color: 'var(--m-blue)' }}>{fmtMoney(v.holdingsSummary.investedAmount)}</b>
              </div>
              {v.holdingsSummary.todayPnl != null ? (
                <div>
                  今日盈亏{' '}
                  <b
                    className={
                      v.holdingsSummary.todayPnl > 0
                        ? 'm-up'
                        : v.holdingsSummary.todayPnl < 0
                          ? 'm-down'
                          : undefined
                    }
                  >
                    {fmtSignedMoney(v.holdingsSummary.todayPnl)}
                  </b>
                  {v.holdingsSummary.todayPnlWeight != null
                    ? `（${spct(v.holdingsSummary.todayPnlWeight)}）`
                    : ''}
                </div>
              ) : null}
              <div>
                余留现金 <b style={{ color: 'var(--m-text)' }}>{fmtMoney(v.holdingsSummary.remainingCash)}</b>
                {v.holdingsSummary.remainingCashWeight != null
                  ? `（${pct(v.holdingsSummary.remainingCashWeight, 2)}）`
                  : ''}
                {' · '}目标现金 {fmtMoney(v.holdingsSummary.targetCashAmount)}
                {' · '}整手余留 {fmtMoney(v.holdingsSummary.roundingCash)}
              </div>
              {v.holdingsSummary.missingPriceCount > 0 ? (
                <div style={{ color: 'var(--m-amber)' }}>
                  {v.holdingsSummary.missingPriceCount} 只标的缺少价格，整手与余留现金无法完整汇总。
                </div>
              ) : null}
              {v.holdingsSummary.missingReturnCount > 0 ? (
                <div style={{ color: 'var(--m-amber)' }}>
                  {v.holdingsSummary.missingReturnCount} 只标的缺少当日涨跌或行情陈旧，今日金额盈亏无法完整汇总。
                </div>
              ) : null}
              {v.holdingsSummary.stalePriceCount > 0 &&
              v.holdingsSummary.missingPriceCount === 0 &&
              v.holdingsSummary.missingReturnCount === 0 ? (
                <div>含 {v.holdingsSummary.stalePriceCount} 只陈旧价，按最新可得价测算。</div>
              ) : null}
            </div>
          ) : null}
          <div className="m-pos-head"><span>标的</span><span>权重</span><span>当日</span><span>{v.segLabel}涨跌</span><span>贡献</span></div>
          {v.positions.map((p) => (
            <div key={p.code} className={`m-pos-row ${p.stale ? 'stale' : ''}`} onClick={() => goEtf(p.code, p.name)}>
              <span className="nm">{p.name}<i>{p.code}</i></span>
              <span>{p.weight}</span>
              <span className={p.t1}>{p.ret}</span>
              <span className={p.t2}>{p.segRet}</span>
              <span className={p.t3}>{p.contrib}</span>
              {p.sizing ? (
                <div
                  style={{
                    gridColumn: '1 / -1',
                    fontSize: 10.5,
                    color: 'var(--m-text-3)',
                    paddingTop: 2,
                    fontVariantNumeric: 'tabular-nums',
                  }}
                >
                  <div>
                    整手 {p.sizing.lotsText} · 实际 {p.sizing.actualText} · 占比 {p.sizing.weightText}
                    {' · '}目标 {p.sizing.targetText}
                  </div>
                  {p.sizing.pnlText ? (
                    <div className={p.sizing.pnlTone}>当日涨跌金额 {p.sizing.pnlText}</div>
                  ) : null}
                </div>
              ) : null}
            </div>
          ))}
          <div className="m-note" style={{ marginTop: 8 }}>
            {v.isLive
              ? (v.isRebalanceLive
                  ? `当前实际持仓仍为 ${v.officialDate || '—'} 收盘持仓；现价、当日涨跌、本段涨跌与贡献按 ${v.liveDate || '今日'} 盘中快照实时更新，不落库。`
                  : `持仓来自 ${v.officialDate || '—'} 收盘正式记录；现价、当日涨跌、本段涨跌与贡献按 ${v.liveDate || '今日'} 盘中快照实时更新，不落库。`)
              : `当前持仓对标已落库的最新交易日（${v.officialDate || '—'}）收盘。`}
          </div>
        </div>
      ) : null}

      {/* 换仓卡 */}
      {v.rebalance ? (
        <div className="m-card">
          <div className="m-card-title">{v.rebalance.title}<span className="m-chip blue">{v.rebalance.kind}</span></div>
          <div className="m-note">
            {v.rebalance.transition ? `${v.rebalance.transition} · ` : ''}{v.rebalance.reason}
            {v.rebalance.turnover ? ` · 单边换手 ${v.rebalance.turnover}` : ''} · {v.rebalance.cashText}
          </div>
          {v.rebalance.sizingSummary ? (
            <div
              className="m-note"
              style={{
                marginTop: 8,
                padding: '8px 10px',
                borderRadius: 8,
                background: 'var(--m-chip)',
                lineHeight: 1.7,
                fontVariantNumeric: 'tabular-nums',
              }}
            >
              <div>
                仓位金额 <b style={{ color: 'var(--m-text)' }}>{fmtMoney(v.rebalance.sizingSummary.totalAmount)}</b>
                {' · '}目标持仓实际{' '}
                <b style={{ color: 'var(--m-blue)' }}>{fmtMoney(v.rebalance.sizingSummary.investedAmount)}</b>
              </div>
              <div>
                余留现金{' '}
                <b style={{ color: 'var(--m-text)' }}>{fmtMoney(v.rebalance.sizingSummary.remainingCash)}</b>
                {v.rebalance.sizingSummary.remainingCashWeight != null
                  ? `（${pct(v.rebalance.sizingSummary.remainingCashWeight, 2)}）`
                  : ''}
                {' · '}目标现金 {fmtMoney(v.rebalance.sizingSummary.targetCashAmount)}
                {' · '}整手余留 {fmtMoney(v.rebalance.sizingSummary.roundingCash)}
              </div>
            </div>
          ) : null}
          <div className="m-sheet-sec" style={{ marginTop: 10 }}>成交明细（{v.rebalance.trades.length} 笔）</div>
          {v.rebalance.trades.map((t) => (
            <div key={`${t.code}-${t.actText}`} className="m-tr" onClick={() => goEtf(t.code, t.name)}>
              <span className={`m-tr-a ${t.buy ? 'buy' : 'sell'}`}>{t.actText}</span>
              <span className="m-tr-m"><b>{t.name}</b><i>{t.code} · {t.moveText} · {t.deltaText}</i></span>
            </div>
          ))}
          <div className="m-sheet-sec" style={{ marginTop: 10 }}>目标持仓</div>
          <div className="m-tags">
            {v.rebalance.targets.map((x) => (
              <span
                key={x.code}
                className="m-chip"
                style={x.sizing ? {
                  display: 'inline-flex',
                  flexDirection: 'column',
                  alignItems: 'flex-start',
                  borderRadius: 8,
                  padding: '5px 8px',
                  lineHeight: 1.45,
                } : undefined}
              >
                <span>{x.name} {x.weight}</span>
                {x.sizing ? (
                  <span style={{ fontSize: 10.5, color: 'var(--m-text-3)', fontVariantNumeric: 'tabular-nums' }}>
                    {x.sizing.lotsText} · {x.sizing.actualText} · 占 {x.sizing.weightText}
                  </span>
                ) : null}
              </span>
            ))}
          </div>
          {v.rebalance.isSim ? <div className="m-note" style={{ marginTop: 6 }}>盘中预估，收盘结算后才成为正式持仓。</div> : null}
        </div>
      ) : null}

      {/* 当日入选 */}
      {v.picks ? (
        <div className="m-card">
          <div className="m-card-title">当日入选 <span className="m-chip">{v.picks.source}</span><span className="m-sub">{v.picks.dueDay ? '轮动日：入选即目标名单' : '预备名单，仅作观察'}</span></div>
          <div className="m-note">进攻 TOP5{v.stateLabel === '防御' ? '（防御状态时为下一轮切换目标）' : ''}</div>
          {v.picks.attack.map((x) => (
            <div key={x.code} className="m-pick" onClick={() => goEtf(x.code, x.name)}>
              <span className={`pr ${x.rank <= 5 ? 'top' : ''}`}>{x.rank}</span>
              <span className="pn">{x.name}{x.held ? ' · 持仓中' : ''} <i className="pcd">{x.code}</i></span>
              <span className="ps">{x.scoreText}</span>
              <span className={`pv ${x.pctTone}`}>{x.pctText}</span>
            </div>
          ))}
          <div className="m-note" style={{ marginTop: 8 }}>防御 TOP3</div>
          {v.picks.defense.map((x) => (
            <div key={x.code} className="m-pick" onClick={() => goEtf(x.code, x.name)}>
              <span className="pr">{x.rank}</span>
              <span className="pn">{x.name}{x.held ? ' · 持仓中' : ''} <i className="pcd">{x.code}</i></span>
              <span className="ps">{x.scoreText}</span>
              <span className={`pv ${x.pctTone}`}>{x.pctText}</span>
            </div>
          ))}
          {!v.picks.dueDay && v.picks.nextDue ? <div className="m-note" style={{ marginTop: 8 }}>非轮动日网格不换仓；下次调仓 {v.picks.nextDue}。名单按当日排名生成，牛转熊等即时切换以策略卡结论为准。</div> : null}
        </div>
      ) : null}

      {/* 伴生策略对照（纯进攻/纯防守/牛攻熊空） */}
      {v.peers.map((peer) => (
        <div key={peer.key} className="m-card">
          <div className="m-card-title" onClick={() => setPeerOpen((o) => ({ ...o, [peer.key]: !o[peer.key] }))}>
            <span>{peer.title} <span className={`m-chip ${peer.tagCls}`}>{peer.tag}</span><span className={`m-chip ${peer.data!.regimeCls}`}>{peer.data!.regimeText}</span></span>
            <span className="m-sub">
              净值 {peer.data!.nav} · 今日 <span className={peer.data!.dayTone}>{peer.data!.dayReturn}</span>
              {' '}{peerOpen[peer.key] ? '▴' : '▾'}
            </span>
          </div>
          {!peerOpen[peer.key] ? (
            <div className="m-note">持仓 {peer.data!.top.length} 只 · 点标题展开明细</div>
          ) : null}
          {peerOpen[peer.key] ? <div className="m-note">{peer.data!.action}</div> : null}
          {peerOpen[peer.key] ? (
            <>
              {peer.data!.top.map((x) => (
                <div key={x.code} className="m-pick" onClick={() => goEtf(x.code, x.name)}>
                  <span className="pr" />
                  <span className="pn">{x.name} <i className="pcd">{x.code}</i></span>
                  <span className="ps">{x.weight}</span><span className={`pv ${x.t}`}>{x.ret}</span>
                </div>
              ))}
              <div className="m-note" style={{ marginTop: 8 }}>{peer.note}</div>
            </>
          ) : null}
        </div>
      ))}
    </div>
  );
}
