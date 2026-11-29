// 长辈版共享判别与格式化 — 数据口径与 CONTRIBUTING §3.1 对齐
import type { IndexQuote } from '@/lib/api'

// A股判别: enriched 的 asset_type 只有 stock/etf/index 三值, crypto 行落默认
// 'stock' (watchlist.py 的 asset_map 仅显式标注 etf/index) — 代码后缀才是市场
// 判别依据 (A股入库即带 .SH/.SZ/.BJ)。两者同时满足才视为境内场内标的。
const A_SHARE_SYMBOL_RE = /\.(SH|SZ|BJ)$/

export function isAShareRow(row: any): boolean {
  const t = row?.asset_type
  if (t !== 'stock' && t !== 'etf') return false
  return typeof row?.symbol === 'string' && A_SHARE_SYMBOL_RE.test(row.symbol)
}

// 指数行情缓存 (/api/intraday/indices) 的涨跌幅为百分数口径, 直接格式化, 不走 fmtPct
export function indexPct(v: number | null | undefined): string {
  if (v == null || Number.isNaN(Number(v))) return '--'
  return `${Number(v) >= 0 ? '+' : ''}${Number(v).toFixed(2)}%`
}

export function indexPctClass(v: number | null | undefined): string {
  if (v == null || Number.isNaN(Number(v))) return 'text-muted'
  const n = Number(v)
  if (n === 0) return 'text-foreground'
  return n > 0 ? 'text-bull' : 'text-bear'
}

export function indexValue(q: IndexQuote | undefined): number | null | undefined {
  return q?.last_price ?? q?.close
}
