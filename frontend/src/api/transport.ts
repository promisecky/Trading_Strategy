const BASE = `${__APP_BASE__}/api`

async function parseError(res: Response): Promise<Error> {
  let msg = `API error: ${res.status}`
  try {
    const body = await res.json()
    if (body && typeof body.detail === 'string') msg = body.detail
  } catch {
    /* 忽略非 JSON 响应 */
  }
  return new Error(msg)
}

// 请求超时兜底: 后端未就绪/接口慢时不让页面无限挂起, 由 React Query 重试恢复
const DEFAULT_TIMEOUT_MS = 20_000

export async function request<T>(path: string, init?: RequestInit, timeoutMs = DEFAULT_TIMEOUT_MS, signal?: AbortSignal): Promise<T> {
  const ctrl = new AbortController()
  const timer = setTimeout(() => ctrl.abort(), timeoutMs)
  const onAbort = () => ctrl.abort()
  signal?.addEventListener('abort', onAbort)
  try {
    const res = await fetch(`${BASE}${path}`, { ...init, signal: ctrl.signal })
    if (!res.ok) throw await parseError(res)
    return res.json()
  } finally {
    clearTimeout(timer)
    signal?.removeEventListener('abort', onAbort)
  }
}

export async function get<T>(path: string, timeoutMs?: number, signal?: AbortSignal): Promise<T> {
  return request<T>(path, undefined, timeoutMs, signal)
}

export async function post<T>(path: string, body?: unknown, timeoutMs?: number): Promise<T> {
  const hasBody = body !== undefined
  return request<T>(
    path,
    {
      method: 'POST',
      headers: hasBody ? { 'Content-Type': 'application/json' } : undefined,
      body: hasBody ? JSON.stringify(body) : undefined,
    },
    timeoutMs,
  )
}
