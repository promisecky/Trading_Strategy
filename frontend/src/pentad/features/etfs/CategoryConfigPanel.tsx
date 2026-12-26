import type { ReactNode } from 'react';
import { Grid, Space, Tag, Typography } from 'antd';
import type { EtfCategoriesResponse } from '@pentad/api/types';

const SECONDARY_TEXT = 'var(--pentad-text-secondary)';
const BORDER_COLOR = 'var(--pentad-border)';
const BLUE = 'var(--pentad-blue)';

const tileStyle = {
  border: `1px solid ${BORDER_COLOR}`,
  borderRadius: 8,
  padding: '10px 12px',
  minWidth: 0,
};

function Section({
  title,
  hint,
  children,
}: {
  title: string;
  hint?: string;
  children: ReactNode;
}) {
  return (
    <div>
      <div style={{ display: 'flex', alignItems: 'baseline', gap: 8, marginBottom: 8 }}>
        <Typography.Title level={5} style={{ margin: 0 }}>
          {title}
        </Typography.Title>
        {hint && (
          <Typography.Text style={{ fontSize: 12, color: SECONDARY_TEXT }}>{hint}</Typography.Text>
        )}
      </div>
      {children}
    </div>
  );
}

function MetaTile({ label, value, accent }: { label: string; value: number | string; accent?: boolean }) {
  return (
    <div style={tileStyle}>
      <Typography.Text style={{ display: 'block', fontSize: 12, color: SECONDARY_TEXT }}>
        {label}
      </Typography.Text>
      <Typography.Text
        strong
        style={{
          display: 'block',
          marginTop: 2,
          fontSize: 18,
          lineHeight: 1.3,
          fontVariantNumeric: 'tabular-nums',
          color: accent ? BLUE : undefined,
        }}
      >
        {value}
      </Typography.Text>
    </div>
  );
}

function RuleTile({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div style={tileStyle}>
      <Typography.Text style={{ display: 'block', fontSize: 12, color: SECONDARY_TEXT }}>
        {label}
      </Typography.Text>
      <Typography.Text style={{ display: 'block', marginTop: 3, fontSize: 13, lineHeight: 1.6 }}>
        {children}
      </Typography.Text>
    </div>
  );
}

interface Props {
  data: EtfCategoriesResponse;
}

export default function CategoryConfigPanel({ data }: Props) {
  const screens = Grid.useBreakpoint();
  const isMobile = !screens.md;
  const { summary, categories, industries, boards, config } = data;
  const rules = config.rules;
  const staticMeta = config.static;
  const pct = (value: number) => `${Math.round(value * 100)}%`;

  return (
    <Space direction="vertical" size={22} style={{ width: '100%' }}>
      <Section title="数据覆盖" hint="运行期以数据库为准，CSV 仅作首次默认种子">
        <div
          style={{
            display: 'grid',
            gridTemplateColumns: isMobile ? 'repeat(2, minmax(0, 1fr))' : 'repeat(3, minmax(0, 1fr))',
            gap: 8,
          }}
        >
          <MetaTile label="分类清单" value={`${staticMeta.category_rows} 条`} />
          <MetaTile label="行业主题 ETF" value={staticMeta.industry_theme_codes} accent />
          <MetaTile
            label="暴露覆盖"
            value={`${staticMeta.exposure_codes}/${staticMeta.industry_theme_codes}`}
          />
          <MetaTile
            label="多行业 / 单行业"
            value={`${staticMeta.multi_codes} / ${staticMeta.single_codes}`}
          />
          <MetaTile label="暴露记录" value={`${staticMeta.exposure_rows} 条`} />
          <MetaTile label="待修复变化" value={staticMeta.pending_changes} />
        </div>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '4px 16px', marginTop: 8 }}>
          <Typography.Text style={{ fontSize: 12, color: SECONDARY_TEXT }}>
            默认分类种子：<code>{staticMeta.category_file}</code>
          </Typography.Text>
          <Typography.Text style={{ fontSize: 12, color: SECONDARY_TEXT }}>
            默认暴露种子：<code>{staticMeta.exposure_file}</code>
          </Typography.Text>
        </div>
      </Section>

      <Section title="拆分风险规则" hint="排名降权 + 全天候 T+1 clean">
        <div
          style={{
            display: 'grid',
            gridTemplateColumns: isMobile ? '1fr' : 'repeat(2, minmax(0, 1fr))',
            gap: 8,
          }}
        >
          <RuleTile label="生效窗口">
            T 日拆分 T+1 可用，T+1 起生效 {rules.split_active_days} 个交易日（至 T+{rules.split_active_days}）；
            T+{rules.split_active_days + 1} 恢复；熊市信号日清空当日风险
          </RuleTile>
          <RuleTile label="前期大涨判定">
            前 60 个交易日涨幅 ≥ {pct(rules.split_hot_r60)}；或至少 {rules.split_high_min_bars} 根日线、
            距 250 日高点回撤不超过 {Math.abs(Math.round(rules.split_near_high_dd * 100))}% 且 60 日为正
          </RuleTile>
          <RuleTile label="单公司批量排除">
            同一基金公司滚动 {rules.split_batch_window} 个交易日内跨 ≥ {rules.split_batch_min_industries} 个行业拆分，
            视为行政批量，不触发
          </RuleTile>
          <RuleTile label="熊市排除">
            拆分发生日或信号日 <code>risk_condition=1</code> 不触发；信号日为熊市时清空全部 active 风险
          </RuleTile>
          <RuleTile label="行业暴露命中">
            取活跃行业中<strong>最大暴露</strong>，达到 <strong>{pct(rules.split_exposure_threshold)}</strong> 即命中，
            固定扣 <strong>-{rules.split_industry_penalty.toFixed(2)}</strong>；多行业同时活跃只扣一次，不叠加
          </RuleTile>
          <RuleTile label="小宽基联动">
            科创板 / 创业板 / 双创小宽基命中关联行业时固定扣{' '}
            <strong>-{rules.board_split_penalty.toFixed(2)}</strong>；沪深300/中证500/中证1000/A500 等大宽基不参与
          </RuleTile>
          <RuleTile label="优先级">
            行业优先于宽基，两者不叠加；行业主题/风格/其他 ETF 的 board 仅作归属展示，不扣分
          </RuleTile>
          <RuleTile label="全市场拆分事实（v13）">
            读取 fact_macro_split_daily 的 T-1 最近行：截至该日滚动 {rules.split_market_window_days} 交易日
            全市场拆分 ETF 数量；进攻排名追加市场级扣分 min(数量 × {rules.split_market_penalty_per_etf.toFixed(2)},{' '}
            {rules.split_market_penalty_cap.toFixed(2)})；全市场同值，只改总分与留痕，不改同日相对名次
          </RuleTile>
          <RuleTile label="T+1 clean 执行">
            进攻持有、非轮动节点且当前持仓命中当日惩罚时，当日收盘立即换仓：剔除命中持仓与候选，
            按 TOP{rules.hold_top} + 前 {rules.hold_buffer_rank} 缓冲补足；后续轮动节点不变
          </RuleTile>
          <RuleTile label="正常进攻换仓">
            S6.4.0：每 {rules.rebalance_every} 个交易日轮动（序号余 {rules.rebalance_offset}，锚点{' '}
            {rules.core_anchor}），每 {rules.entry_every} 个交易日（偶数日）允许建仓与防御转攻；TOP
            {rules.hold_top} + 前 {rules.hold_buffer_rank} 缓冲；等权 × 当前波动率路径与主题结构暴露
          </RuleTile>
          <RuleTile label="规则版本">
            进攻 <code>{rules.attack_rule_version}</code> · 防御 <code>{rules.defense_rule_version}</code> ·
            全天候 <code>{rules.allweather_rule_version}</code>
          </RuleTile>
        </div>
      </Section>

      <Section title={`${categories.length} 个分类`} hint="策略身份保持单值；下拉选项可在「管理与 Agent」维护">
        <div
          style={{
            display: 'grid',
            gridTemplateColumns: isMobile ? '1fr' : 'repeat(3, minmax(0, 1fr))',
            gap: 8,
          }}
        >
          {categories.map((item) => (
            <div key={item.value} style={tileStyle}>
              <div style={{ display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', gap: 8 }}>
                <Typography.Text strong>{item.label}</Typography.Text>
                <Typography.Text style={{ fontVariantNumeric: 'tabular-nums', color: BLUE }}>
                  {summary.category_counts[item.value] ?? 0} 只
                </Typography.Text>
              </div>
              <Typography.Text style={{ display: 'block', marginTop: 2, fontSize: 11, color: SECONDARY_TEXT }}>
                <code>{item.value}</code>
              </Typography.Text>
              <Typography.Text style={{ display: 'block', marginTop: 4, fontSize: 12, color: SECONDARY_TEXT }}>
                {item.description}
              </Typography.Text>
            </div>
          ))}
        </div>
      </Section>

      <Section title={`${industries.length} 个行业`} hint="主行业与多行业暴露共用；可在「管理与 Agent」维护">
        <div
          style={{
            display: 'grid',
            gridTemplateColumns: isMobile ? '1fr' : 'repeat(3, minmax(0, 1fr))',
            gap: 8,
          }}
        >
          {industries.map((item) => (
            <div key={item.value} style={tileStyle}>
              <div style={{ display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', gap: 8 }}>
                <Typography.Text strong style={{ fontSize: 13 }}>
                  {item.label}
                </Typography.Text>
                <Typography.Text style={{ fontSize: 12, color: SECONDARY_TEXT, fontVariantNumeric: 'tabular-nums' }}>
                  {summary.industry_counts[item.value] ?? 0} 只
                </Typography.Text>
              </div>
              <Typography.Text style={{ display: 'block', marginTop: 2, fontSize: 12, color: SECONDARY_TEXT }}>
                {item.description}
              </Typography.Text>
            </div>
          ))}
        </div>
      </Section>

      <Section title="宽基板块与联动" hint="仅小宽基参与拆分联动">
        <div
          style={{
            display: 'grid',
            gridTemplateColumns: isMobile ? '1fr' : 'repeat(3, minmax(0, 1fr))',
            gap: 8,
          }}
        >
          {boards.map((item) => (
            <div key={item.value} style={tileStyle}>
              <div style={{ display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', gap: 8 }}>
                <Typography.Text strong>{item.label}</Typography.Text>
                <Typography.Text style={{ fontSize: 12, color: SECONDARY_TEXT, fontVariantNumeric: 'tabular-nums' }}>
                  小宽基 {config.board_broad_counts[item.value] ?? 0} 只
                </Typography.Text>
              </div>
              <Typography.Text style={{ display: 'block', marginTop: 3, fontSize: 12, color: SECONDARY_TEXT }}>
                {item.description}
              </Typography.Text>
              <Typography.Text style={{ display: 'block', marginTop: 6, fontSize: 11, color: SECONDARY_TEXT }}>
                关联行业
              </Typography.Text>
              <Space size={[4, 4]} wrap style={{ marginTop: 4 }}>
                {item.linked_industries.map((linked) => (
                  <Tag key={linked.value} style={{ marginInlineEnd: 0, fontSize: 11 }}>
                    {linked.label}
                  </Tag>
                ))}
              </Space>
            </div>
          ))}
        </div>
        <Typography.Text style={{ display: 'block', marginTop: 8, fontSize: 12, color: SECONDARY_TEXT }}>
          无 board 的大宽基（沪深300/中证500/中证1000/A500 等）共 {config.large_broad_count} 只，不参与联动；
          行业主题/风格/其他 ETF 的 board 仅展示，不触发扣分。
        </Typography.Text>
      </Section>

      <Section title="维护与生效" hint="网页 / Agent 写入同一后端校验入口">
        <Typography.Paragraph style={{ margin: 0, fontSize: 13, color: SECONDARY_TEXT }}>
          分类、行业、板块下拉选项，板块关联行业，以及单只 ETF 的分类关联与多行业暴露，均可在
          「管理与 Agent」或「分类清单」行内编辑中在线维护；代码库 CSV 仅作为首次默认种子，不再覆盖已有修改。
          任何影响策略/拆分的改动都会递增分类版本（当前 <code>{staticMeta.category_revision || '—'}</code>）
          并写入待修复变化，触发重建后重算排名与全天候历史。当前规则口径：行业与主题暴露按最大暴露扣 0.20，
          小宽基联动扣 0.20，大宽基不参与；拆分 T+1 命中进攻持仓时立即 clean 换仓。
          具体参数见上方规则与后端 <code>docs/theme-split-cluster-study.md</code>。
        </Typography.Paragraph>
      </Section>
    </Space>
  );
}
