import { useQuery } from '@tanstack/react-query'
import { Loader2 } from 'lucide-react'
import { api, type AlertEvent } from '@/lib/api'
import { QK } from '@/lib/queryKeys'

const SHOW_LIMIT = 8

// 提醒时间与监控中心同口径: toLocaleString 本地时区
function fmtTime(ts: number): string {
  return new Date(ts).toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function AlertRow({ a }: { a: AlertEvent }) {
  return (
    <li className="flex items-start gap-4 border-b border-border/60 py-3 last:border-b-0">
      <span className="num w-[104px] shrink-0 pt-0.5 text-[14px] leading-6 text-muted">{fmtTime(a.ts)}</span>
      <div className="min-w-0 flex-1">
        {a.name && <span className="mr-2 text-[16px] font-medium leading-6">{a.name}</span>}
        <span className="text-[16px] leading-6 text-secondary">{a.message}</span>
      </div>
    </li>
  )
}

/** 长辈版最近提醒 — 监控规则触发记录大字只读列表, 数据与监控中心同源 (alertsList) */
export function ElderAlertsList() {
  // alerts 列表没有 SSE 失效路径, 挂载拉取 + 60s 轮询兜底 (保持最新)
  const { data, isLoading, isError } = useQuery({
    queryKey: QK.alerts(),
    queryFn: () => api.alertsList({ days: 7, limit: SHOW_LIMIT }),
    refetchInterval: 60_000,
    placeholderData: (prev) => prev,
  })

  if (isLoading) {
    return (
      <div className="grid place-items-center gap-2 py-10">
        <Loader2 className="h-6 w-6 animate-spin text-muted" aria-hidden="true" />
        <span className="text-[16px] text-secondary">提醒加载中</span>
      </div>
    )
  }
  if (isError) {
    return (
      <p className="rounded-xl border border-border bg-surface px-5 py-6 text-center text-[16px] text-secondary">
        提醒暂时拿不到，稍后再看
      </p>
    )
  }

  const alerts = data?.alerts ?? []

  if (alerts.length === 0) {
    return (
      <p className="rounded-xl border border-border bg-surface px-5 py-8 text-center text-[16px] text-secondary">
        最近 7 天没有触发提醒
      </p>
    )
  }

  return (
    <div className="rounded-2xl border border-border bg-surface px-5 py-2">
      <ul aria-label="最近提醒">
        {alerts.slice(0, SHOW_LIMIT).map(a => (
          <AlertRow key={`${a.ts}-${a.rule_id ?? a.type}`} a={a} />
        ))}
      </ul>
      {data?.total != null && data.total > SHOW_LIMIT && (
        <p className="border-t border-border/60 py-2.5 text-[14px] text-muted">
          最近 7 天共 {data.total} 条，这里只显示最新的 {SHOW_LIMIT} 条
        </p>
      )}
    </div>
  )
}
