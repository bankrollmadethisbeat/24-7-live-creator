import { useEffect, useRef, useState, type ReactNode } from 'react'

const icons = {
  play: <path d="m9 5 11 7-11 7z" fill="currentColor" stroke="none"/>,
  stop: <rect x="7" y="7" width="10" height="10" rx="1" fill="currentColor" stroke="none"/>,
  reset: <><path d="M3 12a9 9 0 1 1 2.7 6.4M3 5v7h7"/></>,
  copy: <><rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/></>,
  folder: <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>,
  film: <><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 4v16M17 4v16M3 9h4m-4 6h4m10-6h4m-4 6h4"/></>,
  eye: <><path d="M2 12s3.6-6 10-6 10 6 10 6-3.6 6-10 6-10-6-10-6Z"/><circle cx="12" cy="12" r="2.5"/></>,
  lock: <><rect x="5" y="10" width="14" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3m-4 5v2"/></>,
  info: <><circle cx="12" cy="12" r="9"/><path d="M12 11v5m0-8h.01"/></>,
  check: <path d="m5 12 4 4L19 6"/>,
  clock: <><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></>,
  loop: <><path d="m17 2 4 4-4 4M3 11V9a3 3 0 0 1 3-3h15M7 22l-4-4 4-4m14-1v2a3 3 0 0 1-3 3H3"/></>,
  display: <><rect x="3" y="4" width="18" height="13" rx="2"/><path d="M8 21h8m-4-4v4"/></>,
  link: <><path d="m10 13 4-4m-6 5-1 1a3 3 0 0 1-4-4l4-4a3 3 0 0 1 4 0m2 2 1-1a3 3 0 0 1 4 4l-4 4a3 3 0 0 1-4 0" transform="translate(1 1)"/></>,
  youtube: <><rect x="2.5" y="5.5" width="19" height="13" rx="3"/><path d="m10 9 5 3-5 3z" fill="currentColor" stroke="none"/></>,
  minus: <path d="M6 12h12"/>,
  maximize: <rect x="6" y="6" width="12" height="12" rx="1"/>,
  close: <path d="m6 6 12 12M18 6 6 18"/>,
}

function Icon({ name, className = 'size-4' }: { name: keyof typeof icons; className?: string }) {
  return <svg aria-hidden="true" className={`shrink-0 ${className}`} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round">{icons[name]}</svg>
}

const mono = 'font-mono text-sm font-semibold tracking-[.055em]'
const button = `${mono} inline-flex min-h-11 items-center justify-center gap-2 rounded-[8px] border border-line bg-linear-to-b from-[#26241f] to-raised px-3 whitespace-nowrap text-ink shadow-[inset_0_1px_0_#ffffff08] transition-colors hover:border-soft hover:from-[#302d26] disabled:cursor-not-allowed`
const field = 'w-full rounded-[8px] border border-line bg-field px-3.5 py-2.5 text-sm text-ink shadow-[inset_0_1px_4px_#0005] placeholder:text-soft focus:border-signal'
const defaultTitle = '24/7 Live'
const defaultDescription = '24/7 live. The playlist loops until the stream is stopped.'
const qualities = { '1080p': '1920×1080', '720p': '1280×720', '480p': '854×480' }
const extensions = '.mp4 .mkv .mov .webm .avi .m4v .flv .ts .wmv .mpeg .mpg'
const states = ['OFF', 'STARTING', 'DOWNLOADING', 'PREPARING', 'NORMALIZING', 'LIVE', 'RECONNECTING', 'STOPPING', 'STOPPED', 'ERROR'] as const
type Phase = typeof states[number]
type Quality = keyof typeof qualities

type StatusPayload = {
  running: boolean
  phase: Phase
  message: string
  now_playing: string
  index: number
  total: number
  uptime_sec: number
  error: string
  prepared?: boolean
}

type BootstrapPayload = {
  title: string
  description: string
  playlist: string
  stream_key: string
  has_stream_key?: boolean
  stream_key_masked?: string
  resolution: Quality
  video_dir: string
  ffmpeg: boolean
  version: string
  status: StatusPayload
}

type UpdatePayload = {
  current: string
  latest: string
  available: boolean
  url: string
  page: string
  notes: string
  error: string
}

type PreviewPayload = {
  ok: boolean
  count: number
  videos: string[]
  error: string
}

type DownloadUpdatePayload = {
  ok: boolean
  path: string
  latest: string
  cached?: boolean
}

function formatUptime(seconds: number) {
  return [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60]
    .map((value) => String(value).padStart(2, '0')).join(':')
}

const dialogs = {
  playlist: { title: 'Playlist needed', message: 'Paste a YouTube playlist or choose video files.' },
  key: { title: 'Stream key needed', message: 'Paste your YouTube stream key.' },
  ffmpeg: { title: 'FFmpeg missing', message: 'FFmpeg was not found. Reinstall 24/7 Live Creator.' },
  already: { title: 'Already live', message: 'The 24/7 live is already running.' },
  prepare: { title: 'Prepare videos first', message: 'Press PREPARE VIDEOS and wait until the videos are ready.' },
  start: { title: 'Could not start', message: 'The live could not start.' },
  reset: { title: 'Reset creator confirmation', message: 'Stop the live and delete downloaded and prepared video files in the video folder?', detail: 'Your stream key and video folder stay saved. Original videos in folders you picked are not deleted.' },
  resetFailed: { title: 'Reset failed', message: 'The working files could not be deleted. Close any programs using them and try again.' },
  clipboard: { title: 'Could not copy', message: 'Clipboard access is unavailable. Select the text and copy it manually.' },
  copyright: { title: 'YouTube copyright alert', message: 'YouTube can end this live for copyright even while this app still shows LIVE. Only stream videos you own or have rights to use. If the public live disappears, check YouTube Studio. This app cannot see YouTube copyright actions.' },
}
type DialogName = keyof typeof dialogs

async function api<T>(path: string, body?: unknown): Promise<T> {
  const response = await fetch(path, {
    method: body === undefined ? 'GET' : 'POST',
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  const data = await response.json()
  if (!response.ok) {
    throw new Error(typeof data?.error === 'string' ? data.error : 'Request failed')
  }
  return data as T
}

function Section({ number, title, action, children }: { number: string; title: string; action?: ReactNode; children: ReactNode }) {
  return (
    <section aria-labelledby={`section-${number}`} className="rounded-xl border border-line bg-linear-to-b from-[#1c1b17] to-panel px-4 py-3 shadow-[0_3px_8px_#0002] sm:px-5">
      <div className="mb-2.5 flex flex-wrap items-center justify-between gap-x-4 gap-y-1 border-b border-line pb-2">
        <div className="flex items-center gap-3">
          <span className="grid size-7 place-items-center rounded-md border border-[#594820] bg-[#2b2312] font-mono text-xs font-bold text-signal">{number}</span>
          <h2 id={`section-${number}`} className="font-display text-[25px] leading-none font-bold tracking-[.055em]">{title}</h2>
        </div>
        {action}
      </div>
      {children}
    </section>
  )
}

type WindowApi = {
  minimize: () => Promise<void>
  toggle_maximize: () => Promise<boolean>
  close: () => Promise<void>
}

function windowApi(): WindowApi | null {
  return (window as Window & { pywebview?: { api?: WindowApi } }).pywebview?.api ?? null
}

function Logo({ compact = false }: { compact?: boolean }) {
  return (
    <img
      src="/logo.png"
      alt=""
      className={`shrink-0 ${compact ? 'size-7' : 'size-[64px] drop-shadow-[0_4px_12px_#f5ba2730] sm:size-[76px]'}`}
    />
  )
}

function LiveMetrics({ uptime, position, total, quality }: { uptime: string; position: number; total: number; quality: Quality }) {
  const metrics = [
    { label: 'Uptime', value: uptime, icon: 'clock' },
    { label: 'Playlist', value: `${position} of ${total}`, icon: 'loop' },
    { label: 'Quality', value: quality, icon: 'display' },
  ] as const
  return (
    <dl className="grid w-full grid-cols-2 gap-px overflow-hidden rounded-lg border border-[#4b3b21] bg-[#4b3b21] min-[420px]:grid-cols-3">
      {metrics.map(({ label, value, icon }) => (
        <div key={label} className="flex min-w-0 items-center gap-2.5 bg-[#18150f] px-2.5 py-2 last:col-span-2 min-[420px]:last:col-span-1 sm:px-3.5">
          <span className="grid size-8 shrink-0 place-items-center rounded-md border border-[#4b3b21] bg-[#251e13] text-signal"><Icon name={icon}/></span>
          <div className="min-w-0">
            <dt className="text-sm leading-tight text-soft">{label}</dt>
            <dd className={`wrap-break-word font-mono text-base leading-snug font-semibold tabular-nums ${label === 'Uptime' ? 'text-signal' : 'text-ink'}`} {...(label === 'Uptime' ? { role: 'timer', 'aria-live': 'off' } : {})}>{value}</dd>
          </div>
        </div>
      ))}
    </dl>
  )
}

export default function App() {
  const [phase, setPhase] = useState<Phase>('OFF')
  const [title, setTitle] = useState(defaultTitle)
  const [description, setDescription] = useState(defaultDescription)
  const [source, setSource] = useState('')
  const [key, setKey] = useState('')
  const [savedKey, setSavedKey] = useState(false)
  const [showKey, setShowKey] = useState(false)
  const [quality, setQuality] = useState<Quality>('1080p')
  const [videoDir, setVideoDir] = useState('')
  const [appVersion, setAppVersion] = useState('1.3.3')
  const [update, setUpdate] = useState<UpdatePayload | null>(null)
  const [updateState, setUpdateState] = useState<'idle' | 'downloading' | 'saved' | 'installing' | 'error'>('idle')
  const [updatePath, setUpdatePath] = useState('')
  const [updateError, setUpdateError] = useState('')
  const [preview, setPreview] = useState<PreviewPayload | null>(null)
  const [previewing, setPreviewing] = useState(false)
  const [runQuality, setRunQuality] = useState<Quality>('1080p')
  const [position, setPosition] = useState(0)
  const [total, setTotal] = useState(0)
  const [uptimeSec, setUptimeSec] = useState(0)
  const [statusMessage, setStatusMessage] = useState('')
  const [prepared, setPrepared] = useState(false)
  const [nowPlaying, setNowPlaying] = useState('')
  const [resetMessage, setResetMessage] = useState('')
  const [copied, setCopied] = useState('')
  const [pickerMessage, setPickerMessage] = useState('')
  const [dialog, setDialog] = useState<DialogName | null>(null)
  const [dialogMessage, setDialogMessage] = useState('')
  const [ready, setReady] = useState(false)
  const [maximized, setMaximized] = useState(false)
  const modal = useRef<HTMLDialogElement>(null)
  const sourceField = useRef<HTMLTextAreaElement>(null)
  const keyField = useRef<HTMLInputElement>(null)
  const nextFocus = useRef<'source' | 'key' | null>(null)
  const saveTimer = useRef<number>(0)
  const active = !['OFF', 'STOPPED', 'ERROR'].includes(phase)
  const streaming = phase === 'LIVE' || phase === 'RECONNECTING'
  const preparing = ['DOWNLOADING', 'PREPARING', 'NORMALIZING', 'STARTING'].includes(phase)
  const uptime = formatUptime(Math.max(0, uptimeSec))
  const statusLabel = phase === 'STOPPED' ? 'OFF' : phase
  const sourceLines = source.split(/\r?\n/).map((line) => line.trim()).filter(Boolean)
  const hasSource = sourceLines.length > 0
  const hasKey = key.trim().length > 0 || savedKey
  const liveReady = prepared && hasKey && !active
  const missing = !hasSource ? 'Add a video source' : !prepared ? 'Prepare videos first' : !hasKey ? 'Add a stream key' : ''

  function applyStatus(status: StatusPayload) {
    setPhase(status.phase)
    setPosition(status.index || 0)
    setTotal(status.total || 0)
    setUptimeSec(status.uptime_sec || 0)
    setStatusMessage(status.message || '')
    setNowPlaying(status.now_playing || '')
    setPrepared(Boolean(status.prepared))
  }

  function formPayload() {
    return {
      title: title.trim() || defaultTitle,
      description,
      playlist: source.trim(),
      stream_key: key.trim(),
      resolution: quality,
      video_dir: videoDir.trim(),
    }
  }

  async function saveForm() {
    await api('/api/config', formPayload())
  }

  useEffect(() => {
    let cancelled = false
    api<BootstrapPayload>('/api/bootstrap')
      .then((data) => {
        if (cancelled) return
        setTitle(data.title || defaultTitle)
        setDescription(data.description || defaultDescription)
        setSource(data.playlist || '')
        setKey('')
        setSavedKey(Boolean(data.has_stream_key || data.stream_key))
        setQuality(data.resolution in qualities ? data.resolution : '1080p')
        setVideoDir(data.video_dir || '')
        setAppVersion(data.version || '1.3.3')
        setRunQuality(data.resolution in qualities ? data.resolution : '1080p')
        applyStatus(data.status)
        setReady(true)
        if (!data.ffmpeg) setDialog('ffmpeg')
        api<UpdatePayload>('/api/update')
          .then(async (info) => {
            if (cancelled) return
            setUpdate(info)
            if (!info.available) return
            setUpdateState('downloading')
            setUpdateError('')
            try {
              const saved = await api<DownloadUpdatePayload>('/api/download-update', {})
              if (cancelled) return
              setUpdatePath(saved.path)
              setUpdateState('saved')
            } catch (error) {
              if (cancelled) return
              setUpdateError(error instanceof Error ? error.message : 'Could not download the update installer.')
              setUpdateState('error')
            }
          })
          .catch(() => undefined)
      })
      .catch((error: Error) => {
        if (cancelled) return
        setDialogMessage(error.message)
        setDialog('start')
        setReady(true)
      })
    return () => {
      cancelled = true
    }
  }, [])

  useEffect(() => {
    if (!ready) return
    const timer = window.setInterval(() => {
      api<StatusPayload>('/api/status')
        .then(applyStatus)
        .catch(() => undefined)
    }, 1000)
    return () => window.clearInterval(timer)
  }, [ready])

  useEffect(() => {
    if (!ready) return
    window.clearTimeout(saveTimer.current)
    saveTimer.current = window.setTimeout(() => {
      saveForm().catch(() => undefined)
    }, 400)
    return () => window.clearTimeout(saveTimer.current)
  }, [ready, title, description, source, key, quality, videoDir])

  useEffect(() => {
    if (!ready) return
    const playlist = source.trim()
    if (!playlist) {
      setPreview(null)
      setPreviewing(false)
      return
    }
    let cancelled = false
    setPreviewing(true)
    const timer = window.setTimeout(() => {
      api<PreviewPayload>('/api/preview', { playlist })
        .then((result) => {
          if (!cancelled) setPreview(result)
        })
        .catch((error: Error) => {
          if (!cancelled) setPreview({ ok: false, count: 0, videos: [], error: error.message })
        })
        .finally(() => {
          if (!cancelled) setPreviewing(false)
        })
    }, 500)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [ready, source])

  useEffect(() => {
    document.title = '24/7 Live Creator'
  }, [title])

  useEffect(() => {
    if (dialog && !modal.current?.open) modal.current?.showModal()
    if (!dialog && modal.current?.open) modal.current.close()
  }, [dialog])

  useEffect(() => {
    if (!copied) return
    const timer = window.setTimeout(() => setCopied(''), 1800)
    return () => window.clearTimeout(timer)
  }, [copied])

  async function copy(value: string, fieldName: string) {
    try {
      await navigator.clipboard.writeText(value)
      setCopied(fieldName)
    } catch {
      setDialog('clipboard')
    }
  }

  async function browse(kind: 'folder' | 'files') {
    try {
      const result = await api<{ path: string; count: number }>(kind === 'folder' ? '/api/browse-folder' : '/api/browse-files', {})
      if (!result.path) return
      setSource(result.path)
      setPickerMessage(kind === 'folder' ? 'Folder selected' : `${result.count} video${result.count === 1 ? '' : 's'} selected`)
      setResetMessage('')
    } catch (error) {
      setPickerMessage(error instanceof Error ? error.message : 'Could not open the picker.')
    }
  }

  async function browseVideoDir() {
    try {
      const result = await api<{ path: string; count: number }>('/api/browse-folder', { purpose: 'download' })
      if (!result.path) return
      setVideoDir(result.path)
      setPickerMessage('Video folder selected')
      setResetMessage('')
    } catch (error) {
      setPickerMessage(error instanceof Error ? error.message : 'Could not open the folder picker.')
    }
  }

  async function openVideoDir() {
    try {
      await saveForm()
      await api('/api/open-folder', {})
    } catch (error) {
      setPickerMessage(error instanceof Error ? error.message : 'Could not open the video folder.')
    }
  }

  async function installUpdate() {
    setUpdateState('installing')
    setUpdateError('')
    try {
      await saveForm()
      let path = updatePath
      if (!path) {
        const saved = await api<DownloadUpdatePayload>('/api/download-update', {})
        path = saved.path
        setUpdatePath(path)
      }
      await api('/api/install-update', { path })
    } catch (error) {
      setUpdateError(error instanceof Error ? error.message : 'The update could not be installed.')
      setUpdateState('error')
    }
  }

  async function prepareVideos() {
    if (active) return setDialog('already')
    if (!hasSource) {
      nextFocus.current = 'source'
      return setDialog('playlist')
    }
    try {
      await saveForm()
      const status = await api<StatusPayload>('/api/prepare', formPayload())
      setRunQuality(quality)
      setResetMessage('')
      applyStatus(status)
    } catch (error) {
      const message = error instanceof Error ? error.message : 'The videos could not be prepared.'
      if (message.toLowerCase().includes('ffmpeg')) setDialog('ffmpeg')
      else if (message.toLowerCase().includes('already')) setDialog('already')
      else {
        setDialogMessage(message)
        setDialog('start')
        setPhase('ERROR')
      }
    }
  }

  async function start() {
    if (active) return setDialog('already')
    if (!hasSource) {
      nextFocus.current = 'source'
      return setDialog('playlist')
    }
    if (!prepared) return setDialog('prepare')
    if (!hasKey) {
      nextFocus.current = 'key'
      return setDialog('key')
    }
    setDialog('copyright')
  }

  async function startLive() {
    if (active) return setDialog('already')
    if (!hasSource) {
      nextFocus.current = 'source'
      return setDialog('playlist')
    }
    if (!prepared) return setDialog('prepare')
    if (!hasKey) {
      nextFocus.current = 'key'
      return setDialog('key')
    }
    try {
      await saveForm()
      const status = await api<StatusPayload>('/api/start', formPayload())
      setRunQuality(quality)
      setResetMessage('')
      applyStatus(status)
    } catch (error) {
      const message = error instanceof Error ? error.message : 'The live could not start.'
      if (message.toLowerCase().includes('ffmpeg')) setDialog('ffmpeg')
      else if (message.toLowerCase().includes('prepare')) setDialog('prepare')
      else if (message.toLowerCase().includes('already')) setDialog('already')
      else {
        setDialogMessage(message)
        setDialog('start')
        setPhase('ERROR')
      }
    }
  }

  async function stop() {
    try {
      const status = await api<StatusPayload>('/api/stop', {})
      applyStatus(status)
      setPhase('STOPPED')
    } catch (error) {
      setDialogMessage(error instanceof Error ? error.message : 'Could not stop the live.')
      setDialog('start')
    }
  }

  async function reset() {
    try {
      const result = await api<{ deleted: number; title: string; description: string; playlist: string; stream_key: string; has_stream_key?: boolean; resolution: Quality; video_dir: string; status: StatusPayload }>('/api/reset', {})
      setTitle(result.title || defaultTitle)
      setDescription(result.description || defaultDescription)
      setSource(result.playlist || '')
      setKey('')
      setSavedKey(Boolean(result.has_stream_key || result.stream_key))
      setQuality(result.resolution in qualities ? result.resolution : '1080p')
      setVideoDir(result.video_dir || videoDir)
      setPickerMessage('')
      setShowKey(false)
      setResetMessage(`Reset complete. Deleted ${result.deleted} working file${result.deleted === 1 ? '' : 's'}.`)
      applyStatus(result.status)
      setDialog(null)
    } catch (error) {
      setDialogMessage(error instanceof Error ? error.message : dialogs.resetFailed.message)
      setDialog('resetFailed')
    }
  }

  function closeDialog() {
    setDialog(null)
    const target = nextFocus.current === 'source' ? sourceField.current : nextFocus.current === 'key' ? keyField.current : null
    nextFocus.current = null
    target?.focus()
  }

  async function minimizeWindow() {
    setShowKey(false)
    await windowApi()?.minimize()
  }

  async function toggleMaximizeWindow() {
    const next = await windowApi()?.toggle_maximize()
    if (typeof next === 'boolean') setMaximized(next)
  }

  async function closeWindow() {
    setShowKey(false)
    const api = windowApi()
    if (api) {
      await api.close()
      return
    }
    window.close()
  }

  const mainLine = phase === 'LIVE' ? `${position}/${total} ${nowPlaying || 'Video'}`
    : preparing ? (statusMessage || `${phase === 'DOWNLOADING' ? 'Downloading' : phase === 'NORMALIZING' ? 'Normalizing' : 'Preparing'} video ${position}/${Math.max(total, 1)}`)
    : phase === 'RECONNECTING' ? (statusMessage || 'Reconnecting to YouTube…')
    : phase === 'STOPPING' ? 'Stopping the live…'
    : phase === 'STOPPED' ? 'Live stopped'
    : phase === 'ERROR' ? (statusMessage || 'The live hit an error.')
    : prepared ? (statusMessage || 'Videos ready. Press GO LIVE 24/7.')
    : 'Not live'
  const progress = phase === 'LIVE' ? 'Now playing · Playlist looping'
    : phase === 'RECONNECTING' ? 'Retrying connection'
    : phase === 'STOPPED' ? 'Live is off'
    : phase === 'ERROR' ? 'Fix the problem and try again.'
    : active ? phase
    : prepared ? `${total || 0} videos ready`
    : missing || 'Prepare videos first'
  const statusHelp = resetMessage || (phase === 'RECONNECTING' ? 'The playlist resumes automatically when the connection returns.'
    : phase === 'LIVE' ? 'This app stays LIVE while video is sending. YouTube can still end the live for copyright. Check YouTube Studio.'
    : preparing ? 'PREPARE VIDEOS downloads and prepares the files. GO LIVE starts the stream.'
    : prepared ? 'Videos are ready. Press GO LIVE 24/7 to start the stream.'
    : phase === 'STOPPED' ? 'Press GO LIVE 24/7 to start again, or PREPARE VIDEOS if the playlist changed.'
    : phase === 'ERROR' ? (statusMessage || 'Silent videos are rejected.')
    : 'Press PREPARE VIDEOS first, then GO LIVE 24/7.')

  return (
    <main className="relative isolate flex min-h-dvh flex-col bg-[radial-gradient(ellipse_at_50%_0%,#302414_0%,#15120e_42%,#0b0a09_86%)]">
      <div aria-hidden="true" className="pointer-events-none absolute inset-0 -z-10 bg-[radial-gradient(#ffe4a920_1px,transparent_1px)] bg-size-[20px_20px] mask-[linear-gradient(#000,transparent_80%)]"/>
        <div className="flex min-h-dvh flex-col overflow-hidden bg-base">
          <div className="flex min-h-10 shrink-0 items-center justify-between border-b border-line bg-linear-to-r from-[#232019] to-[#171612] pl-4">
            <div className="pywebview-drag-region flex min-h-10 flex-1 items-center gap-2.5 text-sm font-medium text-soft">
              <Logo compact/>
              24/7 Live Creator
              <span className="rounded-sm border border-[#514528] bg-[#282013] px-1.5 py-0.5 font-mono text-xs font-semibold tracking-[.08em] text-signal">v{appVersion}</span>
            </div>
            <div className="flex text-soft">
              {([
                { icon: 'minus', label: 'Minimize window', click: minimizeWindow },
                { icon: 'maximize', label: maximized ? 'Restore window size' : 'Maximize window', click: toggleMaximizeWindow },
                { icon: 'close', label: 'Close window', click: closeWindow },
              ] as const).map(({ icon, label, click }) => (
                <button key={icon} type="button" title={label} aria-label={label} onClick={click} className={`grid size-11 place-items-center transition-colors hover:bg-raised hover:text-ink focus-visible:outline-offset-[-3px] ${icon === 'close' ? 'hover:bg-[#462521]' : ''}`}>
                  <Icon name={icon}/>
                </button>
              ))}
            </div>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
          <header className="relative isolate flex flex-wrap items-center justify-between gap-x-5 gap-y-4 overflow-hidden border-b border-[#4b3b21] bg-[radial-gradient(ellipse_at_top_right,#352914_0%,transparent_70%),linear-gradient(105deg,#211d14,#15130f)] px-4 py-4 sm:px-6">
              <svg aria-hidden="true" className="pointer-events-none absolute right-0 bottom-0 -z-10 h-full w-[66%] text-[#f5ca66]" viewBox="0 0 540 132" fill="none" preserveAspectRatio="xMaxYMax slice">
                <path d="M114 132 257 0M147 132 290 0M180 132 323 0M213 132 356 0M246 132 389 0M279 132 422 0M312 132 455 0M345 132 488 0M378 132 521 0M411 132 554 0M444 132 587 0M477 132 620 0M510 132 653 0" stroke="currentColor" opacity=".13"/>
                <path d="M200 132 343 0h17L217 132zM399 132 542 0h20L419 132z" fill="currentColor" opacity=".05"/>
              </svg>
              <div className="flex min-w-0 items-center gap-3.5 sm:gap-4">
                <Logo/>
                <div className="min-w-0">
                  <h1 className="font-display text-[44px] leading-[.89] font-extrabold tracking-[.015em] sm:text-[65px]">LIVE CREATOR</h1>
                  <p className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-0.5 font-mono text-sm font-medium text-soft"><span className="text-signal">VERSION {appVersion}</span><span aria-hidden="true">·</span><span className="text-signal">YOUTUBE 24/7</span><span aria-hidden="true">·</span><span>PASTE A PLAYLIST</span><span aria-hidden="true">·</span><span>LOOP UNTIL STOP</span></p>
                </div>
              </div>
              <div className={`flex min-w-[128px] flex-col gap-1 rounded-xl border px-3.5 py-2 shadow-[0_4px_10px_#0003,inset_0_1px_0_#ffffff09] ${phase === 'ERROR' ? 'border-[#743838] bg-[#241315] text-danger' : active ? 'border-[#796124] bg-[#292110] text-signal' : 'border-[#524737] bg-[#1a1711] text-ink'}`}>
                <span className="flex items-center gap-1.5 font-mono text-xs font-semibold tracking-[.15em] text-soft"><Icon name="youtube" className="size-3.5"/>YOUTUBE</span>
                <span className="flex items-center gap-2.5 font-display text-2xl leading-none font-bold tracking-wider"><span className={`size-2 rounded-full ${active || phase === 'ERROR' ? 'bg-current shadow-[0_0_10px_currentColor]' : 'bg-[#928773]'} ${phase === 'RECONNECTING' ? 'motion-safe:animate-pulse' : ''} ring-4 ring-current/10`}/>{statusLabel}</span>
              </div>
          </header>

          <div className="space-y-2.5 px-4 pt-3 pb-3 sm:px-6">
            {update?.available && (
              <section aria-label="Update available" className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#796124] bg-[#292110] px-4 py-3">
                <div className="min-w-0">
                  <p className="font-semibold text-signal">Update {update.latest} is available</p>
                  <p className="text-sm text-soft">
                    {updateState === 'downloading'
                      ? `This PC is on ${update.current}. Downloading the update…`
                      : updateState === 'saved'
                        ? 'Update downloaded. Press UPDATE NOW to install it from this app.'
                        : updateState === 'installing'
                          ? 'Installing the update. The app will close and reopen.'
                          : updateState === 'error'
                            ? updateError
                            : `This PC is on ${update.current}. Press UPDATE NOW to install it from this app.`}
                  </p>
                </div>
                <button type="button" disabled={updateState === 'downloading' || updateState === 'installing'} className={`${mono} inline-flex min-h-11 items-center gap-1.5 rounded-[8px] border border-[#ffe179] bg-linear-to-b from-[#ffe378] to-[#ffc927] px-3.5 text-[#1a1304] disabled:cursor-not-allowed disabled:opacity-70`} onClick={installUpdate}>{updateState === 'installing' ? 'INSTALLING…' : updateState === 'downloading' ? 'DOWNLOADING…' : 'UPDATE NOW'}</button>
              </section>
            )}
            <section aria-label="YouTube copyright alert" className="rounded-xl border border-[#796124] bg-[#292110] px-4 py-3">
              <p className="font-semibold text-signal">YouTube copyright alert</p>
              <p className="mt-1 text-sm text-soft">YouTube can end this live for copyright even if this app still shows LIVE. Only stream videos you own or have rights to use. If the public live disappears, check YouTube Studio.</p>
            </section>
            <section aria-label="Live status and controls" className={`relative flex flex-wrap items-center justify-between gap-x-4 gap-y-3 rounded-xl border bg-[linear-gradient(105deg,#282113,#191712_47%,#181714)] py-3 pr-4 pl-5 before:absolute before:inset-y-4 before:left-0 before:w-[3px] before:rounded-r ${phase === 'ERROR' ? 'border-[#743838] before:bg-danger' : 'border-[#5a471f] before:bg-signal'}`}>
              <div className="min-w-0 flex-1 basis-60">
                <p role="status" className={`wrap-break-word text-[23px] leading-tight font-semibold tracking-[-.035em] ${phase === 'ERROR' ? 'text-danger' : ''}`}>{mainLine}</p>
                <p className={`mt-0.5 flex items-center gap-1.5 font-mono text-sm tabular-nums ${phase === 'ERROR' ? 'text-soft' : 'text-signal'}`}>{progress === 'Ready' && <Icon name="check"/>}{progress}</p>
                <p className="mt-1.5 flex items-start gap-1.5 text-sm text-soft"><Icon name="info" className="mt-0.5 size-[15px]"/>{statusHelp}</p>
              </div>
              <div className="flex flex-wrap gap-2">
                <button type="button" disabled={active} onClick={prepareVideos} className={button}><Icon name="film"/>PREPARE VIDEOS</button>
                <button type="button" disabled={active} onClick={start} className={`${mono} inline-flex min-h-11 items-center gap-1.5 rounded-[8px] border px-3.5 disabled:cursor-not-allowed disabled:border-[#514529] disabled:from-[#302819] disabled:to-[#302819] disabled:text-[#c5b387] disabled:shadow-none ${liveReady ? 'border-[#8dffb0] bg-linear-to-b from-[#6dff9a] to-[#1fbf57] text-[#06210f] shadow-[0_3px_12px_#1fbf5740,inset_0_1px_0_#ffffff88] hover:from-[#8dffb0] focus-visible:outline-[#6dff9a]' : 'border-[#ffe179] bg-linear-to-b from-[#ffe378] to-[#ffc927] text-[#1a1304] shadow-[0_3px_12px_#ffc42d28,inset_0_1px_0_#fff8] hover:from-[#fff0aa] focus-visible:outline-signal'}`}><Icon name="play"/>GO LIVE 24/7</button>
                <button type="button" onClick={stop} className={button}><Icon name="stop"/>STOP</button>
                <button type="button" onClick={() => setDialog('reset')} className={`${button} border-[#53362e] from-[#2b201b] to-[#241b17] text-danger hover:border-danger`}><Icon name="reset"/>RESET</button>
              </div>
              {streaming && <LiveMetrics uptime={uptime} position={position} total={total} quality={runQuality}/>}
              {preparing && total > 0 && (
                <div className="w-full rounded-lg border border-[#4b3b21] bg-[#18150f] px-3 py-2.5">
                  <div className="mb-1.5 flex flex-wrap items-center justify-between gap-x-3 gap-y-1 text-sm text-soft">
                    <span>{phase === 'DOWNLOADING' ? 'Playlist download' : phase === 'NORMALIZING' ? 'Video normalization' : 'Playlist preparation'}</span>
                    <span className="font-mono tabular-nums text-ink">{Math.max(position - 1, 0)} of {total} done</span>
                  </div>
                  <progress aria-label={`${phase.toLowerCase()} progress`} max={Math.max(1, total)} value={Math.max(position - 1, 0)} className="block h-1.5 w-full overflow-hidden rounded-full [&::-webkit-progress-bar]:bg-[#393123] [&::-webkit-progress-value]:rounded-full [&::-webkit-progress-value]:bg-signal [&::-moz-progress-bar]:bg-signal"/>
                </div>
              )}
            </section>

            <Section number="01" title="YOUTUBE LIVE" action={<span role="status" className="inline-flex items-center gap-1.5 text-sm text-soft"><Icon name={copied ? 'copy' : 'youtube'} className="size-4 text-signal"/>{copied ? `${copied} copied` : 'Copy these into YouTube Studio'}</span>}>
              <div className="grid gap-x-3 gap-y-2 sm:grid-cols-[112px_minmax(0,1fr)_auto] sm:items-center">
                <label className={mono} htmlFor="title">TITLE</label>
                <input id="title" className={`${field} h-11`} value={title} maxLength={100} onChange={(event) => setTitle(event.target.value)}/>
                <button aria-label="Copy title" className={`${button} mb-1 justify-self-start sm:mb-0 sm:w-full`} onClick={() => copy(title, 'Title')}><Icon name={copied === 'Title' ? 'check' : 'copy'} className={copied === 'Title' ? 'size-4 text-signal' : 'size-4'}/>COPY</button>
                <label className={`${mono} sm:self-start sm:pt-3`} htmlFor="description">DESCRIPTION</label>
                <textarea id="description" className={`${field} min-h-[50px] resize-y`} rows={2} value={description} maxLength={5000} onChange={(event) => setDescription(event.target.value)}/>
                <button className={`${button} justify-self-start sm:w-full sm:self-start`} onClick={() => copy(description, 'Description')}><Icon name={copied === 'Description' ? 'check' : 'copy'} className={copied === 'Description' ? 'size-4 text-signal' : 'size-4'}/>COPY DESCRIPTION</button>
              </div>
            </Section>

            <Section number="02" title="SOURCE" action={<span role="status" className={`text-sm ${hasSource ? 'text-signal' : 'text-soft'}`}>{pickerMessage || (hasSource ? 'Source entered' : 'No source selected')}</span>}>
              <div className="grid items-start gap-2.5 sm:grid-cols-[minmax(0,1fr)_auto]">
                <div className="relative flex min-w-0">
                  <Icon name="link" className="pointer-events-none absolute top-3 left-3.5 size-[18px] text-signal"/>
                  <textarea ref={sourceField} aria-label="Playlist or video source" aria-describedby="source-help" className={`${field} min-h-[70px] resize-y pl-10`} placeholder={'Paste a YouTube playlist or video URL…\nOr enter a folder, video paths, or a .txt / .m3u / .m3u8 list.'} rows={2} value={source} onChange={(event) => { setSource(event.target.value); setResetMessage(''); setPickerMessage('') }}/>
                </div>
                <div className="flex flex-wrap gap-2">
                  <button className={`${button} grow`} onClick={() => browse('folder')}><Icon name="folder"/>FOLDER</button>
                  <button className={`${button} grow`} onClick={() => browse('files')}><Icon name="film"/>VIDEOS</button>
                </div>
              </div>
              <p id="source-help" className="mt-2 text-sm text-soft">Video types: <span className="font-mono">{extensions}</span></p>
              {(previewing || preview) && (
                <div className={`mt-3 rounded-lg border px-3 py-2.5 ${preview && !preview.ok ? 'border-[#743838] bg-[#241616]' : 'border-[#4b3b21] bg-[#18150f]'}`}>
                  <p className={`text-sm font-semibold ${preview && !preview.ok ? 'text-danger' : 'text-signal'}`}>
                    {previewing ? 'Checking playlist…' : preview?.ok ? `${preview.count} video${preview.count === 1 ? '' : 's'} found` : preview?.error || 'Playlist could not be read'}
                  </p>
                  {!previewing && preview && preview.videos.length > 0 && (
                    <ol className="mt-2 max-h-36 space-y-1 overflow-y-auto text-sm text-ink">
                      {preview.videos.map((name, index) => (
                        <li key={`${index}-${name}`} className="flex gap-2">
                          <span className="w-6 shrink-0 font-mono text-soft">{index + 1}.</span>
                          <span className="min-w-0 wrap-break-word">{name}</span>
                        </li>
                      ))}
                    </ol>
                  )}
                  {!previewing && preview && !preview.ok && preview.count > 0 && (
                    <p className="mt-1 text-sm text-soft">{preview.count} name{preview.count === 1 ? '' : 's'} read before the error.</p>
                  )}
                </div>
              )}
              <div className="mt-3 grid gap-2 sm:grid-cols-[112px_minmax(0,1fr)_auto] sm:items-center">
                <label className={mono} htmlFor="video-dir">VIDEO FOLDER</label>
                <input id="video-dir" className={`${field} h-11`} value={videoDir} spellCheck={false} disabled={active} placeholder="Folder where videos download and play from" onChange={(event) => { setVideoDir(event.target.value); setResetMessage(''); setPickerMessage('') }}/>
                <div className="flex flex-wrap gap-2">
                  <button className={button} disabled={active} onClick={browseVideoDir}><Icon name="folder"/>CHOOSE</button>
                  <button className={button} onClick={openVideoDir}><Icon name="folder"/>OPEN</button>
                </div>
              </div>
              <p className="mt-2 text-sm text-soft">Playlist videos download once into this folder. The live prepares matching files there and plays from those files. Later starts reuse the saved videos. New installers are saved in the updates folder inside it.</p>
            </Section>

            <Section number="03" title="STREAM KEY">
              <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_auto]">
                <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <div className="relative min-w-0 grow">
                    <Icon name="lock" className="pointer-events-none absolute top-1/2 left-3.5 size-4 -translate-y-1/2 text-soft"/>
                    <input ref={keyField} aria-label="YouTube stream key" aria-describedby="key-help" className={`${field} h-11 pl-10`} type={showKey ? 'text' : 'password'} autoComplete="off" spellCheck={false} placeholder={savedKey ? 'Stream key saved. Paste a new key to replace it.' : 'Paste your YouTube stream key'} value={key} onChange={(event) => { setKey(event.target.value); if (event.target.value.trim()) setSavedKey(true) }}/>
                  </div>
                  <button className={`${button} aria-pressed:border-[#796124] aria-pressed:text-signal`} aria-pressed={showKey} onClick={() => setShowKey(!showKey)}><Icon name="eye"/>{showKey ? 'HIDE' : 'SHOW'}</button>
                </div>
                <p id="key-help" className="mt-2 text-sm text-soft">YouTube Studio → Go live → Stream</p>
                </div>
                <fieldset aria-describedby="quality-detail" className="min-w-0">
                  <legend className="sr-only">QUALITY</legend>
                  <div className="grid grid-cols-3 gap-0.5 rounded-[8px] bg-field ring-1 ring-inset ring-line">
                    {(Object.keys(qualities) as Quality[]).map((value) => (
                      <label key={value} className="cursor-pointer">
                        <input className="peer sr-only" type="radio" name="quality" value={value} checked={quality === value} onChange={() => setQuality(value)}/>
                        <span className="grid min-h-11 place-items-center rounded-[8px] border border-transparent px-2.5 font-mono text-sm font-semibold text-soft hover:text-ink peer-checked:border-[#796124] peer-checked:bg-[#302510] peer-checked:text-signal peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-signal">{value}</span>
                      </label>
                    ))}
                  </div>
                  <p id="quality-detail" className="mt-2 font-mono text-sm text-soft"><span className="font-semibold">{active && quality !== runQuality ? 'NEXT LIVE' : 'QUALITY'}</span> · {qualities[quality]}</p>
                </fieldset>
              </div>
            </Section>
          </div>
          </div>

          <footer className="shrink-0 border-t border-[#4b3b21] bg-linear-to-r from-[#211b11] to-[#171510] px-4 py-2.5 sm:px-6">
            <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5 font-mono text-sm font-semibold text-soft">
              <span className="inline-flex items-center gap-1.5 text-ink"><Icon name="youtube" className="size-[18px] text-signal"/>YOUTUBE</span>
              <span className="rounded-sm border border-[#514528] bg-[#282013] px-1.5 py-0.5 text-xs">AUTO-START <strong className="text-signal">ON</strong></span>
              <span className="rounded-sm border border-[#514528] bg-[#282013] px-1.5 py-0.5 text-xs">AUTO-STOP <strong className="text-signal">OFF</strong></span>
              <span aria-hidden="true">·</span>
              <span>PASTE TITLE AND DESCRIPTION INTO YOUTUBE STUDIO</span>
            </div>
            <p className="mt-1 text-sm text-soft">Keep your PC powered on. The Windows app prevents sleep, reconnects, and resumes after sign-in. Stop with <span className="font-mono text-ink">STOP</span> or the Start menu <span className="font-mono text-ink">Stop Live</span> shortcut.</p>
            <p className="mt-2 flex items-center justify-center gap-2 border-t border-[#4b3b21] pt-2 text-center text-sm text-soft">
              <img src="/company-logo.png" alt="BMTB" className="h-5 w-auto"/>
              <span>© <strong className="font-semibold text-ink">BMTB 2026</strong>. All rights reserved.</span>
              <span aria-hidden="true">·</span>
              <span>VERSION {appVersion}</span>
            </p>
          </footer>
        </div>

      <dialog ref={modal} aria-labelledby="dialog-heading" aria-describedby="dialog-message" onClose={closeDialog} className="m-auto w-[calc(100%-2rem)] max-w-[440px] rounded-xl border border-line bg-panel p-6 text-ink shadow-2xl backdrop:bg-black/75">
        {dialog && <div>
          <Icon name={dialog === 'reset' ? 'reset' : 'info'} className={`mb-3 size-6 ${dialog === 'reset' || dialog === 'start' || dialog === 'resetFailed' || dialog === 'copyright' ? 'text-danger' : 'text-signal'}`}/>
          <h2 id="dialog-heading" className="font-display text-3xl leading-tight font-bold">{dialogs[dialog].title}</h2>
          <div id="dialog-message" className="mt-2 space-y-2 text-sm leading-relaxed text-soft"><p>{dialogMessage && (dialog === 'start' || dialog === 'resetFailed') ? dialogMessage : dialogs[dialog].message}</p>{'detail' in dialogs[dialog] && <p>{dialogs.reset.detail}</p>}</div>
          <div className="mt-5 flex flex-wrap justify-end gap-2">
            <button autoFocus className={button} onClick={() => setDialog(null)}>{dialog === 'reset' || dialog === 'copyright' ? 'CANCEL' : 'OK'}</button>
            {dialog === 'reset' && <button className={`${button} border-danger from-[#902d34] to-[#77252a] text-white hover:from-[#a7373e]`} onClick={reset}>RESET CREATOR</button>}
            {dialog === 'copyright' && <button className={`${button} border-[#ffe179] bg-linear-to-b from-[#ffe378] to-[#ffc927] text-[#1a1304]`} onClick={() => { setDialog(null); void startLive() }}>I OWN THESE VIDEOS, GO LIVE</button>}
          </div>
        </div>}
      </dialog>
    </main>
  )
}
