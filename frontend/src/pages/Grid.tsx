import { useGridWorkspace } from '../components/grid/useGridWorkspace'
import GridSymbols from '../components/grid/GridSymbols'
import GridSettings from '../components/grid/GridSettings'
import GridResults from '../components/grid/GridResults'

export default function Grid() {
  const workspace = useGridWorkspace()
  return (
    <div className="max-w-[1500px] mx-auto space-y-4">
      <div>
        <h2 className="text-xl font-bold text-white">网格 · 定价与回放</h2>
        <p className="mt-1 text-xs text-gray-500">
          加载代码 → 选择定价区间 → 填本金和费用 → 计算并回放。挂单前核对券商可卖份额与可用现金。
          不用回放期行情反推参数, 也不挑最赚钱的线。区间与参数可保存为多个方案, 随时切换。
        </p>
      </div>

      <GridSymbols {...workspace} />
      <GridSettings {...workspace} />
      <GridResults {...workspace} />
    </div>
  )
}
