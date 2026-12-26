import { useEffect, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Alert, Button, Card, DatePicker, InputNumber, Select, Space, Spin, Tabs, Typography } from 'antd'
import dayjs from 'dayjs'
import { Link } from 'react-router-dom'
import { OPS_PATH } from '@pentad/app/routes'
import type { FollowAccount, Replay } from '@pentad/api/types'
import History from './History'
import Plan from './Plan'
import Receipts from './Receipts'
import { base, cash, key, request, useReplay } from './format'

function load():FollowAccount|null|false {
  try {
    const raw=localStorage.getItem(key)
    if(!raw)return null
    const v:FollowAccount=JSON.parse(raw)
    if(!v.start_date||!Array.isArray(v.receipts)||!v.capital)throw Error()
    return v
  } catch {return false}
}
function Setup({a,r,save,busy}:{a:FollowAccount|null;r:Replay;save:(v:FollowAccount)=>Promise<boolean>;busy:boolean}) {
  const [draft,edit]=useState(a??{...base,start_date:r.end})
  const [problem,setProblem]=useState('')
  const locked=!!a?.receipts.length
  return <Card title="从现金开始跟投">
    <Space wrap size={16}>
      起算日 <DatePicker disabled={locked} allowClear={false} value={dayjs(draft.start_date)}
        onChange={d=>edit({...draft,start_date:d.format('YYYY-MM-DD')})}/>
      预算（元）<InputNumber disabled={locked} style={{width:144}} min={100} max={1e8} precision={2} value={draft.capital}
        onChange={v=>edit({...draft,capital:v??0})}/>
      <Select disabled={locked} value={draft.join?1:0} onChange={v=>edit({...draft,join:v===1})}
        options={[{label:'等待下一次正式调仓',value:0},{label:'起算日按收盘持仓对齐',value:1}]}/>
      单边万分之 <InputNumber min={0} max={100} value={draft.fee_bp} onChange={v=>edit({...draft,fee_bp:v??0})}/>
      限价 ±% <InputNumber min={0} max={5} value={draft.limit_pct} onChange={v=>edit({...draft,limit_pct:v??0})}/>
    </Space>
    <p>起算日从收盘后开始，若非交易日则顺延。默认不继承旧仓。订单按100份整手、最低费用5元、前日成交量1%上限估算，
      目标最多复核三个开盘，新信号优先。已有回单后锁定本金、日期和起步方式。</p>
    <Space wrap>
      <Button loading={busy} type="primary" onClick={()=>{void save({...draft,verified:null})}}>保存并核对账户</Button>
      {!a&&<label>导入备份 <input type="file" accept=".json" onChange={async e=>{
        const f=e.target.files?.[0]
        if(!f)return
        try {
          const v:FollowAccount=JSON.parse(await f.text())
          if(!Array.isArray(v.receipts)||!v.start_date||!v.capital)throw Error()
          await save({...v,verified:null})
        } catch{setProblem('备份格式不正确')}
      }}/></label>}
    </Space>
    {problem&&<Alert type="error" message={problem}/>}
  </Card>
}

export default function FollowPage() {
  const client=useQueryClient()
  const [stored,setStored]=useState(load)
  const a=stored||null
  const [tab,select]=useState(a?'plan':'setup')
  const [busy,setBusy]=useState(false)
  const [error,warn]=useState('')
  const result=useReplay(a??base)
  const r=result.data
  useEffect(()=>{
    const sync=(e:StorageEvent)=>{if(e.key===key||!e.key){setStored(load());select('plan')}}
    window.addEventListener('storage',sync)
    return ()=>window.removeEventListener('storage',sync)
  },[])
  async function save(v:FollowAccount) {
    setBusy(true);warn('')
    try {
      const next=await request(v)
      if(JSON.stringify(load())!==JSON.stringify(stored))throw Error('其他标签页已更改账本，请重新载入')
      if(stored===false)throw Error('本地账本无法读取，禁止覆盖')
      localStorage.setItem(key,JSON.stringify(v))
      client.setQueryData(['pentad-follow',v],next)
      setStored(v)
      select(v.verified===next.end?'plan':'book')
      return true
    } catch(e){warn(e instanceof Error?e.message:'保存失败，请检查浏览器存储');return false}
    finally{setBusy(false)}
  }
  return <div style={{maxWidth:1460,margin:'0 auto'}}>
    <Space wrap style={{width:'100%',justifyContent:'space-between'}}>
      <Typography.Title level={3} style={{marginBlock:4}}>Pentad · 跟投与回测</Typography.Title>
      <Button loading={result.isFetching} onClick={()=>result.refetch()}>刷新收盘结果</Button>
    </Space>
    <Typography.Paragraph type="secondary">
      {a?`${a.start_date} 起 · 本金 ¥${cash(a.capital)} · ${a.join?'首日对齐':'等待调仓'} · `:'尚未开户 · '}
      数据截至 {r?.end??'—'} · 账本保存在本浏览器，核算时发送到本系统，不写入服务器数据库。无券商连接。
    </Typography.Paragraph>
    {stored===false&&<Alert message="本地账本无法读取，已禁止覆盖，请先备份浏览器数据" type="error"/>}
    {error&&<Alert type="error" message={error} closable onClose={()=>warn('')}/>}
    {result.error?<Alert type="error" message={result.error.message} description={<Link to={OPS_PATH}>检查数据链路</Link>}/>:
    !r?<Spin/>:<Tabs activeKey={tab} onChange={select} destroyOnHidden items={[
      {key:'plan',label:'次日计划',children:a?<Plan r={r} updated={result.dataUpdatedAt} review={()=>select('book')}/>:<Button onClick={()=>select('setup')}>先设置跟投账户</Button>},
      {key:'book',label:'账户与回单',disabled:!a,children:a&&<Receipts r={r} a={a} save={save} busy={busy}/>},
      {key:'history',label:'历史回测',children:<History account={a??base}/>},
      {key:'setup',label:'跟投设置',children:<Setup a={a} r={r} save={save} busy={busy}/>}
    ]}/>}
  </div>
}
