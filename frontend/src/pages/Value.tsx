import MaBuyPanel from '../components/value/MaBuyPanel'
import { useValueWorkspace } from '../components/value/useValueWorkspace'
import ValueOverview from '../components/value/ValueOverview'
import ValueReplay from '../components/value/ValueReplay'
import ValuePrices from '../components/value/ValuePrices'
import ValueAdmin from '../components/value/ValueAdmin'

export default function Value() {
  const workspace = useValueWorkspace()
  const { tab, overview, ov, runJob, pageTitle, tabBar } = workspace
  if (overview.isLoading && tab !== 'mabuy') return <div className="text-gray-400 text-center py-20">价值回归数据加载中...</div>
  // 破线买入策略: 独立数据体系(mabuy_*), 不依赖价值回归是否就绪
  if (tab === 'mabuy') {
    return (
      <div className="space-y-4">
        {pageTitle}
        {tabBar}
        <MaBuyPanel />
      </div>
    )
  }

  if (!ov?.ready) {
    return (
      <div className="space-y-4">
        {pageTitle}
        {tabBar}
        <div className="bg-gray-900 border border-gray-800 rounded-lg p-8 text-center text-sm text-gray-400 space-y-4">
          <p>{ov?.hint ?? '暂无数据'}</p>
          <div className="flex justify-center gap-3">
            <button onClick={() => runJob('value_fetch_data')}
              className="px-4 py-2 rounded bg-blue-600 hover:bg-blue-500 text-white text-sm">
              拉取个股数据(后台)
            </button>
            <button onClick={() => runJob('value_rebuild_pool')}
              className="px-4 py-2 rounded bg-gray-800 hover:bg-gray-700 text-gray-200 text-sm border border-gray-700">
              重建股票池
            </button>
          </div>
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
      {tabBar}

      <ValueOverview {...workspace} />
      <ValueReplay {...workspace} />
      <ValuePrices {...workspace} />
      <ValueAdmin {...workspace} />
    </div>
  )
}
