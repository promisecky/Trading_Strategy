import { useLayoutEffect, useState } from 'react'
import { Alert, Button, Card, Space, Table, Tag, Typography } from 'antd'
import { Link } from 'react-router-dom'
import type { Replay, Instruction } from '@pentad/api/types'
import { etfDetailPath, OPS_PATH } from '@pentad/app/routes'
import { cash, pct, download } from './format'

function saveOrders(r:Replay) {
  const rows = r.plan.orders.filter(t=>t.qty).map(t=>[
    r.plan.next_day, t.code, t.qty>0?'买入':'卖出', Math.abs(t.qty), t.limit.toFixed(3), t.amount, t.fee, t.reason,
  ].join(','))
  download('\ufeff日期,代码,方向,份额,参考限价,限价金额,费用估计,原因\n'+rows.join('\n'),'Pentad-核对单-'+r.plan.next_day+'.csv')
}

export default function Plan({r,review,updated}:{r:Replay;review:()=>void;updated:number}) {
  const {state:s, plan:p,real} = r
  const [validUntil,setValidUntil]=useState(0)
  const deadline=updated+Math.min(90,p.valid_seconds-3)*1000
  useLayoutEffect(()=>{
    const remaining=deadline-Date.now()
    if(!(remaining>0))return
    setValidUntil(deadline)
    const timer=window.setTimeout(()=>setValidUntil(0),remaining)
    const sync=()=>{if(Date.now()>=deadline)setValidUntil(0)}
    document.addEventListener('visibilitychange',sync)
    return ()=>{window.clearTimeout(timer);document.removeEventListener('visibilitychange',sync)}
  },[deadline])
  const ready = !p.errors.length && validUntil===deadline && validUntil>0
  const orders = p.orders.filter(t=>t.qty)
  const count = orders.length
  const mode = {defense:'防御',attack:'进攻',cash:'现金'}[s.state]
  return <Space direction="vertical" size={14} style={{width:'100%'}}>
    <Card title={<>下一开盘 · {p.next_day || '日历待补'}</>} extra={<Tag color={ready?'green':'orange'}>{ready?'已核对':'计划锁定'}</Tag>}>
      {!ready ? <Alert type="warning" showIcon message="暂不生成交易单" description={<>
        {!p.errors.length && <div>开盘窗口临近或页面数据过期，请刷新。</div>}
        {p.errors.map(e=><div key={e}>{e}</div>)}
        <Space wrap style={{marginTop:8}}><Button onClick={review}>核对账户</Button><Link to={OPS_PATH}>检查数据链路</Link></Space>
      </>} /> : <Alert showIcon type={count?'info':'success'}
        message={count?`共 ${count} 项操作 · 买入预留 ¥${cash(p.reserve)} · 剩余 ¥${cash(p.remaining)}`:
          p.left?'无需下单，目标差额不足或资金受限':'本次没有新指令，等待下一个调仓信号'}
        description="仅供人工核对。开盘前复查停牌、除权与券商可用额，越过限价不追单。卖款下次排单才计入。" />}
      <Typography.Paragraph style={{marginTop:14}}>
        <Tag color="blue">{mode}</Tag>正式收盘 {r.end} · {s.is_rebalance?'当日调仓':'维持原状态'}
        {p.origin && p.left>0 && ` · 执行信号 ${p.origin}`} · 实际账面现金 ¥{cash(real.cash)}
      </Typography.Paragraph>
      {ready && !p.left && real.holdings.some(h=>!r.targets.some(t=>t.code===h.code)) &&
        <Alert type="warning" message="存在模型外持仓，补单期已结束，请人工核对剩余仓位。" />}
      {ready && p.orders.length>0 && <Table<Instruction> size="small" scroll={{x:1030}}
        rowKey="code" pagination={false} dataSource={p.orders} columns={[
          {title:'操作 / 份额',fixed:'left',width:132,render:(_,t)=><Tag color={t.qty>0?'red':t.qty<0?'green':'default'}>
            {t.qty>0?'买入':t.qty<0?'卖出':'保持'} {Math.abs(t.qty).toLocaleString()}</Tag>},
          {title:'标的',render:(_,t)=><Link to={etfDetailPath(t.code)}>{r.names[t.code]}<br/>{t.code}</Link>},
          {title:'现有 → 目标',render:(_,t)=>pct(t.weight)+' → '+pct(t.target)},
          {title:'原收盘',render:(_,t)=>t.close.toFixed(3)},
          {title:'参考限价',render:(_,t)=>t.qty?(t.qty>0?'≤ ':'≥ ')+t.limit.toFixed(3):'—'},
          {title:'限价金额 / 元',render:(_,t)=>cash(t.amount)},
          {title:'费用 / 元',render:(_,t)=>cash(t.fee)},
          {title:'原因',dataIndex:'reason',width:240}
        ]}/>}
      {ready && count>0 && <Button style={{marginTop:12}} onClick={()=>{if(Date.now()<deadline)saveOrders(r);else setValidUntil(0)}}>导出核对单</Button>}
    </Card>
    <Card title="信号依据与官方持仓" extra={<Tag>{s.rule_version}</Tag>}>
      <p>沪深300 {s.hs300_close ?? '—'} · 年线 {s.hs300_ma250 ?? '—'} · 站上60日线 {pct(s.breadth60)} ·
        10日平均上涨占比 {pct(s.up_ratio_ma10)} · 进攻波动预算 {pct(s.overlay_exposure)}</p>
      <p>指数位于年线下方且广度不足 30% 时进入危险区。新开防御与退出防御分别参考 35% 和 30% 的上涨占比。
        进攻优先排名前五，已持仓前十五名可保留，防御使用低波篮子和国债。引擎记录为 {s.reason}。</p>
      <Space wrap>{r.targets.map(t=><Link key={t.code} to={etfDetailPath(t.code)}>
        <Tag>{t.name} {t.code} · {pct(t.weight)}{t.stale?' · 旧价':''}</Tag></Link>)}</Space>
      <p>以上是模型持仓，可能含行业、跨境等基金。请核对交易权限和溢价。点击标的查看 K 线。</p>
    </Card>
  </Space>
}
