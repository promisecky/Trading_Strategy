import { useMemo, useState } from 'react'
import { Alert, Button, Card, DatePicker, InputNumber, Segmented, Space, Table, Tabs } from 'antd'
import dayjs from 'dayjs'
import { Link } from 'react-router-dom'
import ThemedECharts from '@pentad/shared/charts/ThemedECharts'
import { etfDetailPath, RECORDS_PATH } from '@pentad/app/routes'
import type { Execution, FollowAccount, Replay } from '@pentad/api/types'
import { cash, pct, base, useReplay } from './format'

export function Performance({r,personal=false}:{r:Replay;personal?:boolean}) {
  const [view,setView] = useState('累计收益')
  const series = useMemo(()=>[
    ...(personal?[{name:'已录回单',data:r.real}]:[]),
    {name:'次日模拟',data:r.sim},{name:'官方毛回放',data:r.official}
  ],[personal,r])
  const option = useMemo(()=>({
    color:personal?['#ea8c2d','#199c92','#6487cd']:['#199c92','#6487cd'],
    grid:{left:62,right:16,top:44,bottom:55},legend:{top:2},
    tooltip:{trigger:'axis',valueFormatter:(v:number)=>v.toFixed(2)+'%'},
    xAxis:{type:'category',data:r.sim.curve.map(t=>t.date)},
    yAxis:{type:'value',axisLabel:{formatter:'{value}%'}},
    dataZoom:[{type:'inside'},{height:18,bottom:5}],
    series:series.map(s=>({name:s.name,type:'line',showSymbol:false,
      data:s.data.curve.map(t=>100*(view==='累计收益'?t.ret:t.drawdown)),
      markArea:{data:[]},markPoint:{data:[]},markLine:{data:[]}})),
  }),[r,view,series,personal])
  const fills = useMemo(()=>[...r.sim.fills].reverse(),[r])
  return <>
    <Table rowKey="name" scroll={{x:680}} dataSource={series} size="small" pagination={false} columns={[
      {title:'账户',dataIndex:'name'},{title:'期末资产',render:(_,t)=>cash(t.data.value)},
      {title:'累计收益',render:(_,t)=>pct(t.data.total)},{title:'年化（满一年）',render:(_,t)=>pct(t.data.annual)},
      {title:'最大回撤',render:(_,t)=>pct(t.data.dd)}
    ]} />
    <Segmented style={{marginBlock:12}} value={view} onChange={setView} options={['累计收益','回撤']} />
    <ThemedECharts option={option} notMerge style={{height:315}} />
    <Tabs items={[
      {key:'fills',label:`模拟成交（${fills.length}）`,children:<Table<Execution> size="small" scroll={{x:920}}
        rowKey={t=>t.date+t.code} dataSource={fills} pagination={{pageSize:12,showSizeChanger:false}} columns={[
          {title:'开盘日',dataIndex:'date'},{title:'标的',render:(_,t)=><Link to={etfDetailPath(t.code)}>{r.names[t.code]} {t.code}</Link>},
          {title:'买+ / 卖−',dataIndex:'qty'},{title:'估算价',dataIndex:'price'},
          {title:'金额',render:(_,t)=>cash(t.amount)},{title:'费用',dataIndex:'fee'},
          {title:'成交后现金',render:(_,t)=>cash(t.cash)},{title:'信号与原因',dataIndex:'reason'}
        ]}/>},
      {key:'year',label:'分年表现',children:<Table size="small" rowKey="year" pagination={false} dataSource={r.sim.years}
        columns={[{title:'年度（首尾可能不完整）',dataIndex:'year'},...series.map(t=>({title:t.name,key:t.name,
          render:(_:unknown,x:{year:string})=>pct(t.data.years.find(v=>v.year===x.year)?.ret ?? null)}))]}/>},
      {key:'issues',label:`模拟异常与事件（${r.sim.count}）`,children:r.sim.count?
        <div>仅列最近20项{r.sim.issues.map((s,i)=><div key={i}>{s}</div>)}</div>:'无异常'}
    ]}/>
    <p>官方毛回放沿用原持仓并按当日收盘定权。模拟从现金起步，缺原价、降级、跳空越限等可能漏单。
      使用原收盘加复权开收差估计开盘，拆分、分红到账和排队成交可能有偏差。请查看异常明细。收益包含未平仓浮动损益。</p>
  </>
}

export default function History({account}:{account:FollowAccount}) {
  const [args,setArgs]=useState({...base,capital:account.capital,fee_bp:account.fee_bp,limit_pct:account.limit_pct})
  const [draft,edit]=useState(args)
  const {data:r,error,isFetching}=useReplay(args)
  return <Card title="现金起步回测" extra={<Link to={RECORDS_PATH}>原策略记录</Link>}>
    <Space wrap>
      起算日 <DatePicker allowClear={false} value={dayjs(draft.start_date)} onChange={d=>edit({...draft,start_date:d.format('YYYY-MM-DD')})}/>
      预算 <InputNumber min={100} max={1e8} value={draft.capital} onChange={v=>edit({...draft,capital:v??0})}/>
      单边万分之 <InputNumber min={0} max={100} value={draft.fee_bp} onChange={v=>edit({...draft,fee_bp:v??0})}/>
      限价偏移 % <InputNumber min={0} max={5} value={draft.limit_pct} onChange={v=>edit({...draft,limit_pct:v??0})}/>
      <Button type="primary" loading={isFetching} onClick={()=>setArgs(draft)}>运行回测</Button>
    </Space>
    {error?<Alert type="error" message={error.message}/>:r&&<>
      <p>{r.start} 至 {r.end} · {cash(args.capital)} 元 · 万 {args.fee_bp} · 限价 ±{args.limit_pct}% · 等待正式调仓</p>
      {r.sim.count>0&&<Alert showIcon type="warning" message={`本段模拟有 ${r.sim.count} 条跳单、估值或权益事件提示。缺原价的早期成交可能被跳过，不能与官方毛回放直接比较。`} />}
      <Performance r={r}/>
    </>}
  </Card>
}
