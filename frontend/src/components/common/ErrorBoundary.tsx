import { Component, type ErrorInfo, type ReactNode } from 'react'

interface State {
  error: Error | null
}

/**
 * 全局渲染错误边界: 任何页面组件抛错时显示可读的错误信息与刷新按钮,
 * 而不是整页白屏(典型场景: 前端已更新、后端未重启导致接口字段缺失)。
 */
export default class ErrorBoundary extends Component<{ children: ReactNode }, State> {
  state: State = { error: null }

  static getDerivedStateFromError(error: Error): State {
    return { error }
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error('[render-error]', error, info.componentStack)
  }

  render(): ReactNode {
    if (!this.state.error) return this.props.children
    return (
      <div className="min-h-screen bg-gray-950 flex items-center justify-center p-6">
        <div className="max-w-xl w-full bg-gray-900 border border-red-900/60 rounded-lg p-6 space-y-3">
          <h1 className="text-base font-bold text-red-300">页面渲染出错</h1>
          <p className="text-sm text-gray-300 break-all">{this.state.error.message}</p>
          <p className="text-xs text-gray-500 leading-relaxed">
            常见原因: 前端已更新但后端未重启(接口字段不匹配)、或本地缓存的旧资源。
            可先点下方按钮刷新; 若仍失败, 请重启后端服务后重试。
          </p>
          <div className="flex gap-2">
            <button onClick={() => window.location.reload()}
              className="px-3 py-1.5 rounded bg-sky-600/20 text-sky-200 border border-sky-600/50 text-sm">
              刷新页面
            </button>
            <button onClick={() => { window.location.href = '/' }}
              className="px-3 py-1.5 rounded bg-gray-800 text-gray-200 border border-gray-700 text-sm">
              回到首页
            </button>
          </div>
        </div>
      </div>
    )
  }
}