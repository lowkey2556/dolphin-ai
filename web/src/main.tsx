import {useEffect, useState} from 'react'
import {createRoot} from 'react-dom/client'
import {ApiError, SessionEnded, example, request, type Session, type Summary, type RecordView} from './api'
import {Builder} from './Builder'
import './style.css'

const label = (text:string) => text.replaceAll('_',' ')
const brand = <strong className="brand"><svg width="40" height="32" viewBox="0 0 40 32" aria-hidden="true">
  <path fill="#54e0ce" d="M1 24Q8 9 19 8L16 2Q24 3 27 9Q35 10 39 17L31 16Q19 12 8 24L9 31L4 27L0 29Z"/>
</svg>Dolphin AI</strong>

function App(){
  const [user,login] = useState<Session>()
  const [error,fail] = useState('')
  if(user) return <Library user={user} logout={(reason='')=>{fail(reason);login(undefined)}}/>
  return <main className="sea"><form onSubmit={async e=>{
    e.preventDefault()
    const credentials = Object.fromEntries(new FormData(e.currentTarget))
    fail('')
    try {
      const session = await request<Session>('/auth/login','',credentials)
      login({...session,username:String(credentials.username)})
    } catch(err){ fail((err as Error).message) }
  }}>
    {brand}
    <h1>Sign in</h1>
    <label>Username<input name="username" autoComplete="username" required/></label>
    <label>Password<input name="password" type="password" autoComplete="current-password" required/></label>
    {error && <p role="alert">{error}</p>}
    <button>Open workspace →</button>
  </form></main>
}

function Library({user,logout}:{user:Session,logout:(reason?:string)=>void}){
  const [agents,list] = useState<Summary[]>()
  const [record,open] = useState<RecordView>()
  const [error,fail] = useState('')
  const [busy,loading] = useState(false)
  const [query,search] = useState('')
  const [building,build] = useState(false)
  const editable = user.roles.some(r=>['builder','officer','master','admin'].includes(r))
  const token = user.access_token
  async function load(id?:string){
    loading(true)
    fail('')
    try {
      if(id) open(await request<RecordView>('/agents/'+encodeURIComponent(id),token))
      else list(await request<Summary[]>('/agents',token))
    } catch(err){
      if(err instanceof SessionEnded) return logout(err.message)
      fail((err as Error).message)
    }
    finally {loading(false)}
  }
  useEffect(()=>{void load()},[])
  const matches = agents?.filter(a=>a.name.toLowerCase().includes(query.trim().toLowerCase()))
  return <>
    <header>{brand}<span>{user.username} · {user.roles.map(label).join(', ')}</span>
      <button className="quiet" onClick={()=>logout()}>Sign out</button></header>
    <main>{building ? <Builder token={token} back={()=>build(false)}
      review={r=>{build(false);open(r)}}/> : record ? <Editor key={record.config.id+'@'+record.version} record={record} editable={editable} token={token}
      back={()=>{open(undefined);void load()}} reload={()=>load(record.config.id)} ended={logout}/> :
    <>
      <div className="bar"><h1>My agents</h1>
      {editable && <span className="actions">
        <button disabled={busy} onClick={()=>build(true)}>+ Build with chat</button>
        <button className="quiet" disabled={busy} onClick={()=>open(example())}>+ Training example</button></span>}</div>
      <input type="search" aria-label="Search agents" placeholder="Search agents by name" value={query} onChange={e=>search(e.target.value)}/>
      {error && <p role="alert">{error} <button onClick={()=>load()}>Retry</button></p>}
      {busy && <p>Loading…</p>}
      {matches?.length===0 && <section>{agents?.length ? 'No matching agents.' : 'No saved agents yet.'}</section>}
      {matches?.map(a=><button disabled={busy} className="row" key={a.id} onClick={()=>load(a.id)}>
        <b>{a.name}</b><small>v{a.version} · {label(a.risk_tier)} risk</small><mark>{label(a.status)}</mark> ›
      </button>)}
    </>}</main>
  </>
}

function Editor({record,editable,token,back,reload,ended}:{record:RecordView,editable:boolean,token:string,
  back:()=>void,reload:()=>void,ended:(reason:string)=>void}){
  const {config,version} = record
  const [name,rename] = useState(config.name)
  const [settings,edit] = useState(config.steps.map(s=>JSON.stringify(s.settings,null,2)))
  const [error,fail] = useState('')
  const [busy,saving] = useState(false)
  const [stale,outdated] = useState(false)
  async function save(){
    saving(true)
    fail('')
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
  return <>
    <button className="link" disabled={busy} onClick={back}>← My agents</button>
    <div className="bar"><h1>{version?'Agent details':'New agent'}</h1><mark>{label(config.status)}</mark></div>
    <section>
      <label>Agent name<input disabled={!editable||busy} value={name} onChange={e=>rename(e.target.value)}/></label>
      <p>{config.purpose}</p>
      <small>For {config.roles_allowed.map(label).join(', ')} · {label(config.risk_tier)} risk {version?'· v'+version:''}</small>
      {config.rule_sets.length>0 && <p>Rule sets • {config.rule_sets.join(', ')}</p>}
    </section>
    <h2>Workflow</h2>
    {config.steps.map((s,i)=><details key={s.id}>
      <summary>{i+1}. {label(s.block)} <small> / {s.id}</small></summary>
      <label>Settings (JSON)<textarea spellCheck={false} disabled={!editable||busy} value={settings[i]}
        onChange={e=>edit(settings.map((v,j)=>i===j?e.target.value:v))}/></label>
      {s.wait!=null && <pre>{JSON.stringify(s.wait,null,2)}</pre>}
      <small>{!s.next?'End of workflow':typeof s.next==='string'?'Next → '+s.next:'Pass → '+s.next.pass+' · Fail → '+s.next.fail}</small>
    </details>)}
    {error && <p role="alert">{error}{stale && <> <button onClick={reload}>Load latest version</button></>}</p>}
    {editable && <button disabled={busy||!name.trim()} onClick={save}>{config.risk_tier==='low'?'Save and publish':'Save and submit for approval'}</button>}
  </>
}

createRoot(document.getElementById('root')!).render(<App/>)
