import { useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, Loader2, Plus, Search } from 'lucide-react'
import { api } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import { Modal } from '@/components/Modal'
import { toast } from '@/components/Toast'

interface Props {
  /** 当前自选 symbol 集合, 用于「已在自选」判定 */
  existing: Set<string>
  onClose: () => void
}

/** 长辈版添加自选 — 只搜境内场内标的 (stock,etf), 复用专业版同一搜索接口 */
export function ElderSearchDialog({ existing, onClose }: Props) {
  const [query, setQuery] = useState('')
  const inputRef = useRef<HTMLInputElement>(null)
  const qc = useQueryClient()
  const trimmed = query.trim()

  const search = useQuery({
    queryKey: QK.instrumentSearch(trimmed, 'stock,etf'),
    queryFn: () => api.instrumentSearch(trimmed, 20, 'stock,etf'),
    enabled: trimmed.length > 0,
    staleTime: 30_000,
  })

  const add = useMutation({
    mutationFn: (symbol: string) => api.watchlistAdd(symbol),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: QK.watchlistEnriched() })
      toast('已加入自选', 'success')
    },
    onError: (e) => toast(e instanceof Error ? e.message : '添加失败'),
  })

  const results = search.data?.results ?? []

  return (
    <Modal
      onClose={onClose}
      ariaLabel="添加自选"
      panelClassName="w-[92vw] max-w-xl bg-surface border border-border rounded-2xl shadow-xl"
      initialFocusRef={inputRef}
    >
      <div className="flex flex-col gap-4 p-6">
        <h2 className="text-[20px] font-semibold leading-7">添加自选</h2>
        <div className="relative">
          <Search
            className="pointer-events-none absolute left-4 top-1/2 h-5 w-5 -translate-y-1/2 text-muted"
            aria-hidden="true"
          />
          <input
            ref={inputRef}
            value={query}
            onChange={e => setQuery(e.target.value)}
            placeholder="输入代码或名称"
            aria-label="搜索股票"
            className="h-[52px] w-full rounded-xl border border-border bg-base pl-12 pr-4 text-[18px] leading-6 placeholder:text-muted"
          />
        </div>

        <div className="max-h-[46vh] overflow-y-auto" aria-live="polite">
          {trimmed.length === 0 ? (
            <p className="py-8 text-center text-[16px] text-secondary">
              输入 6 位代码或名称，如 001219 或 青岛食品
            </p>
          ) : search.isLoading ? (
            <div className="grid place-items-center gap-2 py-8">
              <Loader2 className="h-6 w-6 animate-spin text-muted" aria-hidden="true" />
              <span className="text-[15px] text-secondary">搜索中</span>
            </div>
          ) : results.length === 0 ? (
            <p className="py-8 text-center text-[16px] text-secondary">
              没有找到，试试别的名称或代码
            </p>
          ) : (
            <ul className="flex flex-col gap-1">
              {results.map(r => {
                const added = existing.has(r.symbol)
                return (
                  <li
                    key={r.symbol}
                    className="flex items-center justify-between gap-3 rounded-xl px-3 py-2.5"
                  >
                    <div className="min-w-0">
                      <div className="truncate text-[18px] leading-6">
                        {r.name}
                        {r.asset_type === 'etf' && (
                          <span className="ml-2 text-[13px] text-muted">场内基金</span>
                        )}
                      </div>
                      <div className="num text-[14px] leading-5 text-muted">{r.symbol}</div>
                    </div>
                    <button
                      type="button"
                      onClick={() => add.mutate(r.symbol)}
                      disabled={added || add.isPending}
                      className={`flex h-10 shrink-0 items-center gap-1.5 rounded-lg px-4 text-[16px] transition-colors ${
                        added
                          ? 'cursor-default bg-elevated text-muted'
                          : 'bg-foreground text-white hover:bg-foreground/85'
                      } disabled:cursor-not-allowed`}
                    >
                      {added ? (
                        <>
                          <Check className="h-4 w-4" aria-hidden="true" />
                          已在自选
                        </>
                      ) : (
                        <>
                          <Plus className="h-4 w-4" aria-hidden="true" />
                          添加
                        </>
                      )}
                    </button>
                  </li>
                )
              })}
            </ul>
          )}
        </div>
      </div>
    </Modal>
  )
}
