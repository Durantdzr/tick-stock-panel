import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { Loader2, LogOut, Plus, RotateCw } from 'lucide-react'
import { api, type IndexQuote } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import { usePreferences } from '@/lib/useSharedQueries'
import { useQuoteStream } from '@/lib/useQuoteStream'
import { CORE_INDEXES } from '@/components/Layout'
import { ToastContainer } from '@/components/Toast'
import { AlertToastContainer } from '@/components/AlertToast'
import { getTheme, setTheme } from '@/lib/theme'
import { fmtPct, fmtPrice, priceColorClass } from '@/lib/format'
import { isAShareRow, indexPct, indexPctClass, indexValue } from './elderShared'
import { ElderStockDetail } from './ElderStockDetail'
import { ElderSearchDialog } from './ElderSearchDialog'
import { ElderIndexDetail } from './ElderIndexDetail'
import { ElderMarketToday } from './ElderMarketToday'
import { ElderAlertsList } from './ElderAlertsList'
import { ElderRealtimeBar } from './ElderRealtimeBar'
import './elder.css'

// 视图状态机: 列表(分节单页) / 个股详情 / 指数详情, 详情替换内容区, 报眼指数条常驻
type ElderView =
  | { kind: 'list' }
  | { kind: 'stock'; symbol: string }
  | { kind: 'index'; symbol: string }

function SectionTitle({ children }: { children: React.ReactNode }) {
  return <h2 className="text-[20px] font-semibold leading-7">{children}</h2>
}

// 报眼指数条 — 核心四只与后端 index_const.py 单一权威对齐, 复用专业版同一查询;
// 点卡片进入指数大字走势详情
function ElderIndexStrip({
  rows,
  onOpen,
}: {
  rows: IndexQuote[] | undefined
  onOpen: (symbol: string) => void
}) {
  const bySymbol = new Map((rows ?? []).map(q => [q.symbol, q]))
  return (
    <section
      aria-label="大盘指数"
      className="grid grid-cols-2 gap-px overflow-hidden rounded-2xl border border-border bg-border lg:grid-cols-4"
    >
      {CORE_INDEXES.map(item => {
        const q = bySymbol.get(item.symbol)
        const pct = q?.change_pct
        const cls = indexPctClass(pct)
        return (
          <button
            key={item.symbol}
            type="button"
            onClick={() => onOpen(item.symbol)}
            className="bg-surface px-5 py-4 text-left transition-colors hover:bg-elevated/60"
          >
            <div className="text-[16px] leading-6 text-secondary">{item.name}</div>
            <div className={`num mt-1 text-[26px] leading-8 ${cls}`}>{fmtPrice(indexValue(q))}</div>
            <div className={`num mt-0.5 text-[16px] leading-6 ${cls}`}>{indexPct(pct)}</div>
          </button>
        )
      })}
    </section>
  )
}

// 自选大卡片 — 名称/代码一行, 现价大数字 + 涨跌幅, 较昨收给参照
function ElderQuoteCard({ row, onOpen }: { row: any; onOpen: () => void }) {
  const pct = typeof row?.change_pct === 'number' ? row.change_pct : null
  const cls = priceColorClass(pct)
  return (
    <button
      type="button"
      onClick={onOpen}
      className="flex min-h-[128px] flex-col justify-between rounded-2xl border border-border bg-surface p-5 text-left transition-colors hover:bg-elevated/60"
    >
      <div className="flex items-baseline justify-between gap-3">
        <span className="truncate text-[20px] font-medium leading-7">{row?.name || row?.symbol}</span>
        <span className="num shrink-0 text-[14px] leading-5 text-muted">{row?.symbol}</span>
      </div>
      <div className="mt-3 flex items-baseline gap-4">
        <span className={`num text-[34px] leading-none tracking-tight ${cls}`}>{fmtPrice(row?.close)}</span>
        <span className={`num text-[22px] font-semibold leading-none ${cls}`}>{fmtPct(pct)}</span>
      </div>
      <div className="mt-3 text-[15px] leading-5 text-secondary">
        较昨收 <span className="num">{fmtPrice(row?.change_amount)}</span>
        <span className="mx-2 text-border" aria-hidden="true">·</span>
        今开 <span className="num">{fmtPrice(row?.open)}</span>
      </div>
    </button>
  )
}

export function ElderApp() {
  const [view, setView] = useState<ElderView>({ kind: 'list' })
  const [searchOpen, setSearchOpen] = useState(false)
  const { data: prefs } = usePreferences()
  const navigate = useNavigate()

  // 长辈版固定亮色纸面: 进入时切 light (图表调色板随之匹配), 退出时恢复原主题。
  // 走同一 setTheme 通道, html.dark class 与 localStorage 保持一致, 不另建机制。
  // prev 存 ref: 退出按钮先显式恢复再 navigate (SPA 内跳转才触发 unmount 清理)。
  const prevThemeRef = useRef<'dark' | 'light'>(getTheme())
  useEffect(() => {
    const prev = prevThemeRef.current
    if (prev !== 'light') setTheme('light')
    return () => {
      if (prev !== 'light') setTheme(prev)
    }
  }, [])
  const exitElder = () => {
    if (prevThemeRef.current !== 'light') setTheme(prevThemeRef.current)
    navigate('/')
  }

  // 与专业版同一份 SSE hook: 行情失效 + 监控告警 toast, 不建第二套连接
  useQuoteStream(!!prefs?.realtime_quotes_enabled, prefs?.sse_refresh_pages)

  const enriched = useQuery({
    queryKey: QK.watchlistEnriched(),
    queryFn: () => api.watchlistEnriched(),
  })

  // 报眼指数数据提升到本层: 指数详情直接复用同一份快照
  const indexQuotes = useQuery({
    queryKey: [...QK.indexQuotes, 'elder'] as const,
    queryFn: () => api.indexQuotes(CORE_INDEXES.map(p => p.symbol)),
    placeholderData: (prev) => prev,
  })
  const quoteBySymbol = useMemo(
    () => new Map((indexQuotes.data?.rows ?? []).map(q => [q.symbol, q])),
    [indexQuotes.data?.rows],
  )

  const rows = useMemo(
    () => (enriched.data?.rows ?? []).filter(isAShareRow),
    [enriched.data],
  )
  // 行情日期: 按资产类型取股票口径, 旧后端缺 dates 时退回全局 as_of
  const quoteDate = enriched.data?.dates?.stock ?? enriched.data?.as_of ?? null

  const selectedRow = view.kind === 'stock'
    ? rows.find(r => r.symbol === view.symbol)
    : undefined
  const indexName = view.kind === 'index'
    ? CORE_INDEXES.find(p => p.symbol === view.symbol)?.name
    : undefined

  // 详情打开但行已被移除 (自选中删除后 enriched 刷新) → 自动退回列表
  useEffect(() => {
    if (view.kind === 'stock' && enriched.isSuccess && !selectedRow) {
      setView({ kind: 'list' })
    }
  }, [view.kind, enriched.isSuccess, selectedRow])

  return (
    <div className="elder-root">
      <div className="mx-auto flex min-h-full max-w-6xl flex-col gap-5 px-5 py-6 sm:px-8">
        <header className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-[26px] font-semibold leading-9">A股看盘</h1>
            <p className="mt-1 text-[15px] leading-5 text-secondary">
              行情日期 <span className="num">{quoteDate ?? '--'}</span>
            </p>
          </div>
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => setSearchOpen(true)}
              className="flex h-12 items-center gap-2 rounded-xl bg-foreground px-5 text-[17px] font-medium text-white transition-colors hover:bg-foreground/85"
            >
              <Plus className="h-5 w-5" aria-hidden="true" />
              添加自选
            </button>
            <button
              type="button"
              onClick={exitElder}
              className="flex h-12 items-center gap-2 rounded-xl border border-border bg-surface px-5 text-[17px] text-foreground transition-colors hover:bg-elevated"
            >
              <LogOut className="h-5 w-5 text-secondary" aria-hidden="true" />
              退出长辈版
            </button>
          </div>
        </header>

        {/* 实时刷新置顶: 长辈最常找的开关放最上面 */}
        <ElderRealtimeBar />

        <ElderIndexStrip
          rows={indexQuotes.data?.rows}
          onOpen={symbol => setView({ kind: 'index', symbol })}
        />

        {view.kind === 'stock' && selectedRow ? (
          <ElderStockDetail
            key={selectedRow.symbol}
            row={selectedRow}
            onClose={() => setView({ kind: 'list' })}
          />
        ) : view.kind === 'index' && indexName ? (
          <ElderIndexDetail
            key={view.symbol}
            symbol={view.symbol}
            name={indexName}
            quote={quoteBySymbol.get(view.symbol)}
            onClose={() => setView({ kind: 'list' })}
          />
        ) : (
          <>
            <main aria-label="自选股列表">
              <div className="mb-3 flex items-baseline justify-between">
                <SectionTitle>自选行情</SectionTitle>
                <span className="num text-[14px] text-muted">{rows.length} 只</span>
              </div>
              {enriched.isLoading ? (
                <div className="grid place-items-center gap-3 py-20">
                  <Loader2 className="h-8 w-8 animate-spin text-muted" aria-hidden="true" />
                  <span className="text-[18px] text-secondary">行情加载中</span>
                </div>
              ) : enriched.isError ? (
                <div className="grid place-items-center gap-4 py-20">
                  <span className="text-[20px] font-medium">行情加载失败</span>
                  <button
                    type="button"
                    onClick={() => enriched.refetch()}
                    className="flex h-12 items-center gap-2 rounded-xl border border-border bg-surface px-6 text-[17px] transition-colors hover:bg-elevated"
                  >
                    <RotateCw className="h-5 w-5 text-secondary" aria-hidden="true" />
                    重试
                  </button>
                </div>
              ) : rows.length === 0 ? (
                <div className="grid place-items-center gap-2 rounded-2xl border border-border bg-surface py-16 text-center">
                  <span className="text-[20px] font-medium">自选列表还是空的</span>
                  <span className="text-[16px] text-secondary">
                    点右上角「添加自选」，输入股票代码或名称加入
                  </span>
                </div>
              ) : (
                <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                  {rows.map(row => (
                    <ElderQuoteCard
                      key={row.symbol}
                      row={row}
                      onOpen={() => setView({ kind: 'stock', symbol: row.symbol })}
                    />
                  ))}
                </div>
              )}
            </main>

            <section aria-label="今日市场">
              <div className="mb-3">
                <SectionTitle>今日市场</SectionTitle>
              </div>
              <ElderMarketToday />
            </section>

            <section aria-label="最近提醒">
              <div className="mb-3">
                <SectionTitle>最近提醒</SectionTitle>
              </div>
              <ElderAlertsList />
            </section>
          </>
        )}
      </div>

      {searchOpen && (
        <ElderSearchDialog
          existing={new Set(rows.map(r => r.symbol as string))}
          onClose={() => setSearchOpen(false)}
        />
      )}
      <ToastContainer />
      <AlertToastContainer />
    </div>
  )
}
