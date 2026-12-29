import { lazy, Suspense } from 'react'
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom'
import Layout from './components/common/Layout'
import ErrorBoundary from './components/common/ErrorBoundary'
import SectionLayout from './components/common/SectionLayout'
import { SECTION_TABS } from './components/common/navConfig'
import Dashboard from './pages/Dashboard'
import EtfDetail from './pages/EtfDetail'
import Sentiment from './pages/Sentiment'
import TradeCalendar from './pages/TradeCalendar'
import Resonance from './pages/Resonance'
import KlineCompare from './pages/KlineCompare'
import PortfolioBacktest from './pages/PortfolioBacktest'
import PrimaryExit from './pages/PrimaryExit'
import EtfManage from './pages/EtfManage'
import DataManage from './pages/DataManage'
import ScheduledTasks from './pages/ScheduledTasks'
import Value from './pages/Value'
import Quad from './pages/Quad'
import V10 from './pages/V10'
import Bottom from './pages/Bottom'
import Grid from './pages/Grid'
import Methodology from './pages/Methodology'
import PolicyBackdrop from './pages/PolicyBackdrop'
import MacroLeverage from './pages/MacroLeverage'
import RealRate from './pages/RealRate'
import HouseholdGov from './pages/HouseholdGov'
import Response from './pages/Response'

const Pentad = lazy(() => import('./pages/Pentad'))

export default function App() {
  return (
    <BrowserRouter basename={__APP_BASE__ || undefined}>
      <ErrorBoundary>
        <Routes>
        <Route element={<Layout />}>
          <Route path="/" element={<Navigate to="/resonance" replace />} />

          {/* 策略 1: ETF 择时策略(择时总览 / 走势对比 / 组合回测 同属一个策略) */}
          <Route element={<SectionLayout tabs={SECTION_TABS.etfTiming} />}>
            <Route path="/resonance" element={<Resonance />} />
            <Route path="/compare" element={<KlineCompare />} />
            <Route path="/portfolio" element={<PortfolioBacktest />} />
          </Route>

          {/* 策略 2-5: 四标的 / 价值回归 / ETF 组合(R32-I) / 网格 */}
          <Route path="/quad" element={<Quad />} />
          <Route path="/value" element={<Value />} />
          <Route path="/v10" element={<V10 />} />
          <Route path="/v10/accounts/r22" element={<V10 archive="R22" />} />
          <Route path="/v10/accounts/v10" element={<V10 archive="V10" />} />
          <Route path="/bottom" element={<Navigate to="/v10" replace />} />
          <Route path="/bottom/archive" element={<Bottom />} />
          <Route path="/grid" element={<Grid />} />

          {/* 策略 6: Pentad 完整子系统(自带内部导航) */}
          <Route
            path="/pentad/*"
            element={
              <Suspense fallback={<div className="text-gray-400 text-sm">加载 Pentad…</div>}>
                <Pentad />
              </Suspense>
            }
          />

          <Route path="/etf/:code" element={<EtfDetail />} />

          {/* 辅助数据: 7 个数据/运维子页合并为带 Tab 的聚合页 */}
          <Route element={<SectionLayout tabs={SECTION_TABS.auxData} />}>
            <Route path="/sentiment" element={<Sentiment />} />
            <Route path="/supply" element={<PrimaryExit />} />
            <Route path="/monitor" element={<Dashboard />} />
            <Route path="/etfs" element={<EtfManage />} />
            <Route path="/data" element={<DataManage />} />
            <Route path="/tasks" element={<ScheduledTasks />} />
            <Route path="/calendar" element={<TradeCalendar />} />
          </Route>

          {/* 逻辑说明: 6 篇研究/说明页合并为带 Tab 的聚合页 */}
          <Route element={<SectionLayout tabs={SECTION_TABS.docs} contained />}>
            <Route path="/framework" element={<Methodology />} />
            <Route path="/policy" element={<PolicyBackdrop />} />
            <Route path="/macro" element={<MacroLeverage />} />
            <Route path="/real-rate" element={<RealRate />} />
            <Route path="/household" element={<HouseholdGov />} />
            <Route path="/response" element={<Response />} />
          </Route>
        </Route>
        </Routes>
      </ErrorBoundary>
    </BrowserRouter>
  )
}
