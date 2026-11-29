import { useEffect, useMemo, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, Loader2, Trash2 } from 'lucide-react'
import { api } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import { klineDailyQueryOptions } from '@/lib/kline'
import { StockDailyKChart, getDefaultRange, toOHLC } from '@/components/StockDailyKChart'
import { StockIntradayChart } from '@/components/StockIntradayChart'
import { fmtBigNum, fmtPct, fmtPrice, fmtVolume, priceColorClass } from '@/lib/format'
import { toast } from '@/components/Toast'
import { ElderAiAnalysis } from './ElderAiAnalysis'

interface Props {
  /** 自选 enriched 行 (含现价/涨跌幅/名称) */
  row: any
  onClose: () => void
}

// 键值统计格 — 标签一行 + 数值一行, 三列网格铺开, 数字右对齐等宽
function StatCell({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-xl border border-border bg-surface px-4 py-3">
      <div className="text-[14px] leading-5 text-secondary">{label}</div>
      <div className="num mt-1 text-right text-[19px] leading-7">{value}</div>
    </div>
  )
}

/** 长辈版个股详情 — 大字现价 + 分时/日K + 关键数字, 与专业版共用同一批图表与查询 */
export function ElderStockDetail({ row, onClose }: Props) {
  const symbol: string = row.symbol
  const qc = useQueryClient()

  // 日K查询与专业版同一 cache key/配置 (klineDailyQueryOptions), 不发第二套请求
  const dateRange = useMemo(() => getDefaultRange(), [])
  const kline = useQuery({ ...klineDailyQueryOptions(symbol, dateRange), enabled: !!symbol })
  const rows = useMemo(() => toOHLC(kline.data?.rows ?? []), [kline.data?.rows])

  // 与 StockPanel 同口径: 未选日期时自动选中最新交易日; 昨收缩外推
  const [selectedDate, setSelectedDate] = useState<string | null>(null)
  useEffect(() => {
    if (!selectedDate && rows.length > 0) setSelectedDate(rows[rows.length - 1].date)
  }, [selectedDate, rows])
  const selectedIdx = selectedDate ? rows.findIndex(r => r.date === selectedDate) : -1
  const selectedRow = selectedIdx >= 0 ? rows[selectedIdx] : undefined
  const prevClose = selectedIdx > 0
    ? rows[selectedIdx - 1].close
    : rows.length >= 2
      ? rows[rows.length - 2].close
      : undefined

  const pct = typeof row.change_pct === 'number' ? row.change_pct : null
  const cls = priceColorClass(pct)

  // 移出自选 — 两步确认: 点一次变「再点一次确认」, 4 秒不点自动还原, 防误触
  const [confirming, setConfirming] = useState(false)
  const confirmTimer = useRef<ReturnType<typeof setTimeout>>()
  const remove = useMutation({
    mutationFn: () => api.watchlistRemove(symbol),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: QK.watchlistEnriched() })
      toast('已移出自选', 'success')
      onClose()
    },
    onError: (e) => toast(e instanceof Error ? e.message : '移除失败'),
  })
  useEffect(() => () => clearTimeout(confirmTimer.current), [])
  const handleRemove = () => {
    if (!confirming) {
      setConfirming(true)
      clearTimeout(confirmTimer.current)
      confirmTimer.current = setTimeout(() => setConfirming(false), 4000)
      return
    }
    clearTimeout(confirmTimer.current)
    setConfirming(false)
    remove.mutate()
  }

  const turnoverRate = typeof row.turnover_rate === 'number' ? `${row.turnover_rate.toFixed(2)}%` : '—'

  return (
    <section aria-label={`${row.name || symbol} 详情`} className="flex flex-col gap-4">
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
          <div className="truncate text-[20px] font-medium leading-7">{row.name || symbol}</div>
          <div className="num text-[14px] leading-5 text-muted">{symbol}</div>
        </div>
      </div>

      <div className="flex flex-wrap items-baseline gap-x-6 gap-y-2 rounded-2xl border border-border bg-surface px-6 py-5">
        <span className={`num text-[44px] leading-none tracking-tight ${cls}`}>{fmtPrice(row.close)}</span>
        <span className={`num text-[26px] font-semibold leading-none ${cls}`}>{fmtPct(pct)}</span>
        <span className="text-[16px] text-secondary">
          较昨收 <span className="num">{fmtPrice(row.change_amount)}</span>
        </span>
      </div>

      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
        <StatCell label="今开" value={fmtPrice(row.open)} />
        <StatCell label="最高" value={fmtPrice(row.high)} />
        <StatCell label="最低" value={fmtPrice(row.low)} />
        <StatCell label="成交量" value={fmtVolume(row.volume)} />
        <StatCell label="成交额" value={fmtBigNum(row.amount)} />
        <StatCell label="换手率" value={turnoverRate} />
      </div>

      <ElderAiAnalysis symbol={symbol} />

      {selectedDate && (
        <StockIntradayChart
          symbol={symbol}
          date={selectedDate}
          prevClose={prevClose}
          dailySummary={selectedRow}
          height={360}
        />
      )}

      <StockDailyKChart
        symbol={symbol}
        dateRange={dateRange}
        height={400}
        showIndicatorControls={false}
        showMarkerToggle={false}
        showLimitMarkers={false}
      />

      <div className="flex justify-end">
        <button
          type="button"
          onClick={handleRemove}
          disabled={remove.isPending}
          className={`flex h-12 items-center gap-2 rounded-xl border px-5 text-[17px] transition-colors ${
            confirming
              ? 'border-danger bg-danger text-white hover:opacity-90'
              : 'border-border bg-surface text-danger hover:bg-elevated'
          } disabled:cursor-not-allowed disabled:opacity-60`}
        >
          {remove.isPending ? (
            <Loader2 className="h-5 w-5 animate-spin" aria-hidden="true" />
          ) : (
            <Trash2 className="h-5 w-5" aria-hidden="true" />
          )}
          {confirming ? '再点一次确认移除' : '移出自选'}
        </button>
      </div>
    </section>
  )
}
