import { NavLink } from 'react-router-dom'
import type { SectionTabItem } from './navConfig'

/** 统一的分组 Tab 栏(深色主题, 下划线激活态), 与价值回归页 tabBar 视觉一致。 */
export default function SectionTabs({ items }: { items: SectionTabItem[] }) {
  return (
    <div className="flex gap-1 border-b border-gray-800 flex-wrap">
      {items.map(item => (
        <NavLink
          key={item.to}
          to={item.to}
          end
          className={({ isActive }) =>
            `px-4 py-2 text-sm transition-colors ${
              isActive ? 'text-white border-b-2 border-sky-500' : 'text-gray-500 hover:text-gray-300'
            }`
          }
        >
          {item.label}
        </NavLink>
      ))}
    </div>
  )
}
