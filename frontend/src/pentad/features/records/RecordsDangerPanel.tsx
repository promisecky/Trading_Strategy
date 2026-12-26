import { Typography } from 'antd';
import dayjs from 'dayjs';
import { fmtSignedPct, returnColor } from '@pentad/shared/format';
import { DANGER_MERGE_GAP_DAYS, type DangerEpisode } from './recordsDanger';

function rangeText(episode: DangerEpisode): string {
  const start = dayjs(episode.startDate);
  const end = dayjs(episode.endDate);
  const endText = start.year() === end.year() ? end.format('MM-DD') : end.format('YYYY-MM-DD');
  return `${start.format('YYYY-MM-DD')} → ${endText}`;
}

function daysText(episode: DangerEpisode): string {
  return `${episode.partialStart ? '≥' : ''}${episode.days}日${episode.ongoing ? '+' : ''}`;
}

function titleText(episode: DangerEpisode): string {
  const partial = episode.partialStart ? '，区间起点早于所选区间' : '';
  const ongoing = episode.ongoing ? '，截止最新记录仍在进行' : '';
  const merged =
    episode.segments > 1
      ? `，合并 ${episode.segments} 段原始熊市（实际熊市 ${episode.bearDays} 个交易日，间隔 ≤${DANGER_MERGE_GAP_DAYS} 个交易日）`
      : '';
  return `${episode.startDate} → ${episode.endDate} · ${episode.days} 个交易日${merged}${partial}${ongoing} · 沪深300最大回撤 ${fmtSignedPct(episode.hs300Drawdown, 2)}`;
}

export default function RecordsDangerPanel({ episodes }: { episodes: DangerEpisode[] }) {
  if (!episodes.length) return null;
  const hasPartial = episodes.some((episode) => episode.partialStart);
  const hasOngoing = episodes.some((episode) => episode.ongoing);
  const totalSegments = episodes.reduce((sum, episode) => sum + episode.segments, 0);
  const hasMerged = totalSegments > episodes.length;
  return (
    <div className="records-danger-panel">
      <div className="records-danger-panel__head">
        <Typography.Text strong style={{ fontSize: 12 }}>
          熊市区间
        </Typography.Text>
        <Typography.Text type="secondary" style={{ fontSize: 11 }}>
          共 {episodes.length} 段 · 跌幅为区间内沪深300最大回撤
        </Typography.Text>
      </div>
      {hasMerged || hasPartial || hasOngoing ? (
        <Typography.Text type="secondary" style={{ fontSize: 10, marginTop: -4 }}>
          {hasMerged
            ? `相邻熊市间隔 ≤${DANGER_MERGE_GAP_DAYS} 个交易日合并为一段（原始 ${totalSegments} 段）`
            : ''}
          {hasMerged && (hasPartial || hasOngoing) ? '；' : ''}
          {hasPartial ? '≥ 表示区间起点早于所选区间' : ''}
          {hasPartial && hasOngoing ? '；' : ''}
          {hasOngoing ? '+ 表示截至最新记录仍在进行' : ''}
        </Typography.Text>
      ) : null}
      <div className="records-danger-panel__list">
        {episodes.map((episode) => (
          <div
            className="records-danger-chip"
            key={`${episode.startDate}-${episode.endDate}`}
            title={titleText(episode)}
          >
            <span className="records-danger-chip__range">{rangeText(episode)}</span>
            <span className="records-danger-chip__days">{daysText(episode)}</span>
            <span
              className="records-danger-chip__drop"
              style={{ color: returnColor(episode.hs300Drawdown) }}
            >
              {fmtSignedPct(episode.hs300Drawdown, 1)}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}
