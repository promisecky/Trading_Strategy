import type { ComponentType } from 'react';
import { Card, Col, Grid, Menu, Row, Select, Space, Tag, Typography } from 'antd';
import type { MenuProps } from 'antd';
import { Navigate, useNavigate, useParams } from 'react-router-dom';
import { DOCS_PATH } from '@pentad/app/routes';
import AllweatherEngine from './articles/AllweatherEngine';
import DecisionPipeline from './articles/DecisionPipeline';
import AttackFactors from './articles/AttackFactors';
import DefenseFactors from './articles/DefenseFactors';
import LessonWukong from './articles/LessonWukong';
import LessonZhizhi from './articles/LessonZhizhi';
import LessonZhiqin from './articles/LessonZhiqin';
import MacroQuadrant from './articles/MacroQuadrant';
import MarketLessonsOverview from './articles/MarketLessonsOverview';
import StrategyOverview from './articles/StrategyOverview';

const { Title, Paragraph, Text } = Typography;

type ArticleKey =
  | 'macro-quadrant'
  | 'strategy-overview'
  | 'attack-factors'
  | 'defense-factors'
  | 'market-lessons-overview'
  | 'lesson-zhizhi'
  | 'lesson-wukong'
  | 'lesson-zhiqin'
  | 'allweather-engine'
  | 'decision-pipeline';

type Article = {
  key: ArticleKey;
  group: string;
  label: string;
  component: ComponentType;
};

const ARTICLES: Article[] = [
  {
    key: 'macro-quadrant',
    group: '第一篇',
    label: '宏观四象限',
    component: MacroQuadrant,
  },
  {
    key: 'strategy-overview',
    group: '第二篇',
    label: '两套策略的作用',
    component: StrategyOverview,
  },
  {
    key: 'attack-factors',
    group: '第二篇',
    label: '进攻策略因子',
    component: AttackFactors,
  },
  {
    key: 'defense-factors',
    group: '第二篇',
    label: '防御策略因子',
    component: DefenseFactors,
  },
  {
    key: 'market-lessons-overview',
    group: '第三篇',
    label: '市场课 · 总览',
    component: MarketLessonsOverview,
  },
  {
    key: 'lesson-zhizhi',
    group: '第三篇',
    label: '知止（知耻）',
    component: LessonZhizhi,
  },
  {
    key: 'lesson-wukong',
    group: '第三篇',
    label: '勿空（悟空）',
    component: LessonWukong,
  },
  {
    key: 'lesson-zhiqin',
    group: '第三篇',
    label: '智勤（智擒）',
    component: LessonZhiqin,
  },
  {
    key: 'allweather-engine',
    group: '第四篇',
    label: '全天候引擎：能力与原因',
    component: AllweatherEngine,
  },
  {
    key: 'decision-pipeline',
    group: '第四篇',
    label: '子篇 · 决策流水线',
    component: DecisionPipeline,
  },
];

const MENU_ITEMS: MenuProps['items'] = [
  {
    key: 'macro-quadrant',
    label: '第一篇 · 宏观四象限',
  },
  {
    key: 'strategies',
    label: '第二篇 · 两套策略',
    children: [
      { key: 'strategy-overview', label: '两套策略的作用' },
      { key: 'attack-factors', label: '子篇 1 · 进攻策略因子' },
      { key: 'defense-factors', label: '子篇 2 · 防御策略因子' },
    ],
  },
  {
    key: 'market-lessons',
    label: '第三篇 · 市场课',
    children: [
      { key: 'market-lessons-overview', label: '市场课 · 总览' },
      { key: 'lesson-zhizhi', label: '子篇 1 · 知止（知耻）' },
      { key: 'lesson-wukong', label: '子篇 2 · 勿空（悟空）' },
      { key: 'lesson-zhiqin', label: '子篇 3 · 智勤（智擒）' },
    ],
  },
  {
    key: 'engine',
    label: '第四篇 · 全天候引擎',
    children: [
      { key: 'allweather-engine', label: '能力与设计原因' },
      { key: 'decision-pipeline', label: '子篇 · 决策流水线' },
    ],
  },
];

const SELECT_OPTIONS = [
  {
    label: '第一篇 · 宏观分析',
    options: [{ value: 'macro-quadrant', label: '宏观四象限' }],
  },
  {
    label: '第二篇 · 两套策略',
    options: [
      { value: 'strategy-overview', label: '两套策略的作用' },
      { value: 'attack-factors', label: '子篇 1 · 进攻策略因子' },
      { value: 'defense-factors', label: '子篇 2 · 防御策略因子' },
    ],
  },
  {
    label: '第三篇 · 市场课',
    options: [
      { value: 'market-lessons-overview', label: '市场课 · 总览' },
      { value: 'lesson-zhizhi', label: '子篇 1 · 知止（知耻）' },
      { value: 'lesson-wukong', label: '子篇 2 · 勿空（悟空）' },
      { value: 'lesson-zhiqin', label: '子篇 3 · 智勤（智擒）' },
    ],
  },
  {
    label: '第四篇 · 全天候引擎',
    options: [
      { value: 'allweather-engine', label: '能力与设计原因' },
      { value: 'decision-pipeline', label: '子篇 · 决策流水线' },
    ],
  },
];

export default function DocsPage() {
  const { slug } = useParams<{ slug?: string }>();
  const navigate = useNavigate();
  const screens = Grid.useBreakpoint();
  const isMobile = !screens.md;
  const active = ARTICLES.find((item) => item.key === slug) ?? ARTICLES[0];

  if (!slug || !ARTICLES.some((item) => item.key === slug)) {
    return <Navigate to={`${DOCS_PATH}/${ARTICLES[0].key}`} replace />;
  }

  const ActiveArticle = active.component;

  return (
    <Space
      direction="vertical"
      size={16}
      style={{ display: 'flex', alignItems: 'stretch', width: '100%', maxWidth: 1240, margin: '0 auto' }}
    >
      <Card>
        <Space wrap size={8} align="center">
          <Title level={2} style={{ margin: 0 }}>
            文档
          </Title>
          <Tag color="blue">框架与市场课</Tag>
          <Text type="secondary">宏观四象限 · 两套策略 · 市场课 · 全天候引擎</Text>
        </Space>
        <Paragraph type="secondary" style={{ margin: '8px 0 0' }}>
          先看市场状态，再看两套策略如何分工，再理解计算引擎如何执行，最后处理执行时的心态；所有内容只做解释，不构成投资建议。
        </Paragraph>
      </Card>

      <Row gutter={[24, 16]}>
        <Col xs={24} md={8} lg={6}>
          {isMobile ? (
            <Card size="small">
              <Select
                value={active.key}
                onChange={(key) => navigate(`${DOCS_PATH}/${key}`)}
                options={SELECT_OPTIONS}
                style={{ width: '100%' }}
              />
            </Card>
          ) : (
            <Card size="small">
              <Menu
                mode="inline"
                items={MENU_ITEMS}
                selectedKeys={[active.key]}
                defaultOpenKeys={['strategies', 'market-lessons', 'engine']}
                onClick={({ key }) => {
                  if (ARTICLES.some((item) => item.key === key)) {
                    navigate(`${DOCS_PATH}/${key}`);
                  }
                }}
                style={{ border: 'none' }}
              />
            </Card>
          )}
        </Col>
        <Col xs={24} md={16} lg={18}>
          <Card>
            <ActiveArticle />
          </Card>
        </Col>
      </Row>
    </Space>
  );
}
