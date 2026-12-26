import { useState } from 'react'
import dayjs from 'dayjs'
import { Alert, Button, Card, DatePicker, Input, InputNumber, Popconfirm, Select, Space, Table } from 'antd'
import type { FollowAccount, Receipt, Replay } from '@pentad/api/types'
import { cash, download } from './format'
import { Performance } from './History'

export default function Receipts({r,a,save,busy}:{r:Replay;a:FollowAccount;save:(v:FollowAccount)=>Promise<boolean>;busy:boolean}) {
  const [kind,change]=useState('buy')
  const [day,pick]=useState(r.end)
  const [code,type]=useState('')
  const [qty,setQty]=useState<number|null>(null)
  const [price,quote]=useState<number|null>(null)
  const [fee,cost]=useState<number|null>(null)
  const [amount,setAmount]=useState<number|null>(null)
  const fill=kind==='buy'||kind==='sell'
  const labels:Record<string,string>={buy:'买入',sell:'卖出',cash:'分红或费用调整',split:'折算后总份额'}
  const record=async()=>{
    const t:Receipt={day,id:crypto.randomUUID?.() ?? String(Date.now()),kind:fill?'fill':kind==='cash'?'cash':'split',
      code:kind==='cash'?'':code,qty:kind==='cash'?0:(kind==='sell'?-1:1)*(qty??0),
      fee:fill?(fee??0):0,price:fill?(price??0):0,amount:kind==='cash'?(amount??0):0}
    if(await save({...a,receipts:[...a.receipts,t],verified:null})){
      setQty(null); quote(null); cost(null); setAmount(null)
    }
  }
  const b=r.real
  const ok=a.verified===r.end
  return <Space direction="vertical" style={{width:'100%'}} size={12}>
    <Card title="我的实际账本" extra={<Button onClick={()=>download(JSON.stringify(a,null,2),'Pentad-跟投备份.json')}>备份账本</Button>}>
      <p>截至 {r.end} · 可用现金 ¥{cash(b.cash)} · 资产 ¥{cash(b.value)} · 累计损益 ¥{cash(b.value-a.capital)}</p>
      {b.count>0 && <Alert type="warning" message="请复核权益事件与估价" description={b.issues.join(' / ')} />}
      <Table rowKey="code" size="small" pagination={false} scroll={{x:560}} dataSource={b.holdings} locale={{emptyText:'无已录持仓'}}
        columns={[{title:'基金',render:(_,t)=>r.names[t.code]+' '+t.code},{title:'份额',dataIndex:'qty'},
          {title:'估值价',dataIndex:'price'},{title:'市值',render:(_,t)=>cash(t.amount)}]}/>
      <p>仅按你录入的成交和调整记账。同日请按成交顺序逐笔录入，部分成交按实际份额，未成交不用补录。现金调整会计入收益，请勿用于出入金。</p>
      <Popconfirm title="已对照券商现金、持仓和全部回单？" description="若未成交，可确认当前空仓。不会自动下单。"
        onConfirm={()=>{void save({...a,verified:r.end})}}>
        <Button type="primary" disabled={ok||busy}>{ok?'已核对至 '+r.end:'核对完成，查看计划'}</Button>
      </Popconfirm>
    </Card>
    <Card title="记录成交与调整">
      <Space wrap>
        <DatePicker allowClear={false} value={dayjs(day)} onChange={d=>pick(d.format('YYYY-MM-DD'))}
          disabledDate={d=>d.format('YYYY-MM-DD')<r.start||d.format('YYYY-MM-DD')>r.end}/>
        <Select style={{width:160}} value={kind} onChange={change} options={Object.entries(labels).map(([value,label])=>({value,label}))}/>
        {kind==='cash'?<InputNumber placeholder="正收负付" value={amount} onChange={setAmount} precision={2}/>:
          <><Input placeholder="六位代码" style={{width:110}} maxLength={6} value={code} onChange={e=>type(e.target.value.trim())}/>
            <InputNumber placeholder="份额" min={1} precision={0} value={qty} onChange={setQty}/></>}
        {fill&&<><InputNumber placeholder="成交价" min={0.001} precision={5} value={price} onChange={quote}/>
          <InputNumber placeholder="费用" min={0} precision={2} value={fee} onChange={cost}/></>}
        <Button loading={busy} disabled={kind==='cash'?!amount:!qty||!/^[0-9]{6}$/.test(code)||fill&&(!price||fee==null)}
          onClick={record}>保存回单</Button>
      </Space>
      <Table rowKey="id" size="small" style={{marginTop:14}} scroll={{x:690}} dataSource={[...a.receipts].reverse()}
        columns={[{title:'交易日',dataIndex:'day'},{title:'事项',render:(_,t)=>t.kind==='fill'?labels[t.qty>0?'buy':'sell']:labels[t.kind]},
          {title:'代码',dataIndex:'code'},{title:'份额',dataIndex:'qty'},{title:'价格 / 调整额',render:(_,t)=>t.price||t.amount||'—'},
          {title:'费用',dataIndex:'fee'},{title:'操作',render:(_,t)=><Popconfirm title="撤销这条记录并重新核算？"
            onConfirm={()=>{void save({...a,verified:null,receipts:a.receipts.filter(v=>v.id!==t.id)})}}>
            <Button size="small" danger disabled={busy}>撤销</Button></Popconfirm>}]}/>
    </Card>
    <Card title="跟投表现 · 同起点对照"><Performance r={r} personal/></Card>
  </Space>
}
