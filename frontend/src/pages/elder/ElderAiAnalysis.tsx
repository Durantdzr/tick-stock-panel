import { useEffect, useRef, useState } from 'react'
import { Loader2, RotateCw, Sparkles } from 'lucide-react'
import { api } from '@/lib/api'
import { MarkdownRenderer } from '@/components/financials/MarkdownRenderer'

type Phase = 'idle' | 'running' | 'done' | 'error'

/** 长辈版个股 AI 解读 — 与个股分析页同一流式接口 (stockAnalyzeStream),
 * 大字号 Markdown 呈现; 卸载/关闭时中断流, 不留后台请求 */
export function ElderAiAnalysis({ symbol }: { symbol: string }) {
  const [open, setOpen] = useState(false)
  const [content, setContent] = useState('')
  const [phase, setPhase] = useState<Phase>('idle')
  const [errMsg, setErrMsg] = useState('')
  const abortRef = useRef<AbortController | null>(null)

  // 卸载即中断: 长辈退出详情页不应继续消耗 LLM 流量
  useEffect(() => () => abortRef.current?.abort(), [])

  const run = async () => {
    abortRef.current?.abort()
    const ctrl = new AbortController()
    abortRef.current = ctrl
    setContent('')
    setErrMsg('')
    setPhase('running')
    setOpen(true)
    let received = false
    try {
      for await (const chunk of api.stockAnalyzeStream(symbol, '', ctrl.signal)) {
        if (ctrl.signal.aborted) return
        if (chunk.type === 'delta') {
          received = true
          setContent(prev => prev + (chunk.content ?? ''))
        } else if (chunk.type === 'error') {
          throw new Error(chunk.message || '分析失败')
        } else if (chunk.type === 'done') {
          break
        }
      }
      if (!received) throw new Error('分析未返回内容，请重试')
      setPhase('done')
    } catch (e) {
      if (ctrl.signal.aborted) return
      setPhase('error')
      setErrMsg(e instanceof Error ? e.message : '分析失败')
    }
  }

  const close = () => {
    abortRef.current?.abort()
    setOpen(false)
    setPhase('idle')
    setContent('')
    setErrMsg('')
  }

  return (
    <section aria-label="AI 解读" className="rounded-2xl border border-border bg-surface p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h3 className="text-[17px] font-medium">AI 解读</h3>
        <div className="flex items-center gap-2">
          {open && (
            <button
              type="button"
              onClick={close}
              className="flex h-10 items-center rounded-lg border border-border px-4 text-[15px] text-secondary transition-colors hover:bg-elevated"
            >
              收起
            </button>
          )}
          <button
            type="button"
            onClick={run}
            disabled={phase === 'running'}
            className="flex h-10 items-center gap-2 rounded-lg bg-foreground px-4 text-[15px] font-medium text-white transition-colors hover:bg-foreground/85 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {phase === 'running' ? (
              <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
            ) : phase === 'done' || phase === 'error' ? (
              <RotateCw className="h-4 w-4" aria-hidden="true" />
            ) : (
              <Sparkles className="h-4 w-4" aria-hidden="true" />
            )}
            {phase === 'running' ? '分析中' : phase === 'done' ? '重新解读' : '开始解读'}
          </button>
        </div>
      </div>

      {open && (
        <div className="mt-4 border-t border-border/60 pt-4">
          {phase === 'error' ? (
            <div className="flex flex-col gap-2">
              <p className="text-[16px] text-danger">{errMsg || 'AI 暂时不可用，请稍后再试'}</p>
              <button
                type="button"
                onClick={run}
                className="h-10 w-fit rounded-lg border border-border px-4 text-[15px] transition-colors hover:bg-elevated"
              >
                重试
              </button>
            </div>
          ) : (
            <>
              {content ? (
                <div className="text-[17px] leading-7 [&_p]:my-3">
                  <MarkdownRenderer content={content} />
                </div>
              ) : (
                <p className="flex items-center gap-2 text-[16px] text-secondary">
                  <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                  正在分析，请稍等
                </p>
              )}
              {phase === 'running' && content && (
                <p className="mt-2 flex items-center gap-2 text-[15px] text-muted">
                  <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                  还在继续写
                </p>
              )}
              <p className="mt-3 text-[14px] text-muted">AI 生成内容，仅供参考，不构成投资建议</p>
            </>
          )}
        </div>
      )}
    </section>
  )
}
