import {useEffect, useState} from 'react'
import {createRoot} from 'react-dom/client'
import {ApiError, DEMO_LOGINS, SessionEnded, example, isSenior, request,
  type RecordView, type RunItem, type RunLists, type Session, type Summary} from './api'
import {Builder} from './Builder'
import {Run} from './Run'
import './style.css'

const label = (text:string) => text.replaceAll('_',' ')
const brand = <strong className="brand"><svg width="40" height="32" viewBox="0 0 40 32" aria-hidden="true">
  <path fill="#54e0ce" d="M1 24Q8 9 19 8L16 2Q24 3 27 9Q35 10 39 17L31 16Q19 12 8 24L9 31L4 27L0 29Z"/>
</svg>Dolphin AI</strong>
const SUPERVISORS = ['officer','master','admin']

function App(){
  const [user,login] = useState<Session>()
  const [error,fail] = useState('')
  async function signIn(credentials:{username:string,password:string}){
    fail('')
    try {
      const session = await request<Session>('/auth/login','',credentials)
      login({...session,username:credentials.username})
    } catch(err){ fail((err as Error).message) }
  }
  if(user) return <Shell user={user} logout={(reason='')=>{fail(reason);login(undefined)}}/>
  return <main className="sea"><form onSubmit={e=>{
    e.preventDefault()
    const f = new FormData(e.currentTarget)
    void signIn({username:String(f.get('username')),password:String(f.get('password'))})
  }}>
    {brand}
    <h1>Sign in</h1>
    <label>Username<input name="username" autoComplete="username" required/></label>
    <label>Password<input name="password" type="password" autoComplete="current-password" required/></label>
    {error && <p role="alert">{error}</p>}
    <button>Open workspace →</button>
    {DEMO_LOGINS.length>0 && <div className="demo-logins"><small>Demo accounts (test only)</small>
      {DEMO_LOGINS.map(d=><button type="button" key={d.username} className="quiet"
        onClick={()=>void signIn(d)}>{d.who}</button>)}</div>}
  </form></main>
}

type Tab = 'agents'|'build'|'inbox'|'runs'|'audit'
type View = {tab:Tab} | {tab:'agent', record:RecordView} | {tab:'run', runId:string, from:View}

function Shell({user,logout}:{user:Session,logout:(reason?:string)=>void}){
  const [view,go] = useState<View>({tab:'agents'})
  const [waiting,count] = useState(0)
  const token = user.access_token
  const ended = (reason:string)=>logout(reason)
  // The "Needs me" badge: permits to approve and alerts to acknowledge.
  useEffect(()=>{
    let live = true
    const check = ()=>request<RunLists>('/runs',token).then(r=>{ if(live) count(r.for_me.length) }).catch(()=>{})
    void check(); const timer = setInterval(check,8000)
    return ()=>{live=false; clearInterval(timer)}
  },[token])
  const supervisor = user.roles.some(r=>SUPERVISORS.includes(r))
  const tabs:[Tab,string][] = [['agents','Agents'],['build','Build'],['inbox','Needs me'],['runs','My runs'],
    ...(supervisor ? [['audit','Audit'] as [Tab,string]] : [])]
  const openRun = (runId:string)=>go({tab:'run',runId,from:view})
  async function start(agentId:string){
    try { const r = await request<{run_id:string}>('/runs',token,{config_id:agentId}); openRun(r.run_id) }
    catch(err){ if(err instanceof SessionEnded) return ended(err.message); alert((err as Error).message) }
  }
  return <>
    <header>{brand}
      <nav>{tabs.map(([t,name])=><button key={t} className={'tab'+(view.tab===t?' on':'')} onClick={()=>go({tab:t})}>
        {name}{t==='inbox' && waiting>0 && <span className="badge">{waiting}</span>}</button>)}</nav>
      <span>{user.username} · {user.roles.map(label).join(', ')}</span>
      <button className="quiet" onClick={()=>logout()}>Sign out</button></header>
    <main>
      {view.tab==='agents' && <Library user={user} open={record=>go({tab:'agent',record})} start={start} ended={ended}/>}
      {view.tab==='build' && <Builder token={token} back={()=>go({tab:'agents'})} review={record=>go({tab:'agent',record})}/>}
      {view.tab==='agent' && <Editor key={view.record.config.id+'@'+view.record.version} record={view.record} user={user}
        back={()=>go({tab:'agents'})} start={start} ended={ended}
        reload={async()=>go({tab:'agent',record:await request<RecordView>('/agents/'+encodeURIComponent(view.record.config.id),token)})}/>}
      {view.tab==='run' && <Run runId={view.runId} user={user} back={()=>go(view.from)} ended={ended}/>}
      {view.tab==='inbox' && <Inbox user={user} openRun={openRun} open={record=>go({tab:'agent',record})} ended={ended}/>}
      {view.tab==='runs' && <MyRuns token={token} openRun={openRun} ended={ended}/>}
      {view.tab==='audit' && <Audit user={user} ended={ended}/>}
    </main>
  </>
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

function Library({user,open,start,ended}:{user:Session,open:(r:RecordView)=>void,start:(id:string)=>void,ended:(r:string)=>void}){
  const token = user.access_token
  const {data:agents,error,reload} = useLoad(()=>request<Summary[]>('/agents',token),ended)
  const [query,search] = useState('')
  async function details(id:string){
    try { open(await request<RecordView>('/agents/'+encodeURIComponent(id),token)) }
    catch(err){ if(err instanceof SessionEnded) return ended(err.message); alert((err as Error).message) }
  }
  const matches = agents?.filter(a=>a.name.toLowerCase().includes(query.trim().toLowerCase()))
  return <>
    <div className="bar"><h1>Agents</h1>
      <button className="quiet" onClick={()=>open(example())}>+ Training example</button></div>
    <input type="search" aria-label="Search agents" placeholder="Search agents by name" value={query} onChange={e=>search(e.target.value)}/>
    {error && <p role="alert">{error} <button onClick={()=>void reload()}>Retry</button></p>}
    {!agents && !error && <p>Loading…</p>}
    {matches?.length===0 && <section>{agents?.length ? 'No matching agents.' : 'No agents yet. Use Build to make one.'}</section>}
    {matches?.map(a=><div className="row" key={a.id}>
      <b>{a.name}</b><small>v{a.version} · {label(a.risk_tier)} risk</small><mark className={'status '+a.status}>{label(a.status)}</mark>
      <button className="quiet" onClick={()=>void details(a.id)}>Details</button>
      <button disabled={a.status!=='published'} onClick={()=>start(a.id)}>Run ▸</button>
    </div>)}
  </>
}

function Editor({record,user,back,reload,start,ended}:{record:RecordView,user:Session,back:()=>void,
  reload:()=>void,start:(id:string)=>void,ended:(reason:string)=>void}){
  const {config,version} = record
  const token = user.access_token
  const [name,rename] = useState(config.name)
  const [settings,edit] = useState(config.steps.map(s=>JSON.stringify(s.settings,null,2)))
  const [error,fail] = useState('')
  const [busy,saving] = useState(false)
  const [stale,outdated] = useState(false)
  async function save(){
    saving(true); fail('')
    try {
      const steps = config.steps.map((s,i)=>{
        try {return {...s,settings:JSON.parse(settings[i])}}
        catch {throw new Error('Check the JSON in step '+(i+1)+' ('+s.id+').')}
      })
      const path = version ? '/agents/'+encodeURIComponent(config.id)+'?version='+version : '/agents'
      await request(path,token,{...config,name:name.trim(),steps},version?'PUT':'POST')
      back()
    }catch(err){
      if(err instanceof SessionEnded) return ended(err.message)
      outdated(err instanceof ApiError && err.status===409 && version>0)
      fail((err as Error).message);saving(false)
    }
  }
  async function decide(e:React.FormEvent<HTMLFormElement>){
    e.preventDefault()
    const f = new FormData(e.currentTarget)
    const approve = (e.nativeEvent as SubmitEvent).submitter?.getAttribute('value')!=='reject'
    saving(true); fail('')
    try {
      await request('/agents/'+encodeURIComponent(config.id)+'/approve',token,
        {version,approve,note:String(f.get('note') ?? ''),pin:String(f.get('pin') ?? '') || null})
      reload()
    } catch(err){ if(err instanceof SessionEnded) return ended(err.message); fail((err as Error).message); saving(false) }
  }
  const approver = config.status==='awaiting_approval' && version>0 && user.roles.some(r=>['master','admin'].includes(r))
  return <>
    <button className="link" disabled={busy} onClick={back}>← Agents</button>
    <div className="bar"><h1>{version?'Agent details':'New agent'}</h1><mark className={'status '+config.status}>{label(config.status)}</mark></div>
    <section>
      <label>Agent name<input disabled={busy} value={name} onChange={e=>rename(e.target.value)}/></label>
      <p>{config.purpose}</p>
      <small>For {config.roles_allowed.map(label).join(', ')} · {label(config.risk_tier)} risk {version?'· v'+version:''}</small>
      {config.rule_sets.length>0 && <p>Rule sets • {config.rule_sets.join(', ')}</p>}
      {version>0 && config.status==='published' && <p><button onClick={()=>start(config.id)}>Run this agent ▸</button></p>}
    </section>
    {approver && <form className="step approve" onSubmit={decide}>
      <b>This safety-critical agent waits for your approval.</b>
      <label>Note<input name="note" placeholder="Optional"/></label>
      {isSenior(user.roles) && <label className="pin">Your PIN<input name="pin" type="password" inputMode="numeric" required/></label>}
      <div className="actions"><button disabled={busy} value="approve">Approve and publish</button>
        <button disabled={busy} className="danger" value="reject">Send back</button></div>
    </form>}
    <h2>Workflow</h2>
    {config.steps.map((s,i)=><details key={s.id}>
      <summary>{i+1}. {label(s.block)} <small> / {s.id}</small></summary>
      <label>Settings (JSON)<textarea spellCheck={false} disabled={busy} value={settings[i]}
        onChange={e=>edit(settings.map((v,j)=>i===j?e.target.value:v))}/></label>
      {s.wait!=null && <pre>{JSON.stringify(s.wait,null,2)}</pre>}
      <small>{!s.next?'End of workflow':typeof s.next==='string'?'Next → '+s.next:'Pass → '+s.next.pass+' · Fail → '+s.next.fail}</small>
    </details>)}
    {error && <p role="alert">{error}{stale && <> <button onClick={reload}>Load latest version</button></>}</p>}
    <button disabled={busy||!name.trim()} onClick={save}>{version ? 'Save changes' : 'Save agent'}</button>
  </>
}

function RunRows({runs,openRun,owner}:{runs:RunItem[],openRun:(id:string)=>void,owner?:boolean}){
  return <>{runs.map(r=><button className="row" key={r.run_id} onClick={()=>openRun(r.run_id)}>
    <b>{r.agent_name}</b>
    <small>{owner && r.owner ? r.owner+' · ' : ''}{r.current_step ? label(r.current_step) : ''}
      {r.started_at ? ' · '+new Date(r.started_at).toLocaleString() : ''}</small>
    <mark className={'status '+r.status}>{label(r.status)}</mark> ›
  </button>)}</>
}

function Inbox({user,openRun,open,ended}:{user:Session,openRun:(id:string)=>void,open:(r:RecordView)=>void,ended:(r:string)=>void}){
  const token = user.access_token
  const {data,error,reload} = useLoad(async()=>{
    const runs = await request<RunLists>('/runs',token)
    const agents = (await request<Summary[]>('/agents',token)).filter(a=>a.status==='awaiting_approval')
    return {runs:runs.for_me, agents}
  },ended)
  useEffect(()=>{ const t = setInterval(()=>void reload(),8000); return ()=>clearInterval(t) },[])
  const approver = user.roles.some(r=>['master','admin'].includes(r))
  async function details(id:string){ open(await request<RecordView>('/agents/'+encodeURIComponent(id),token)) }
  return <>
    <div className="bar"><h1>Needs me</h1><button className="quiet" onClick={()=>void reload()}>Refresh</button></div>
    {error && <p role="alert">{error}</p>}
    {data && data.runs.length===0 && !(approver && data.agents.length) && <section>Nothing waiting for you.</section>}
    {data && data.runs.length>0 && <><h2>Permits and alerts</h2><RunRows runs={data.runs} openRun={openRun} owner/></>}
    {approver && data && data.agents.length>0 && <><h2>Agents to approve</h2>
      {data.agents.map(a=><button className="row" key={a.id} onClick={()=>void details(a.id)}>
        <b>{a.name}</b><small>v{a.version} · {label(a.risk_tier)} risk</small><mark className="status awaiting_approval">review</mark> ›</button>)}</>}
  </>
}

function MyRuns({token,openRun,ended}:{token:string,openRun:(id:string)=>void,ended:(r:string)=>void}){
  const {data,error} = useLoad(()=>request<RunLists>('/runs',token),ended)
  return <>
    <div className="bar"><h1>My runs</h1></div>
    {error && <p role="alert">{error}</p>}
    {data?.mine.length===0 && <section>No runs yet. Open Agents and press Run.</section>}
    {data && <RunRows runs={data.mine} openRun={openRun}/>}
  </>
}

type AuditRow = {id:number, action:string, run_id:string | null, user_id:string, agent_id:string, step:string, at:string, payload:any}
type LogRow = {id:number, action:string, target:string, username:string, factor:string, at?:string, created_at?:string, detail:any}

function Audit({user,ended}:{user:Session,ended:(r:string)=>void}){
  const token = user.access_token
  const {data:rows,error} = useLoad(()=>request<AuditRow[]>('/audit',token),ended)
  const readsLog = user.roles.some(r=>['master','admin'].includes(r))
  const {data:log} = useLoad(()=>readsLog ? request<LogRow[]>('/approval-log',token) : Promise.resolve([] as LogRow[]),ended)
  const [chain,check] = useState('')
  const admin = user.roles.includes('admin')
  const latest = rows ? [...rows].reverse().slice(0,150) : []
  return <>
    <div className="bar"><h1>Audit</h1>
      {admin && <button className="quiet" onClick={async()=>{
        const r = await request<{ok:boolean,message:string}>('/audit/verify',token); check((r.ok?'✓ ':'✗ ')+r.message)}}>Verify the hash chain</button>}</div>
    <p><small>Every build, save, approval and run step, newest first. Each row carries the hash of the row before it, so a changed or deleted row breaks the chain.</small></p>
    {chain && <p className={chain.startsWith('✓')?'ok':''} role="status">{chain}</p>}
    {error && <p role="alert">{error}</p>}
    {readsLog && log && log.length>0 && <details open><summary>Approval log ({log.length})</summary><table className="audit"><tbody>
      {log.slice(0,50).map(l=><tr key={l.id}><td>{label(l.action)}</td><td>{l.username}</td><td>{l.target}</td><td>{l.factor}</td>
        <td>{new Date(l.created_at ?? l.at ?? '').toLocaleString()}</td></tr>)}</tbody></table></details>}
    <table className="audit"><thead><tr><th>When</th><th>Action</th><th>Agent</th><th>Step</th><th>User</th><th>What</th></tr></thead><tbody>
      {latest.map(r=><tr key={r.id}><td>{new Date(r.at).toLocaleString()}</td><td>{label(r.action)}</td><td>{r.agent_id}</td>
        <td>{r.step}</td><td>{r.user_id}</td><td>{r.payload?.message ?? r.payload?.outcome ?? ''}</td></tr>)}
    </tbody></table>
  </>
}

createRoot(document.getElementById('root')!).render(<App/>)
