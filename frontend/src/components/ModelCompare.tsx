import { useState } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { Scale, Loader2, AlertCircle, Timer, Coins, Search } from 'lucide-react'
import { apiFetch } from '../lib/api'

interface CompareResult {
  model: string
  label: string
  answer: string
  error: string | null
  first_text_seconds: number | null
  total_seconds: number
  tool_calls: { tool: string; query: string }[]
  api_calls: number
  input_tokens: number
  output_tokens: number
  cost_usd: number | null
  served_model: string | null
}

interface CompareResponse {
  question: string
  effort: string
  current_model: string
  current_effort: string
  results: CompareResult[]
}

interface Round extends CompareResponse {
  id: number
}

const EFFORTS: { value: string; label: string }[] = [
  { value: 'low', label: '淺（最快）' },
  { value: 'medium', label: '中（預設）' },
  { value: 'high', label: '深（最仔細）' },
]

const TOOL_LABELS: Record<string, string> = {
  search_knowledge_base: '搜尋知識庫',
  query_structured_database: '全文件統計',
  search_web_fallback: '網路搜尋',
  delegate_to_document_subagent: '整份文件分析',
}

const usd = (n: number) => `US$${n.toFixed(n < 0.1 ? 4 : 2)}`

// 管理員專用：同一個問題同時交給 Sonnet 與 Opus 回答，並排比較答案、速度與費用
export function ModelCompare({ accessToken }: { accessToken: string }) {
  const [question, setQuestion] = useState('')
  const [effort, setEffort] = useState('medium')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [rounds, setRounds] = useState<Round[]>([])

  const run = async () => {
    const q = question.trim()
    if (!q || busy) return
    setBusy(true)
    setError(null)
    try {
      const res = await apiFetch<CompareResponse>('/api/admin/compare-models', accessToken, {
        method: 'POST',
        body: JSON.stringify({ question: q, effort }),
      })
      setRounds((prev) => [{ ...res, id: Date.now() }, ...prev])
      setQuestion('')
    } catch (e: any) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  // 各型號累計（只算成功的回答）
  const totals = new Map<string, { label: string; n: number; first: number; total: number; cost: number }>()
  for (const r of rounds) {
    for (const x of r.results) {
      if (x.error) continue
      const t = totals.get(x.model) ?? { label: x.label, n: 0, first: 0, total: 0, cost: 0 }
      t.n += 1
      t.first += x.first_text_seconds ?? x.total_seconds
      t.total += x.total_seconds
      t.cost += x.cost_usd ?? 0
      totals.set(x.model, t)
    }
  }

  return (
    <section className="rounded-2xl bg-slate-900/60 border border-slate-800 p-5 space-y-4">
      <div>
        <h2 className="text-base font-semibold text-white flex items-center gap-2">
          <Scale className="w-4 h-4 text-indigo-400" /> 型號比較
        </h2>
        <p className="text-sm text-slate-400 mt-1">
          輸入一個社友會問的問題，系統會同時用 Sonnet 5.6 和 Opus 5.6 各回答一次，方便比較答案、速度與費用。
          每按一次會實際花費 API 額度；測試內容不會存進對話紀錄。這裡以管理員身分查詢，看得到所有文件。
        </p>
      </div>

      <div className="space-y-3">
        <textarea
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) run()
          }}
          rows={2}
          placeholder="例如：松青社有誰得獎？"
          className="w-full px-3.5 py-2.5 rounded-xl bg-slate-950 border border-slate-800 text-slate-100 text-sm placeholder-slate-600 focus:outline-none focus:border-indigo-500"
        />
        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-2 text-sm text-slate-300">
            思考深度
            <select
              value={effort}
              onChange={(e) => setEffort(e.target.value)}
              className="px-2.5 py-2 rounded-lg bg-slate-950 border border-slate-800 text-slate-100 text-sm focus:outline-none focus:border-indigo-500"
            >
              {EFFORTS.map((e) => (
                <option key={e.value} value={e.value}>{e.label}</option>
              ))}
            </select>
          </label>
          <button
            onClick={run}
            disabled={busy || !question.trim()}
            className="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 disabled:cursor-not-allowed text-white text-sm font-medium flex items-center gap-2 transition cursor-pointer"
          >
            {busy ? <Loader2 className="w-4 h-4 animate-spin" /> : <Scale className="w-4 h-4" />}
            {busy ? '兩個型號回答中…' : '開始比較'}
          </button>
        </div>
      </div>

      {error && (
        <div className="p-3 rounded-xl bg-red-500/10 border border-red-500/30 text-red-300 text-sm flex items-start gap-2">
          <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" /><span>{error}</span>
        </div>
      )}

      {totals.size > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <caption className="text-left text-xs text-slate-500 pb-2">
              本次測試累計（共 {rounds.length} 題；重新整理頁面後歸零）
            </caption>
            <thead>
              <tr className="text-left text-xs text-slate-400 border-b border-slate-800">
                <th className="py-2 pr-4 font-medium">型號</th>
                <th className="py-2 pr-4 font-medium">成功題數</th>
                <th className="py-2 pr-4 font-medium">平均幾秒開始出字</th>
                <th className="py-2 pr-4 font-medium">平均總秒數</th>
                <th className="py-2 pr-4 font-medium">平均每題費用</th>
                <th className="py-2 font-medium">累計費用</th>
              </tr>
            </thead>
            <tbody className="text-slate-200 tabular-nums">
              {[...totals.entries()].map(([model, t]) => (
                <tr key={model} className="border-b border-slate-800/60">
                  <td className="py-2 pr-4 font-medium">{t.label}</td>
                  <td className="py-2 pr-4">{t.n}</td>
                  <td className="py-2 pr-4">{(t.first / t.n).toFixed(1)} 秒</td>
                  <td className="py-2 pr-4">{(t.total / t.n).toFixed(1)} 秒</td>
                  <td className="py-2 pr-4">{usd(t.cost / t.n)}</td>
                  <td className="py-2">{usd(t.cost)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="text-xs text-slate-500 mt-2">費用依公開牌價估算，實際以 Claude 主控台的帳單為準。</p>
        </div>
      )}

      {rounds.map((r) => (
        <div key={r.id} className="space-y-3 pt-2 border-t border-slate-800">
          <p className="text-sm text-slate-300">
            <span className="text-slate-500">問題：</span>{r.question}
            <span className="text-slate-500 ml-2">（思考深度：{EFFORTS.find((e) => e.value === r.effort)?.label ?? r.effort}）</span>
          </p>
          <div className="grid gap-4 lg:grid-cols-2">
            {r.results.map((x) => (
              <div key={x.model} className="rounded-xl bg-slate-950 border border-slate-800 p-4 space-y-3 min-w-0">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-sm font-semibold text-white">{x.label}</h3>
                  {!x.error && (
                    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-300 tabular-nums">
                      <span className="inline-flex items-center gap-1">
                        <Timer className="w-3.5 h-3.5 text-slate-500" />
                        {x.first_text_seconds ?? '—'} 秒開始出字／共 {x.total_seconds} 秒
                      </span>
                      {x.cost_usd !== null && (
                        <span className="inline-flex items-center gap-1">
                          <Coins className="w-3.5 h-3.5 text-slate-500" />{usd(x.cost_usd)}
                        </span>
                      )}
                    </div>
                  )}
                </div>
                {x.error ? (
                  <div className="p-3 rounded-lg bg-red-500/10 border border-red-500/30 text-red-300 text-sm flex items-start gap-2">
                    <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" /><span>{x.error}</span>
                  </div>
                ) : (
                  <>
                    {x.tool_calls.length > 0 && (
                      <p className="text-xs text-slate-500 flex items-start gap-1.5">
                        <Search className="w-3.5 h-3.5 shrink-0 mt-0.5" />
                        <span>
                          {x.tool_calls.map((t, i) => (
                            <span key={i}>
                              {i > 0 && '、'}
                              {TOOL_LABELS[t.tool] ?? t.tool}{t.query ? `「${t.query}」` : ''}
                            </span>
                          ))}
                        </span>
                      </p>
                    )}
                    <div className="text-sm text-slate-200 leading-relaxed space-y-2 overflow-x-auto [&_strong]:text-white [&_ul]:list-disc [&_ul]:pl-5 [&_ol]:list-decimal [&_ol]:pl-5 [&_li]:my-0.5 [&_a]:text-indigo-300 [&_a]:underline [&_table]:w-full [&_thead]:bg-slate-900 [&_th]:text-left [&_th]:px-3 [&_th]:py-2 [&_th]:text-white [&_td]:px-3 [&_td]:py-2 [&_td]:border-t [&_td]:border-slate-800">
                      <ReactMarkdown remarkPlugins={[remarkGfm]}>{x.answer || '（沒有回答內容）'}</ReactMarkdown>
                    </div>
                    <p className="text-xs text-slate-600 tabular-nums">
                      呼叫 {x.api_calls} 次・輸入 {x.input_tokens.toLocaleString()}・輸出 {x.output_tokens.toLocaleString()} tokens
                      {x.served_model && x.served_model !== x.model ? `・實際由 ${x.served_model} 回答` : ''}
                    </p>
                  </>
                )}
              </div>
            ))}
          </div>
        </div>
      ))}
    </section>
  )
}
