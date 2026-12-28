import { useCallback, useState } from 'react';

const STORAGE_KEY = 'pentad-position-amount';

function readAmount(): number | null {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const value = Number(raw);
    return Number.isFinite(value) && value > 0 ? value : null;
  } catch {
    return null;
  }
}

/** 仓位金额仅保存在浏览器 localStorage，不写入后端。 */
export function usePositionAmount(): [number | null, (value: number | null) => void] {
  const [amount, setAmountState] = useState<number | null>(readAmount);

  const setAmount = useCallback((value: number | null) => {
    const next = value != null && Number.isFinite(value) && value > 0 ? value : null;
    setAmountState(next);
    try {
      if (next == null) window.localStorage.removeItem(STORAGE_KEY);
      else window.localStorage.setItem(STORAGE_KEY, String(next));
    } catch {
      // 隐私模式下 localStorage 可能不可用，金额仍可在本次会话中使用。
    }
  }, []);

  return [amount, setAmount];
}
