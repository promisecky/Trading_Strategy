import type { FollowAccount, Replay } from '@pentad/api/types'
import { postJson } from '@pentad/api/client'
import { useQuery } from '@tanstack/react-query'

export const key = `pentad-follow-v1:${__APP_BASE__}`
export const base: FollowAccount = {
  capital: 1000000, start_date: '2015-01-05', fee_bp: 5, limit_pct: 2,
  join: false, verified: null, receipts: [],
}
export const cash = (n:number) => n.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
export const pct = (n:number|null) => n == null ? '—' : (n*100).toFixed(2)+'%'
export const request = (a:FollowAccount) => postJson<Replay>('/api/follow/replay', a)
export function useReplay(account:FollowAccount, active = true) {
  return useQuery({
    queryKey: ['pentad-follow', account], queryFn: () => request(account),
    refetchInterval: 60000, retry: false, enabled: active, gcTime: 0,
    refetchOnWindowFocus: 'always', staleTime: 0,
  })
}
export function download(text:string,name:string) {
  const link = document.createElement('a')
  link.href = URL.createObjectURL(new Blob([text],{type:'text/plain;charset=utf-8'}))
  link.download = name
  link.click()
  setTimeout(()=>URL.revokeObjectURL(link.href),1000)
}
