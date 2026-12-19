import { useEffect, useRef, useState } from 'react'
import {
  ArrowUp,
  PanelLeftOpen,
  RotateCcw,
  Sparkles,
  BookOpen,
  Compass,
  FlaskConical,
  Scale,
} from 'lucide-react'
import {
  checkHealth,
  deleteSession,
  getSession,
  listSessions,
  resetSession,
  streamChatMessage,
} from './api'
import MessageItem from './components/MessageItem'
import ResearchProgress from './components/ResearchProgress'
import Sidebar from './components/Sidebar'

const SUGGESTED_PROMPTS = [
  {
    icon: Scale,
    title: 'Compare architectures',
    prompt: 'Compare RAG vs Fine-tuning for medical domain LLMs with trade-offs and cost.',
  },
  {
    icon: FlaskConical,
    title: 'Deep scientific dive',
    prompt: 'What is the current state of solid-state batteries in 2026?',
  },
  {
    icon: Compass,
    title: 'Verify a technical myth',
    prompt: 'Does using async def in FastAPI automatically make blocking time.sleep() calls non-blocking?',
  },
  {
    icon: BookOpen,
    title: 'Academic synthesis',
    prompt: 'How do sparse autoencoders help interpret mechanistic features in large language models?',
  },
]

function createLocalSessionId() {
  if (typeof crypto !== 'undefined' && crypto.randomUUID) {
    return crypto.randomUUID().replace(/-/g, '')
  }
  return `sess_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`
}

export default function App() {
  const [darkMode, setDarkMode] = useState(() => localStorage.getItem('claude_theme') === 'dark')
  const [sidebarOpen, setSidebarOpen] = useState(true)
  const [backendOk, setBackendOk] = useState(true)

  const [sessions, setSessions] = useState([])
  const [activeSessionId, setActiveSessionId] = useState(() => {
    const saved = localStorage.getItem('active_session_id')
    if (saved) return saved
    const fresh = createLocalSessionId()
    localStorage.setItem('active_session_id', fresh)
    return fresh
  })

  const [messages, setMessages] = useState([])
  const [input, setInput] = useState('')
  const [activeJob, setActiveJob] = useState(null)
  const [streamingText, setStreamingText] = useState('')
  const [errorBanner, setErrorBanner] = useState(null)

  const messagesEndRef = useRef(null)
  const textareaRef = useRef(null)

  // Apply dark mode class on <html>
  useEffect(() => {
    const root = document.documentElement
    if (darkMode) {
      root.classList.add('dark')
      localStorage.setItem('claude_theme', 'dark')
    } else {
      root.classList.remove('dark')
      localStorage.setItem('claude_theme', 'light')
    }
  }, [darkMode])

  // Check backend health & load sessions on mount
  useEffect(() => {
    const init = async () => {
      try {
        await checkHealth()
        setBackendOk(true)
      } catch {
        setBackendOk(false)
      }
      await refreshSessions()
    }
    init()
  }, [])

  // Load messages whenever activeSessionId changes
  useEffect(() => {
    if (!activeSessionId) return
    localStorage.setItem('active_session_id', activeSessionId)
    loadSessionMessages(activeSessionId)
  }, [activeSessionId])

  // Auto-scroll to bottom
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, activeJob, streamingText])

  async function refreshSessions() {
    try {
      const data = await listSessions()
      setSessions(data.sessions || [])
    } catch {
      // backend might be offline
    }
  }

  async function loadSessionMessages(sessionId) {
    try {
      const data = await getSession(sessionId)
      setMessages(data.messages || [])
      setErrorBanner(null)
    } catch {
      setMessages([])
    }
  }

  function handleNewChat() {
    setActiveJob(null)
    setStreamingText('')
    setErrorBanner(null)
    const fresh = createLocalSessionId()
    setActiveSessionId(fresh)
    setMessages([])
  }

  async function handleResetSession() {
    if (!activeSessionId || activeJob?.status === 'running') return
    try {
      await resetSession(activeSessionId)
      setMessages([])
      setErrorBanner(null)
      await refreshSessions()
    } catch (err) {
      setErrorBanner(err.message)
    }
  }

  async function handleDeleteSession(sessionId) {
    try {
      await deleteSession(sessionId)
      await refreshSessions()
      if (sessionId === activeSessionId) {
        handleNewChat()
      }
    } catch (err) {
      setErrorBanner(err.message)
    }
  }

  async function handleSend(customPrompt) {
    const text = (customPrompt ?? input).trim()
    if (!text || activeJob?.status === 'running') return

    setErrorBanner(null)
    setStreamingText('')
    if (!customPrompt) setInput('')
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto'
    }

    // Optimistic user message
    const optimisticMsg = {
      role: 'user',
      content: text,
      created_at: new Date().toISOString(),
    }
    setMessages((prev) => [...prev, optimisticMsg])
    setActiveJob({ status: 'running', stage: 'queued', stage_label: 'Starting...' })

    try {
      await streamChatMessage(activeSessionId, text, (event) => {
        if (event.type === 'stage') {
          setActiveJob({
            job_id: event.job_id,
            status: 'running',
            stage: event.stage,
            stage_label: event.stage_label,
            intent: event.intent,
            depth: event.depth,
            sub_questions: event.sub_questions || [],
          })
        } else if (event.type === 'token') {
          setStreamingText((prev) => prev + event.delta)
        } else if (event.type === 'done') {
          setActiveJob(null)
          setStreamingText('')
        } else if (event.type === 'error') {
          setActiveJob(null)
          setStreamingText('')
          if (event.error) setErrorBanner(event.error)
        }
      })
    } catch (err) {
      setErrorBanner(err.message)
    } finally {
      setActiveJob(null)
      setStreamingText('')
      await loadSessionMessages(activeSessionId)
      await refreshSessions()
    }
  }

  function handleKeyDown(e) {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      handleSend()
    }
  }

  function handleTextareaInput(e) {
    setInput(e.target.value)
    e.target.style.height = 'auto'
    e.target.style.height = `${Math.min(e.target.scrollHeight, 180)}px`
  }

  const isRunning = activeJob?.status === 'running'

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-claude-bg text-claude-text dark:bg-claude-darkBg dark:text-claude-darkText">
      <Sidebar
        sessions={sessions}
        activeSessionId={activeSessionId}
        onSelectSession={(id) => {
          if (!isRunning) setActiveSessionId(id)
        }}
        onNewChat={handleNewChat}
        onDeleteSession={handleDeleteSession}
        darkMode={darkMode}
        onToggleDark={() => setDarkMode((prev) => !prev)}
        isOpen={sidebarOpen}
        onClose={() => setSidebarOpen(false)}
        backendOk={backendOk}
      />

      <main className="flex min-w-0 flex-1 flex-col">
        {/* Top Bar */}
        <header className="flex h-13 shrink-0 items-center justify-between border-b border-claude-border/60 px-4 py-2.5 dark:border-claude-darkBorder/60">
          <div className="flex items-center gap-2.5">
            {!sidebarOpen && (
              <button
                onClick={() => setSidebarOpen(true)}
                title="Open sidebar"
                className="rounded-lg p-1.5 text-claude-muted transition hover:bg-black/5 hover:text-claude-text dark:text-claude-darkMuted dark:hover:bg-white/5 dark:hover:text-claude-darkText"
              >
                <PanelLeftOpen className="h-4 w-4" />
              </button>
            )}
            <span className="text-sm font-medium text-claude-text dark:text-claude-darkText">
              Deep Research Agent
            </span>
            <span className="rounded-full bg-claude-accentSoft px-2 py-0.5 text-[11px] font-medium text-claude-accent dark:bg-claude-darkAccentSoft">
              Verified Citations
            </span>
          </div>

          {messages.length > 0 && (
            <button
              onClick={handleResetSession}
              disabled={isRunning}
              title="Clear this conversation and reset report context"
              className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-medium text-claude-muted transition hover:bg-black/5 hover:text-claude-text disabled:opacity-40 dark:text-claude-darkMuted dark:hover:bg-white/5 dark:hover:text-claude-darkText"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              <span>Reset</span>
            </button>
          )}
        </header>

        {/* Chat Scroll Area */}
        <div className="flex-1 overflow-y-auto px-4 sm:px-6">
          <div className="mx-auto flex min-h-full max-w-3xl flex-col">
            {messages.length === 0 && !activeJob ? (
              <div className="my-auto py-12">
                <div className="mb-8 text-center">
                  <div className="mx-auto mb-4 flex h-12 w-12 items-center justify-center rounded-2xl bg-claude-accent text-white shadow-sm">
                    <Sparkles className="h-6 w-6" />
                  </div>
                  <h1 className="font-serif text-3xl font-normal tracking-tight text-claude-text sm:text-4xl dark:text-claude-darkText">
                    What would you like to research?
                  </h1>
                  <p className="mt-2.5 text-sm text-claude-muted dark:text-claude-darkMuted">
                    Autonomous web &amp; academic search, quote-level claim verification, and cited PDF reports.
                  </p>
                </div>

                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  {SUGGESTED_PROMPTS.map((item, idx) => {
                    const Icon = item.icon
                    return (
                      <button
                        key={idx}
                        onClick={() => handleSend(item.prompt)}
                        className="group flex flex-col items-start rounded-2xl border border-claude-border bg-claude-surface p-4 text-left transition hover:border-claude-accent/60 hover:shadow-sm dark:border-claude-darkBorder dark:bg-claude-darkSurface dark:hover:border-claude-accent/60"
                      >
                        <div className="mb-2 flex items-center gap-2 text-xs font-medium text-claude-accent">
                          <Icon className="h-3.5 w-3.5" />
                          <span>{item.title}</span>
                        </div>
                        <p className="text-sm leading-snug text-claude-text/90 group-hover:text-claude-text dark:text-claude-darkText/90 dark:group-hover:text-claude-darkText">
                          {item.prompt}
                        </p>
                      </button>
                    )
                  })}
                </div>
              </div>
            ) : (
              <div className="py-4">
                {messages.map((msg, idx) => (
                  <MessageItem key={idx} message={msg} />
                ))}
                {!streamingText && <ResearchProgress job={activeJob} />}
                {streamingText && (
                  <MessageItem
                    message={{ role: 'assistant', content: streamingText }}
                    isStreaming
                  />
                )}
                <div ref={messagesEndRef} />
              </div>
            )}
          </div>
        </div>

        {/* Error Banner */}
        {errorBanner && (
          <div className="mx-auto mb-2 w-full max-w-3xl px-4">
            <div className="rounded-xl border border-red-300 bg-red-50 px-3.5 py-2 text-xs text-red-700 dark:border-red-900/60 dark:bg-red-950/40 dark:text-red-300">
              {errorBanner}
            </div>
          </div>
        )}

        {/* Composer */}
        <div className="shrink-0 px-4 pb-5 pt-2 sm:px-6">
          <div className="mx-auto max-w-3xl">
            <div className="relative flex items-end rounded-2xl border border-claude-border bg-claude-surface p-2.5 shadow-sm transition focus-within:border-claude-accent/70 focus-within:ring-2 focus-within:ring-claude-accent/15 dark:border-claude-darkBorder dark:bg-claude-darkSurface">
              <textarea
                ref={textareaRef}
                rows={1}
                value={input}
                onChange={handleTextareaInput}
                onKeyDown={handleKeyDown}
                disabled={isRunning}
                placeholder={
                  isRunning
                    ? 'Research in progress...'
                    : 'Ask a research question or follow up on your report...'
                }
                className="max-h-44 min-h-[28px] flex-1 resize-none bg-transparent px-2 py-1 text-[15px] text-claude-text placeholder:text-claude-muted focus:outline-none disabled:opacity-60 dark:text-claude-darkText dark:placeholder:text-claude-darkMuted"
              />
              <button
                onClick={() => handleSend()}
                disabled={!input.trim() || isRunning}
                title="Send message"
                className="ml-2 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-claude-accent text-white transition hover:bg-claude-accentHover disabled:cursor-not-allowed disabled:opacity-35"
              >
                <ArrowUp className="h-4 w-4" />
              </button>
            </div>
            <p className="mt-2 text-center text-[11px] text-claude-muted dark:text-claude-darkMuted">
              Claims are verified against retrieved source quotes. Always review primary references for critical decisions.
            </p>
          </div>
        </div>
      </main>
    </div>
  )
}
