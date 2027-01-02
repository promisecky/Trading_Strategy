import { useValueWorkspace } from '../components/value/useValueWorkspace'
import ValueOverview from '../components/value/ValueOverview'
import ValueReplay from '../components/value/ValueReplay'
import ValuePrices from '../components/value/ValuePrices'
import ValueAdmin from '../components/value/ValueAdmin'

export default function Value() {
  const workspace = useValueWorkspace()
  const { overview, ov, pageTitle } = workspace
  if (overview.isLoading) return <div className="text-gray-400 text-center py-20">价值回归数据加载中...</div>

  if (overview.isError) return <button onClick={() => void overview.refetch()}>个股数据读取失败，点击重试</button>
  if (!ov?.ready) {
    return (
      <div className="space-y-4">
        {pageTitle}
        <div className="bg-gray-900 border border-gray-800 rounded-lg p-8 text-center text-sm text-gray-400 space-y-4">
          <p>{ov?.hint ?? '暂无数据'}</p>
          <p>先拉取个股数据，完成后重建股票池。任务状态显示在上方。</p>
          <p className="text-[11px] text-gray-600">
            策略: 季度首日七道门选白马 → 恐慌深坑(bias≤0.88 且企稳)买入 → 动态止损/移动止盈(+8%激活,回落4%卖)/bias≥1.08 卖出 → 5 槽等权, 闲钱货币化
          </p>
        </div>
      </div>
    )
  }

  return (
    <div className="space-y-4">
      {pageTitle}
      {workspace.tabBar}

      <ValueOverview {...workspace} />
      <ValueReplay {...workspace} />
      <ValuePrices {...workspace} />
      <ValueAdmin {...workspace} />
    </div>
  )
}
