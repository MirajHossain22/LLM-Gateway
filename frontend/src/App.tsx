import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import {
  Activity, ArrowDownRight, ArrowRight, ArrowUpRight, BookOpen, Check, CheckCircle2,
  ChevronRight, CircleHelp, Clock3, Copy, DollarSign, ExternalLink, GitBranch,
  KeyRound, Layers3, LayoutDashboard, Loader2, LogOut, Menu, Network,
  Play, Radio, RefreshCw, Search, Server, ShieldCheck, Terminal, Users, X,
} from 'lucide-react'
import { Button } from './components/ui/button'
import { request, money, number, type Status, type ModelList, type Team } from './lib/api'
import { parseMetrics, type Metrics } from './lib/metrics'

const pages = [
  { id: 'overview', name: 'Overview', icon: LayoutDashboard, description: 'A clear view of your LLM infrastructure.' },
  { id: 'providers', name: 'Providers', icon: Network, description: 'Configuration and circuit state, across every provider.' },
  { id: 'teams', name: 'Teams & budgets', icon: Users, description: 'Keep usage in view and spending under control.' },
  { id: 'playground', name: 'Playground', icon: Terminal, description: 'Send a request. See exactly where it goes.' },
] as const
type Page = typeof pages[number]['id']
type Run = { time: string; provider: string; model: string; latency: number; fallback: boolean; attempts: string; tokens: number; text: string; raw: string }
function currentPage(): Page { return pages.find(p => p.id === location.hash.slice(1))?.id ?? 'overview' }
function Badge({ children, tone = 'neutral' }: { children: ReactNode; tone?: string }) { return <span className={`badge ${tone}`}>{children}</span> }
function Panel({ title, subtitle, action, children, className = '' }: { title: string; subtitle?: string; action?: ReactNode; children: ReactNode; className?: string }) {
  return <section className={`panel ${className}`}><div className="panel-head"><div><h2>{title}</h2>{subtitle && <p>{subtitle}</p>}</div>{action}</div>{children}</section>
}
function Empty({ icon = <KeyRound />, title, children, action }: { icon?: ReactNode; title: string; children: ReactNode; action?: ReactNode }) {
  return <div className="empty"><span className="empty-icon">{icon}</span><h3>{title}</h3><p>{children}</p>{action}</div>
}

export default function App() {
  const [page, setPage] = useState<Page>(currentPage)
  const [mobile, setMobile] = useState(false)
  const [narrow, setNarrow] = useState(() => matchMedia('(max-width: 760px)').matches)
  const [adminKey, setAdminKey] = useState('')
  const [teamKey, setTeamKey] = useState('')
  const [status, setStatus] = useState<Status | null>(null)
  const [metrics, setMetrics] = useState<Metrics | null>(null)
  const [ready, setReady] = useState<boolean | null>(null)
  const [updated, setUpdated] = useState<Date | null>(null)
  const [error, setError] = useState('')
  const [adminError, setAdminError] = useState('')
  const [loading, setLoading] = useState(false)
  const [refresh, setRefresh] = useState(0)
  const [autoRefresh, setAutoRefresh] = useState(true)
  const [connectionOpen, setConnectionOpen] = useState(false)
  const [search, setSearch] = useState('')
  const [runs, setRuns] = useState<Run[]>([])
  const active = pages.find(p => p.id === page)!

  useEffect(() => {
    const media = matchMedia('(max-width: 760px)')
    const change = () => { setNarrow(media.matches); if (!media.matches) setMobile(false) }
    media.addEventListener('change', change)
    return () => media.removeEventListener('change', change)
  }, [])

  useEffect(() => {
    if (!narrow || !mobile) return
    const previous = document.activeElement as HTMLElement | null
    document.querySelector<HTMLElement>('nav [aria-current="page"]')?.focus()
    const escape = (event: KeyboardEvent) => { if (event.key === 'Escape') setMobile(false) }
    window.addEventListener('keydown', escape)
    return () => { window.removeEventListener('keydown', escape); previous?.focus() }
  }, [narrow, mobile])

  useEffect(() => {
    const handler = () => { setPage(currentPage()); setMobile(false) }
    window.addEventListener('hashchange', handler)
    return () => window.removeEventListener('hashchange', handler)
  }, [])

  useEffect(() => {
    let cancelled = false, busy = false
    const controller = new AbortController()
    async function load() {
      if (busy) return
      busy = true
      setLoading(true)
      const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(12000)])
      const [publicData, adminData] = await Promise.allSettled([
        Promise.all([request('/metrics', '', { signal }).then(r => r.text()), fetch('/ready', { cache: 'no-store', signal }).then(async r => {
          if (r.status !== 200 && r.status !== 503) throw new Error('Readiness unavailable')
          return (await r.json()).ready === true
        })]),
        adminKey ? request('/admin/status', adminKey, { signal }).then(r => r.json() as Promise<Status>) : Promise.resolve(null),
      ])
      if (cancelled) return
      if (publicData.status === 'fulfilled') {
        setMetrics(parseMetrics(publicData.value[0])); setReady(publicData.value[1]); setUpdated(new Date()); setError('')
      } else { setError('Cannot reach the gateway. Check the server and refresh to reconnect.'); setReady(null) }
      if (adminData.status === 'fulfilled') { setStatus(adminData.value); setAdminError('') }
      else { setStatus(null); setAdminError(adminData.reason instanceof Error ? adminData.reason.message : 'Admin data unavailable.') }
      setLoading(false); busy = false
    }
    void load()
    const timer = window.setInterval(() => { if (autoRefresh && !document.hidden) void load() }, 15000)
    return () => { cancelled = true; controller.abort(); clearInterval(timer) }
  }, [adminKey, refresh, autoRefresh])

  function disconnect() { setAdminKey(''); setTeamKey(''); setStatus(null); setRuns([]); setAdminError('') }
  const connectButton = <Button variant="outline" onClick={() => setConnectionOpen(true)}><KeyRound size={15} />Connect workspace</Button>
  const providers = Object.entries(status?.providers ?? {})
  const teams = Object.entries(status?.teams ?? {})
  const spent = teams.length && teams.every(([, t]) => t.usage) ? teams.reduce((sum, [, t]) => sum + t.usage!.daily_usd, 0) : null

  function ProviderTable({ compact = false }: { compact?: boolean }) {
    const filtered = providers.filter(([name]) => compact || name.toLowerCase().includes(search.toLowerCase()))
    if (!status) return <Empty title="Your providers, all in one place">Connect with your admin key to see configuration and circuit states.{adminError && <span className="inline-error">{adminError}</span>}{connectButton}</Empty>
    return <><div className="table-scroll"><table><thead><tr><th>Provider</th><th>Configuration</th><th>Circuit</th>{!compact && <th>Served requests</th>}</tr></thead><tbody>
      {filtered.map(([name, p]) => <tr key={name}><td><div className="provider-cell"><span className={`provider-logo ${p.kind === 'mock' ? 'mock' : ''}`}><Server size={17} /></span><div><strong>{name}</strong><span>{p.kind === 'mock' ? 'Demo provider' : p.kind === 'ollama' ? 'Local inference' : 'Cloud provider'}</span></div></div></td>
        <td><Badge tone={p.available ? 'positive' : 'neutral'}><span className="dot" />{p.available ? 'Configured' : 'Missing API key'}</Badge></td>
        <td><span className={`circuit ${p.circuit === 'open' ? 'warning-text' : ''}`}><GitBranch size={14} />{p.circuit === 'closed' ? 'Closed' : p.circuit === 'half_open' ? 'Half-open' : 'Open'}</span></td>
        {!compact && <td className="mono">{metrics ? number(metrics.providers[name] ?? 0) : '—'}</td>}</tr>)}
    </tbody></table></div>{!filtered.length && <p className="table-note">No providers match “{search}”.</p>}<p className="table-note"><CircleHelp size={14} />Configured means credentials are present or not required. Reachability is not probed.</p></>
  }

  return <div className="app-shell">
    <a className="skip-link" href="#main-content" onClick={e => { e.preventDefault(); document.getElementById('main-content')?.focus() }}>Skip to content</a>
    {mobile && <button className="nav-backdrop" aria-label="Close navigation" onClick={() => setMobile(false)} />}
    <aside className={`sidebar ${mobile ? 'is-open' : ''}`} inert={narrow && !mobile}>
      <button className="mobile-nav-close" aria-label="Close navigation" onClick={() => setMobile(false)}><X size={18} /></button>
      <a className="brand" href="#overview"><span className="brand-symbol"><Layers3 size={23} /></span><span>LLM Gateway<span className="brand-caption">INFRASTRUCTURE CONSOLE</span></span></a>
      <div className="workspace-label"><span className="workspace-avatar">W</span><div>Workspace<span>{adminKey ? 'Admin connected' : 'Local gateway'}</span></div><span className={`dot ${adminKey ? 'connected-dot' : ''}`} /></div>
      <div className="nav-heading">WORKSPACE</div>
      <nav aria-label="Main navigation">{pages.map(({ id, name, icon: Icon }) => <a key={id} href={`#${id}`} aria-current={page === id ? 'page' : undefined}><Icon size={18} /><span>{name}</span>{id === 'playground' && <span className="nav-new">TRY IT</span>}</a>)}</nav>
      <div className="sidebar-bottom"><div className="sidebar-note"><ShieldCheck size={21} /><h3>Built for resilience.</h3><p>One endpoint. Multiple providers. A fallback when it matters.</p><a href="/docs" target="_blank" rel="noreferrer">Explore the API <ArrowUpRight size={14} /></a></div>
        <a className="docs-link" href="/docs" target="_blank" rel="noreferrer"><BookOpen size={17} />API documentation<ExternalLink size={13} /></a>
        <div className="sidebar-foot"><span className="dot" />OpenAI-compatible API</div>
      </div>
    </aside>
    <div className="main-shell" inert={narrow && mobile}><header className="topbar"><div className="breadcrumb"><button className="mobile-toggle" aria-label="Open navigation" aria-expanded={mobile} onClick={() => setMobile(!mobile)}><Menu size={21} /></button><span>Workspace</span><ChevronRight size={13} /><strong>{active.name}</strong></div><div className="topbar-actions"><span className="environment"><span className="dot" />{location.hostname === 'localhost' || location.hostname === '127.0.0.1' ? 'Local environment' : 'Gateway environment'}</span><span className="top-divider" /><Button variant="ghost" onClick={() => setConnectionOpen(true)}><KeyRound size={15} /><span>{adminKey || teamKey ? 'Connection' : 'Connect'}</span></Button></div></header>
      <main id="main-content" tabIndex={-1}>
        <div className="page-heading"><div><div className="eyebrow">YOUR GATEWAY, AT A GLANCE</div><h1>{active.name}</h1><p>{active.description}</p></div><div className="heading-actions"><Button variant="outline" onClick={() => setRefresh(n => n + 1)} disabled={loading}><RefreshCw size={15} className={loading ? 'spin' : ''} />Refresh</Button>{page !== 'playground' && <Button asChild><a href="#playground"><Play size={14} />Send a request</a></Button>}</div></div>
        {error && <div className="alert" role="alert"><Activity size={18} /><div><strong>Connection interrupted</strong><p>{error} Previous metrics may be stale.</p></div></div>}
        <div className="status-strip"><div><span className={`status-orb ${ready === true ? 'is-ready' : ready === false ? 'is-warning' : ''}`} /><strong>{ready === true ? 'Gateway ready' : ready === false ? 'Gateway not ready' : loading ? 'Connecting to gateway' : 'Gateway unavailable'}</strong><span className="status-detail">{ready === true ? 'Accepting requests' : ready === false ? 'Check the backing store' : 'Waiting for a live status'}</span></div><div><span className="updated">{updated ? `Updated ${updated.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })}` : 'No snapshot yet'}</span><label className="refresh-control"><input type="checkbox" checked={autoRefresh} onChange={e => setAutoRefresh(e.target.checked)} />Auto-refresh</label></div></div>

        {page === 'overview' && <>
          <div className="stats-grid">
            <Stat label="Routed requests" value={metrics ? number(metrics.requests) : '—'} detail="Since this process started" icon={<ArrowUpRight />} />
            <Stat label="Successful requests" value={metrics?.requests ? `${(metrics.successful / metrics.requests * 100).toFixed(1)}%` : '—'} detail={metrics ? `${number(metrics.successful)} completed successfully` : 'Waiting for metrics'} icon={<CheckCircle2 />} />
            <Stat label="Average latency" value={metrics?.latencyMs != null ? number(metrics.latencyMs) : '—'} suffix={metrics?.latencyMs != null ? 'ms' : ''} detail="Recorded completion duration" icon={<Clock3 />} />
            <Stat label="Today's spend" value={spent != null ? money(spent) : '—'} detail={status ? 'Estimated · UTC day' : 'Connect to see team spend'} icon={<DollarSign />} />
          </div>
          <div className="overview-grid"><Panel title="Request distribution" subtitle="Successful requests by provider" action={<Badge>Since restart</Badge>}>
            <div className="distribution-summary"><strong>{metrics ? number(metrics.successful) : '—'}</strong><span>requests served</span><span className="metric-footnote"><GitBranch size={14} />{metrics ? number(metrics.fallbacks) : '—'} fallbacks</span></div>
            {metrics && metrics.successful > 0 ? <div className="bar-chart">{Object.entries(metrics.providers).sort((a, b) => b[1] - a[1]).map(([name, count], i) => <div className="bar-row" key={name}><div><span className={`chart-dot tone-${i % 3}`} /><span>{name}</span><strong>{number(count)}</strong><span>{Math.round(count / metrics.successful * 100)}%</span></div><div className="bar-track"><div className={`bar-fill tone-${i % 3}`} style={{ width: `${count / metrics.successful * 100}%` }} /></div></div>)}</div> : <Empty icon={<Activity />} title="Ready for your first request">Run a request in the playground to see provider activity here.</Empty>}
            <div className="panel-footer"><span><Radio size={14} />Live Prometheus counters</span><span>{metrics ? number(metrics.tokens) : '—'} tokens processed</span></div>
          </Panel>
          <section className="routing-card"><div className="routing-eyebrow"><GitBranch size={16} />RESILIENT BY DESIGN</div><h2>Keep your requests<br />moving.</h2><p>Your gateway retries transient failures and routes to the next configured provider.</p><div className="route-illustration" aria-label="Request flows from your application through the gateway to a provider"><span><Terminal size={18} />Your app</span><i /><span className="route-hub"><Layers3 size={22} />Gateway</span><i /><span><Server size={18} />Provider</span></div><a href="#playground">Try the demo model <ArrowRight size={17} /></a><div className="routing-foot"><ShieldCheck size={14} />Mock responses. No provider charges.</div></section></div>
          <div className="lower-grid"><Panel title="Provider status" subtitle={status ? `${providers.length} providers in your configuration` : 'Configuration and circuit breakers'} action={<a className="text-link" href="#providers">View all <ArrowUpRight size={15} /></a>}><ProviderTable compact /></Panel>
            <Panel title="Team budgets" subtitle="Daily estimated spend · USD" action={<a className="text-link" href="#teams">Details <ArrowUpRight size={15} /></a>}>
              {status ? <div className="team-list">{teams.map(([name, team]) => <BudgetRow key={name} name={name} team={team} />)}{!teams.length && <p>No teams configured.</p>}<p className="subtle-note">Budgets are soft caps. Concurrent requests can exceed a limit.</p></div> : <Empty icon={<Users />} title="Give every team a boundary">Connect your workspace to view spend, budgets, and rate limits.{connectButton}</Empty>}
            </Panel></div>
        </>}

        {page === 'providers' && <><div className="section-intro"><div><h2>Your provider fleet <span className="count-pill">{status ? providers.length : '—'}</span></h2><p>A closed circuit allows requests; it does not guarantee availability.</p></div><label className="search-field"><Search size={16} /><input aria-label="Search providers" placeholder="Find a provider…" value={search} onChange={e => setSearch(e.target.value)} /></label></div><Panel title="Configured providers" subtitle="Read-only · managed in gateway.yaml"><ProviderTable /></Panel><div className="explanation-grid"><Info icon={<RefreshCw />} title="Retry, then route" text="Transient upstream failures retry with backoff before moving to the next provider." /><Info icon={<GitBranch />} title="Circuit protection" text="Repeated failures open a circuit. After cooldown, a probe can restore traffic." /><Info icon={<ShieldCheck />} title="Safe streaming" text="Fallback is possible before the first chunk. After that, errors stay with the stream." /></div></>}

        {page === 'teams' && <><Panel title="Teams & spending limits" subtitle="Spend windows use UTC. Values are estimates from configured prices.">
          {status ? <div className="team-cards">{teams.map(([name, team]) => <article className="team-card" key={name}><BudgetRow name={name} team={team} /><dl><div><dt>Monthly spend</dt><dd>{team.usage ? money(team.usage.monthly_usd) : 'Unavailable'} <span>/ {team.budget.monthly_usd ? money(team.budget.monthly_usd) : 'No cap'}</span></dd></div><div><dt>Request limit</dt><dd>{number(team.rate_limit.requests_per_minute)} <span>/ minute</span></dd></div><div><dt>Burst capacity</dt><dd>{number(team.rate_limit.burst ?? team.rate_limit.requests_per_minute)} <span>requests</span></dd></div></dl></article>)}</div> : <Empty icon={<Users />} title="See how your teams use the gateway">Connect with your admin key to view budgets and rate limits.{connectButton}</Empty>}
        </Panel><div className="info-banner"><ShieldCheck size={20} /><p><strong>Limits are managed in your gateway configuration.</strong> Budgets are checked before each request and charged afterward. Concurrent requests may exceed a soft cap.</p></div></>}

        {page === 'playground' && <Playground key={teamKey} teamKey={teamKey} connect={() => setConnectionOpen(true)} onRun={run => { setRuns(previous => [run, ...previous].slice(0, 10)); setRefresh(n => n + 1) }} runs={runs} />}

        <footer className="page-footer"><span><Layers3 size={14} />LLM Gateway<span className="footer-separator">/</span>Infrastructure, simplified.</span><a href="/docs" target="_blank" rel="noreferrer">API reference <ArrowUpRight size={13} /></a></footer>
      </main>
    </div>
    {connectionOpen && <Connection initialAdmin={adminKey} initialTeam={teamKey} close={() => setConnectionOpen(false)} connected={!!(adminKey || teamKey)} disconnect={() => { disconnect(); setConnectionOpen(false) }} save={(admin, team) => { setAdminKey(admin); setTeamKey(team); setConnectionOpen(false); setRefresh(n => n + 1) }} />}
  </div>
}

function Stat({ label, value, detail, suffix, icon }: { label: string; value: string; detail: string; suffix?: string; icon: ReactNode }) {
  return <section className="stat"><div className="stat-top"><h2>{label}</h2>{icon}</div><div className="stat-number">{value}<span>{suffix}</span></div><p>{detail}</p></section>
}
function Info({ icon, title, text }: { icon: ReactNode; title: string; text: string }) { return <div className="explanation"><span>{icon}</span><h3>{title}</h3><p>{text}</p></div> }
function BudgetRow({ name, team }: { name: string; team: Team }) {
  const spent = team.usage?.daily_usd, cap = team.budget.daily_usd
  const percent = spent != null && cap ? spent / cap * 100 : null
  return <div className="budget-row"><div className="budget-title"><span className="team-avatar">{name.slice(0, 2).toUpperCase()}</span><strong>{name}</strong><span>{percent != null ? `${Math.round(percent)}% used` : cap ? 'Usage unavailable' : 'No daily cap'}</span></div><div className="budget-amount"><strong>{spent != null ? money(spent) : 'Unavailable'}</strong><span>{cap ? `of ${money(cap)}` : 'today'}</span></div>{percent != null && <progress className={percent >= 90 ? 'high-usage' : ''} value={Math.min(percent, 100)} max={100} aria-label={`${name} daily budget used`} />}</div>
}

function Connection({ initialAdmin, initialTeam, close, save, disconnect, connected }: { initialAdmin: string; initialTeam: string; close: () => void; save: (admin: string, team: string) => void; disconnect: () => void; connected: boolean }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [admin, setAdmin] = useState(initialAdmin), [team, setTeam] = useState(initialTeam)
  const [error, setError] = useState(''), [busy, setBusy] = useState(false)
  useEffect(() => { dialog.current?.showModal() }, [])
  async function submit(e: FormEvent) {
    e.preventDefault(); setError(''); setBusy(true)
    try {
      if (!admin.trim() && !team.trim()) throw new Error('Enter an admin key, a team key, or both.')
      await Promise.all([admin.trim() ? request('/admin/status', admin.trim()) : null, team.trim() ? request('/v1/models', team.trim()) : null])
      save(admin.trim(), team.trim())
    } catch (err) { setError(err instanceof Error ? err.message : 'Could not connect. Please try again.') }
    finally { setBusy(false) }
  }
  return <dialog ref={dialog} className="connection-dialog" aria-labelledby="connection-title" onCancel={close}>
    <button className="dialog-close" aria-label="Close connection settings" onClick={close}><X size={20} /></button><div className="dialog-icon"><KeyRound size={23} /></div><h2 id="connection-title">Connect your workspace</h2><p>Use your gateway keys to unlock provider insights and send requests.</p><form onSubmit={submit}>
      <label htmlFor="admin-key">Admin key <span>For providers & budgets</span></label><input id="admin-key" type="password" autoComplete="off" value={admin} onChange={e => setAdmin(e.target.value)} placeholder="Enter your admin key" /><p className="field-help">The ADMIN_API_KEY value in your server’s .env file.</p>
      <label htmlFor="team-key">Team key <span>For the playground</span></label><input id="team-key" type="password" autoComplete="off" value={team} onChange={e => setTeam(e.target.value)} placeholder="Enter a team API key" /><p className="field-help">Use a configured team key, such as PLATFORM_API_KEY.</p>
      {error && <p className="form-error" role="alert">{error}</p>}<div className="privacy-note"><ShieldCheck size={16} />Keys stay in this tab’s memory and are cleared on reload.</div><Button type="submit" className="w-full" disabled={busy}>{busy ? <Loader2 className="spin" /> : <ArrowRight />} {busy ? 'Checking connection…' : 'Connect workspace'}</Button>
      {connected && <Button type="button" variant="ghost" className="w-full disconnect" onClick={disconnect}><LogOut />Disconnect & clear keys</Button>}
    </form></dialog>
}

function Playground({ teamKey, connect, onRun, runs }: { teamKey: string; connect: () => void; onRun: (run: Run) => void; runs: Run[] }) {
  const [models, setModels] = useState<string[]>([]), [model, setModel] = useState('')
  const [prompt, setPrompt] = useState('Explain what an LLM gateway does in one sentence.')
  const [busy, setBusy] = useState(false), [error, setError] = useState(''), [consent, setConsent] = useState(false)
  const [result, setResult] = useState<Run | null>(null), [raw, setRaw] = useState(false), [copied, setCopied] = useState(false)
  const [reloadModels, setReloadModels] = useState(0)
  const controller = useRef<AbortController | null>(null)
  useEffect(() => {
    let cancelled = false
    const abort = new AbortController()
    if (teamKey) {
      setError('')
      request('/v1/models', teamKey, { signal: AbortSignal.any([abort.signal, AbortSignal.timeout(15000)]) }).then(r => r.json() as Promise<ModelList>).then(data => {
        if (!cancelled) { const ids = data.data.map(m => m.id); setModels(ids); setModel(ids.includes('demo') ? 'demo' : ids[0] ?? '') }
      }).catch(err => { if (!cancelled) setError(err.message) })
    }
    return () => { cancelled = true; abort.abort() }
  }, [teamKey, reloadModels])
  useEffect(() => () => controller.current?.abort(), [])
  async function submit(e: FormEvent) {
    e.preventDefault(); setBusy(true); setError(''); setResult(null); setCopied(false)
    const started = performance.now(), abort = new AbortController()
    controller.current = abort
    try {
      const response = await request('/v1/chat/completions', teamKey, {
        method: 'POST', headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ model, messages: [{ role: 'user', content: prompt.trim() }], max_tokens: 128, stream: false }),
        signal: AbortSignal.any([abort.signal, AbortSignal.timeout(60000)]),
      })
      const body = await response.json()
      const run: Run = { time: new Date().toLocaleTimeString(), provider: response.headers.get('x-gateway-provider') ?? 'Unknown', model,
        latency: Math.round(performance.now() - started), fallback: response.headers.get('x-gateway-fallback') === 'true',
        attempts: response.headers.get('x-gateway-attempts') ?? '—', tokens: body.usage?.total_tokens ?? 0,
        text: body.choices?.[0]?.message?.content ?? 'No text returned.', raw: JSON.stringify(body, null, 2) }
      setResult(run); onRun(run)
    } catch (err) { setError(err instanceof Error ? err.message : 'Request failed.') }
    finally { setBusy(false); controller.current = null }
  }
  return <>
    {!teamKey && <div className="info-banner"><KeyRound size={20} /><p><strong>Connect a team key to send your first request.</strong> Your key determines which models you can use.</p><Button variant="outline" onClick={connect}>Connect key <ArrowRight size={14} /></Button></div>}
    <div className="playground-grid"><Panel title="Compose a request" subtitle="OpenAI-compatible chat completion" action={<Badge>POST</Badge>}><form className="request-form" onSubmit={submit}>
      <label htmlFor="model">Model</label><div className="model-field"><select id="model" value={model} disabled={!models.length || busy} onChange={e => { setModel(e.target.value); setConsent(false) }}><option value="" disabled>{teamKey ? 'Loading models…' : 'Connect a team key first'}</option>{models.map(m => <option key={m}>{m}</option>)}</select>{teamKey && <Button type="button" variant="outline" aria-label="Reload models" onClick={() => setReloadModels(n => n + 1)} disabled={busy}><RefreshCw size={15} /></Button>}</div>
      <p className="field-help">{model === 'demo' ? 'The default demo route uses mock providers.' : 'Models available to the connected team.'}</p>
      <label htmlFor="prompt">Message</label><textarea id="prompt" value={prompt} onChange={e => setPrompt(e.target.value)} rows={7} maxLength={12000} placeholder="What would you like to ask?" required /><div className="request-options"><span><Terminal size={14} />Text completion</span><span>Max output: 128 tokens</span></div>
      {model && model !== 'demo' && <label className="consent"><input type="checkbox" checked={consent} onChange={e => setConsent(e.target.checked)} />I understand this may call a real provider and incur charges.</label>}
      {error && <p className="form-error" role="alert">{error}</p>}
      <Button type="submit" className="w-full" disabled={busy || !teamKey || !model || !prompt.trim() || (model !== 'demo' && !consent)}>{busy ? <Loader2 className="spin" /> : <Play size={15} />}{busy ? 'Waiting for response…' : 'Send request'}</Button>
      <p className="field-help centered">Your gateway applies routing, rate limits, and budgets.</p>
    </form></Panel><Panel title="Response" subtitle={result ? `Served by ${result.provider}` : 'Your response and routing details appear here'} action={result && <Badge tone="positive"><Check size={12} />200 OK</Badge>}>
      {result ? <div className="result"><div className="result-meta"><span><Clock3 size={14} />{number(result.latency)} ms</span><span>{number(result.tokens)} tokens</span><span><GitBranch size={14} />{result.fallback ? 'Fallback used' : 'Primary route'}</span></div><div className="response-toolbar"><div role="group" aria-label="Response format"><button aria-pressed={!raw} onClick={() => setRaw(false)}>Message</button><button aria-pressed={raw} onClick={() => setRaw(true)}>JSON</button></div><button aria-label="Copy response" onClick={async () => { try { await navigator.clipboard.writeText(raw ? result.raw : result.text); setCopied(true) } catch { setError('Could not copy. Select the response text to copy it manually.') } }}>{copied ? <Check size={15} /> : <Copy size={15} />}{copied ? 'Copied' : 'Copy'}</button></div><pre className={raw ? 'raw-response' : 'message-response'}>{raw ? result.raw : result.text}</pre><div className="response-footer"><span>Provider <strong>{result.provider}</strong></span><span>Route attempts <strong>{result.attempts}</strong></span></div></div> : <Empty icon={busy ? <Loader2 className="spin" /> : <Terminal />} title={busy ? 'Routing your request' : 'A little clarity with every call.'}>{busy ? 'The gateway is finding an available provider.' : 'See the answer, provider, timing, and fallback details in one place.'}</Empty>}
    </Panel></div>
    <Panel title="Recent playground requests" subtitle="This tab only · last 10 successful requests"><div className="table-scroll"><table><thead><tr><th>Time</th><th>Model</th><th>Provider</th><th>Latency</th><th>Routing</th></tr></thead><tbody>{runs.map((run, i) => <tr key={`${run.time}-${i}`}><td className="mono">{run.time}</td><td>{run.model}</td><td>{run.provider}</td><td className="mono">{run.latency} ms</td><td><Badge tone={run.fallback ? 'warning' : 'positive'}>{run.fallback ? <ArrowDownRight size={12} /> : <Check size={12} />}{run.fallback ? 'Fallback' : 'Primary'}</Badge></td></tr>)}</tbody></table></div>{!runs.length && <p className="table-note">No requests yet. Send one above to get started.</p>}</Panel>
  </>
}
