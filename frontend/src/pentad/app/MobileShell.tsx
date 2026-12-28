import { BarChartOutlined, HomeOutlined, LeftOutlined, MoonOutlined, PieChartOutlined, SunOutlined, UserOutlined } from '@ant-design/icons';
import { lazy, Suspense, type ReactNode } from 'react';
import { Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom';
import { useTheme } from '@pentad/theme/themeContext';
import {
  MOBILE_MY_PATH,
  MOBILE_RANKINGS_PATH,
  MOBILE_RECORDS_PATH,
  MOBILE_TODAY_PATH,
} from '@pentad/app/routes';
import { writeLayoutPref } from './useIsMobile';
import '@pentad/features/mobile/mobile.css';

const MobileToday = lazy(() => import('@pentad/features/mobile/MobileToday'));
const MobileRankings = lazy(() => import('@pentad/features/mobile/MobileRankings'));
const MobileRecords = lazy(() => import('@pentad/features/mobile/MobileRecords'));
const MobileMy = lazy(() => import('@pentad/features/mobile/MobileMy'));
const EtfDetail = lazy(() => import('@pentad/features/etfs/EtfDetailPage'));
const DocsPage = lazy(() => import('@pentad/features/docs/DocsPage'));

const TABS = [
  { key: 'today', path: MOBILE_TODAY_PATH, label: '今天', icon: <HomeOutlined /> },
  { key: 'rankings', path: MOBILE_RANKINGS_PATH, label: '排名', icon: <BarChartOutlined /> },
  { key: 'records', path: MOBILE_RECORDS_PATH, label: '记录', icon: <PieChartOutlined /> },
  { key: 'my', path: MOBILE_MY_PATH, label: '我的', icon: <UserOutlined /> },
] as const;

const TAB_TITLES: Record<string, string> = {
  [MOBILE_TODAY_PATH]: 'Pentad · 今天',
  [MOBILE_RANKINGS_PATH]: 'Pentad · 排名',
  [MOBILE_RECORDS_PATH]: 'Pentad · 记录',
  [MOBILE_MY_PATH]: 'Pentad · 我的',
};

/** 桌面版组件在移动壳里的全屏子页包装（带返回）。 */
function SubPage({ title, children }: { title: string; children: ReactNode }) {
  const navigate = useNavigate();
  return (
    <div className="m-subpage">
      <div className="m-sub-head">
        <button type="button" className="m-back" onClick={() => navigate(-1)} aria-label="返回">
          <LeftOutlined /> 返回
        </button>
        <span className="m-sub-title">{title}</span>
        <span className="m-sub-pad" />
      </div>
      <div className="m-sub-body">{children}</div>
    </div>
  );
}

export default function MobileShell() {
  const location = useLocation();
  const navigate = useNavigate();
  const { mode, setMode } = useTheme();
  const active = TABS.find((t) => location.pathname === t.path || location.pathname.startsWith(`${t.path}/`))?.key ?? null;
  const title = TAB_TITLES[location.pathname] ?? 'Pentad';

  const toDesktop = () => {
    writeLayoutPref('desktop');
    window.location.reload();
  };

  return (
    <div className="m-shell">
      <header className="m-head">
        <span className="m-title">{active ? title : 'Pentad'}</span>
        <span className="m-head-actions">
          <button
            type="button"
            className="m-icon-btn"
            aria-label={mode === 'dark' ? '切换到浅色' : '切换到深色'}
            onClick={() => setMode(mode === 'dark' ? 'light' : 'dark')}
          >
            {mode === 'dark' ? <SunOutlined /> : <MoonOutlined />}
          </button>
          <button type="button" className="m-text-btn" onClick={toDesktop}>
            桌面版
          </button>
        </span>
      </header>

      <main className="m-body">
        <Suspense fallback={<div className="m-loading">加载中…</div>}>
          {/* 挂在主应用 /pentad/* 下：子 Routes 匹配去掉前缀后的剩余路径，跳转使用带前缀常量 */}
          <Routes>
            <Route path="/" element={<Navigate to={MOBILE_TODAY_PATH} replace />} />
            <Route path="/m/today" element={<MobileToday />} />
            <Route path="/m/rankings" element={<MobileRankings />} />
            <Route path="/m/records" element={<MobileRecords />} />
            <Route path="/m/my" element={<MobileMy />} />
            <Route path="/dictionary/today" element={<Navigate to={MOBILE_TODAY_PATH} replace />} />
            <Route path="/records" element={<Navigate to={MOBILE_RECORDS_PATH} replace />} />
            <Route path="/etf/:code" element={<SubPage title="ETF 详情"><EtfDetail /></SubPage>} />
            <Route path="/docs" element={<SubPage title="文档"><DocsPage /></SubPage>} />
            <Route path="/docs/:slug" element={<SubPage title="文档"><DocsPage /></SubPage>} />
            <Route path="/dictionary/data/:dataset" element={<Navigate to={MOBILE_MY_PATH} replace />} />
            <Route path="*" element={<Navigate to={MOBILE_TODAY_PATH} replace />} />
          </Routes>
        </Suspense>
      </main>

      <nav className="m-tabbar" role="tablist">
        {TABS.map((tab) => (
          <button
            key={tab.key}
            type="button"
            role="tab"
            aria-selected={active === tab.key}
            className={`m-tab ${active === tab.key ? 'on' : ''}`}
            onClick={() => navigate(tab.path)}
          >
            <span className="m-tab-icon">{tab.icon}</span>
            <span className="m-tab-label">{tab.label}</span>
          </button>
        ))}
      </nav>
    </div>
  );
}
