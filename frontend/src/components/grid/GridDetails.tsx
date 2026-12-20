export function Stat({ label, value, sub, tone }: { label: string; value: string; sub?: string; tone?: 'green' | 'red' | 'gray' | 'amber' }) {
  const color = tone === 'green' ? 'text-green-400' : tone === 'red' ? 'text-red-400' : tone === 'amber' ? 'text-amber-400' : 'text-white'
  return (
    <div className="bg-gray-900 border border-gray-800 rounded-lg p-3">
      <div className="text-xs text-gray-500 mb-1">{label}</div>
      <div className={`text-base font-bold ${color}`}>{value}</div>
      {sub && <div className="text-[11px] text-gray-500 mt-0.5 leading-snug">{sub}</div>}
    </div>
  )
}

export function Badge({ children, tone }: { children: React.ReactNode; tone: 'green' | 'amber' | 'gray' | 'red' | 'blue' }) {
  const cls = {
    green: 'bg-green-500/15 text-green-400 border-green-500/30',
    amber: 'bg-amber-500/15 text-amber-400 border-amber-500/30',
    red: 'bg-red-500/15 text-red-400 border-red-500/30',
    blue: 'bg-blue-500/15 text-blue-300 border-blue-500/30',
    gray: 'bg-gray-700/40 text-gray-400 border-gray-600/40',
  }[tone]
  return <span className={`inline-block px-2 py-0.5 rounded border text-[11px] ${cls}`}>{children}</span>
}
