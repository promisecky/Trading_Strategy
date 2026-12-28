import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { MOBILE_TODAY_PATH } from '@pentad/app/routes';
import ThemedECharts from '@pentad/shared/charts/ThemedECharts';
import type { RecordsOverviewRow } from '@pentad/api/types/records';
import { useRecordsOverview } from '@pentad/features/records/useRecords';
import { useAllWeatherDay } from '@pentad/features/allweather/useAllWeather';
import { findDangerEpisodes } from '@pentad/features/records/recordsDanger';
import { computeVisibleNavMetrics } from '@pentad/features/records/recordsMetrics';
import { chartRegimeOf, NAV_SERIES_OPTIONS, RECORDS_REGIMES } from '@pentad/features/records/recordsChartOption';

const pct = (v: number | null | undefined, d = 2) => (v == null || !isFinite(v) ? '—' : `${(v * 100).toFixed(d)}%`);
const spct = (v: number | null | undefined) => (v == null || !isFinite(v) ? '—' : `${v > 0 ? '+' : ''}${(v * 100).toFixed(2)}%`);
const tone = (v: number | null | undefined) => (v == null || v === 0 ? '' : v > 0 ? 'up' : 'down');
const pp = (v: number | null | undefined) => (v == null || !isFinite(v) ? '—' : `${v > 0 ? '+' : ''}${(v * 100).toFixed(2)}pp`);
const STATE_TEXT: Record<string, string> = { attack: '进攻', defense: '防御', cash: '空仓' };

const PRESETS: Array<{ key: string; label: string; years: number | null }> = [
  { key: '1y', label: '近1年', years: 1 },
  { key: '3y', label: '近3年', years: 3 },
  { key: 'all', label: '全部', years: null },
];

function presetStart(years: number | null, latest: string): string {
  if (years == null) return '2015-01-01';
  const d = new Date(latest);
  d.setFullYear(d.getFullYear() - years);
  return d.toISOString().slice(0, 10);
}

/** 换仓区间（与小程序 buildSegments 同口径） */
function buildSegments(rows: RecordsOverviewRow[]) {
  if (!rows.length) return [];
  const idxs: number[] = [];
  rows.forEach((r, i) => { if (r.is_rebalance) idxs.push(i); });
  const segs: Array<{ a: number; b: number; partial: boolean }> = [];
  if (idxs.length && idxs[0] > 0) segs.push({ a: 0, b: idxs[0] - 1, partial: true });
  idxs.forEach((start, k) => {
    const end = k + 1 < idxs.length ? idxs[k + 1] - 1 : rows.length - 1;
    segs.push({ a: start, b: end, partial: false });
  });
  return segs.reverse().slice(0, 10).map((sg) => {
    const rs = rows.slice(sg.a, sg.b + 1);
    const first = rs[0];
    const last = rs[rs.length - 1];
    let peak = first.nav;
    let maxDd = 0;
    for (const r of rs) {
      if (r.nav > peak) peak = r.nav;
      const dd = r.nav / peak - 1;
      if (dd < maxDd) maxDd = dd;
    }
    return {
      startDate: first.date, endDate: last.date, days: rs.length,
      state: last.state, regime: last.regime,
      retText: spct(last.nav / first.nav - 1), retTone: tone(last.nav / first.nav - 1),
      ddText: pct(maxDd), reason: last.reason_text || last.reason || '',
      partial: sg.partial,
    };
  });
}

export default function MobileRecords() {
  const navigate = useNavigate();
  const latest = useMemo(() => {
    // 起始日预设需要“最新已结算日”：先用今天日期近似，overview 返回后以 rows 末日为准
    return new Date().toISOString().slice(0, 10);
  }, []);
  const [rangeKey, setRangeKey] = useState('1y');
  const [customStart, setCustomStart] = useState<string | null>(null);
  const preset = PRESETS.find((x) => x.key === rangeKey);
  // years=null 是「全部」的合法值，不能用 ?? 回退（会把 null 当缺失）
  const start = rangeKey === 'custom' ? customStart : presetStart(preset ? preset.years : 1, latest);
  const overview = useRecordsOverview(start, null);
  const rows = useMemo(() => overview.data?.rows ?? [], [overview.data]);
  const [zoom, setZoom] = useState<{ s: number; e: number } | null>(null);
  const rowsRef = useRef<RecordsOverviewRow[]>([]);
  useEffect(() => {
    rowsRef.current = rows;
  }, [rows]);
  const [checked, setChecked] = useState<Record<string, boolean>>({ allweather: true, pure_attack: false, pure_defense: false, attack_cash: false, hs300: false });
  const [sheetDate, setSheetDate] = useState<string | null>(null);
  const day = useAllWeatherDay(sheetDate);

  const episodes = useMemo(() => findDangerEpisodes(rows), [rows]);
  const windowRows = useMemo(() => (zoom ? rows.slice(zoom.s, zoom.e + 1) : rows), [rows, zoom]);
  const metrics = useMemo(
    () => computeVisibleNavMetrics(windowRows, checked as never),
    [windowRows, checked],
  );
  const segments = useMemo(() => buildSegments(rows), [rows]);

  const option = useMemo(() => {
    if (rows.length < 2) return {};
    const dates = rows.map((r) => r.date);
    const fieldOf: Record<string, string> = { allweather: 'nav', pure_attack: 'pure_attack_nav', pure_defense: 'pure_defense_nav', attack_cash: 'attack_cash_nav', hs300: 'hs300_nav' };
    const series = NAV_SERIES_OPTIONS.filter((s) => checked[s.key]).map((s, si) => {
      const raw = rows.map((r) => (r as unknown as Record<string, number | null>)[fieldOf[s.key]] ?? null);
      const first = raw.find((v) => v != null && isFinite(v) && v > 0);
      const item = {
        name: s.label, type: 'line' as const, showSymbol: false, symbol: 'none' as const,
        lineStyle: { width: s.key === 'allweather' ? 2 : 1.4, color: s.color },
        itemStyle: { color: s.color },
        data: first ? raw.map((v) => (v != null && isFinite(v) ? (v / first - 1) * 100 : null)) : raw,
      };
      if (si === 0) {
        const bands: Array<[{ xAxis: string; itemStyle: { color: string } }, { xAxis: string }]> = [];
        let run: { k: string; a: number } | null = null;
        rows.forEach((r, i) => {
          const k = chartRegimeOf(r) ?? 'normal';
          if (!run || run.k !== k) {
            if (run) bands.push([{ xAxis: dates[run.a], itemStyle: { color: (RECORDS_REGIMES[run.k as keyof typeof RECORDS_REGIMES] as { bg: string }).bg } }, { xAxis: dates[i - 1] }]);
            run = { k, a: i };
          }
        });
        if (run) bands.push([{ xAxis: dates[(run as { a: number }).a], itemStyle: { color: (RECORDS_REGIMES[(run as { k: string }).k as keyof typeof RECORDS_REGIMES] as { bg: string }).bg } }, { xAxis: dates[dates.length - 1] }]);
        const eps = episodes.map((ep) => [{
          xAxis: dates[ep.startIndex],
          itemStyle: { color: 'rgba(207,19,34,0.05)', borderColor: 'rgba(207,19,34,0.6)', borderWidth: 1, borderType: 'dashed' as const },
          label: ep.days >= 8 ? { show: true, position: 'insideTop' as const, color: '#cf1322', fontSize: 9, formatter: `${ep.partialStart ? '≥' : ''}${ep.days}日 · ${pct(ep.hs300Drawdown)}` } : { show: false },
        }, { xAxis: dates[ep.endIndex] }]);
        (item as Record<string, unknown>).markArea = { silent: true, data: [...bands, ...eps] };
      }
      return item;
    });
    return {
      animation: false,
      grid: { left: 8, right: 8, top: 14, bottom: 56 },
      xAxis: { type: 'category', data: dates, boundaryGap: false, axisLabel: { fontSize: 9, formatter: (v: string) => v.slice(2, 7) } },
      yAxis: { type: 'value', scale: true, axisLabel: { fontSize: 9, formatter: '{value}%' }, splitLine: { lineStyle: { opacity: 0.25 } } },
      tooltip: { trigger: 'axis', confine: true, textStyle: { fontSize: 11 }, valueFormatter: (v: number | null) => (v == null ? '—' : `${v.toFixed(2)}%`) },
      dataZoom: [
        { type: 'inside', xAxisIndex: 0, minValueSpan: 15 },
        { type: 'slider', brushSelect: false, realtime: true, throttle: 60, xAxisIndex: 0, height: 30, bottom: 8 },
      ],
      series,
    };
  }, [rows, checked, episodes]);

  /** 与桌面记录页同款：datazoom 读滑块区间联动指标；zr 点击把 x 像素换算成日期开弹层。 */
  const onChartReady = (chart: import('echarts').ECharts) => {
    chart.on('datazoom', () => {
      const n = rowsRef.current.length;
      if (n < 2) return;
      const dz = (chart.getOption().dataZoom as Array<{ start?: number; end?: number }>)[0];
      const s0 = dz?.start ?? 0;
      const e0 = dz?.end ?? 100;
      if (s0 <= 0.5 && e0 >= 99.5) { setZoom(null); return; }
      const s = Math.max(0, Math.round((s0 / 100) * (n - 1)));
      const e = Math.min(n - 1, Math.round((e0 / 100) * (n - 1)));
      if (e - s >= 1) setZoom({ s, e });
    });
    chart.getZr().on('click', (event: { offsetX: number; offsetY: number }) => {
      const idx = chart.convertFromPixel({ gridIndex: 0 }, [event.offsetX, event.offsetY]);
      const r = rowsRef.current[Math.round(idx?.[0] ?? -1)];
      if (r) setSheetDate(r.date);
    });
  };

  const last = rows[rows.length - 1];
  const st = (day.data as { state?: Record<string, unknown> } | undefined)?.state;
  const dayTrades = ((day.data as { trades?: Array<Record<string, number | string | null>> } | undefined)?.trades) ?? [];
  const dayPnl = ((day.data as { pnl?: Array<Record<string, number | string | null>> } | undefined)?.pnl) ?? [];

  return (
    <div>
      <div className="m-card">
        <div className="m-seg">
          {PRESETS.map((x) => (
            <button key={x.key} type="button" className={rangeKey === x.key ? 'on' : ''}
              onClick={() => { setRangeKey(x.key); setZoom(null); }}>{x.label}</button>
          ))}
          <button type="button" className={rangeKey === 'custom' ? 'on' : ''} onClick={() => setRangeKey('custom')}>起始日</button>
        </div>
        {rangeKey === 'custom' ? (
          <input type="date" className="m-date" value={customStart ?? ''}
            onChange={(e) => { setCustomStart(e.target.value); setRangeKey('custom'); setZoom(null); }} />
        ) : null}
        {rows.length ? (
          <div className="m-note" style={{ marginTop: 8 }}>
            {rows[0].date} → {last.date} · {rows.length} 个交易日
            {zoom ? ` · 缩放窗口 ${windowRows[0]?.date} → ${windowRows[windowRows.length - 1]?.date}` : ''}
          </div>
        ) : null}
      </div>

      <div className="m-card">
        <div className="m-card-title">净值曲线<span className="m-sub">拖动滑块指标联动 · 点曲线看当日</span></div>
        <div className="m-tags" style={{ marginBottom: 8 }}>
          {NAV_SERIES_OPTIONS.map((s) => (
            <button key={s.key} type="button" className={`m-schip ${checked[s.key] ? 'on' : ''}`}
              onClick={() => setChecked((c) => ({ ...c, [s.key]: !c[s.key] }))}>
              <i style={{ background: s.color }} />{s.label}
            </button>
          ))}
        </div>
        {overview.isLoading ? <div className="m-loading">记录加载中…</div> : rows.length < 2 ? <div className="m-loading">该区间暂无数据</div> : (
          <ThemedECharts option={option} onChartReady={onChartReady} style={{ height: 300 }} notMerge lazyUpdate />
        )}
        {metrics.length ? (
          <div style={{ marginTop: 8 }}>
            {metrics.map((m) => (
              <div key={m.key} className="m-kv">
                <span className="k"><i className="m-dot" style={{ background: m.color }} />{m.label}</span>
                <span className="v">
                  <span className={tone(m.cumulative)}>{spct(m.cumulative)}</span>
                  {' · 回撤 '}{pct(m.maxDrawdown)}
                  {m.sharpe != null ? ` · 夏普 ${m.sharpe.toFixed(2)}` : ''}
                  {m.calmar != null ? ` · 卡玛 ${m.calmar.toFixed(2)}` : ''}
                  {m.excess != null ? <span className={tone(m.excess)}> · 相对 {spct(m.excess)}</span> : ''}
                </span>
              </div>
            ))}
          </div>
        ) : null}
      </div>

      {segments.length ? (
        <div className="m-card">
          <div className="m-card-title">换仓区间<span className="m-sub">最近 {segments.length} 段</span></div>
          {segments.map((sg) => (
            <div key={sg.startDate} className="m-seg-row" onClick={() => setSheetDate(sg.startDate)}>
              <div className="l1">
                <b>{sg.partial ? '≥' : ''}{sg.startDate} → {sg.endDate}</b>
                <span className={`m-chip ${sg.state === 'attack' ? 'red' : sg.state === 'defense' ? 'amber' : ''}`}>{STATE_TEXT[sg.state] ?? sg.state}</span>
                <span className={`m-chip ${sg.regime === 'bear' ? 'green' : 'red'}`}>{sg.regime === 'bear' ? '熊' : '牛'}</span>
              </div>
              <div className="l2">
                <span>{sg.days} 个交易日 · {sg.reason}</span>
                <span className={sg.retTone}>{sg.retText}<i className="dd"> 峰谷 {sg.ddText}</i></span>
              </div>
            </div>
          ))}
        </div>
      ) : null}

      {sheetDate ? <div className="m-mask" onClick={() => setSheetDate(null)} /> : null}
      {sheetDate ? (
        <div className="m-sheet">
          <div className="m-sheet-head">
            <span className="m-sheet-title">
              {sheetDate}
              {st ? <span className="m-chip" style={{ marginLeft: 8 }}>{STATE_TEXT[st.state as string] ?? '—'}</span> : null}
              {st?.is_rebalance ? <span className="m-chip gold">换仓日</span> : null}
            </span>
            <button type="button" className="m-sheet-x" onClick={() => setSheetDate(null)}>×</button>
          </div>
          <div className="m-sheet-body">
            {day.isLoading ? <div className="m-loading">加载中…</div> : null}
            {st ? (
              <>
                <div className="m-note">{String(st.reason_text || st.reason || '')}</div>
                <div className="m-kv"><span className="k">净值 / 当日 / 本段</span><span className="v">{st.nav != null ? Number(st.nav).toFixed(4) : '—'} · <span className={tone(st.day_return as number)}>{spct(st.day_return as number)}</span> · <span className={tone(st.segment_return as number)}>{spct(st.segment_return as number)}</span></span></div>
              </>
            ) : null}
            {dayTrades.length ? (
              <>
                <div className="m-sheet-sec">成交（{dayTrades.length} 笔）</div>
                {dayTrades.map((t, i) => (
                  <div key={i} className="m-tr">
                    <span className={`m-tr-a ${t.action === 'buy' ? 'buy' : 'sell'}`}>{t.action === 'buy' ? '买' : '卖'}</span>
                    <span className="m-tr-m">
                      <b>{(t.name as string) || String(t.code)}</b>
                      <i>{String(t.code)} · {pct((t.prev_weight as number) ?? 0, 1)} → {pct((t.target_weight as number) ?? 0, 1)}{t.price != null ? ` · ${Number(t.price).toFixed(3)}` : ''}</i>
                    </span>
                  </div>
                ))}
              </>
            ) : null}
            {dayPnl.length ? (
              <>
                <div className="m-sheet-sec">当日贡献</div>
                {dayPnl.map((r, i) => (
                  <div key={i} className="m-kv">
                    <span className="k">{(r.name as string) || String(r.code)}</span>
                    <span className="v"><span className={tone(r.day_return as number)}>{spct(r.day_return as number)}</span> · <span className={tone(r.contribution as number)}>{pp(r.contribution as number)}</span></span>
                  </div>
                ))}
              </>
            ) : null}
            <button type="button" className="m-detf" onClick={() => navigate(MOBILE_TODAY_PATH)}>回今天 ›</button>
          </div>
        </div>
      ) : null}
    </div>
  );
}
