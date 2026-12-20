/** 图表回调中使用的最小数据集。 */
export interface ChartDatum {
  dataIndex: number
  seriesName: string
  value: number | string | number[] | null
  color?: string
  event?: { event?: ChartPointer }
}
export type ChartTooltip = ChartDatum | ChartDatum[]
export interface ChartPointer {
  offsetX: number
  offsetY: number
}
