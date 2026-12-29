import {useEffect, useRef, useState} from 'react'
import {createRoot} from 'react-dom/client'
import {DEMO_LOGINS, SessionEnded, example, request, type RecordView, type RunItem, type RunLists, type Session, type Summary} from './api'
import {Builder} from './Builder'
import {Editor} from './Editor'
import {Icon, Logo, agentIcon, runCode} from './icons'
import {Avatar, Profile} from './Profile'
import {label, sentence} from './Run'
import {Workspace, pillFor, type Mode} from './Workspace'
import './style.css'

const logo = <Logo/>

/** Light or dark, remembered on this computer. Set before the first paint so the page does not flash. */
const savedTheme = () => { try { return localStorage.getItem('dolphin-theme') } catch { return null } }
document.documentElement.dataset.theme = savedTheme()==='dark' ? 'dark' : 'light'

function ThemeToggle(){
  const [theme,set] = useState(document.documentElement.dataset.theme)
  const next = theme==='dark' ? 'light' : 'dark'
  return <button type="button" className="ghost theme-toggle" title={'Switch to '+next+' mode'} aria-label={'Switch to '+next+' mode'} onClick={()=>{
    document.documentElement.dataset.theme = next
    try { localStorage.setItem('dolphin-theme',next) } catch { /* storage blocked: the choice lasts until reload */ }
    set(next)
  }}><Icon name={theme==='dark'?'sun':'moon'} size={17}/></button>
}

type Credentials = {username:string,password:string}
const SUPERVISORS = ['officer','master','admin']

function App(){
  const [user,login] = useState<Session>()
  const [error,fail] = useState('')
  async function open(credentials:Credentials){
    const session = await request<Session>('/auth/login','',credentials)
    login({...session,username:credentials.username})
  }
  async function signIn(credentials:Credentials){
    fail('')
    try { await open(credentials) } catch(err){ fail((err as Error).message) }
  }
  // the key gives each person a fresh screen, so nothing of the last one stays open
  if(user) return <Shell key={user.username} user={user} switchTo={open} logout={(reason='')=>{fail(reason);login(undefined)}}/>
  return <main className="sea"><ThemeToggle/><form className="login" onSubmit={e=>{
    e.preventDefault()
    const f = new FormData(e.currentTarget)
    void signIn({username:String(f.get('username')),password:String(f.get('password'))})
  }}>
    <div className="brand">{logo}<span>Dolphin <i>|</i> <em>AI</em></span></div>
    <p className="tag">Safe, offline agents for every job on board.</p>
    <label>Username<input name="username" autoComplete="username" required/></label>
    <label>Password<input name="password" type="password" autoComplete="current-password" required/></label>
    {error && <p role="alert">{error}</p>}
    <button className="primary wide">Sign in <Icon name="arrow" size={16}/></button>
    {DEMO_LOGINS.length>0 && <div className="demo-logins"><small>Demo accounts (test only)</small>
      {DEMO_LOGINS.map(d=><button type="button" key={d.username} onClick={()=>void signIn(d)}><Avatar name={d.username} role={d.username.replace(/^dev_/,'')} size="small"/>{d.who}</button>)}</div>}
  </form></main>
}

type View = {page:'home'} | {page:'build'} | {page:'inbox'} | {page:'audit'} | {page:'draft', record:RecordView}
  | {page:'agent', agentId:string, mode:Mode}

function Shell({user,switchTo,logout}:{user:Session,switchTo:(c:Credentials)=>Promise<void>,logout:(reason?:string)=>void}){
  const [view,go] = useState<View>({page:'home'})
  const [waiting,count] = useState(0)
  const token = user.access_token
  const ended = (reason:string)=>logout(reason)
  useEffect(()=>{
    let live = true
    const check = ()=>request<RunLists>('/runs',token).then(r=>{ if(live) count(r.for_me.length) }).catch(()=>{})
    void check(); const timer = setInterval(check,8000)
    return ()=>{live=false; clearInterval(timer)}
  },[token])
  const supervisor = user.roles.some(r=>SUPERVISORS.includes(r))
  const openAgent = (agentId:string, mode:Mode = {kind:'new'}) => go({page:'agent',agentId,mode})
  const heading = view.page==='build' ? 'Build an Agent' : view.page==='inbox' ? 'Needs Me' : view.page==='audit' ? 'Audit'
    : view.page==='draft' ? 'New Agent' : view.page==='agent' ? label(view.agentId) : 'Agents'
  return <>
    <header className="topbar">
      <button className="brand" onClick={()=>go({page:'home'})}>{logo}<span>Dolphin <i>|</i> <em>AI</em></span></button>
      <span className="crumb">{view.page==='agent' ? <AgentTitle id={view.agentId} token={token}/> : heading}</span>
      <nav>
        <button className="ghost nav-new" onClick={()=>go({page:'build'})}><Icon name="plus" size={16}/> New Agent</button>
        <button className={'ghost nav-inbox'+(view.page==='inbox'?' on':'')} onClick={()=>go({page:'inbox'})}><Icon name="bell" size={16}/> Needs me
          {waiting>0 && <span className="badge">{waiting}</span>}</button>
        {supervisor && <button className={'ghost nav-audit'+(view.page==='audit'?' on':'')} onClick={()=>go({page:'audit'})}><Icon name="shield" size={16}/> Audit</button>}
        <ThemeToggle/>
        <Profile user={user} switchTo={switchTo} ended={ended}/>
        <button className="ghost nav-logout" onClick={()=>logout()}><Icon name="logout" size={16}/> Logout</button>
      </nav>
    </header>
    {view.page==='home' && <Home user={user} open={openAgent} build={()=>go({page:'build'})} draft={r=>go({page:'draft',record:r})} ended={ended}/>}
    {view.page==='build' && <div className="page narrow"><Builder token={token} back={()=>go({page:'home'})} review={record=>go({page:'draft',record})}/></div>}
    {view.page==='draft' && <div className="page narrow"><div className="card pad"><Editor record={view.record} user={user}
      back={()=>go({page:'home'})} start={id=>openAgent(id)} ended={ended} reload={()=>go({page:'home'})}/></div></div>}
    {view.page==='agent' && <Workspace key={view.agentId} agentId={view.agentId} user={user} mode={view.mode}
      go={mode=>go({page:'agent',agentId:view.agentId,mode})} home={()=>go({page:'home'})} ended={ended}/>}
    {view.page==='inbox' && <Inbox user={user} open={openAgent} ended={ended}/>}
    {view.page==='audit' && <Audit user={user} ended={ended}/>}
  </>
}

function AgentTitle({id,token}:{id:string,token:string}){
  const [name,set] = useState(label(id))
  useEffect(()=>{ request<RecordView>('/agents/'+encodeURIComponent(id),token).then(r=>set(r.config.name)).catch(()=>{}) },[id])
  return <>{name}</>
}

function useLoad<T>(load:()=>Promise<T>, ended:(r:string)=>void){
  const [data,set] = useState<T>()
  const [error,fail] = useState('')
  async function run(){
    fail('')
    try { set(await load()) }
    catch(err){ if(err instanceof SessionEnded) return ended(err.message); fail((err as Error).message) }
  }
  useEffect(()=>{void run()},[])
  return {data,error,reload:run}
}

const madeOn = (iso:string) => new Date(iso).toLocaleString([], {day:'numeric',month:'short',year:'numeric',hour:'numeric',minute:'2-digit'})
const when = (iso?:string | null) => iso ? new Date(iso).toLocaleString([], {day:'2-digit',month:'short',hour:'2-digit',minute:'2-digit'}) : ''

function Home({user,open,build,draft,ended}:{user:Session,open:(id:string,mode?:Mode)=>void,build:()=>void,
  draft:(r:RecordView)=>void,ended:(r:string)=>void}){
  const token = user.access_token
  const {data,error,reload} = useLoad(async()=>({agents:await request<Summary[]>('/agents',token),
    runs:await request<RunLists>('/runs',token)}),ended)
  const [query,search] = useState('')
  const [purposes,setPurposes] = useState<Record<string,string>>({})
  useEffect(()=>{ // agent descriptions for the cards
    data?.agents.forEach(a=>{ if(!purposes[a.id]) request<RecordView>('/agents/'+encodeURIComponent(a.id),token)
      .then(r=>setPurposes(p=>({...p,[a.id]:r.config.purpose}))).catch(()=>{}) })
  },[data])
  const matches = data?.agents.filter(a=>a.name.toLowerCase().includes(query.trim().toLowerCase()))
  const active = data?.runs.mine.filter(r=>r.status!=='finished' && r.status!=='stopped') ?? []
  return <div className="page">
    <div className="hero">
      <div><h1>Agents</h1>
        <p className="muted">Shipboard jobs, guided step by step and recorded for the log</p></div>
      <div className="stats">
        <div className="s-blue"><b>{data?.agents.length ?? '–'}</b><small>Agents</small></div>
        <div className="s-teal"><b>{active.length}</b><small>In progress</small></div>
        <div className={data?.runs.for_me.length ? 'lead' : ''}><b>{data?.runs.for_me.length ?? '–'}</b><small>Waiting on you</small></div>
      </div>
      <button className="primary" onClick={build}><Icon name="chat" size={16}/> Build an agent</button>
    </div>
    {error && <p role="alert">{error} <button onClick={()=>void reload()}>Retry</button></p>}
    <div className="home-grid">
      <div>
        <div className="cards cards-head"><h2>Your agents</h2><AgentSearch query={query} search={search}/></div>
        <div className="cards">
          {matches?.map(a=>{const icon = agentIcon(a.name+' '+(purposes[a.id] ?? ''))
            return <button key={a.id} className="agent-tile" onClick={()=>open(a.id)}>
              <span className={"agent-icon hue-"+icon}><Icon name={icon} size={24}/></span>
              <b>{a.name}</b><p>{purposes[a.id] ?? ''}</p>
              {a.made_at && <small className="made">Made {madeOn(a.made_at)}</small>}
              <span className="tile-foot">{a.generated && <span className="pill made-tag">Generated</span>}
                {a.risk_tier==='safety_critical' && <span className="pill warn">Safety critical</span>}
                {a.status!=='published' && <span className={'pill '+pillFor(a.status)}>{label(a.status)}</span>}</span>
            </button>})}
          <button className="agent-tile add" onClick={()=>draft(example())}><span className="agent-icon hue-quiz"><Icon name="quiz" size={24}/></span>
            <b>Training example</b><p>A ready-made engine room training agent to look at and save.</p></button>
        </div>
        {matches?.length===0 && <p className="muted">No matching agents.</p>}
      </div>
      <aside>
        <div className="card pad"><h3><Icon name="bell"/> Waiting on you</h3>
          {data?.runs.for_me.length ? <RunList runs={data.runs.for_me} open={open} who/> : <p className="muted">Nothing waiting for you.</p>}</div>
        <div className="card pad"><h3><Icon name="history"/> Your recent runs</h3>
          {data?.runs.mine.length ? <RunList runs={data.runs.mine.slice(0,6)} open={open}/> : <p className="muted">No executions yet.</p>}</div>
      </aside>
    </div>
  </div>
}

/** A search icon that opens into a search box as wide as the card below it. It closes again when left empty. */
function AgentSearch({query,search}:{query:string,search:(q:string)=>void}){
  const [opened,show] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  const icon = useRef<HTMLButtonElement>(null)
  return <div className={'search'+(opened?' open':'')}>
    <button ref={icon} type="button" title="Search agents" aria-label="Search agents" aria-expanded={opened}
      onMouseDown={e=>e.preventDefault()} onClick={()=>{ show(true); input.current?.focus() }}><Icon name="search" size={18}/></button>
    <input ref={input} type="search" aria-label="Agent name" placeholder="Search agents" value={query} tabIndex={opened?0:-1} aria-hidden={!opened}
      onChange={e=>search(e.target.value)} onBlur={()=>{ if(!query.trim()) show(false) }}
      onKeyDown={e=>{ if(e.key==='Escape'){ search(''); show(false); icon.current?.focus() } }}/>
  </div>
}

function RunList({runs,open,who}:{runs:RunItem[],open:(id:string,mode?:Mode)=>void,who?:boolean}){
  return <>{runs.map(r=><button key={r.run_id} className="recent-row" onClick={()=>open(r.agent_id,{kind:'run',runId:r.run_id})}>
    <span><b className="code">{runCode(r.agent_name,r.run_id)}</b><small>{r.agent_name}{who && r.owner ? ' · '+r.owner : ''} · {when(r.started_at)}</small></span>
    <span className={'pill '+pillFor(r.status)}>{label(r.status)}</span></button>)}</>
}

function Inbox({user,open,ended}:{user:Session,open:(id:string,mode?:Mode)=>void,ended:(r:string)=>void}){
  const token = user.access_token
  const {data,error,reload} = useLoad(async()=>{
    const runs = await request<RunLists>('/runs',token)
    const agents = (await request<Summary[]>('/agents',token)).filter(a=>a.status==='awaiting_approval')
    return {runs:runs.for_me, agents}
  },ended)
  useEffect(()=>{ const t = setInterval(()=>void reload(),8000); return ()=>clearInterval(t) },[])
  const approver = user.roles.some(r=>['master','admin'].includes(r))
  return <div className="page narrow">
    <div className="bar"><h1>Needs me</h1><button className="quiet" onClick={()=>void reload()}>Refresh</button></div>
    {error && <p role="alert">{error}</p>}
    <div className="card pad"><h3><Icon name="alert"/> Permits and alerts</h3>
      {data?.runs.length ? <RunList runs={data.runs} open={open} who/> : <p className="muted">Nothing waiting for you.</p>}</div>
    {approver && data && data.agents.length>0 && <div className="card pad"><h3><Icon name="shield"/> Agents to approve</h3>
      {data.agents.map(a=><button className="recent-row" key={a.id} onClick={()=>open(a.id,{kind:'details'})}>
        <span><b>{a.name}</b><small>v{a.version} · {label(a.risk_tier)} risk</small></span><span className="pill warn">review</span></button>)}</div>}
  </div>
}

type AuditRow = {id:number, action:string, run_id:string | null, user_id:string, agent_id:string, step:string, at:string, payload:any}
type LogRow = {id:number, action:string, target:string, username:string, factor:string, at?:string, detail:any}

function Audit({user,ended}:{user:Session,ended:(r:string)=>void}){
  const token = user.access_token
  const {data:rows,error} = useLoad(()=>request<AuditRow[]>('/audit',token),ended)
  const readsLog = user.roles.some(r=>['master','admin'].includes(r))
  const {data:log} = useLoad(()=>readsLog ? request<LogRow[]>('/approval-log',token) : Promise.resolve([] as LogRow[]),ended)
  const [chain,check] = useState('')
  const admin = user.roles.includes('admin')
  const latest = rows ? [...rows].reverse().slice(0,150) : []
  return <div className="page">
    <div className="bar"><h1>Audit</h1>
      {admin && <button className="primary" onClick={async()=>{
        const r = await request<{ok:boolean,message:string}>('/audit/verify',token); check((r.ok?'✓ ':'✗ ')+r.message)}}>
        <Icon name="shield" size={16}/> Verify the hash chain</button>}</div>
    <p className="muted">Every build, save, approval and run step, newest first. Each row carries the hash of the row before it, so a changed or deleted row breaks the chain.</p>
    {chain && <p className={chain.startsWith('✓')?'ok':''} role="status">{chain}</p>}
    {error && <p role="alert">{error}</p>}
    {readsLog && log && log.length>0 && <div className="card pad"><h3>Approval log ({log.length})</h3><table className="grid"><thead>
      <tr><th>Action</th><th>By</th><th>Target</th><th>Confirmed with</th><th>When</th></tr></thead><tbody>
      {log.slice(0,50).map(l=><tr key={l.id}><td>{sentence(l.action)}</td><td>{l.username}</td><td>{l.target.slice(0,12)}</td><td>{l.factor}</td>
        <td>{when(l.at)}</td></tr>)}</tbody></table></div>}
    <div className="card pad"><h3>Audit trail</h3><table className="grid"><thead><tr><th>When</th><th>Action</th><th>Agent</th><th>Step</th><th>User</th><th>What</th></tr></thead><tbody>
      {latest.map(r=><tr key={r.id}><td>{when(r.at)}</td><td>{sentence(r.action)}</td><td>{r.agent_id}</td>
        <td>{r.step}</td><td>{r.user_id}</td><td>{r.payload?.message ?? r.payload?.outcome ?? ''}</td></tr>)}
    </tbody></table></div>
  </div>
}

createRoot(document.getElementById('root')!).render(<App/>)
