import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { etfDetailPath } from '@pentad/app/routes';
import type { TodayRankingRow, TodayRankingPayload, TodaySnapshot } from '@pentad/api/types/today';
import { useTodayContext, useTodayOverview } from '@pentad/features/today/useToday';
import { buildFactorRows } from './factorFmt';

const SOURCE_LABEL: Record<string, string> = {
  settled: '结算快照', intraday: '盘中快照', carried: '沿用上一日', mixed: '盘中+正式混合', missing: '缺失',
};
const DEF_STATUS: Record<string, { text: string; cls: string }> = {
  selected: { text: '入选', cls: 'green' },
  corr: { text: '相关跳过', cls: 'amber' },
  ma60_below: { text: 'MA60水下', cls: 'blue' },
  top3_full: { text: '满额', cls: '' },
  candidate: { text: '候选', cls: '' },
};

function spct(v: number | null | undefined, d = 2): string {
  return v == null || !isFinite(v) ? '—' : `${v > 0 ? '+' : ''}${(v * 100).toFixed(d)}%`;
}
function tone(v: number | null | undefined): 'up' | 'down' | '' {
  if (v == null || v === 0) return '';
  return v > 0 ? 'up' : 'down';
}
function defenseNote(x: TodayRankingRow): string {
  if (x.status_kind === 'corr' && x.corr_with) {
    return `与已选 ${x.corr_with} 的 120 日最大正相关 ${(x.corr_max ?? 0).toFixed(2)}，上限 0.80，按相关性去重跳过`;
  }
  if (x.status_kind === 'ma60_below') return '收盘价低于自身 MA60，选 top3 时跳过；不影响防御分排名';
  if (x.status_kind === 'top3_full') return 'top3 已满，本行为通过硬底线的备选';
  return '';
}

interface RankItem {
  code: string; name: string; theme: string; rank: number;
  scoreText: string; pctText: string; pctTone: string;
  segText: string; segTone: string; move: string; moveCls: string;
  selected: boolean; held: boolean;
  statusText: string; statusCls: string; statusNote: string;
  stage: string; reasonText: string; corrText: string; amountText: string;
  factors: ReturnType<typeof buildFactorRows>;
}

export default function MobileRankings() {
  const ctx = useTodayContext();
  const overview = useTodayOverview();
  const navigate = useNavigate();
  const [side, setSide] = useState<'attack' | 'defense'>('attack');
  const [kw, setKw] = useState('');
  const [shown, setShown] = useState(30);
  const [expanded, setExpanded] = useState('');

  const { lists, meta, notice, splitBanner, neutralNote, segLabel } = useMemo(() => {
    const r = ctx.data?.rankings;
    const seg = ctx.data?.segment;
    const byCode: Record<string, { return?: number | null }> = seg?.by_code ?? {};
    const label = seg?.mode === 'closed' ? '上段' : '本段';
    const build = (payload: TodaySnapshot<TodayRankingPayload> | null | undefined, rankKey: 'attack_rank' | 'rank'): RankItem[] => {
      const rows = payload?.payload?.rows ?? [];
      const prevAvail = !!payload?.payload?.prev_rank_available;
      return rows.map((x: TodayRankingRow, i: number) => {
        const rank = (x[rankKey] as number | null | undefined) ?? i + 1;
        const s = byCode[x.code];
        let move = '';
        let moveCls = '';
        if (x.prev_rank == null && prevAvail) { move = '昨未入池'; moveCls = 'cyan'; }
        else if (x.prev_rank != null) {
          const mv = x.prev_rank - rank;
          if (mv > 0) { move = `↑${mv}`; moveCls = 'up'; }
          else if (mv < 0) { move = `↓${-mv}`; moveCls = 'down'; }
          else move = '—';
        }
        const st = x.status_kind ? DEF_STATUS[x.status_kind] : null;
        return {
          code: x.code, name: x.name || x.code, theme: x.theme || '', rank,
          scoreText: x.score != null ? x.score.toFixed(3) : '—',
          pctText: spct(x.last_pct), pctTone: tone(x.last_pct),
          segText: s ? spct(s.return) : '—', segTone: s ? tone(s.return) : '',
          move, moveCls,
          selected: !!x.selected, held: !!x.held,
          statusText: st?.text ?? '', statusCls: st?.cls ?? '', statusNote: defenseNote(x),
          stage: x.stage ?? '', reasonText: x.reason_text ?? '',
          corrText: x.corr_max != null && x.corr_with ? `与 ${x.corr_with} 的120日最大正相关 ${x.corr_max.toFixed(2)}（上限 0.80）` : '',
          amountText: x.amount_yi != null ? `日均成交额 ${x.amount_yi.toFixed(2)} 亿` : '',
          factors: buildFactorRows(x.core_factors),
        };
      });
    };
    const attack = build(r?.attack, 'attack_rank');
    const defense = build(r?.defense, 'rank');
    let banner: { cls: string; text: string; marketText: string } | null = null;
    if (attack.length) {
      const hasKey = (x: RankItem, keys: string[]) => x.factors.some((f) => keys.includes(f.key));
      const market = attack[0].factors.find((f) => f.key === 'market_split_breadth_20d');
      const penalized = attack.filter((x) => hasKey(x, ['industry_split_penalty', 'board_split_penalty']));
      const bearCleared = attack.filter((x) => hasKey(x, ['split_bear_cleared']));
      const parts: string[] = [];
      if (bearCleared.length) parts.push(`熊市清空 ${bearCleared.length} 只`);
      if (penalized.length) parts.push(`拆分降权 ${penalized.length} 只`);
      banner = {
        cls: bearCleared.length ? 'red' : penalized.length ? 'amber' : 'gray',
        text: parts.length ? parts.join(' · ') : '今日无生效拆分降权',
        marketText: market?.note ?? '',
      };
    }
    const ap = r?.attack?.payload;
    const neutral = ap?.scored != null && ap.scored < 20 ? `候选池 ${ap.scored} 只 < 20，六因子中性，排名无区分度` : '';
    const cal = overview.data?.calendar;
    const note = !cal ? '' : cal.is_rebalance_day
      ? `${cal.is_entry_day ? '今日为允许建仓/转攻的偶数日；' : ''}今日为轮动日（每 6 个交易日轮动）：「入选」即本次轮动目标名单，收盘结算后生效`
      : `今日非轮动日，网格不换仓${cal.next_rebalance_date ? `；下次调仓 ${cal.next_rebalance_date}${cal.trading_days_to_rebalance != null ? `（还剩 ${cal.trading_days_to_rebalance} 个交易日）` : ''}` : ''}。「入选」是按今日排名的预备名单，仅作观察`;
    return {
      lists: { attack, defense },
      meta: {
        sourceLabel: SOURCE_LABEL[r?.source ?? ''] ?? r?.source ?? '—',
        tradeDate: ap?.trade_date ?? r?.official_date ?? '',
        scored: ap?.scored,
      },
      notice: note, splitBanner: banner, neutralNote: neutral, segLabel: label,
    };
  }, [ctx.data, overview.data]);

  const filtered = useMemo(() => {
    const all = lists[side];
    const k = kw.trim().toLowerCase();
    if (!k) return all;
    return all.filter((x) => x.code.includes(k) || x.name.toLowerCase().includes(k) || x.theme.toLowerCase().includes(k));
  }, [lists, side, kw]);

  const heldChips = useMemo(() => {
    const seen = new Set<string>();
    const out: RankItem[] = [];
    [...lists.attack, ...lists.defense].forEach((x) => {
      if (x.held && !seen.has(x.code)) { seen.add(x.code); out.push(x); }
    });
    return out;
  }, [lists]);

  if (ctx.isLoading) return <div className="m-loading">排名加载中…</div>;
  if (ctx.isError || !lists.attack.length) return <div className="m-loading">排名数据不可用（快照缺失或后端不可达）</div>;

  const visible = filtered.slice(0, shown);

  return (
    <div>
      <div className="m-card">
        <div className="m-seg">
          <button type="button" className={side === 'attack' ? 'on' : ''} onClick={() => { setSide('attack'); setShown(30); setExpanded(''); }}>进攻排名</button>
          <button type="button" className={side === 'defense' ? 'on' : ''} onClick={() => { setSide('defense'); setShown(30); setExpanded(''); }}>防御排名</button>
        </div>
        <div style={{ marginTop: 10 }}>
          <span className="m-chip">{meta.sourceLabel}</span>
          <span className="m-chip">数据日 {meta.tradeDate || '—'}</span>
          {meta.scored != null ? <span className="m-chip">评分池 {meta.scored}</span> : null}
        </div>
      </div>

      {notice ? <div className="m-card m-rk-notice">{notice}</div> : null}

      {side === 'attack' && splitBanner ? (
        <div className={`m-card m-rk-split ${splitBanner.cls}`}>
          <div style={{ fontWeight: 700 }}>🧩 {splitBanner.text}</div>
          {splitBanner.marketText ? <div className="m-note" style={{ marginTop: 4 }}>{splitBanner.marketText}</div> : null}
        </div>
      ) : null}
      {neutralNote ? <div className="m-card m-note">{neutralNote}</div> : null}

      <div className="m-card">
        <input
          className="m-search"
          placeholder="代码 / 名称 / 主题，如 半导体"
          value={kw}
          onChange={(e) => { setKw(e.target.value); setShown(30); setExpanded(''); }}
        />
        {heldChips.length ? (
          <div className="m-hchips">
            {heldChips.map((x) => (
              <button key={x.code} type="button" className="m-hchip" onClick={() => setKw(x.code)}>
                {x.name} #{x.rank}
              </button>
            ))}
          </div>
        ) : null}
        <div className="m-note" style={{ margin: '8px 0 2px' }}>
          {kw ? `已按"${kw}"筛选 · ` : ''}共 {filtered.length} 只 · 列：分 / 当日 / {segLabel}涨跌
        </div>

        {visible.map((x) => (
          <div key={x.code} className="m-rk-row-wrap">
            <div className={`m-rk-row ${x.held ? 'held' : ''}`} onClick={() => setExpanded(expanded === x.code ? '' : x.code)}>
              <div className="m-rk-left">
                <span className={`m-rk-num ${x.rank <= 5 ? 'top' : ''}`}>{x.rank}</span>
                <span className={`m-rk-move ${x.moveCls}`}>{x.move}</span>
              </div>
              <div className="m-rk-name">
                <span className="nm">
                  {x.name}
                  {x.selected ? <span className="m-rk-tag sel">入选</span> : null}
                  {x.statusText ? <span className={`m-rk-tag ${x.statusCls}`}>{x.statusText}</span> : null}
                </span>
                <span className="cd">{x.code}</span>
              </div>
              <span className="m-rk-col">{x.scoreText}</span>
              <span className={`m-rk-col ${x.pctTone}`}>{x.pctText}</span>
              <span className={`m-rk-col ${x.segTone}`}>{x.segText}</span>
            </div>
            {expanded === x.code ? (
              <div className="m-rk-detail">
                {x.statusNote ? <div className="m-dstatus">{x.statusNote}</div> : null}
                {x.corrText ? <div className="m-dstatus">{x.corrText}</div> : null}
                {x.amountText ? <div className="m-dstatus">{x.amountText}</div> : null}
                {side === 'attack' && x.stage ? <div className="m-dstatus">阶段：{x.stage}{x.reasonText ? ` · ${x.reasonText}` : ''}</div> : null}
                <div className="m-ftable">
                  <div className="m-frow head">
                    <span className="fn">因子</span><span>原始值</span><span>z</span><span>权重</span><span>贡献</span>
                  </div>
                  {x.factors.map((f) => (
                    <div key={f.key} className="m-frow">
                      <span className={`fn ${f.isPenalty ? 'penalty' : ''}`}>{f.label}</span>
                      <span>{f.valText}</span>
                      <span className={f.zTone}>{f.zText || '—'}</span>
                      <span>{f.wText || '—'}</span>
                      <span className={f.cTone}>{f.cText || '—'}</span>
                    </div>
                  ))}
                </div>
                {x.factors.filter((f) => f.note && f.key !== 'market_split_breadth_20d').map((f) => (
                  <div key={`n-${f.key}`} className="m-fnote">{f.label}：{f.note}</div>
                ))}
                <button
                  type="button"
                  className="m-detf"
                  onClick={(e) => { e.stopPropagation(); navigate(`${etfDetailPath(x.code)}?name=${encodeURIComponent(x.name)}`); }}
                >
                  查看 K 线详情 ›
                </button>
              </div>
            ) : null}
          </div>
        ))}
        {shown < filtered.length ? (
          <button type="button" className="m-more" onClick={() => setShown((s) => s + 60)}>
            加载更多（{shown}/{filtered.length}）
          </button>
        ) : null}
      </div>
    </div>
  );
}
