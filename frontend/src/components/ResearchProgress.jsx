import { CheckCircle2, Loader2, Search, ShieldCheck, FileText, BrainCircuit } from 'lucide-react'

const STAGES = [
  { key: 'routing', label: 'Routing', icon: BrainCircuit },
  { key: 'planning', label: 'Planning', icon: BrainCircuit },
  { key: 'researching', label: 'Researching', icon: Search },
  { key: 'critiquing', label: 'Critiquing', icon: ShieldCheck },
  { key: 'verifying', label: 'Verifying', icon: ShieldCheck },
  { key: 'writing', label: 'Writing', icon: FileText },
]

export default function ResearchProgress({ job }) {
  if (!job || job.status === 'done' || job.status === 'error') return null

  const currentIndex = STAGES.findIndex((s) => s.key === job.stage)

  return (
    <div className="my-4 rounded-2xl border border-claude-border bg-claude-surface p-4 shadow-sm dark:border-claude-darkBorder dark:bg-claude-darkSurface">
      <div className="flex items-center gap-3">
        <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-claude-accentSoft text-claude-accent dark:bg-claude-darkAccentSoft">
          <Loader2 className="h-4 w-4 animate-spin" />
        </div>
        <div className="min-w-0 flex-1">
          <p className="text-sm font-medium text-claude-text dark:text-claude-darkText">
            {job.stage_label || 'Working on your request...'}
          </p>
          {job.intent && (
            <p className="text-xs text-claude-muted dark:text-claude-darkMuted">
              Mode: <span className="capitalize">{job.intent}</span>
              {job.depth ? ` (${job.depth})` : ''}
            </p>
          )}
        </div>
      </div>

      {/* Stage pills */}
      <div className="mt-3 flex flex-wrap gap-1.5">
        {STAGES.map((stage, idx) => {
          const isDone = currentIndex > idx
          const isActive = currentIndex === idx
          return (
            <span
              key={stage.key}
              className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-medium transition ${
                isActive
                  ? 'bg-claude-accent text-white'
                  : isDone
                    ? 'bg-claude-accentSoft text-claude-accent dark:bg-claude-darkAccentSoft'
                    : 'bg-claude-bubble text-claude-muted dark:bg-claude-darkBg dark:text-claude-darkMuted'
              }`}
            >
              {isDone && <CheckCircle2 className="h-3 w-3" />}
              {stage.label}
            </span>
          )
        })}
      </div>

      {/* Planned sub-questions */}
      {Array.isArray(job.sub_questions) && job.sub_questions.length > 0 && (
        <div className="mt-3 border-t border-claude-border pt-2.5 dark:border-claude-darkBorder">
          <p className="mb-1 text-[11px] font-medium uppercase tracking-wider text-claude-muted dark:text-claude-darkMuted">
            Investigating Sub-Questions
          </p>
          <ul className="space-y-1">
            {job.sub_questions.map((q, i) => (
              <li key={i} className="text-xs text-claude-muted dark:text-claude-darkMuted">
                • {q}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}
