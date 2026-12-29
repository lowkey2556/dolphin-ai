import {useState} from 'react'
import {ApiError, SessionEnded, isSenior, request, source, type Citation, type RecordView, type Session} from './api'
import {Icon} from './icons'
import {label, sentence} from './Run'

type Item = {id:string, text:string, citation?:Citation}
const itemsOf = (json:string):Item[] | null => {
  try { const v = JSON.parse(json).items; return Array.isArray(v) && v.every(i=>i && typeof i.text==='string') ? v : null }
  catch { return null }
}

/** Checklist items as plain text boxes. It edits the same settings JSON that is saved. */
function Items({json,change,disabled}:{json:string,change:(json:string)=>void,disabled:boolean}){
  const items = itemsOf(json)
  if(!items) return null
  const put = (next:Item[]) => change(JSON.stringify({...JSON.parse(json),items:next},null,2))
  function add(){
    let n = items!.length+1
    while(items!.some(i=>i.id==='item_'+n)) n++
    put([...items!,{id:'item_'+n,text:''}])
  }
  return <div className="items-edit">
    {items.map((it,i)=><div key={it.id}><input aria-label={'Item '+(i+1)} disabled={disabled} value={it.text} autoFocus={it.text===''}
        onChange={e=>put(items.map(x=>x.id===it.id?{id:x.id,text:e.target.value}:x))}/>{/* a changed line is no longer the manual's own: its source goes */}
      {it.citation && <small className="from">{source(it.citation)}</small>}
      <button type="button" className="quiet" disabled={disabled||items.length===1} aria-label={'Remove item '+(i+1)}
        onClick={()=>put(items.filter(x=>x.id!==it.id))}>Remove</button></div>)}
    <button type="button" className="quiet" disabled={disabled} onClick={add}><Icon name="plus" size={14}/> Add an item</button>
  </div>
}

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
  // text boxes for new drafts and ordinary checklists; a saved safety-critical one stays as it was, so no check goes with one click
  const plain = (i:number) => (config.risk_tier==='low' || version===0) && !config.rule_sets.length && config.steps[i].block==='checklist' && itemsOf(settings[i])!==null
  const blank = settings.some((s,i)=>plain(i) && itemsOf(s)!.some(it=>!it.text.trim()))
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
    {config.steps.map((s,i)=><details key={s.id} className="step-detail" open={plain(i) && version===0}>
      <summary><span className="num">{i+1}</span> {sentence(s.id)} <small>{label(s.block)}</small></summary>
      {plain(i) ? <Items json={settings[i]} disabled={busy} change={v=>edit(settings.map((old,j)=>i===j?v:old))}/>
        : <label>Settings (JSON)<textarea spellCheck={false} disabled={busy} value={settings[i]}
          onChange={e=>edit(settings.map((v,j)=>i===j?e.target.value:v))}/></label>}
      {s.wait!=null && <pre>{JSON.stringify(s.wait,null,2)}</pre>}
      <small>{!s.next?'End of workflow':typeof s.next==='string'?'Next → '+s.next:'Pass → '+s.next.pass+' · Fail → '+s.next.fail}</small>
    </details>)}
    {error && <p role="alert">{error}{stale && <> <button onClick={reload}>Load latest version</button></>}</p>}
    <div className="actions end"><button className="primary" disabled={busy||!name.trim()||blank} title={blank?'Fill in or remove the empty item':undefined} onClick={save}>{version ? 'Save changes' : 'Save agent'}</button></div>
  </>
}
