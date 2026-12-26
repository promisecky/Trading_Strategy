import { LeftOutlined, RightOutlined } from '@ant-design/icons';
import {
  Alert,
  App as AntdApp,
  Button,
  Card,
  Col,
  DatePicker,
  Row,
  Segmented,
  Space,
  Statistic,
  Tooltip,
  Typography,
  theme,
} from 'antd';
import dayjs from 'dayjs';
import type { CSSProperties } from 'react';
import { useMemo } from 'react';
import { useSearchParams } from 'react-router-dom';
import type { CalendarMonthDay } from '@pentad/api/types';
import { useCalendarMeta, useCalendarMonth, useCalendarYear } from '@pentad/features/calendar/useCalendar';
import { refreshCalendar } from '@pentad/features/ops/api';
import { useOpsStatus, useRunOpsTask } from '@pentad/features/ops/useOps';

const WEEKDAYS = ['一', '二', '三', '四', '五', '六', '日'];

function dayTip(day: CalendarMonthDay) {
  if (!day.trading_day) return `${day.date} · 休市`;
  return `${day.date} · ${day.future ? '未来交易日' : '交易日'}`;
}

/** 年视图里的迷你月历：标出交易日/休市，点月份标题进月视图。 */
function MonthMini({ days }: { days: CalendarMonthDay[] }) {
  const { token } = theme.useToken();
  const leading = days.length ? (dayjs(days[0].date).day() + 6) % 7 : 0;
  return (
    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(7, minmax(0, 1fr))', gap: 2 }}>
      {WEEKDAYS.map((label) => (
        <span key={label} style={{ textAlign: 'center', fontSize: 9, color: token.colorTextSecondary }}>
          {label}
        </span>
      ))}
      {Array.from({ length: leading }).map((_, index) => (
        <span key={`blank-${index}`} />
      ))}
      {days.map((day) => (
        <Tooltip key={day.date} title={dayTip(day)}>
          <div
            style={{
              height: 24,
              borderRadius: 4,
              border: `1px solid ${day.trading_day ? token.colorPrimaryBorder : 'transparent'}`,
              background: day.trading_day ? token.colorPrimaryBg : token.colorFillQuaternary,
              color: day.trading_day ? token.colorText : token.colorTextDisabled,
              opacity: day.future ? 0.5 : 1,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              fontSize: 10,
            }}
          >
            {dayjs(day.date).date()}
          </div>
        </Tooltip>
      ))}
    </div>
  );
}

/** 数据字典 · 交易日历：月/年视图，只展示交易日与休市日。 */
export default function CalendarData() {
  const { token } = theme.useToken();
  const { message } = AntdApp.useApp();
  const { data: ops } = useOpsStatus();
  const runCalendar = useRunOpsTask<void>(() => refreshCalendar());
  const busy = Boolean(ops?.tasks.active) || runCalendar.isPending;
  const [params, setParams] = useSearchParams();
  const view = params.get('view') === 'year' ? 'year' : 'month';
  const monthParam = params.get('month');
  const month = monthParam && /^\d{4}-\d{2}$/.test(monthParam) ? monthParam : dayjs().format('YYYY-MM');
  const yearParam = params.get('year');
  const year = yearParam && /^\d{4}$/.test(yearParam) ? yearParam : month.slice(0, 4);

  const setParamsPatch = (patch: Record<string, string | null>) => {
    const next = new URLSearchParams(params);
    for (const [key, value] of Object.entries(patch)) {
      if (value == null || value === '') next.delete(key);
      else next.set(key, value);
    }
    setParams(next);
  };
  const openMonth = (value: string) => setParamsPatch({ view: null, month: value, year: null });
  const switchView = (nextView: string) => {
    if (nextView === 'year') setParamsPatch({ view: 'year', year: month.slice(0, 4) });
    else setParamsPatch({ view: null, month });
  };

  const meta = useCalendarMeta();
  const monthData = useCalendarMonth(month, view === 'month');
  const yearData = useCalendarYear(year, view === 'year');
  const leading = useMemo(() => (dayjs(`${month}-01`).day() + 6) % 7, [month]);
  const summary = view === 'month' ? monthData.data?.summary : yearData.data?.summary;

  const cellStyle = (day: CalendarMonthDay): CSSProperties => {
    const today = day.date === (view === 'month' ? monthData.data?.today : yearData.data?.today);
    return {
      minHeight: 64,
      padding: '6px 7px',
      borderRadius: 8,
      border: `1px solid ${
        today ? token.colorPrimary : day.trading_day ? token.colorPrimaryBorder : token.colorBorderSecondary
      }`,
      background: day.trading_day ? token.colorPrimaryBg : token.colorFillQuaternary,
      opacity: day.future ? 0.55 : 1,
      display: 'flex',
      flexDirection: 'column',
      gap: 4,
    };
  };

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <Card
        title="交易日历 · 时间轴"
        extra={
          <Space wrap size={8}>
            <Typography.Text type="secondary">独立基础数据</Typography.Text>
            <Button
              size="small"
              loading={runCalendar.isPending}
              disabled={busy}
              onClick={() =>
                runCalendar.mutate(undefined, {
                  onSuccess: (res) =>
                    message.success(`日历刷新任务已提交：${res.task_id}，完成后刷新页面查看。`),
                  onError: (error) => message.error(`日历刷新提交失败：${String(error)}`),
                })
              }
            >
              刷新交易日历
            </Button>
          </Space>
        }
      >
        <Row gutter={[16, 16]}>
          <Col xs={12} md={6}>
            <Statistic
              title="日历范围"
              value={`${meta.data?.first ?? '—'} ~ ${meta.data?.last ?? '—'}`}
              valueStyle={{ fontSize: 15 }}
            />
          </Col>
          <Col xs={12} md={6}>
            <Statistic title="交易日总数" value={meta.data?.days ?? 0} />
          </Col>
          <Col xs={12} md={6}>
            <Statistic title="最新交易日" value={meta.data?.latest_trading_day ?? '—'} />
          </Col>
          <Col xs={12} md={6}>
            <Statistic title="今天" value={meta.data?.today ?? '—'} />
          </Col>
        </Row>
        <Typography.Text type="secondary" style={{ display: 'block', marginTop: 10, fontSize: 12 }}>
          交易日历是独立基础表：只刷新 trade_calendar，不参与今日盘后链和冷库重建。
        </Typography.Text>
      </Card>

      <Card>
        <Space wrap style={{ marginBottom: 12 }}>
          <Segmented
            value={view}
            options={[
              { label: '月', value: 'month' },
              { label: '年', value: 'year' },
            ]}
            onChange={(value) => switchView(String(value))}
          />
          {view === 'month' ? (
            <>
              <Button icon={<LeftOutlined />} onClick={() => openMonth(dayjs(`${month}-01`).subtract(1, 'month').format('YYYY-MM'))} />
              <DatePicker
                picker="month"
                allowClear={false}
                value={dayjs(`${month}-01`)}
                onChange={(value) => value && openMonth(value.format('YYYY-MM'))}
              />
              <Button icon={<RightOutlined />} onClick={() => openMonth(dayjs(`${month}-01`).add(1, 'month').format('YYYY-MM'))} />
              <Button onClick={() => openMonth(dayjs().format('YYYY-MM'))}>本月</Button>
            </>
          ) : (
            <>
              <Button
                icon={<LeftOutlined />}
                onClick={() => setParamsPatch({ view: 'year', year: String(Number(year) - 1) })}
              />
              <DatePicker
                picker="year"
                allowClear={false}
                value={dayjs(`${year}-01-01`)}
                onChange={(value) => value && setParamsPatch({ view: 'year', year: value.format('YYYY') })}
              />
              <Button
                icon={<RightOutlined />}
                onClick={() => setParamsPatch({ view: 'year', year: String(Number(year) + 1) })}
              />
              <Button onClick={() => setParamsPatch({ view: 'year', year: dayjs().format('YYYY') })}>今年</Button>
            </>
          )}
          <Typography.Text type="secondary">
            {view === 'month' ? '本月' : '本年'}交易日 {summary?.trading_days ?? 0}
          </Typography.Text>
        </Space>

        {view === 'month' && monthData.error && (
          <Alert type="error" showIcon message={`交易日历加载失败：${String(monthData.error)}`} style={{ marginBottom: 12 }} />
        )}
        {view === 'year' && yearData.error && (
          <Alert type="error" showIcon message={`交易日历加载失败：${String(yearData.error)}`} style={{ marginBottom: 12 }} />
        )}

        {view === 'month' ? (
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(7, minmax(0, 1fr))', gap: 6 }}>
            {WEEKDAYS.map((label) => (
              <Typography.Text key={label} type="secondary" style={{ textAlign: 'center', fontSize: 12 }}>
                {label}
              </Typography.Text>
            ))}
            {Array.from({ length: leading }).map((_, index) => (
              <div key={`blank-${index}`} />
            ))}
            {(monthData.data?.days ?? []).map((day) => (
              <Tooltip key={day.date} title={dayTip(day)}>
                <div style={cellStyle(day)}>
                  <span style={{ fontSize: 12, color: day.trading_day ? token.colorText : token.colorTextDisabled }}>
                    {dayjs(day.date).date()}
                  </span>
                  {day.trading_day && (
                    <Typography.Text type="secondary" style={{ fontSize: 10 }}>
                      {day.future ? '未来' : '交易'}
                    </Typography.Text>
                  )}
                </div>
              </Tooltip>
            ))}
          </div>
        ) : (
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))', gap: 12 }}>
            {(yearData.data?.months ?? []).map((item) => {
              const days = (yearData.data?.days ?? []).filter((day) => day.date.startsWith(item.month));
              return (
                <Card
                  key={item.month}
                  size="small"
                  title={
                    <Typography.Link onClick={() => openMonth(item.month)}>{item.month_number}月</Typography.Link>
                  }
                  extra={<Typography.Text type="secondary" style={{ fontSize: 11 }}>交易日 {item.trading_days}</Typography.Text>}
                >
                  <MonthMini days={days} />
                </Card>
              );
            })}
          </div>
        )}

        <Space size={16} wrap style={{ marginTop: 12 }}>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            <span
              style={{
                display: 'inline-block',
                width: 12,
                height: 12,
                marginRight: 4,
                borderRadius: 3,
                verticalAlign: '-2px',
                background: token.colorPrimaryBg,
                border: `1px solid ${token.colorPrimaryBorder}`,
              }}
            />
            交易日
          </Typography.Text>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            <span
              style={{
                display: 'inline-block',
                width: 12,
                height: 12,
                marginRight: 4,
                borderRadius: 3,
                verticalAlign: '-2px',
                background: token.colorFillQuaternary,
                border: `1px solid ${token.colorBorderSecondary}`,
              }}
            />
            休市
          </Typography.Text>
        </Space>
      </Card>
    </Space>
  );
}
