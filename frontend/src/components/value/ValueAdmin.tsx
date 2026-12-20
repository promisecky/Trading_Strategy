import type { ValueWorkspace } from './useValueWorkspace'
import { useState, useEffect } from 'react'
import type { ValueScheduledTask } from '../../api/types'

/** 数据管理栏: 手动任务定义(与后端 job_registry 对应) */
const MANUAL_JOBS = [
  { task: 'value_fetch_data', label: '拉取个股数据', desc: 'K线/分红/ROE/PE 全量与增量, 断点续传; 每日 16:30 自动增量' },
  { task: 'value_rebuild_pool', label: '重建股票池', desc: '以最新数据重跑七道门; 每季度首个交易日 17:00 自动执行' },
  { task: 'value_upgrade_kline', label: '升级K线(补高低价)', desc: '一次性任务: 为存量个股重拉含高低价的蜡烛图数据' },
]

const STEP_BADGE: Record<string, { label: string; cls: string }> = {
  fetch: { label: '拉取', cls: 'text-cyan-400 bg-cyan-400/10' },
  derive: { label: '加工', cls: 'text-violet-400 bg-violet-400/10' },
  write: { label: '写库', cls: 'text-emerald-400 bg-emerald-400/10' },
  read: { label: '读库', cls: 'text-blue-400 bg-blue-400/10' },
}

function fmtCountdown(ms: number): string {
  if (ms <= 0) return '即将运行'
  const total = Math.floor(ms / 1000)
  const h = Math.floor(total / 3600)
  const m = Math.floor((total % 3600) / 60)
  const s = total % 60
  const pad = (n: number) => String(n).padStart(2, '0')
  return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`
}


function Countdown({ target }: { target: number }) {
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [])
  return <>{fmtCountdown(target - now)}</>
}

export default function ValueAdmin(workspace: ValueWorkspace) {
  const { tab, jobsQ, scheduledQ, runJob } = workspace
  return (
    <>
      {/* ---------------- 栏四: 数据管理与定时任务(本页专属, 不进 ETF 数据管理页) ---------------- */}
      {tab === 'admin' && (
        <div className="space-y-6">
          <div>
            <h3 className="text-sm font-semibold text-white mb-2">手动任务(后台异步, 断点续传)</h3>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
              {MANUAL_JOBS.map(j => {
                const job = (jobsQ.data ?? [])
                  .filter(x => x.task === j.task)
                  .sort((a, b) => (b.started_at ?? '').localeCompare(a.started_at ?? ''))[0]
                const running = job?.status === 'running'
                return (
                  <div key={j.task} className="bg-gray-900 border border-gray-800 rounded-lg p-4 flex flex-col gap-2">
                    <div className="flex items-center justify-between gap-2">
                      <h4 className="text-sm font-medium text-white">{j.label}</h4>
                      <button
                        onClick={() => runJob(j.task)}
                        disabled={running}
                        className={`px-2.5 py-1 rounded text-xs border ${
                          running
                            ? 'bg-gray-800 text-gray-500 border-gray-700 cursor-not-allowed'
                            : 'bg-sky-600/20 text-sky-300 border-sky-500/40 hover:bg-sky-600/30'
                        }`}
                      >
                        {running ? '运行中...' : '执行'}
                      </button>
                    </div>
                    <p className="text-[11px] text-gray-500 leading-relaxed">{j.desc}</p>
                    {job && (
                      <div className="mt-auto pt-2 border-t border-gray-800 text-[11px] space-y-1">
                        <div className="flex justify-between">
                          <span className={job.status === 'success' ? 'text-green-400' : job.status === 'failed' ? 'text-red-400' : 'text-amber-400'}>
                            {job.status === 'running' ? '运行中' : job.status === 'success' ? '✓ 完成' : '✗ 失败'}
                          </span>
                          <span className="text-gray-600 font-mono">{(job.started_at ?? '').replace('T', ' ').slice(5, 16)}</span>
                        </div>
                        {running && job.total > 0 && (
                          <div className="h-1.5 bg-gray-800 rounded-full overflow-hidden">
                            <div className="h-full bg-sky-500 rounded-full transition-[width]" style={{ width: `${Math.min(100, (job.current / job.total) * 100)}%` }} />
                          </div>
                        )}
                        <div className="text-gray-500 truncate" title={job.message}>{job.message || '-'}</div>
                        {job.error && <div className="text-red-400 truncate" title={job.error}>{job.error}</div>}
                      </div>
                    )}
                  </div>
                )
              })}
            </div>
          </div>

          <div>
            <h3 className="text-sm font-semibold text-white mb-2">定时任务(自动运行, 服务重启后自动恢复)</h3>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              {(scheduledQ.data ?? []).map((t: ValueScheduledTask) => {
                const nextMs = t.next_run ? new Date(t.next_run).getTime() : null
                return (
                  <div key={t.id} className="bg-gray-900 border border-gray-800 rounded-lg p-4 flex flex-col gap-2">
                    <div className="flex items-center justify-between gap-2">
                      <h4 className="text-sm font-medium text-white">{t.label}</h4>
                      <span className="shrink-0 text-[11px] text-gray-400 bg-gray-800 rounded px-2 py-0.5">{t.schedule}</span>
                    </div>
                    {nextMs !== null ? (
                      <div className="flex items-baseline justify-between">
                        <span className="font-mono text-lg text-gray-100"><Countdown target={nextMs} /></span>
                        <span className="text-[11px] text-gray-500 font-mono">下次 {t.next_run?.replace('T', ' ').split('+')[0].slice(5, 19)}</span>
                      </div>
                    ) : (
                      <span className="text-xs text-gray-600">调度器未注册</span>
                    )}
                    <p className="text-[11px] text-gray-400 leading-relaxed">{t.purpose}</p>
                    <div className="mt-auto pt-2 border-t border-gray-800 space-y-1.5">
                      {t.data_flow.map((f, i) => {
                        const badge = STEP_BADGE[f.step] ?? { label: f.step, cls: 'text-gray-400 bg-gray-400/10' }
                        return (
                          <div key={i} className="flex items-start gap-2 text-[11px]">
                            <span className={`shrink-0 rounded px-1.5 py-0.5 font-medium ${badge.cls}`}>{badge.label}</span>
                            <span className="text-gray-400 leading-relaxed">{f.text}</span>
                          </div>
                        )
                      })}
                    </div>
                  </div>
                )
              })}
              {scheduledQ.data?.length === 0 && <div className="text-gray-500 text-sm py-6">调度器未就绪, 请稍后刷新</div>}
            </div>
          </div>
        </div>
      )}
    </>
  )
}
