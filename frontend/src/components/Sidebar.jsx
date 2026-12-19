import {
  MessageSquarePlus,
  Moon,
  Sun,
  Trash2,
  PanelLeftClose,
  Sparkles,
  CircleDot,
} from 'lucide-react'

export default function Sidebar({
  sessions,
  activeSessionId,
  onSelectSession,
  onNewChat,
  onDeleteSession,
  darkMode,
  onToggleDark,
  isOpen,
  onClose,
  backendOk,
}) {
  if (!isOpen) return null

  return (
    <aside className="flex h-full w-64 shrink-0 flex-col border-r border-claude-border bg-claude-sidebar text-claude-text dark:border-claude-darkBorder dark:bg-claude-darkSidebar dark:text-claude-darkText">
      {/* Header */}
      <div className="flex items-center justify-between px-4 py-3.5">
        <div className="flex items-center gap-2">
          <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-claude-accent text-white shadow-sm">
            <Sparkles className="h-4 w-4" />
          </div>
          <span className="font-serif text-lg font-medium tracking-tight">Research</span>
        </div>
        <button
          onClick={onClose}
          title="Collapse sidebar"
          className="rounded-lg p-1.5 text-claude-muted transition hover:bg-black/5 hover:text-claude-text dark:text-claude-darkMuted dark:hover:bg-white/5 dark:hover:text-claude-darkText"
        >
          <PanelLeftClose className="h-4 w-4" />
        </button>
      </div>

      {/* New Chat Button */}
      <div className="px-3 pb-3">
        <button
          onClick={onNewChat}
          className="flex w-full items-center gap-2.5 rounded-xl border border-claude-border bg-claude-surface px-3 py-2.5 text-sm font-medium shadow-sm transition hover:border-claude-accent/50 hover:bg-claude-accentSoft/40 dark:border-claude-darkBorder dark:bg-claude-darkSurface dark:hover:border-claude-accent/50 dark:hover:bg-claude-darkAccentSoft/40"
        >
          <MessageSquarePlus className="h-4 w-4 text-claude-accent" />
          <span>New research</span>
        </button>
      </div>

      {/* Session List */}
      <div className="flex-1 overflow-y-auto px-2.5 py-1">
        <div className="px-2 pb-1.5 text-[11px] font-medium uppercase tracking-wider text-claude-muted dark:text-claude-darkMuted">
          Recent Chats
        </div>
        {sessions.length === 0 ? (
          <p className="px-2 py-3 text-xs text-claude-muted dark:text-claude-darkMuted">
            No previous sessions yet. Start a new research topic below.
          </p>
        ) : (
          <ul className="space-y-0.5">
            {sessions.map((s) => {
              const isActive = s.session_id === activeSessionId
              return (
                <li key={s.session_id} className="group relative flex items-center">
                  <button
                    onClick={() => onSelectSession(s.session_id)}
                    className={`w-full truncate rounded-lg px-2.5 py-2 pr-8 text-left text-sm transition ${
                      isActive
                        ? 'bg-black/[0.06] font-medium text-claude-text dark:bg-white/[0.08] dark:text-claude-darkText'
                        : 'text-claude-muted hover:bg-black/[0.04] hover:text-claude-text dark:text-claude-darkMuted dark:hover:bg-white/[0.04] dark:hover:text-claude-darkText'
                    }`}
                  >
                    {s.title || 'New Research'}
                  </button>
                  <button
                    onClick={(e) => {
                      e.stopPropagation()
                      onDeleteSession(s.session_id)
                    }}
                    title="Delete session"
                    className="absolute right-1.5 hidden rounded p-1 text-claude-muted hover:bg-black/10 hover:text-red-600 group-hover:block dark:text-claude-darkMuted dark:hover:bg-white/10 dark:hover:text-red-400"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </li>
              )
            })}
          </ul>
        )}
      </div>

      {/* Footer */}
      <div className="border-t border-claude-border px-3 py-3 dark:border-claude-darkBorder">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2 text-xs text-claude-muted dark:text-claude-darkMuted">
            <CircleDot
              className={`h-3 w-3 ${backendOk ? 'text-emerald-600 dark:text-emerald-400' : 'text-amber-500'}`}
            />
            <span>{backendOk ? 'API Connected' : 'API Offline'}</span>
          </div>
          <button
            onClick={onToggleDark}
            title={darkMode ? 'Switch to light theme' : 'Switch to dark theme'}
            className="rounded-lg p-1.5 text-claude-muted transition hover:bg-black/5 hover:text-claude-text dark:text-claude-darkMuted dark:hover:bg-white/5 dark:hover:text-claude-darkText"
          >
            {darkMode ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
          </button>
        </div>
      </div>
    </aside>
  )
}
