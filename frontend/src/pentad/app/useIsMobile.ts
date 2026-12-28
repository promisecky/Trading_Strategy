import { useCallback, useEffect, useState } from 'react';

/** 布局偏好：auto = 窄视口自动进移动壳；desktop = 手动锁定桌面版。存 localStorage pentad.layout。 */
const KEY = 'pentad.layout';

export type LayoutPref = 'auto' | 'desktop';

export function readLayoutPref(): LayoutPref {
  try {
    if (window.localStorage.getItem(KEY) === 'desktop') return 'desktop';
  } catch {
    /* 隐私模式下不可用，按 auto */
  }
  return 'auto';
}

export function writeLayoutPref(pref: LayoutPref) {
  try {
    if (pref === 'desktop') window.localStorage.setItem(KEY, 'desktop');
    else window.localStorage.removeItem(KEY);
  } catch {
    /* 忽略持久化失败 */
  }
}

const MQ = '(max-width: 767px)';

export function useIsMobile() {
  const [pref, setPrefState] = useState<LayoutPref>(readLayoutPref);
  const [narrow, setNarrow] = useState(() => window.matchMedia(MQ).matches);

  useEffect(() => {
    const mq = window.matchMedia(MQ);
    const onChange = (e: MediaQueryListEvent) => setNarrow(e.matches);
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, []);

  const setPref = useCallback((next: LayoutPref) => {
    writeLayoutPref(next);
    setPrefState(next);
  }, []);

  return { isMobile: pref === 'auto' && narrow, narrow, pref, setPref };
}
