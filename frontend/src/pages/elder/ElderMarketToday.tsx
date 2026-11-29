import { useQuery } from '@tanstack/react-query'
import { Loader2 } from 'lucide-react'
import { api } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import { fmtPct, fmtPrice, priceColorClass } from '@/lib/format'

// 榜单行 change_pct 为小数口径 (与 enriched 一致, 见 dashboard/shared fmtStockPct)
function RankList({ title, rows }: { title: string; rows: { symbol: string; name?: string | null; close?: number | null; change_pct?: number | null }[] }) {
  const top = rows.slice(0, 5)
  return (
    <div className="min-w-0 flex-1 rounded-2xl border border-border bg-surface p-5">
      <h4 className="text-[17px] font-medium">{title}</h4>
      <ul className="mt-3 flex flex-col gap-1">
        {top.map((r, i) => (
          <li key={r.symbol} className="flex items-baseline gap-3 py-1">
            <span className="num w-5 shrink-0 text-[14px] text-muted">{i + 1}</span>
            <span className="min-w-0 flex-1 truncate text-[16px] leading-6">{r.name || r.symbol}</span>
            <span className="num shrink-0 text-[14px] text-muted">{fmtPrice(r.close)}</span>
            <span className={`num w-[76px] shrink-0 text-right text-[16px] font-medium ${priceColorClass(r.change_pct)}`}>
              {fmtPct(r.change_pct)}
            </span>
          </li>
        ))}
        {top.length === 0 && <li className="py-2 text-[15px] text-muted">暂无数据</li>}
      </ul>
    </div>
  )
}

/** 长辈版今日市场 — 涨跌家数/涨停跌停 + 涨跌幅前五, 数据与看板同源 (overviewMarket stock) */
export function ElderMarketToday() {
  // 不传日期 = 后端取最新交易日 (与看板首次进入同口径); SSE quotes_updated 会失效该前缀
  const { data, isLoading, isError } = useQuery({
    queryKey: QK.overviewMarket(undefined, 'stock'),
    queryFn: () => api.overviewMarket(undefined, 'stock'),
    staleTime: 5_000,
    placeholderData: (prev) => prev,
  })

  if (isLoading) {
    return (
      <div className="grid place-items-center gap-2 py-12">
        <Loader2 className="h-6 w-6 animate-spin text-muted" aria-hidden="true" />
        <span className="text-[16px] text-secondary">市场数据加载中</span>
      </div>
    )
  }
  if (isError || !data) {
    return (
      <p className="rounded-xl border border-border bg-surface px-5 py-6 text-center text-[16px] text-secondary">
        市场数据暂时拿不到，稍后再看
      </p>
    )
  }

  const { breadth, limit } = data

  return (
    <div className="flex flex-col gap-4">
      <div className="grid grid-cols-3 gap-px overflow-hidden rounded-2xl border border-border bg-border">
        <div className="bg-surface px-5 py-4">
          <div className="text-[15px] text-secondary">上涨家数</div>
          <div className="num mt-1 text-[30px] leading-9 text-bull">{breadth.up}</div>
        </div>
        <div className="bg-surface px-5 py-4">
          <div className="text-[15px] text-secondary">下跌家数</div>
          <div className="num mt-1 text-[30px] leading-9 text-bear">{breadth.down}</div>
        </div>
        <div className="bg-surface px-5 py-4">
          <div className="text-[15px] text-secondary">平盘</div>
          <div className="num mt-1 text-[30px] leading-9 text-foreground">{breadth.flat}</div>
        </div>
      </div>

      <p className="text-[17px] text-secondary">
        涨停 <span className="num text-[20px] text-bull">{limit.limit_up}</span>
        <span className="mx-2 text-border" aria-hidden="true">·</span>
        跌停 <span className="num text-[20px] text-bear">{limit.limit_down}</span>
        <span className="mx-2 text-border" aria-hidden="true">·</span>
        炸板 <span className="num text-[20px]">{limit.broken}</span>
      </p>

      <div className="flex flex-col gap-4 lg:flex-row">
        <RankList title="涨幅前五" rows={data.top_gainers} />
        <RankList title="跌幅前五" rows={data.top_losers} />
      </div>
    </div>
  )
}
