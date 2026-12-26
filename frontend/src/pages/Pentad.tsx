import { App as AntdApp, ConfigProvider, theme as antdTheme } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import dayjs from 'dayjs';
import 'dayjs/locale/zh-cn';
import PentadApp from '../pentad/app/App';
import PentadThemeProvider from '../pentad/theme/ThemeProvider';
import { useTheme } from '../pentad/theme/themeContext';
import '../pentad/pentad.css';

dayjs.locale('zh-cn');

/** Pentad 子系统壳：复用主应用 QueryClient 与路由，独立提供 antd 主题与样式域。 */
function PentadShell() {
  const { mode } = useTheme();
  return (
    <ConfigProvider
      locale={zhCN}
      theme={{
        algorithm: mode === 'dark' ? antdTheme.darkAlgorithm : antdTheme.defaultAlgorithm,
        token: { borderRadius: 6 },
      }}
    >
      <AntdApp>
        <div className="pentad-shell">
          <PentadApp />
        </div>
      </AntdApp>
    </ConfigProvider>
  );
}

export default function Pentad() {
  return (
    <PentadThemeProvider>
      <PentadShell />
    </PentadThemeProvider>
  );
}
