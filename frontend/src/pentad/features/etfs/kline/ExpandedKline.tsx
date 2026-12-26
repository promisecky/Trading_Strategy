import { Space, Table, Typography } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import ThemedECharts from '@pentad/shared/charts/ThemedECharts';
import { useMemo } from 'react';
import type { KlineBar } from '@pentad/api/types';
import { useKline } from '@pentad/features/etfs/useEtfs';
import { fmtNum, fmtSignedPct, returnColor } from '@pentad/shared/format';
import { buildCandleOption } from './candleOption';

const WINDOW_BARS = 120;
/** 节点后多看约 4 周, 让节点竖线落在窗口右侧而不是贴边。 */
const TAIL_DAYS = 30;
const DAY_MS = 86_400_000;

function fmtDate(ms: number): string {
  const d = new Date(ms);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

/** 老节点已超出最近 120 根时, 把窗口截止到节点后 30 个自然日; 新节点仍看实时窗口。 */
function windowEnd(nodeDate?: string | null): string | null {
  if (!nodeDate) return null;
  const endMs = new Date(`${nodeDate}T00:00:00`).getTime() + TAIL_DAYS * DAY_MS;
  return endMs >= new Date(`${fmtDate(Date.now())}T00:00:00`).getTime() ? null : fmtDate(endMs);
}

interface DailyMove extends KlineBar {
  /** 相对前一交易日的收盘涨跌, 持有期首日为空。 */
  change: number | null;
  /** 自持有期首个收盘的累计涨跌, 逐日观察这段持仓的走势。 */
  cumulative: number | null;
}

function holdingMoves(bars: KlineBar[], entryDate?: string | null, exitDate?: string | null): DailyMove[] {
  if (!entryDate) return [];
  const inRange = bars.filter((b) => b.date >= entryDate && (!exitDate || b.date <= exitDate));
  const base = inRange.find((b) => b.close != null)?.close ?? null;
  return inRange.map((bar, i) => {
    const prev = i > 0 ? inRange[i - 1].close : null;
    const change = prev != null && prev !== 0 && bar.close != null ? bar.close / prev - 1 : null;
    const cumulative = base != null && base !== 0 && bar.close != null ? bar.close / base - 1 : null;
    return { ...bar, change, cumulative };
  });
}

const moveColumns: ColumnsType<DailyMove> = [
  { title: '日期', dataIndex: 'date', width: 100 },
  { title: '收盘', dataIndex: 'close', width: 84, align: 'right', render: (v: number | null) => fmtNum(v, 3) },
  {
    title: '当日涨跌',
    dataIndex: 'change',
    width: 96,
    align: 'right',
    render: (v: number | null) => <span style={{ color: returnColor(v) }}>{fmtSignedPct(v)}</span>,
  },
  {
    title: '较买入累计',
    dataIndex: 'cumulative',
    width: 104,
    align: 'right',
    render: (v: number | null) => <span style={{ color: returnColor(v) }}>{fmtSignedPct(v)}</span>,
  },
];

interface Props {
  code: string;
  /** 换仓节点日: 图上画竖线, 并且窗口围绕该日截取。 */
  nodeDate?: string | null;
  /** 真实买入日: 图上实线标记, 同时作为每日涨跌表的起点。 */
  entryDate?: string | null;
  /** 真实卖出日: 图上实线标记; 持有中为空。 */
  exitDate?: string | null;
  /** 只画 K 线、不显示持有期逐日表（今日数据页只展示排名事实）。 */
  showHolding?: boolean;
}

/** 表格展开行的迷你K线: 近120根日K + 买卖点标记 + 持有期逐日涨跌。 */
export default function ExpandedKline({
  code,
  nodeDate,
  entryDate,
  exitDate,
  showHolding = true,
}: Props) {
  const end = useMemo(() => windowEnd(nodeDate), [nodeDate]);
  const kline = useKline(code, 'day', WINDOW_BARS, end == null, end);
  const bars = useMemo(() => kline.data?.bars ?? [], [kline.data]);
  const option = useMemo(
    () => buildCandleOption(bars, nodeDate, entryDate, exitDate),
    [bars, nodeDate, entryDate, exitDate],
  );
  const moves = useMemo(() => holdingMoves(bars, entryDate, exitDate), [bars, entryDate, exitDate]);

  if (kline.isLoading) return <Typography.Text type="secondary">K 线加载中…</Typography.Text>;
  if (!option) return <Typography.Text type="secondary">K 线数据不足</Typography.Text>;
  const period = moves.length > 0 ? moves[moves.length - 1].cumulative : null;
  return (
    <Space direction="vertical" size={8} style={{ width: '100%' }}>
      <ThemedECharts option={option} style={{ height: 360 }} notMerge />
      {!showHolding ? null : moves.length > 0 ? (
        <>
          <Space size={12} wrap>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              持有期 {entryDate} → {exitDate ?? '持有中'} · {moves.length} 个交易日
            </Typography.Text>
            <Typography.Text style={{ fontSize: 12 }}>
              收盘区间 <span style={{ color: returnColor(period) }}>{fmtSignedPct(period)}</span>
            </Typography.Text>
          </Space>
          <Table<DailyMove>
            size="small"
            rowKey="date"
            columns={moveColumns}
            dataSource={moves}
            pagination={false}
            scroll={{ x: 384, y: 220 }}
          />
        </>
      ) : (
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          该节点尚无真实买入日（或行情未落地），暂无持有期逐日数据
        </Typography.Text>
      )}
    </Space>
  );
}
