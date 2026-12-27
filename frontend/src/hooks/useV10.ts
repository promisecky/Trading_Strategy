import { useEffect } from 'react'
import type { V10Plan, V10Strategy } from '../api/types'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { estimateV10, fetchV10, fetchV10Bars, refreshV10 } from '../api/client'

const key = ['v10']
export function useV10(strategy: V10Strategy) {
  const client = useQueryClient()
  const query = useQuery({
    queryKey: [...key, 'overview', strategy], queryFn: async ({ signal }) => {
      const data = await fetchV10(signal, strategy)
      if (data.version !== (strategy === 'V10' ? 's10_plus_b30' : strategy)) throw new Error('策略版本不一致，请确认后端已更新')
      return data
    },
    refetchInterval: 60_000, retry: 1, refetchOnWindowFocus: 'always',
  })
  const refresh = useMutation({
    mutationFn: refreshV10, onSettled: () => client.invalidateQueries({ queryKey: key }),
  })
  return { query, refresh }
}

export function useV10Estimate() {
  return useMutation({ mutationFn: estimateV10, gcTime: 0 })
}

export function useV10Bars(code: string, date: string) {
  return useQuery({
    queryKey: [...key, 'bars', code, date],
    queryFn: ({ signal }) => fetchV10Bars(code.replace(/\+$/, ''), signal),
  })
}
const AUTO_PAUSE = 10 * 60_000
const LAST_CHECK = 'portfolio.autoCheck'
let lastCheck = 0

function reserveCheck() {
  const now = Date.now()
  try { lastCheck = Number(sessionStorage.getItem(LAST_CHECK)) || lastCheck } catch { /* 使用内存记录 */ }
  if (now >= lastCheck && now - lastCheck < AUTO_PAUSE) return false
  lastCheck = now
  try { sessionStorage.setItem(LAST_CHECK, String(now)) } catch { /* 浏览器禁用存储 */ }
  return true
}

// 只在当前页已选择跟投账户且收盘日落后时补缺。后台有定时巡检，隐藏的标签页不发请求。
export function useFollowRefresh(plan: V10Plan | undefined, enabled: boolean, refresh: () => void) {
  const expected = plan?.expected
  const asof = plan?.asof
  useEffect(() => {
    if (!enabled || !asof || !expected || asof >= expected) return
    function update() {
      if (document.visibilityState !== 'visible' || !reserveCheck()) return
      refresh()
    }
    update()
    const timer = window.setInterval(update, 60_000)
    document.addEventListener('visibilitychange', update)
    return () => {
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', update)
    }
  }, [enabled, expected, asof, refresh])
}
