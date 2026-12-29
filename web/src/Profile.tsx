import {useEffect, useRef, useState} from 'react'
import {DEMO_LOGINS, SessionEnded, isSenior, request, type RunLists, type Session} from './api'
import {sentence} from './Run'

// Highest role first: people can hold several (a master is also an officer), and the first match names and colours them.
const RANK = ['master','admin','chief_officer','chief_engineer','officer','builder','crew']
export const mainRole = (roles:string[]) => RANK.find(r=>roles.includes(r)) ?? roles[0] ?? 'crew'

/** The round initial, in the colour of the person's main role. */
export function Avatar({name,role,size}:{name:string,role:string,size?:'big'|'small'}){
  return <span className={'avatar role-'+role+(size ? ' '+size : '')} aria-hidden="true">{name.replace(/^dev_/,'').charAt(0).toUpperCase()}</span>
}

// Wording follows rules/policy/roles.yaml and the role checks in api/main.py; the server enforces them.
function abilities(roles:string[]){
  const has = (...any:string[]) => any.some(r=>roles.includes(r))
  return [
    has('admin') ? 'Run any agent' : 'Run the agents open to your role',
    'Build new agents and ask the manuals',
    has('officer','master','admin') && 'Acknowledge alerts',
    has('chief_officer') && 'Approve entry permits for deck spaces',
    has('chief_engineer') && 'Approve entry permits for engine spaces',
    has('master') && 'Authorise entry permits',
    has('master') && 'Approve safety-critical agents, if the company asks for it',
    has('master','admin') && 'Read the approval log',
    has('officer','master','admin') && 'Read the audit trail',
    has('admin') && 'Change roles, reset PINs and verify the audit chain',
  ].filter(Boolean) as string[]
}

/** The avatar button in the top bar; opens a panel with the signed-in person's details. */
export function Profile({user,switchTo,ended}:{user:Session,switchTo:(c:{username:string,password:string})=>Promise<void>,ended:(reason:string)=>void}){
  const [open,show] = useState(false)
  const [info,set] = useState<{id:number,runs:RunLists}>()
  const [error,fail] = useState('')
  const [busy,switching] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  const role = mainRole(user.roles)
  useEffect(()=>{
    if(!open) return
    fail('')
    Promise.all([request<{id:number}>('/auth/me',user.access_token), request<RunLists>('/runs',user.access_token)])
      .then(([me,runs])=>set({id:me.id,runs}))
      .catch(err=>{ if(err instanceof SessionEnded) ended(err.message); else fail((err as Error).message) })
    const outside = (e:PointerEvent) => { if(!box.current?.contains(e.target as Node)) show(false) }
    const escape = (e:KeyboardEvent) => { if(e.key==='Escape') show(false) }
    document.addEventListener('pointerdown',outside); document.addEventListener('keydown',escape)
    return ()=>{ document.removeEventListener('pointerdown',outside); document.removeEventListener('keydown',escape) }
  },[open])
  async function change(to:{username:string,password:string}){
    switching(true); fail('')
    try { await switchTo(to) } catch(err){ fail((err as Error).message); switching(false) }
  }
  const active = info?.runs.mine.filter(r=>r.status!=='finished' && r.status!=='stopped').length
  return <div className="profile" ref={box}>
    <button type="button" className={'ghost profile-btn role-'+role} aria-expanded={open} aria-haspopup="dialog" onClick={()=>show(!open)}>
      <Avatar name={user.username} role={role}/>
      <span className="who"><b>{user.username}</b><small>{sentence(role)}</small></span></button>
    {open && <div className="profile-panel" role="dialog" aria-label="Your profile">
      <div className="profile-head"><Avatar name={user.username} role={role} size="big"/>
        <div><b>{user.username}</b><small>{sentence(role)}</small></div></div>
      {error && <p role="alert">{error}</p>}
      {DEMO_LOGINS.length>0 && <div className="switch"><h4>Switch profile</h4>
        {DEMO_LOGINS.filter(d=>d.username!==user.username).map(d=><button type="button" key={d.username} disabled={busy} onClick={()=>void change(d)}>
          <Avatar name={d.username} role={d.username.replace(/^dev_/,'')} size="small"/><span>{d.who.split(' · ')[0]}<small>{d.who.split(' · ')[1] ?? 'No PIN'}</small></span></button>)}</div>}
      <table className="kv"><tbody>
        <tr><th>User ID</th><td>{info?.id ?? '…'}</td></tr>
        <tr><th>Roles</th><td>{user.roles.map(sentence).join(', ')}</td></tr>
        <tr><th>PIN</th><td>{isSenior(user.roles) ? 'Asked for on every approval' : 'Not needed for this role'}</td></tr>
        <tr><th>Runs in progress</th><td>{active ?? '…'}</td></tr>
        <tr><th>Waiting on you</th><td>{info?.runs.for_me.length ?? '…'}</td></tr>
      </tbody></table>
      <h4>What you can do</h4>
      <ul>{abilities(user.roles).map(a=><li key={a}>{a}</li>)}</ul>
    </div>}
  </div>
}
