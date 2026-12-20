import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { fetchV10Follow } from '../api/client'
import type { V10Overview, V10Profile, V10Shelf } from '../api/types'

const KEY = 'portfolio.v10.accounts.1'
const empty: V10Shelf = { active: '', accounts: [] }

function read() {
  try {
    const raw = localStorage.getItem(KEY)
    if (!raw) return { shelf: empty, error: '' }
    const shelf: V10Shelf = JSON.parse(raw)
    if (!Array.isArray(shelf.accounts) || !shelf.accounts.every(a => a?.id && typeof a.name === 'string'
      && Number.isSafeInteger(a.budget) && Array.isArray(a.receipts)
      && ['simulation', 'confirmed'].includes(a.mode))) throw new Error()
    return { shelf, error: '' }
  } catch {
    return { shelf: empty, error: '无法读取本机跟投记录。为保护原记录，暂时禁止覆盖。' }
  }
}

function body(p: V10Profile, market: V10Overview) {
  return { budget: p.budget, start_date: p.start_date, mode: p.mode, asof: market.plan.asof,
    receipts: p.mode === 'confirmed' ? p.receipts : [] }
}

function key(p?: V10Profile, m?: V10Overview) {
  return ['v10', 'follow', p?.id, p?.revision, p?.mode, m?.plan.asof, m?.plan.blocked, m?.plan.next]
}

export function useV10Follow(market?: V10Overview) {
  const [stored, set] = useState(read)
  const [failure, fail] = useState('')
  const { shelf } = stored
  const selected = shelf.accounts.find(a => a.id === shelf.active)
  const client = useQueryClient()
  useEffect(() => {
    function changed(e: StorageEvent) {
      if (!e.key || e.key === KEY) {
        set(read())
        fail('其他页面修改了跟投记录，已重新读取。请重新核对当前账户。')
      }
    }
    window.addEventListener('storage', changed)
    return () => window.removeEventListener('storage', changed)
  }, [])
  const query = useQuery({
    queryKey: key(selected, market),
    queryFn: () => fetchV10Follow(body(selected!, market!)),
    enabled: !!selected && !!market, gcTime: 0, retry: 1, refetchOnWindowFocus: 'always',
  })
  function commit(next: V10Shelf) {
    const disk = read()
    if (stored.error || disk.error || JSON.stringify(disk.shelf) !== JSON.stringify(shelf)) {
      throw new Error('跟投记录已变化或不可读取，请刷新后再操作。')
    }
    try {
      localStorage.setItem(KEY, JSON.stringify(next))
    } catch {
      throw new Error('本机存储失败，本次更改未保存。请检查浏览器存储权限和空间。')
    }
    set({ shelf: next, error: '' })
    fail('')
  }
  const update = useMutation({
    mutationFn: async (profile: V10Profile) => {
      if (!market) throw new Error('行情尚未到齐')
      const result = await fetchV10Follow(body(profile, market))
      const list = shelf.accounts.filter(a => a.id !== profile.id)
      commit({ active: profile.id, accounts: [profile, ...list] })
      client.setQueryData(key(profile, market), result)
    },
    gcTime: 0,
  })
  function choose(active: string) {
    try {
      update.reset()
      commit({ ...shelf, active })
    } catch (e) { fail((e as Error).message) }
  }
  async function save(profile: V10Profile) {
    await update.mutateAsync({ ...profile, revision: profile.revision + 1 })
  }
  return { shelf, selected, choose, save, busy: update.isPending, query,
    error: stored.error || failure || update.error?.message || query.error?.message }
}
