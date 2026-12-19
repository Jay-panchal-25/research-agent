import { useState } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { Copy, Check, FileDown, ExternalLink, Sparkles, BookOpen } from 'lucide-react'
import { getReportPdfUrl } from '../api'

export default function MessageItem({ message, isStreaming = false }) {
  const [copied, setCopied] = useState(false)
  const [showSources, setShowSources] = useState(false)

  const isUser = message.role === 'user'
  const meta = message.metadata || {}
  const sources = Array.isArray(meta.sources) ? meta.sources : []

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(message.content || '')
      setCopied(true)
      setTimeout(() => setCopied(false), 1800)
    } catch {
      // ignore clipboard errors
    }
  }

  if (isUser) {
    return (
      <div className="flex justify-end py-2">
        <div className="max-w-[82%] rounded-2xl bg-claude-bubble px-4 py-3 text-[15px] leading-relaxed text-claude-text shadow-xs dark:bg-claude-darkSurface dark:text-claude-darkText">
          <p className="whitespace-pre-wrap">{message.content}</p>
        </div>
      </div>
    )
  }

  return (
    <div className="group py-4">
      <div className="flex items-start gap-3.5">
        <div className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-claude-accent text-white shadow-sm">
          <Sparkles className="h-3.5 w-3.5" />
        </div>

        <div className="min-w-0 flex-1">
          <div className="claude-prose text-[15px] leading-7 text-claude-text dark:text-claude-darkText">
            <ReactMarkdown remarkPlugins={[remarkGfm]}>{message.content || ''}</ReactMarkdown>
            {isStreaming && (
              <span className="ml-0.5 inline-block h-4 w-1.5 animate-pulse rounded-xs bg-claude-accent align-middle" />
            )}
          </div>

          {/* Action bar for assistant response */}
          {!isStreaming && (
            <div className="mt-3 flex flex-wrap items-center gap-2">
            <button
              onClick={handleCopy}
              className="inline-flex items-center gap-1.5 rounded-lg border border-claude-border bg-claude-surface px-2.5 py-1 text-xs font-medium text-claude-muted transition hover:text-claude-text dark:border-claude-darkBorder dark:bg-claude-darkSurface dark:text-claude-darkMuted dark:hover:text-claude-darkText"
            >
              {copied ? <Check className="h-3.5 w-3.5 text-emerald-600" /> : <Copy className="h-3.5 w-3.5" />}
              <span>{copied ? 'Copied' : 'Copy'}</span>
            </button>

            {meta.has_pdf && meta.report_id && (
              <a
                href={getReportPdfUrl(meta.report_id)}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1.5 rounded-lg bg-claude-accent px-3 py-1 text-xs font-medium text-white shadow-sm transition hover:bg-claude-accentHover"
              >
                <FileDown className="h-3.5 w-3.5" />
                <span>Download Cited PDF</span>
              </a>
            )}

            {sources.length > 0 && (
              <button
                onClick={() => setShowSources((prev) => !prev)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-claude-border bg-claude-surface px-2.5 py-1 text-xs font-medium text-claude-muted transition hover:text-claude-text dark:border-claude-darkBorder dark:bg-claude-darkSurface dark:text-claude-darkMuted dark:hover:text-claude-darkText"
              >
                <BookOpen className="h-3.5 w-3.5 text-claude-accent" />
                <span>
                  {showSources ? 'Hide' : 'View'} {sources.length} Sources
                </span>
              </button>
            )}
            </div>
          )}

          {/* Expandable Sources Panel */}
          {showSources && sources.length > 0 && (
            <div className="mt-3 rounded-xl border border-claude-border bg-claude-surface p-3 dark:border-claude-darkBorder dark:bg-claude-darkSurface">
              <p className="mb-2 text-xs font-semibold uppercase tracking-wider text-claude-muted dark:text-claude-darkMuted">
                Verified References
              </p>
              <ul className="space-y-1.5">
                {sources.map((src, idx) => (
                  <li key={idx} className="flex items-start gap-2 text-xs">
                    <span className="mt-0.5 rounded bg-claude-accentSoft px-1.5 py-0.5 font-mono text-[10px] font-semibold text-claude-accent dark:bg-claude-darkAccentSoft">
                      [{src.n ?? idx + 1}]
                    </span>
                    <a
                      href={src.url}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 text-claude-text underline-offset-2 hover:text-claude-accent hover:underline dark:text-claude-darkText"
                    >
                      <span className="line-clamp-1">{src.title || src.url}</span>
                      <ExternalLink className="h-3 w-3 shrink-0 opacity-60" />
                    </a>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
