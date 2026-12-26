import { lazy, Suspense } from 'react'
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom'
import Layout from './components/common/Layout'
import ErrorBoundary from './components/common/ErrorBoundary'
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
          <Route path="/monitor" element={<Dashboard />} />
          <Route path="/etf/:code" element={<EtfDetail />} />
          <Route path="/resonance" element={<Resonance />} />
          <Route path="/compare" element={<KlineCompare />} />
          <Route path="/portfolio" element={<PortfolioBacktest />} />
          <Route path="/quad" element={<Quad />} />
          <Route path="/value" element={<Value />} />
          <Route path="/v10" element={<V10 />} />
          <Route path="/bottom" element={<Navigate to="/v10" replace />} />
          <Route path="/bottom/archive" element={<Bottom />} />
          <Route path="/grid" element={<Grid />} />
          <Route
            path="/pentad/*"
            element={
              <Suspense fallback={<div className="text-gray-400 text-sm">加载 Pentad…</div>}>
                <Pentad />
              </Suspense>
            }
          />
          <Route path="/supply" element={<PrimaryExit />} />
          <Route path="/sentiment" element={<Sentiment />} />
          <Route path="/etfs" element={<EtfManage />} />
          <Route path="/calendar" element={<TradeCalendar />} />
          <Route path="/data" element={<DataManage />} />
          <Route path="/tasks" element={<ScheduledTasks />} />
          <Route path="/framework" element={<Methodology />} />
          <Route path="/policy" element={<PolicyBackdrop />} />
          <Route path="/macro" element={<MacroLeverage />} />
          <Route path="/real-rate" element={<RealRate />} />
          <Route path="/household" element={<HouseholdGov />} />
          <Route path="/response" element={<Response />} />
        </Route>
        </Routes>
      </ErrorBoundary>
    </BrowserRouter>
  )
}
