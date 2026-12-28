import { useEffect, useMemo, useState } from 'react';
import { Button, Card, Col, Modal, Row, Space, Spin, Tag, Typography } from 'antd';
import { LeftOutlined, RightOutlined } from '@ant-design/icons';
import { Link } from 'react-router-dom';
import { DOCS_PATH, RECORDS_PATH } from '@pentad/app/routes';
import type { RebalanceEvent } from '@pentad/api/types/allweather';
import type { TodayCalendar, TodayMacroSection, TodayStatus, TodayStrategySection } from '@pentad/api/types';
import { useCalendarMonth } from '@pentad/features/calendar/useCalendar';
import { useAllWeatherDay, useRebalanceEvents } from '@pentad/features/allweather/useAllWeather';

const { Text } = Typography;



interface LaneStep {
  no: string;
  cond: string;
  action: string;
  reasons: string[];
}

const ATTACK_STEPS: LaneStep[] = [
  { no: '①', cond: '判熊？', action: '⚡ 当天切防御（不看日历）', reasons: ['defense_enter'] },
  { no: '②', cond: '换仓日 i%6==4？', action: '🔁 换票：重选 TOP5', reasons: ['attack_rotate'] },
  { no: '③', cond: '拆分 T+1 打到持仓？', action: '⚠️ 插队强换', reasons: ['split_clean'] },
  { no: '④', cond: '以上都不是', action: '⏸ 持有不动（持仓漂移）', reasons: ['attack_hold'] },
];

const DEFENSE_STEPS: LaneStep[] = [
  {
    no: '①',
    cond: '判熊？→ 换仓日再平衡，否则持有不动',
    action: '🛡️ 守',
    reasons: ['defense_rebalance', 'defense_hold'],
  },
  { no: '②', cond: '非熊 且 偶数日？', action: '🏃 切进攻', reasons: ['defense_exit'] },
  { no: '③', cond: '非熊 但 奇数日', action: '⏸ 持有不动（等偶数日）', reasons: ['defense_hold_bull'] },
];

const CASH_STEPS: LaneStep[] = [
  { no: '①', cond: '偶数日？', action: '🏗️ 建仓（按牛熊进攻/防）', reasons: ['initial_buy'] },
  { no: '②', cond: '奇数日', action: '💤 持币等待', reasons: ['initial_hold', 'bear_cash_hold'] },
];

const STATE_LABEL: Record<string, { label: string; color: string }> = {
  attack: { label: '进攻', color: 'red' },
  defense: { label: '防御', color: 'orange' },
  cash: { label: '现金', color: 'default' },
};

const WEEK_HEADERS = ['一', '二', '三', '四', '五', '六', '日'];

function fmtPct(value: number | null | undefined): string {
  return value == null || !Number.isFinite(value) ? '—' : `${(value * 100).toFixed(1)}%`;
}

function pad2(value: number): string {
  return `${value}`.padStart(2, '0');
}

/** 月历：翻月按需拉取（/api/calendar/month + /api/allweather/rebalances）。
 * 过去画事实（金“换”可点详情），未来画资格（🔁/●），不预测宏观。 */
function MonthRhythmCalendar({
  today,
  todayRebalanced,
  todayEntry,
  selectedDate,
  onSelect,
}: {
  today: string;
  todayRebalanced: boolean;
  todayEntry: RebalanceEvent | null;
  selectedDate: string | null;
  onSelect: (entry: RebalanceEvent) => void;
}) {
  const [viewMonth, setViewMonth] = useState(today.slice(0, 7));
  const monthQuery = useCalendarMonth(viewMonth);
  const eventsQuery = useRebalanceEvents(viewMonth);
  const days = monthQuery.data?.days ?? [];
  const events = useMemo(() => {
    const list = [...(eventsQuery.data?.events ?? [])];
    if (todayEntry && !list.some((item) => item.date === todayEntry.date)) list.push(todayEntry);
    return list;
  }, [eventsQuery.data, todayEntry]);
  const byDate = useMemo(() => new Map(events.map((item) => [item.date, item])), [events]);

  const [year, mon] = viewMonth.split('-').map(Number);
  const shift = (delta: number) => {
    const d = new Date(year, mon - 1 + delta, 1);
    setViewMonth(`${d.getFullYear()}-${pad2(d.getMonth() + 1)}`);
  };
  // 弹层打开时：←/→ 在本月换仓日之间切换（按日期升序，到头停止）
  useEffect(() => {
    if (!selectedDate) return;
    const sorted = [...events].sort((a, b) => a.date.localeCompare(b.date));
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
      const t = e.target as HTMLElement | null;
      if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT' || t.isContentEditable)) return;
      const idx = sorted.findIndex((item) => item.date === selectedDate);
      if (idx < 0) return;
      const next = sorted[idx + (e.key === 'ArrowRight' ? 1 : -1)];
      if (next) onSelect(next);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [selectedDate, events, onSelect]);

  const leading = days.length ? (new Date(`${viewMonth}-01T00:00:00`).getDay() + 6) % 7 : 0;
  const cells: Array<{ date: string | null; day: number }> = [];
  for (let i = 0; i < leading; i += 1) cells.push({ date: null, day: 0 });
  days.forEach((day, index) => cells.push({ date: day.date, day: index + 1 }));

  return (
    <div>
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          marginBottom: 6,
        }}
      >
        <Button size="small" type="text" icon={<LeftOutlined />} onClick={() => shift(-1)} />
        <Space size={6}>
          <Text strong style={{ fontSize: 13 }}>
            {year} 年 {mon} 月
          </Text>
          {monthQuery.isFetching ? <Spin size="small" /> : null}
        </Space>
        <Button size="small" type="text" icon={<RightOutlined />} onClick={() => shift(1)} />
      </div>
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(7, 1fr)', gap: 3 }}>
        {WEEK_HEADERS.map((w) => (
          <div
            key={w}
            style={{
              textAlign: 'center',
              fontSize: 10.5,
              color: 'var(--pentad-muted, #8c8c8c)',
              paddingBottom: 2,
            }}
          >
            {w}
          </div>
        ))}
        {cells.map((cell, index) => {
          if (!cell.date) return <div key={`blank-${index}`} />;
          const day = days.find((item) => item.date === cell.date);
          const isTrading = Boolean(day?.trading_day);
          const isToday = cell.date === today;
          const isPast = cell.date < today;
          const entry = byDate.get(cell.date);
          const rebMark = isToday ? todayRebalanced || entry != null : entry != null;
          const clickable = entry != null;
          const tipParts = isPast
            ? [cell.date, entry ? `实际换仓：${entry.reason_text}（点击查看）` : '未换仓']
            : [
                cell.date,
                day?.is_rebalance ? '轮动日资格（同状态换票）' : '',
                day?.is_entry ? '偶数日资格（跨状态闸门）' : '',
                isToday ? '今天（动作见流水线）' : '',
              ].filter(Boolean);
          return (
            <div
              key={cell.date}
              title={isTrading || entry ? tipParts.join(' · ') : `${cell.date} 非交易日`}
              onClick={clickable ? () => onSelect(entry) : undefined}
              style={{
                position: 'relative',
                textAlign: 'center',
                padding: '3px 0 2px',
                borderRadius: 6,
                minHeight: 34,
                cursor: clickable ? 'pointer' : 'default',
                border: isToday
                  ? '1.5px solid var(--pentad-blue, #1677ff)'
                  : clickable
                    ? '1px solid rgba(212,136,6,0.55)'
                    : '1px solid transparent',
                background: rebMark
                  ? 'rgba(250,173,20,0.16)'
                  : !isPast && day?.is_rebalance
                    ? 'rgba(207,19,34,0.08)'
                    : 'transparent',
                opacity: isTrading || entry ? 1 : 0.35,
              }}
            >
              <div style={{ fontSize: 11.5, lineHeight: '15px' }}>{cell.day}</div>
              <div style={{ fontSize: 9.5, height: 13, lineHeight: '13px' }}>
                {rebMark ? (
                  <span style={{ color: '#d48806', fontWeight: 700, fontSize: 9 }}>换</span>
                ) : isPast ? null : (
                  <>
                    {day?.is_rebalance ? <span>🔁</span> : null}
                    {day?.is_entry ? <span style={{ color: '#13c2c2' }}>●</span> : null}
                  </>
                )}
              </div>
            </div>
          );
        })}
      </div>
      <Text type="secondary" style={{ fontSize: 10.5, display: 'block', marginTop: 6 }}>
        过去只画事实：<span style={{ color: '#d48806', fontWeight: 700 }}>换</span>
        =实际换仓日（点击查看标的与原因，可翻到 2015 年）；未来只画资格：🔁 轮动日、
        <span style={{ color: '#13c2c2' }}>●</span> 偶数日。突发转熊/转牛或拆分插队会产生网格外换仓。
      </Text>
    </div>
  );
}

/** 换仓详情弹窗：牛熊、状态转移、原因与进出标的。 */
function RebalanceDetail({ entry, onClose }: { entry: RebalanceEvent | null; onClose: () => void }) {
  const day = useAllWeatherDay(entry?.date ?? null);
  const positions = (day.data?.positions ?? []) as Array<{ code: string; name?: string | null; weight: number }>;
  const st = day.data?.state as
    | { cash_weight?: number | null; closed_segment_return?: number | null; nav?: number | null }
    | undefined;
  return (
    <Modal
      open={entry != null}
      footer={null}
      onCancel={onClose}
      width={520}
      title={
        entry ? (
          <Space wrap size={6}>
            <span>{entry.date}</span>
            <Tag color={entry.regime === 'bear' ? 'green' : 'red'} style={{ marginInlineEnd: 0 }}>
              {entry.regime === 'bear' ? '熊市' : '牛市'}
            </Tag>
            {entry.state_before && entry.state && entry.state_before !== entry.state ? (
              <Tag color="gold" style={{ marginInlineEnd: 0 }}>
                {STATE_LABEL[entry.state_before]?.label ?? entry.state_before}→
                {STATE_LABEL[entry.state]?.label ?? entry.state}
              </Tag>
            ) : null}
            <span>{entry.reason_text}</span>
          </Space>
        ) : (
          ''
        )
      }
    >
      {entry ? (
        <Space direction="vertical" size={10} style={{ width: '100%' }}>
          <div>
            <Text strong style={{ fontSize: 12.5 }}>
              新进标的
            </Text>
            <div style={{ marginTop: 4 }}>
              {entry.added.length ? (
                entry.added.map((item) => (
                  <Tag key={item.code} color="red" style={{ marginBottom: 4 }}>
                    + {item.name ?? item.code} {item.code}
                  </Tag>
                ))
              ) : (
                <Text type="secondary" style={{ fontSize: 12 }}>
                  无（本次仅调权重或清仓）
                </Text>
              )}
            </div>
          </div>
          <div>
            <Text strong style={{ fontSize: 12.5 }}>
              清仓标的
            </Text>
            <div style={{ marginTop: 4 }}>
              {entry.removed.length ? (
                entry.removed.map((item) => (
                  <Tag key={item.code} color="green" style={{ marginBottom: 4 }}>
                    - {item.name ?? item.code} {item.code}
                  </Tag>
                ))
              ) : (
                <Text type="secondary" style={{ fontSize: 12 }}>
                  无
                </Text>
              )}
            </div>
          </div>
          <div>
            <Text strong style={{ fontSize: 12.5 }}>
              换仓后持仓
            </Text>
            <div style={{ marginTop: 4 }}>
              {day.isLoading ? (
                <Text type="secondary" style={{ fontSize: 12 }}>加载当日持仓…</Text>
              ) : positions.length ? (
                positions.map((pos) => (
                  <Tag key={pos.code} style={{ marginBottom: 4 }}>
                    {pos.name ?? pos.code} {pos.code}{' '}
                    <Text strong style={{ color: '#1677ff' }}>
                      {(pos.weight * 100).toFixed(1)}%
                    </Text>
                  </Tag>
                ))
              ) : (
                <Text type="secondary" style={{ fontSize: 12 }}>—</Text>
              )}
              {st && (st.cash_weight ?? 0) > 0.0001 ? (
                <Tag style={{ marginBottom: 4 }}>现金 {(st.cash_weight! * 100).toFixed(1)}%</Tag>
              ) : null}
            </div>
            {st?.closed_segment_return != null ? (
              <Text type="secondary" style={{ fontSize: 12, display: 'block', marginTop: 4 }}>
                该段收益{' '}
                <Text style={{ color: st.closed_segment_return >= 0 ? '#cf1322' : '#389e0d' }}>
                  {`${st.closed_segment_return > 0 ? '+' : ''}${(st.closed_segment_return * 100).toFixed(2)}%`}
                </Text>
                {' '}· 期末净值 {st.nav != null ? Number(st.nav).toFixed(4) : '—'}
              </Text>
            ) : null}
          </div>
          <Text type="secondary" style={{ fontSize: 11.5 }}>
            仅展示最近 5 次换仓的完整明细；更早记录请到
            <Link to={RECORDS_PATH}> 记录页 </Link>
            按换仓区间查看。
          </Text>
        </Space>
      ) : null}
    </Modal>
  );
}

/** 今日决策流水线卡：左侧走当前状态的决策步骤，右侧月历（换仓日可点详情），底部今日观察项。 */
export default function DecisionPipelineCard({
  strategy,
  macro,
  calendar,
  status,
}: {
  strategy?: TodayStrategySection;
  macro?: TodayMacroSection;
  calendar?: TodayCalendar;
  status?: TodayStatus;
  loading?: boolean;
  error?: unknown;
}) {
  const src = strategy?.data;
  const [selected, setSelected] = useState<RebalanceEvent | null>(null);
  if (!src) return null;
  const state = src.state_before ?? src.state ?? 'cash';
  const regime = src.regime ?? null;
  const reason = src.reason ?? null;
  const macroData = macro?.data;
  // 危险象限：盘中优先用 preview 透传，正式/旧快照回退宏观 section 字段
  const risk = src.macro_risk_condition ?? macroData?.risk_condition ?? null;
  const up10 = macroData?.up_ratio_ma10 ?? null;
  const line = state === 'defense' ? 30 : 35;
  const isDue = Boolean(calendar?.is_rebalance_day);
  const isEntry = Boolean(calendar?.is_entry_day);

  const steps = state === 'attack' ? ATTACK_STEPS : state === 'defense' ? DEFENSE_STEPS : CASH_STEPS;
  const firedIndex = steps.findIndex((step) => reason && step.reasons.includes(reason));

  let translateTag: { text: string; color: string } | null = null;
  if (regime === 'bear') translateTag = { text: '判熊', color: 'green' };
  else if (risk === true) translateTag = { text: '恐慌出清', color: 'default' };
  else if (risk === false) translateTag = { text: '安全区', color: 'red' };

  const dueNote = isDue
    ? '今天 ✓'
    : calendar?.trading_days_to_rebalance != null
      ? `下次还有 ${calendar.trading_days_to_rebalance} 个交易日`
      : calendar?.next_rebalance_date
        ? `下次 ${calendar.next_rebalance_date}`
        : '—';
  const entryNote = isEntry
    ? '今天 ✓'
    : calendar?.next_entry_date
      ? `下次 ${calendar.next_entry_date}`
      : '非偶数日';

  return (
    <Card
      size="small"
      title={
        <Space wrap size={6}>
          <span>今日决策流水线</span>
          <Tag color={STATE_LABEL[state]?.color} style={{ marginInlineEnd: 0 }}>
            持仓：{STATE_LABEL[state]?.label ?? state}
          </Tag>
          {translateTag ? (
            <Tag color={translateTag.color} style={{ marginInlineEnd: 0 }}>
              {translateTag.text}
            </Tag>
          ) : null}
          {state !== 'cash' ? (
            <Tag style={{ marginInlineEnd: 0 }}>换仓日 {dueNote}</Tag>
          ) : null}
          {state !== 'attack' ? (
            <Tag style={{ marginInlineEnd: 0 }}>偶数日 {entryNote}</Tag>
          ) : null}
        </Space>
      }
    >
      <Space direction="vertical" size={10} style={{ width: '100%' }}>
        <Text type="secondary" style={{ fontSize: 12.5 }}>
          判熊 = 危险象限{risk == null ? '' : risk ? ' ✓' : ' ✗'} 且 up10 &gt; 本侧线；
          up10 <Text strong>{fmtPct(up10)}</Text> vs {state === 'defense' ? '防御' : '进攻'}线{' '}
          <Text strong>{line}%</Text>
          {up10 == null && risk === true ? (
            <Text type="warning">（up10 缺失 → 按判熊处理，引擎口径）</Text>
          ) : null}
          {up10 != null && risk === true && (
            <Text type="secondary">
              {' '}
              （另一侧线 {line === 30 ? '35' : '30'}% 会判
              {up10 * 100 > (line === 30 ? 35 : 30) ? '熊' : '非熊'}——滞回灰区即两侧不同判）
            </Text>
          )}
        </Text>
        <Row gutter={[12, 12]}>
          <Col xs={24} md={13}>
            <Space direction="vertical" size={6} style={{ width: '100%' }}>
              {steps.map((step, index) => {
                const fired = index === firedIndex;
                const passed = firedIndex >= 0 && index < firedIndex;
                return (
                  <div
                    key={step.no}
                    style={{
                      display: 'flex',
                      gap: 8,
                      alignItems: 'baseline',
                      padding: '6px 8px',
                      borderRadius: 8,
                      border: fired ? '1px solid var(--pentad-up)' : '1px solid transparent',
                      background: fired ? 'rgba(207,19,34,0.07)' : 'transparent',
                      opacity: !fired && firedIndex >= 0 ? 0.55 : 1,
                    }}
                  >
                    <Text style={{ fontWeight: 700, minWidth: 16 }}>{step.no}</Text>
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <Text type="secondary" style={{ fontSize: 12 }}>
                        {step.cond}
                      </Text>
                      <div>
                        <Text
                          strong
                          style={{ fontSize: 12.5, color: fired ? 'var(--pentad-up)' : undefined }}
                        >
                          {step.action}
                        </Text>
                      </div>
                    </div>
                    <span style={{ whiteSpace: 'nowrap' }}>
                      {fired ? (
                        <Tag color="red" style={{ marginInlineEnd: 0 }}>
                          命中
                        </Tag>
                      ) : passed ? (
                        <Text type="secondary" style={{ fontSize: 11 }}>
                          未命中
                        </Text>
                      ) : (
                        <Text type="secondary" style={{ fontSize: 11 }}>
                          未走到
                        </Text>
                      )}
                    </span>
                  </div>
                );
              })}
            </Space>
          </Col>
          <Col xs={24} md={11}>
            {status ? (
              <MonthRhythmCalendar
                selectedDate={selected?.date ?? null}
                today={status.today}
                todayRebalanced={Boolean(src.is_rebalance)}
                todayEntry={
                  src.is_rebalance && status.data_date
                    ? {
                        date: status.data_date,
                        reason: reason ?? '',
                        reason_text: src.reason_text ?? reason ?? '',
                        regime,
                        state_before: src.state_before ?? null,
                        state: src.state ?? null,
                        added: [],
                        removed: [],
                      }
                    : null
                }
                onSelect={setSelected}
              />
            ) : null}
          </Col>
        </Row>
        <Space wrap size={6}>
          {strategy?.flips && strategy.flips.state_flips > 0 ? (
            <Tag
              color="orange"
              style={{ marginInlineEnd: 0 }}
              title={`盘中 ${strategy.flips.samples} 份快照：牛熊翻转 ${strategy.flips.regime_flips} 次、动作翻转 ${strategy.flips.state_flips} 次${
                strategy.flips.last_flip_at ? `，最近一次 ${strategy.flips.last_flip_at}` : ''
              }。跳变越多说明读数越贴近阈值线，收盘结算才是定论。`}
            >
              ⚡ 今日判定已跳变 {strategy.flips.state_flips} 次
            </Tag>
          ) : null}
          {src.split_trigger === true ? (
            (src.split_hit_codes ?? []).length > 0 ? (
              <Tag color="orange" style={{ marginInlineEnd: 0 }}>
                ⚠️ 拆分 T+1 命中持仓：{(src.split_hit_codes ?? []).join('、')}
              </Tag>
            ) : (
              <Tag style={{ marginInlineEnd: 0 }}>拆分 T+1 有事件但未命中持仓</Tag>
            )
          ) : null}
        </Space>
        <Text type="secondary" style={{ fontSize: 12 }}>
          今日动作：
          <Text strong style={{ fontSize: 12 }}>
            {src.reason_text ?? reason ?? '—'}
          </Text>
          {src.is_rebalance ? (
            <Tag color="gold" style={{ marginInlineStart: 6, marginInlineEnd: 0 }}>
              换仓
            </Tag>
          ) : (
            <Tag style={{ marginInlineStart: 6, marginInlineEnd: 0 }}>不动</Tag>
          )}
          {status?.mode === 'intraday' ? '（盘中模拟，以收盘结算为准）' : ''}
          {'　'}
          <Link to={`${DOCS_PATH}/decision-pipeline`} style={{ fontSize: 12 }}>
            流水线规则说明 →
          </Link>
        </Text>
      </Space>
      <RebalanceDetail entry={selected} onClose={() => setSelected(null)} />
    </Card>
  );
}
