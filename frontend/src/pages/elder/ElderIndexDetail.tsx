import { useEffect, useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { ArrowLeft } from 'lucide-react'
import { api, type IndexQuote, type KlineRow, type MinuteKlineRow } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import { useCapabilities } from '@/lib/useSharedQueries'
import { EChartsCandlestick, type OHLC } from '@/components/EChartsCandlestick'
import { EChartsIntraday } from '@/components/EChartsIntraday'
import { fmtPrice } from '@/lib/format'
import { indexPct, indexPctClass, indexValue } from './elderShared'

// 与指数页 defaultRange 同口径: 近 6 个月日K
function defaultRange() {
  const now = new Date()
  const end = now.toISOString().slice(0, 10)
  const s = new Date(now)
  s.setMonth(s.getMonth() - 6)
  return { start: s.toISOString().slice(0, 10), end }
}

function toOHLC(rows: KlineRow[]): OHLC[] {
  return rows
    .filter(r => r?.date != null && r.open != null && r.close != null)
    .map(r => ({
      date: String(r.date),
      open: Number(r.open),
      high: Number(r.high),
      low: Number(r.low),
      close: Number(r.close),
      volume: r.volume != null ? Number(r.volume) : 0,
    }))
}

interface Props {
  symbol: string
  name: string
  /** 报眼条已有的指数快照 (百分数口径 change_pct), 父组件随 SSE 刷新重渲染透传 */
  quote?: IndexQuote
  onClose: () => void
}

/** 长辈版指数详情 — 大字点位 + 分时/日K, 数据链与指数页完全同源 */
export function ElderIndexDetail({ symbol, name, quote, onClose }: Props) {
  const range = useMemo(() => defaultRange(), [])
  const caps = useCapabilities()
  // 分时数据依赖分钟K批量能力 (与指数页同一门控)
  const hasMinuteCap = !!caps.data?.capabilities?.['kline.minute.batch']

  const daily = useQuery({
    queryKey: QK.indexDaily(symbol, range.start, range.end),
    queryFn: () => api.indexDaily(symbol, 180, range),
    enabled: !!symbol,
    placeholderData: (prev) => prev,
  })

  const chartRows = useMemo(() => toOHLC(daily.data?.rows ?? []), [daily.data?.rows])

  // 与指数页同口径: 未选日期自动选中最新交易日; 昨收缩外推
  const [selectedDate, setSelectedDate] = useState<string | null>(null)
  useEffect(() => {
    setSelectedDate(null)
  }, [symbol])
  useEffect(() => {
    if (!selectedDate && chartRows.length > 0) setSelectedDate(chartRows[chartRows.length - 1].date)
  }, [selectedDate, chartRows])

  const minute = useQuery({
    queryKey: QK.indexMinute(symbol, selectedDate ?? ''),
    queryFn: () => api.indexMinute(symbol, selectedDate ?? undefined),
    enabled: !!symbol && !!selectedDate && hasMinuteCap,
  })
  const minuteRows: MinuteKlineRow[] = minute.data?.symbol === symbol
    && minute.data?.date === selectedDate && daily.data?.symbol === symbol
    ? minute.data.rows
    : []

  const selectedIdx = selectedDate ? chartRows.findIndex(r => r.date === selectedDate) : -1
  const prevClose = selectedIdx > 0
    ? chartRows[selectedIdx - 1].close
    : chartRows.length >= 2
      ? chartRows[chartRows.length - 2].close
      : undefined

  const value = indexValue(quote)
  const pct = quote?.change_pct
  const cls = indexPctClass(pct)

  return (
    <section aria-label={`${name} 走势`} className="flex flex-col gap-4">
      <div className="flex items-center gap-3">
        <button
          type="button"
          onClick={onClose}
          className="flex h-11 items-center gap-2 rounded-xl border border-border bg-surface px-4 text-[17px] transition-colors hover:bg-elevated"
        >
          <ArrowLeft className="h-5 w-5 text-secondary" aria-hidden="true" />
          返回
        </button>
        <div className="min-w-0">
          <div className="truncate text-[20px] font-medium leading-7">{name}</div>
          <div className="num text-[14px] leading-5 text-muted">{symbol}</div>
        </div>
      </div>

      <div className="flex flex-wrap items-baseline gap-x-6 gap-y-2 rounded-2xl border border-border bg-surface px-6 py-5">
        <span className={`num text-[44px] leading-none tracking-tight ${cls}`}>{fmtPrice(value)}</span>
        <span className={`num text-[26px] font-semibold leading-none ${cls}`}>{indexPct(pct)}</span>
      </div>

      {hasMinuteCap ? (
        minuteRows.length > 0 ? (
          <>
            <h3 className="text-[17px] font-medium text-secondary">
              分时 <span className="num text-[14px] text-muted">{selectedDate}</span>
            </h3>
            <EChartsIntraday
              key={`${symbol}:${selectedDate}`}
              data={minuteRows}
              height={300}
              prevClose={prevClose}
              date={selectedDate ?? undefined}
              showLimitLines={false}
              showAvgLine={false}
            />
          </>
        ) : (
          <p className="rounded-xl border border-border bg-surface px-5 py-6 text-center text-[16px] text-secondary">
            该日暂无分时数据
          </p>
        )
      ) : (
        <p className="rounded-xl border border-border bg-surface px-5 py-6 text-center text-[16px] text-secondary">
          指数分时数据不可用（数据源无分钟数据能力）
        </p>
      )}

      {chartRows.length > 0 ? (
        <>
          <h3 className="text-[17px] font-medium text-secondary">日K（近 6 个月）</h3>
          <EChartsCandlestick
            data={chartRows}
            height={400}
            showMA={true}
            showInfoBar={true}
            showMarkers={false}
            symbol={symbol}
            onDateClick={(date) => setSelectedDate(date)}
            visibleBars={48}
            activeIndicators={['vol']}
          />
        </>
      ) : (
        <p className="rounded-xl border border-border bg-surface px-5 py-6 text-center text-[16px] text-secondary">
          暂无日K数据
        </p>
      )}
    </section>
  )
}
