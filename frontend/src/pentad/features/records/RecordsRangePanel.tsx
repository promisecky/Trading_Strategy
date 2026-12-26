import { fmtSignedPct, returnColor } from '@pentad/shared/format';
import type { RangeStats } from './recordsRange';

/** 记录页区间统计模式：未选区时给操作提示，选区后展示天数与策略/沪深300区间涨跌。 */
export default function RecordsRangePanel({
  active,
  stats,
  onClear,
}: {
  active: boolean;
  stats: RangeStats | null;
  onClear: () => void;
}) {
  if (!active) return null;
  if (!stats) {
    return (
      <div className="records-range-panel">
        <span className="records-range-panel__badge">区间统计</span>
        <span className="records-range-panel__hint">
          鼠标悬停查看当前交易日；按住拖动选择开始和结束日期，松开后以起始日收盘为基准计算涨跌。
        </span>
      </div>
    );
  }
  return (
    <div className="records-range-panel">
      <span className="records-range-panel__badge">区间统计</span>
      <span className="records-range-panel__range">
        {stats.startDate} → {stats.endDate}
      </span>
      <span className="records-range-panel__days">{stats.days} 个交易日</span>
      <span className="records-range-panel__metrics">
        <span className="records-range-panel__metric">
          <span className="records-range-panel__metric-label">全天候策略</span>
          <span
            className="records-range-panel__metric-value"
            style={{ color: returnColor(stats.strategyReturn) }}
          >
            {fmtSignedPct(stats.strategyReturn)}
          </span>
        </span>
        <span className="records-range-panel__metric">
          <span className="records-range-panel__metric-label">沪深300</span>
          <span
            className="records-range-panel__metric-value"
            style={{ color: returnColor(stats.hs300Return) }}
          >
            {fmtSignedPct(stats.hs300Return)}
          </span>
        </span>
        <span className="records-range-panel__metric">
          <span className="records-range-panel__metric-label">相对沪深300</span>
          <span
            className="records-range-panel__metric-value"
            style={{ color: returnColor(stats.excessReturn) }}
          >
            {fmtSignedPct(stats.excessReturn)}
          </span>
        </span>
      </span>
      <span className="records-range-panel__note">以起始日收盘为基准 · 拖动可重新选择</span>
      <button type="button" className="records-range-panel__clear" onClick={onClear}>
        清除
      </button>
    </div>
  );
}
