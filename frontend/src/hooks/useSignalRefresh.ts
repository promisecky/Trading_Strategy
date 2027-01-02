import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { refreshEtf } from '../api/client'

export function useSignalRefresh() {
  const client = useQueryClient()
  const [refreshing, setRefreshing] = useState(false)
  const [failure, setFailure] = useState('')
  async function handleRefresh() {
    setRefreshing(true)
    setFailure('')
    try {
      const result = await refreshEtf()
      if (result.status !== 'ok') setFailure('本次未更新行情，请核对数据日期。')
      await Promise.all(['resonance', 'etfHistory', 'resonanceTrades', 'etfList'].map(key =>
        client.invalidateQueries({ queryKey: [key] }, { throwOnError: true })))
    } catch {
      setFailure('行情更新失败，当前数据可能过期，请核对日期后重试。')
    } finally {
      setRefreshing(false)
    }
  }
  return { refreshing, handleRefresh, failure }
}
