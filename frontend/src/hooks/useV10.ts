import { useEffect, useRef } from 'react'
import type { V10Plan } from '../api/types'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { estimateV10, fetchV10, fetchV10Bars, refreshV10 } from '../api/client'

const key = ['v10']
export function useV10(leader: boolean) {
  const client = useQueryClient()
  const query = useQuery({
    queryKey: [...key, 'overview', leader], queryFn: async ({ signal }) => {
      const data = await fetchV10(signal, leader)
      if ((data.version === 'R22') !== leader) throw new Error('策略版本不一致，请确认后端已更新')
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

// 只在当前页已选择跟投账户且收盘日落后时补缺。后台有定时巡检，隐藏的标签页不发请求。
export function useFollowRefresh(plan: V10Plan | undefined, enabled: boolean, refresh: () => void) {
  const last = useRef(0)
  const expected = plan?.expected
  const asof = plan?.asof
  useEffect(() => {
    if (!enabled || !asof || !expected || asof >= expected) return
    function update() {
      if (document.visibilityState !== 'visible' || Date.now() - last.current < AUTO_PAUSE) return
      last.current = Date.now()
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
