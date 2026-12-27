/** 主导航与分组 Tab 配置(侧边栏与页面分组布局共用一份)。 */

export interface SectionTabItem {
  to: string
  label: string
}

export interface NavItem extends SectionTabItem {
  /** 命中这些路径前缀时该侧边栏入口保持高亮(策略内子视图/子路由都归属同一策略) */
  match: readonly string[]
}

/** 一级导航: 6 个独立策略, 点进去后由各策略内部 Tab 切换视图。 */
export const STRATEGY_NAV: NavItem[] = [
  { to: '/resonance', label: 'ETF 择时策略', match: ['/resonance', '/compare', '/portfolio'] },
  { to: '/quad', label: '四标的·估值趋势', match: ['/quad'] },
  { to: '/value', label: '价值回归·个股', match: ['/value'] },
  { to: '/v10', label: 'ETF 组合·R22 / V10', match: ['/v10', '/bottom'] },
  { to: '/grid', label: '网格·日K工作台', match: ['/grid'] },
  { to: '/pentad', label: 'Pentad·全天候策略', match: ['/pentad'] },
]

/** 资料与工具: 说明文档与数据运维, 各自合并为一个带 Tab 的聚合页。 */
export const RESOURCE_NAV: NavItem[] = [
  {
    to: '/framework',
    label: '逻辑说明',
    match: ['/framework', '/policy', '/macro', '/real-rate', '/household', '/response'],
  },
  {
    to: '/sentiment',
    label: '辅助数据',
    match: ['/sentiment', '/supply', '/monitor', '/etfs', '/data', '/tasks', '/calendar', '/etf/'],
  },
]

/** 各策略/资料分组内的 Tab 路由(保留原 URL, 不做重定向)。 */
export const SECTION_TABS: Record<'etfTiming' | 'docs' | 'auxData', SectionTabItem[]> = {
  etfTiming: [
    { to: '/resonance', label: '择时总览' },
    { to: '/compare', label: '走势对比' },
    { to: '/portfolio', label: '组合回测' },
  ],
  docs: [
    { to: '/framework', label: '交易框架' },
    { to: '/policy', label: '政策底色' },
    { to: '/macro', label: '宏观杠杆' },
    { to: '/real-rate', label: '实际利率' },
    { to: '/household', label: '居民 vs 政府' },
    { to: '/response', label: '实战配置' },
  ],
  auxData: [
    { to: '/sentiment', label: '市场宏观指标' },
    { to: '/supply', label: '一级退出监测' },
    { to: '/monitor', label: 'ETF流向分析' },
    { to: '/etfs', label: 'ETF 管理' },
    { to: '/data', label: '数据管理' },
    { to: '/tasks', label: '定时任务' },
    { to: '/calendar', label: '交易日历' },
  ],
}

export function isNavActive(pathname: string, match: readonly string[]): boolean {
  return match.some(prefix => pathname === prefix || pathname.startsWith(prefix.endsWith('/') ? prefix : `${prefix}/`))
}
