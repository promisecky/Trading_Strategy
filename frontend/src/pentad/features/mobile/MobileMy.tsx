import { useCallback, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { getJson } from '@pentad/api/client';
import { clearRecordsCache } from '@pentad/features/records/recordsCache';
import { useTheme } from '@pentad/theme/themeContext';
import { readLayoutPref, writeLayoutPref } from '@pentad/app/useIsMobile';
import { DOCS_PATH } from '@pentad/app/routes';

const THEME_KEY = 'pentad-theme';

function themePref(): 'auto' | 'light' | 'dark' {
  try {
    const v = window.localStorage.getItem(THEME_KEY);
    if (v === 'light' || v === 'dark') return v;
  } catch { /* ignore */ }
  return 'auto';
}

export default function MobileMy() {
  const { mode, setMode } = useTheme();
  const navigate = useNavigate();
  const [pref, setPref] = useState(themePref);
  const [checking, setChecking] = useState(false);
  const [checkText, setCheckText] = useState('');
  const [layout, setLayout] = useState(readLayoutPref);

  const pickTheme = (v: 'auto' | 'light' | 'dark') => {
    try {
      if (v === 'auto') window.localStorage.removeItem(THEME_KEY);
      else window.localStorage.setItem(THEME_KEY, v);
    } catch { /* ignore */ }
    setMode(v === 'auto' ? (window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light') : v);
    setPref(v);
  };

  const check = useCallback(async () => {
    setChecking(true);
    const t0 = Date.now();
    try {
      const d = await getJson<{ status?: { data_date?: string; official_date?: string } }>('/api/today');
      const st = d.status || {};
      setCheckText(`连通 ✓ 数据日 ${st.data_date || st.official_date || '—'} · ${Date.now() - t0}ms`);
    } catch {
      setCheckText('不通 ✗ 请检查网络/后端服务');
    }
    setChecking(false);
  }, []);

  const clearCache = async () => {
    try {
      await clearRecordsCache();
      setCheckText('已清除记录缓存');
    } catch {
      setCheckText('清除失败');
    }
  };

  const followScreen = () => {
    writeLayoutPref('auto');
    setLayout('auto');
    window.location.reload();
  };

  return (
    <div>
      <div className="m-card">
        <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
          <div
            style={{
              width: 44, height: 44, borderRadius: 12, background: '#cf1322', color: '#fff',
              display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: 24, fontWeight: 800,
            }}
          >
            P
          </div>
          <div>
            <div style={{ fontSize: 17, fontWeight: 700 }}>Pentad</div>
            <div className="m-note">ETF 数据字典 · 全天候日度复盘</div>
          </div>
        </div>
      </div>

      <div className="m-card">
        <div className="m-card-title">外观</div>
        <div className="m-seg">
          {([['auto', '跟随系统'], ['light', '浅色'], ['dark', '深色']] as const).map(([k, label]) => (
            <button key={k} type="button" className={pref === k ? 'on' : ''} onClick={() => pickTheme(k)}>
              {label}
            </button>
          ))}
        </div>
        <div className="m-note" style={{ marginTop: 8 }}>当前生效：{mode === 'dark' ? '深色' : '浅色'}</div>
      </div>

      <div className="m-card">
        <div className="m-card-title">内容</div>
        <button type="button" className="m-link-row" onClick={() => navigate(DOCS_PATH)}>
          <span className="m-link-t">策略文档</span>
          <span className="m-note">宏观象限 · 两套策略 · 攻防因子 · 市场认知 · 引擎</span>
          <span className="m-link-a">›</span>
        </button>
        <div className="m-link-row static">
          <span className="m-link-t">数据字典</span>
          <span className="m-note">含重建等运维操作，请在桌面版使用</span>
        </div>
      </div>

      <div className="m-card">
        <div className="m-card-title">数据源</div>
        <button type="button" className="m-btn" disabled={checking} onClick={check}>
          {checking ? '测试中…' : '测试连通'}
        </button>
        {checkText ? <div className="m-note" style={{ marginTop: 8 }}>{checkText}</div> : null}
        {layout === 'desktop' ? (
          <button type="button" className="m-btn ghost" style={{ marginTop: 10 }} onClick={followScreen}>
            恢复「跟随屏幕」布局
          </button>
        ) : null}
      </div>

      <div className="m-card">
        <div className="m-card-title">本地</div>
        <button type="button" className="m-btn ghost" onClick={clearCache}>清除记录缓存</button>
      </div>

      <div className="m-note" style={{ textAlign: 'center', padding: '8px 0 16px' }}>
        Pentad Web · 个人研究用途 · 不构成投资建议
      </div>
    </div>
  );
}
