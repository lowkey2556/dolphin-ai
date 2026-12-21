import {useState} from 'react'
import {ApiError, SessionEnded, isSenior, request, type RecordView, type Session} from './api'
import {Icon} from './icons'
import {label, sentence} from './Run'

/** An agent's details: name, purpose, steps (editable), approval when the company setting asks for it. */
export function Editor({record,user,back,reload,start,ended}:{record:RecordView,user:Session,back:()=>void,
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
    finally { saving(false) }
  }
  const approver = config.status==='awaiting_approval' && version>0 && user.roles.some(r=>['master','admin'].includes(r))
  return <>
    <div className="bar"><h2>{version?'Agent Details':'New agent — review and save'}</h2>
      <span className={'pill '+(config.status==='published'?'ok':'warn')}>{label(config.status)}</span></div>
    <label>Agent name<input disabled={busy} value={name} onChange={e=>rename(e.target.value)}/></label>
    <p>{config.purpose}</p>
    <p className="muted">For {config.roles_allowed.map(label).join(', ')} · {label(config.risk_tier)} risk {version?'· version '+version:''}
      {config.rule_sets.length>0 && ' · Rule sets: '+config.rule_sets.join(', ')}</p>
    {version>0 && config.status==='published' && <p><button className="primary" onClick={()=>start(config.id)}>
      <Icon name="play" size={15}/> Run this agent</button></p>}
    {approver && <form className="step approve" onSubmit={decide}>
      <b>This safety-critical agent waits for your approval.</b>
      <label>Note<input name="note" placeholder="Optional"/></label>
      {isSenior(user.roles) && <label className="pin">Your PIN<input name="pin" type="password" inputMode="numeric" required/></label>}
      <div className="actions"><button disabled={busy} value="approve">Approve and publish</button>
        <button disabled={busy} className="danger" value="reject">Send back</button></div>
    </form>}
    <h3>Workflow ({config.steps.length} steps)</h3>
    {config.steps.map((s,i)=><details key={s.id} className="step-detail">
      <summary><span className="num">{i+1}</span> {sentence(s.id)} <small>{label(s.block)}</small></summary>
      <label>Settings (JSON)<textarea spellCheck={false} disabled={busy} value={settings[i]}
        onChange={e=>edit(settings.map((v,j)=>i===j?e.target.value:v))}/></label>
      {s.wait!=null && <pre>{JSON.stringify(s.wait,null,2)}</pre>}
      <small>{!s.next?'End of workflow':typeof s.next==='string'?'Next → '+s.next:'Pass → '+s.next.pass+' · Fail → '+s.next.fail}</small>
    </details>)}
    {error && <p role="alert">{error}{stale && <> <button onClick={reload}>Load latest version</button></>}</p>}
    <div className="actions end"><button className="primary" disabled={busy||!name.trim()} onClick={save}>{version ? 'Save changes' : 'Save agent'}</button></div>
  </>
}
