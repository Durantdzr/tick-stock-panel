import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Loader2, RotateCw } from 'lucide-react'
import { api } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import { usePreferences, useQuoteStatus } from '@/lib/useSharedQueries'
import { useToggleRealtimeQuotes } from '@/lib/useSharedMutations'
import { toast } from '@/components/Toast'

// 刷新后需要立刻重读的查询: 自选/指数/市场温度都吃行情缓存
function invalidateQuoteDependent(qc: ReturnType<typeof useQueryClient>) {
  qc.invalidateQueries({ queryKey: QK.watchlistEnriched() })
  qc.invalidateQueries({ queryKey: QK.indexQuotes })
  qc.invalidateQueries({ queryKey: ['overview-market'] })
}

/** 长辈版实时刷新条 — 「自动刷新」开关与专业版同一偏好/后端轮询;
 * 「刷新一下」直接调 POST /api/intraday/refresh 从数据源实际拉取一次并重读缓存 */
export function ElderRealtimeBar() {
  const qc = useQueryClient()
  const { data: prefs } = usePreferences()
  const { data: qs } = useQuoteStatus({ poll: true })
  const toggle = useToggleRealtimeQuotes()

  const enabled = !!prefs?.realtime_quotes_enabled

  const manual = useMutation({
    mutationFn: () => api.intradayRefresh(),
    onSettled: () => invalidateQuoteDependent(qc),
    onError: (e) => toast(e instanceof Error ? e.message : '刷新失败'),
  })

  const handleToggle = (next: boolean) => {
    toggle.mutate(next, {
      onSuccess: async (res) => {
        if (res?.error) {
          toast(res.error, 'error')
          return
        }
        // 开启后立刻从数据源拉一次, 不等后台轮询的第一拍
        if (next) {
          try {
            await api.intradayRefresh()
          } catch { /* 拉取失败由状态行与手动刷新兜底 */ }
          invalidateQuoteDependent(qc)
        }
      },
      onError: (e) => toast(e instanceof Error ? e.message : '切换失败'),
    })
  }

  const updated = qs?.last_fetch_ms
    ? new Date(qs.last_fetch_ms).toLocaleTimeString('zh-CN', { hour12: false })
    : null
  const modeLabel = qs?.mode === 'full_market' ? '全市场' : qs?.mode === 'watchlist' ? '自选' : null

  return (
    <div className="flex flex-wrap items-center gap-x-5 gap-y-3 rounded-2xl border border-border bg-surface px-5 py-4">
      {/* 自动刷新 — 与专业版同一开关 (realtime_quotes_enabled), 后台轮询由 quote service 负责 */}
      <button
        type="button"
        role="switch"
        aria-checked={enabled}
        onClick={() => handleToggle(!enabled)}
        disabled={toggle.isPending || qs?.realtime_allowed === false}
        className="flex h-11 items-center gap-3 rounded-xl px-1 text-[17px] transition-colors hover:bg-elevated disabled:cursor-not-allowed disabled:opacity-60"
      >
        {toggle.isPending ? (
          <Loader2 className="h-5 w-5 animate-spin text-secondary" aria-hidden="true" />
        ) : (
          <span
            className={`relative inline-flex h-7 w-12 shrink-0 items-center rounded-full border transition-colors ${
              enabled ? 'border-accent/50 bg-accent' : 'border-border bg-elevated'
            }`}
            aria-hidden="true"
          >
            <span
              className={`inline-block h-5 w-5 rounded-full border border-black/5 bg-white transition-transform ${
                enabled ? 'translate-x-[23px]' : 'translate-x-0.5'
              }`}
            />
          </span>
        )}
        自动刷新
      </button>

      <button
        type="button"
        onClick={() => manual.mutate()}
        disabled={manual.isPending}
        className="flex h-11 items-center gap-2 rounded-xl border border-border bg-base px-5 text-[17px] transition-colors hover:bg-elevated disabled:cursor-not-allowed disabled:opacity-60"
      >
        {manual.isPending ? (
          <Loader2 className="h-5 w-5 animate-spin text-secondary" aria-hidden="true" />
        ) : (
          <RotateCw className="h-5 w-5 text-secondary" aria-hidden="true" />
        )}
        {manual.isPending ? '获取中' : '刷新一下'}
      </button>

      <p className="text-[15px] leading-5 text-secondary" aria-live="polite">
        {manual.isPending
          ? '正在从数据源获取行情，请稍等'
          : qs?.realtime_allowed === false
          ? '当前数据源不支持实时行情'
          : enabled
            ? `自动更新中${modeLabel ? `（${modeLabel}）` : ''}`
            : '自动更新未开启'}
        {updated && (
          <>
            <span className="mx-2 text-border" aria-hidden="true">·</span>
            更新于 <span className="num">{updated}</span>
          </>
        )}
      </p>
    </div>
  )
}
