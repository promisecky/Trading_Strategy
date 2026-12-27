import { Outlet } from 'react-router-dom'
import SectionTabs from './SectionTabs'
import type { SectionTabItem } from './navConfig'

/** 路由分组布局: 顶部统一 Tab 栏 + 子路由内容, 原 URL 保持不变。 */
export default function SectionLayout({
  tabs,
  contained = false,
}: {
  tabs: SectionTabItem[]
  /** 逻辑说明等文章页自带 max-w-6xl 居中容器, Tab 栏需与之对齐 */
  contained?: boolean
}) {
  return (
    <div className={contained ? 'mx-auto max-w-6xl space-y-4' : 'space-y-4'}>
      <SectionTabs items={tabs} />
      <Outlet />
    </div>
  )
}
