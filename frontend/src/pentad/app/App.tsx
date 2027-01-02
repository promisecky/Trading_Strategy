import { MoonOutlined, SunOutlined } from '@ant-design/icons';
import { Button, Layout, Tooltip, Typography } from 'antd';
import { lazy, Suspense } from 'react';
import { Link, Navigate, Route, Routes, useLocation, useParams } from 'react-router-dom';
import HeaderNav from '@pentad/app/layout/HeaderNav';
import MobileShell from '@pentad/app/MobileShell';
import { useIsMobile } from '@pentad/app/useIsMobile';
import { useTheme } from '@pentad/theme/themeContext';
import {
  DATA_LIBRARY_PATH,
  DEFAULT_DICTIONARY_PATH,
  DOCS_PATH,
  FLOWS_PATH,
  HOME_PATH,
  FOLLOW_PATH,
  LEGACY_DATA_TABS,
  OPS_PATH,
  RECORDS_PATH,
  TODAY_PATH,
  dataLibraryPath,
  isDataDataset,
  isDictionaryTab,
  pentadLocalPath,
} from '@pentad/app/routes';

const FollowPage = lazy(() => import('@pentad/features/follow/FollowPage'));
const HomePage = lazy(() => import('@pentad/features/home/HomePage'));
const DocsPage = lazy(() => import('@pentad/features/docs/DocsPage'));
const DataDictionary = lazy(() => import('@pentad/features/dictionary/DataDictionaryPage'));
const TodayPage = lazy(() => import('@pentad/features/today/TodayPage'));
const RecordsPage = lazy(() => import('@pentad/features/records/RecordsPage'));
const EtfDetail = lazy(() => import('@pentad/features/etfs/EtfDetailPage'));
const PipelinePage = lazy(() => import('@pentad/features/ops/PipelinePage'));
const SharesFlowPage = lazy(() => import('@pentad/features/flows/SharesFlowPage'));

const { Header, Content } = Layout;
const { Text } = Typography;

/** 顶栏常驻明暗切换；偏好写入 localStorage，未选择时跟随系统。 */
function ThemeToggle() {
  const { mode, toggle } = useTheme();
  const label = mode === 'dark' ? '切换到浅色模式' : '切换到暗黑模式';
  return (
    <Tooltip title={label}>
      <Button
        type="text"
        aria-label={label}
        onClick={toggle}
        icon={mode === 'dark' ? <SunOutlined /> : <MoonOutlined />}
        style={{ color: 'rgba(255, 255, 255, 0.75)', marginLeft: 'auto', flex: 'none' }}
      />
    </Tooltip>
  );
}

export default function App() {
  const { isMobile, narrow, setPref } = useIsMobile();
  if (isMobile) return <MobileShell />;
  return (
    <Layout style={{ minHeight: 'calc(100vh - 64px)' }}>
      <Header
        className="app-header"
        style={{ display: 'flex', alignItems: 'center', gap: 18, paddingInline: 16, overflowX: 'auto', whiteSpace: 'nowrap' }}
      >
        <Link to={HOME_PATH} style={{ color: 'inherit' }} aria-label="返回首页" title="返回首页">
          <Text strong style={{ fontSize: 18, color: "#fff" }}>Pentad</Text>
        </Link>
        <HeaderNav />
        {narrow ? (
          <Button
            size="small"
            style={{ marginLeft: 'auto', flex: 'none' }}
            onClick={() => { setPref('auto'); window.location.reload(); }}
          >
            移动版
          </Button>
        ) : null}
        <ThemeToggle />
      </Header>
      <Content style={{ padding: 16 }}>
        <Suspense fallback={null}>
          {/* 挂在主应用 /pentad/* 下：子 Routes 匹配去掉前缀后的剩余路径 */}
          <Routes>
            <Route path={pentadLocalPath(HOME_PATH)} element={<HomePage />} />
            <Route path="/dictionary" element={<Navigate to={DEFAULT_DICTIONARY_PATH} replace />} />
            <Route path={pentadLocalPath(TODAY_PATH)} element={<TodayPage />} />
            <Route path={pentadLocalPath(FOLLOW_PATH)} element={<><div role="note">旧版跟投账本 · 本地改造规则，与原版记录分开核算。 <Link to={RECORDS_PATH}>查看原版记录</Link></div><FollowPage /></>} />
            <Route path={pentadLocalPath(RECORDS_PATH)} element={<RecordsPage />} />
            <Route path={pentadLocalPath(DATA_LIBRARY_PATH)} element={<Navigate to={dataLibraryPath()} replace />} />
            <Route path="/dictionary/data/:dataset" element={<DataLibraryRoute />} />
            <Route path="/dictionary/:tab" element={<DataDictionaryRoute />} />
            <Route path="/etf/:code" element={<EtfDetail />} />
            <Route path={pentadLocalPath(FLOWS_PATH)} element={<SharesFlowPage />} />
            <Route path={pentadLocalPath(OPS_PATH)} element={<PipelinePage />} />
            <Route path={pentadLocalPath(DOCS_PATH)} element={<DocsPage />} />
            <Route path={`${pentadLocalPath(DOCS_PATH)}/:slug`} element={<DocsPage />} />
            <Route path="*" element={<Navigate to={HOME_PATH} replace />} />
          </Routes>
        </Suspense>
      </Content>
    </Layout>
  );
}

function DataDictionaryRoute() {
  const { tab } = useParams();
  const location = useLocation();
  const legacyDataset = tab ? LEGACY_DATA_TABS[tab] : undefined;
  if (legacyDataset) {
    return (
      <Navigate
        to={{
          pathname: dataLibraryPath(legacyDataset),
          search: location.search,
          hash: location.hash,
        }}
        replace
      />
    );
  }
  if (tab === 'data') {
    return <Navigate to={dataLibraryPath()} replace />;
  }
  if (tab === 'today') {
    return <Navigate to={TODAY_PATH} replace />;
  }
  if (!isDictionaryTab(tab)) {
    return <Navigate to={DEFAULT_DICTIONARY_PATH} replace />;
  }
  return <DataDictionary tab={tab} />;
}

function DataLibraryRoute() {
  const { dataset } = useParams();
  if (!isDataDataset(dataset)) {
    return <Navigate to={dataLibraryPath()} replace />;
  }
  return <DataDictionary tab="data" dataset={dataset} />;
}
