import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { fetchV10Follow } from '../api/client'
import type { V10Overview, V10Profile, V10Shelf, V10Strategy } from '../api/types'

const accountKey = (strategy: V10Strategy) => strategy === 'R32-I' ? 'portfolio.r32i.accounts.1'
  : strategy === 'R22' ? 'portfolio.r22.accounts.1' : 'portfolio.v10.accounts.1'
const empty: V10Shelf = { active: '', accounts: [] }

function read(storage: string) {
  try {
    const raw = localStorage.getItem(storage)
    if (!raw) return { shelf: empty, error: '' }
    const shelf: V10Shelf = JSON.parse(raw)
    if (!shelf || typeof shelf.active !== 'string' || !Array.isArray(shelf.accounts)
      || new Set(shelf.accounts.map(a => a.id)).size !== shelf.accounts.length
      || (shelf.active && !shelf.accounts.some(a => a.id === shelf.active))
      || !shelf.accounts.every(a => typeof a?.id === 'string' && a.id && typeof a.name === 'string'
      && (a.expiry_after === undefined || typeof a.expiry_after === 'string')
      && accountKey(a.candidate ? 'R32-I' : a.leader ? 'R22' : 'V10') === storage && !(a.candidate && a.leader)
      && Number.isSafeInteger(a.budget) && a.budget > 0 && Number.isSafeInteger(a.revision) && a.revision >= 0 && Array.isArray(a.receipts)
      && ['simulation', 'confirmed'].includes(a.mode))) throw new Error()
    return { shelf, error: '' }
  } catch {
    return { shelf: empty, error: '无法读取本机跟投记录。为保护原记录，暂时禁止覆盖。' }
  }
}

export function hasPreviousAccounts(strategy: 'R22' | 'V10') {
  return read(accountKey(strategy)).shelf.accounts.length > 0
}

function body(p: V10Profile, market: V10Overview) {
  return { expiry_after: p.expiry_after, candidate: market.version === 'R32-I', leader: market.version === 'R22', budget: p.budget, start_date: p.start_date, mode: p.mode, asof: market.plan.asof,
    receipts: p.mode === 'confirmed' ? p.receipts : [] }
}

async function replay(p: V10Profile, market: V10Overview) {
  const result = await fetchV10Follow(body(p, market))
  if ((result.expiry_after ?? undefined) !== p.expiry_after || result.market_date !== market.plan.asof
    || result.mode !== p.mode || result.initial !== p.budget || result.daily[0]?.date !== p.start_date) {
    throw new Error('账户或续单规则与请求不一致，暂停跟投。请核对服务版本和账户。')
  }
  if (result.version !== market.version) throw new Error('回单与策略版本不符，暂停跟投')
  return result
}

function key(p?: V10Profile, m?: V10Overview) {
  return ['v10', 'follow', m?.version, p?.id, p?.budget, p?.start_date, p?.revision, p?.mode, p?.expiry_after, m?.plan.asof, m?.plan.blocked, m?.plan.next]
}

export function useV10Follow(strategy: V10Strategy, market?: V10Overview) {
  const storage = accountKey(strategy)
  const [stored, set] = useState(() => read(storage))
  const [failure, fail] = useState('')
  const { shelf } = stored
  const selected = shelf.accounts.find(a => a.id === shelf.active) ?? (strategy !== 'R32-I' ? shelf.accounts[0] : undefined)
  const client = useQueryClient()
  useEffect(() => {
    function changed(e: StorageEvent) {
      if (!e.key || e.key === storage) {
        void client.invalidateQueries({ queryKey: ['v10', 'follow', strategy] })
        set(read(storage))
        fail('其他页面修改了跟投记录，已重新读取。请重新核对当前账户。')
      }
    }
    window.addEventListener('storage', changed)
    return () => window.removeEventListener('storage', changed)
  }, [storage, client, strategy])
  const query = useQuery({
    queryKey: key(selected, market),
    queryFn: () => replay(selected!, market!),
    enabled: !!selected && !!market, gcTime: 0, retry: 1, refetchOnWindowFocus: 'always',
  })
  function commit(next: V10Shelf) {
    const disk = read(storage)
    if (stored.error || disk.error || JSON.stringify(disk.shelf) !== JSON.stringify(shelf)) {
      throw new Error('跟投记录已变化或不可读取，请刷新后再操作。')
    }
    try {
      localStorage.setItem(storage, JSON.stringify(next))
    } catch {
      throw new Error('本机存储失败，本次更改未保存。请检查浏览器存储权限和空间。')
    }
    set({ shelf: next, error: '' })
    fail('')
  }
  const update = useMutation({
    mutationFn: async (profile: V10Profile) => {
      if (!market) throw new Error('行情尚未到齐')
      const result = await replay(profile, market)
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
    await update.mutateAsync({ ...profile, candidate: strategy === 'R32-I', leader: strategy === 'R22', revision: profile.revision + 1 })
  }
  return { shelf, selected, choose, save, busy: update.isPending, query,
    error: stored.error || failure || update.error?.message || query.error?.message }
}
