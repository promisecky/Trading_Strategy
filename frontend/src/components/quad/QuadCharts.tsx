import { useEffect, useMemo, useRef, type MutableRefObject } from 'react'
import ReactECharts from 'echarts-for-react'
import * as echarts from 'echarts'
import type { QuadSeries, QuadTrade } from '../../api/types'
import { quadEquityOption, quadKlineOption, type KlineCfg } from './quadOption'

const GROUP = 'quad-charts'

function useFullView(ref: MutableRefObject<ReactECharts | null>, deps: unknown[]) {
  useEffect(() => {
    const inst = (ref.current as unknown as { getEchartsInstance?: () => echarts.ECharts } | null)?.getEchartsInstance?.()
    if (inst) inst.dispatchAction({ type: 'dataZoom', start: 55, end: 100 }, { silent: true })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps)
}

export function QuadKline({ series, trades, cfg, height = 430 }: {
  series: QuadSeries
  trades: QuadTrade[]
  cfg: KlineCfg
  height?: number
}) {
  const ref = useRef<ReactECharts | null>(null)
  const { option } = useMemo(() => quadKlineOption(series, trades, cfg), [series, trades, cfg])
  useFullView(ref, [series, cfg])
  const onReady = (inst: { group?: string }) => { inst.group = GROUP; echarts.connect(GROUP) }
  return <ReactECharts ref={ref} option={option} style={{ height }} notMerge lazyUpdate onChartReady={onReady} />
}

export function QuadEquity({ series, mddTrough, height = 300 }: {
  series: QuadSeries
  mddTrough?: string
  height?: number
}) {
  const ref = useRef<ReactECharts | null>(null)
  const { option } = useMemo(() => quadEquityOption(series, mddTrough), [series, mddTrough])
  const onReady = (inst: { group?: string }) => { inst.group = GROUP; echarts.connect(GROUP) }
  return <ReactECharts ref={ref} option={option} style={{ height }} notMerge lazyUpdate onChartReady={onReady} />
}