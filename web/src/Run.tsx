import {useEffect, useState} from 'react'
import {Icon} from './icons'
import {isSenior, openDocument, request, type Citation, type Field, type HistoryEntry, type Passage, type RunView, type Session} from './api'

export const label = (text:string) => text.replaceAll('_',' ')
/** 'space_details' → 'Space details' */
export const sentence = (id:string) => { const t = label(id); return t.charAt(0).toUpperCase() + t.slice(1) }

export const OUTCOME:Record<string,string> = {pass:'Pass', fail:'Fail', done:'Done'}

/** Choosing an officer over the recovery steps is not a failure, so it doesn't read as one. */
export const outcomeText = (h:HistoryEntry) => h.block==='recover' ? (h.outcome==='pass' ? 'Steps done' : 'Referred') : OUTCOME[h.outcome] ?? h.outcome

export function statusText(status:string){
  return ({waiting_input:'Your turn', waiting_event:'Waiting', finished:'Finished', stopped:'Stopped', running:'Running'} as Record<string,string>)[status] ?? status
}

export function download(text:string, name:string){
  const url = URL.createObjectURL(new Blob([text],{type:'text/markdown'}))
  const a = Object.assign(document.createElement('a'),{href:url,download:name}); a.click(); URL.revokeObjectURL(url)
}

/** Steps from the approved documents, in the document's own order. */
export function Procedure({steps,token}:{steps:Passage[],token:string}){
  const c = steps[0].citation
  return <div className="procedure">
    <ol>{steps.map((s,i)=><li key={i}><span className="sec">{s.citation.section}</span><span>{s.text}</span></li>)}</ol>
    <Cite c={c} token={token}/>
  </div>
}

/** What to do now, under an alert. Loaded after the alert has gone out, so it never holds the alert up. */
function AlertProcedure({run,token}:{run:RunView,token:string}){
  const [steps,show] = useState<Passage[]>([])
  useEffect(()=>{
    let live = true
    request<Passage[]>('/runs/'+run.run_id+'/procedure',token).then(s=>{ if(live) show(s) }).catch(()=>{})   // the alert stands without it
    return ()=>{ live = false }
  },[run.run_id,run.current_step])
  return steps.length ? <><b>While help is on the way</b><Procedure steps={steps} token={token}/></> : null
}

/** A finished step: its outcome, message and the evidence behind it. */
/** A citation that opens the quoted PDF at its page. */
export function Cite({c,token}:{c:Citation,token:string}){
  return <cite><button type="button" className="cite-link" title="Open the document at this page"
    onClick={()=>void openDocument(token,c.doc_id,c.page)}><Icon name="doc" size={13}/>{c.doc_id} §{c.section}{c.page?' · p.'+c.page:''} — open PDF</button></cite>
}

export function Done({entry,output,token}:{entry:HistoryEntry,output:any,token:string}){
  const go = entry.block==='rule_check' ? entry.outcome==='pass' : undefined   // this entry's own result, not a later retest's
  const bad = entry.outcome==='fail'
  return <li className={'done '+entry.outcome}>
    <span className="mark"><Icon name={bad?'cross':'check'} size={14}/></span>
    <b>{sentence(entry.step)}</b> <span className="outcome">{outcomeText(entry)}</span>
    {entry.message && <p className={go===true?'go':go===false?'nogo':''}>{entry.message}</p>}
    {entry.block==='ask_inputs' && entry.step==='problems' && output?.values && <p>{Object.values(output.values).map(String).join(' · ')}</p>}
    {entry.block==='rule_check' && output?.results?.length>0 && <table><tbody>
      {output.results.map((r:any,i:number)=><tr key={i} className={r.passed?'':'bad'}>
        <td><span className={'chk '+(r.passed?'ok':'bad')}><Icon name={r.passed?'check':'cross'} size={15}/></span></td><td>{r.message}</td></tr>)}
    </tbody></table>}
    {entry.block==='search_docs' && output?.results?.length>0 && <div className="answers">
      {output.results.slice(0,3).map((r:any,i:number)=><blockquote key={i}>{r.text.slice(0,400)}{r.text.length>400?'…':''}
        <Cite c={r.citation} token={token}/></blockquote>)}
    </div>}
    {entry.block==='quiz' && output?.marked && <ul className="marked">{output.marked.map((m:any,i:number)=>
      <li key={i} className={m.right?'':'bad'}><span className={'chk '+(m.right?'ok':'bad')}><Icon name={m.right?'check':'cross'} size={15}/></span> {m.text}{!m.right && m.explanation && <small> — {m.explanation}</small>}</li>)}</ul>}
    {entry.block==='escalate' && output?.alert && <p className={'alert '+output.alert.severity}>
      {String(output.alert.severity).toUpperCase()} → {output.alert.to_roles.map(label).join(', ')}: {output.alert.message}</p>}
    {entry.block==='recover' && entry.outcome==='fail' && output?.comment && <p><small>“{output.comment}”</small></p>}
    {entry.block==='recover' && entry.outcome==='pass' && output?.steps?.length>0 && <details><summary>Steps followed</summary>
      <Procedure steps={output.steps} token={token}/></details>}
    {entry.block==='approval' && output?.by && <p><small>{output.approved?'Approved':'Rejected'} by {output.by.username}
      {output.comment && ' — “'+output.comment+'”'}</small></p>}
    {entry.citations?.length>0 && entry.block!=='search_docs' && entry.block!=='recover' && <small>Sources: {entry.citations.map(c=>c.doc_id+' §'+c.section).join(', ')}</small>}
  </li>
}

/** The form for the step the run is waiting on, by block. */
export function Step({run,user,busy,send}:{run:RunView,user:Session,busy:boolean,send:(e:Record<string,unknown>)=>void}){
  const p = run.prompt
  const senior = isSenior(user.roles)
  const pin = senior ? <label className="pin">Your PIN<input name="pin" type="password" inputMode="numeric"
    autoComplete="off" required pattern="\d{4,8}" placeholder="4–8 digits"/></label> : null
  const submit = (build:(f:FormData)=>Record<string,unknown>) => (e:React.FormEvent<HTMLFormElement>)=>{
    e.preventDefault(); const f = new FormData(e.currentTarget); const ev = build(f)
    if(senior && f.get('pin')) ev.pin = String(f.get('pin'))
    send(ev)
  }

  if(p.kind==='wait'){
    if(p.for_event==='timer') return <form className="step" onSubmit={submit(()=>({ack:true}))}>
      <p>Timer: {p.timeout_min} min. Continue when it is time.</p><button disabled={busy}>Continue</button></form>
    if(!senior || run.yours) return <div className="step"><p>Alert sent. Waiting for an officer to acknowledge it on their screen.
      This page updates by itself.</p><AlertProcedure run={run} token={user.access_token}/></div>
    return <form className="step" onSubmit={submit(()=>({ack:true}))}>
      <p>An alert is waiting for someone to acknowledge it{p.timeout_min ? ` (response time ${p.timeout_min} min)` : ''}.
        The person running the agent can't acknowledge their own alert.</p>
      {run.outputs.problems?.values?.problem && <p className="alert urgent">What is wrong: {String(run.outputs.problems.values.problem)}</p>}
      <AlertProcedure run={run} token={user.access_token}/>
      {pin}<button disabled={busy}>Acknowledge alert</button></form>
  }
  if(!run.yours && p.block!=='approval')
    return <p className="step">Waiting for the person running this agent to do this step.</p>
  if(p.block==='ask_inputs') return <form className="step" onSubmit={submit(f=>({values:Object.fromEntries(
    (p.fields??[]).map(fl=>[fl.name, fl.type==='yes_no' ? f.get(fl.name)==='yes' : String(f.get(fl.name) ?? '')]))}))}>
    {p.errors && <p role="alert">{p.errors.join('\n')}</p>}
    {(p.fields??[]).map(fl=><Input key={fl.name} field={fl}/>)}
    <button disabled={busy}>Next →</button></form>
  if(p.block==='checklist') return <form className="step" onSubmit={submit(f=>({ticked:f.getAll('ticked').map(String)}))}>
    <b>{p.title}</b>
    {(p.items??[]).map(it=><label key={it.id} className="tick"><input type="checkbox" name="ticked" value={it.id}/><span>{it.text}{it.citation && <> <Cite c={it.citation} token={user.access_token}/></>}</span></label>)}
    <div className="step-foot"><span className="hint"><Icon name="info" size={16}/> Leave a box empty if that item is not OK.</span>
      <button disabled={busy}>Submit checklist</button></div></form>
  if(p.block==='recover') return <Recover run={run} busy={busy} send={send} token={user.access_token}/>
  if(p.block==='quiz') return <form className="step" onSubmit={submit(f=>({answers:(p.questions??[]).map((_,i)=>Number(f.get('q'+i)))}))}>
    <b>{p.title}</b>
    {(p.questions??[]).map((q,i)=><fieldset key={i}><legend>{i+1}. {q.text}</legend>
      {q.choices.map((c,j)=><label key={j} className="tick"><input type="radio" name={'q'+i} value={j} required/>{c}</label>)}</fieldset>)}
    <div className="step-foot"><button disabled={busy}>Submit answers</button></div></form>
  if(p.block==='search_docs') return <form className="step" onSubmit={submit(f=>({question:String(f.get('question'))}))}>
    <label>Your question<input name="question" required/></label><button disabled={busy}>Search the manuals</button></form>
  if(p.block==='approval'){
    const may = user.roles.some(r=>(p.approver_roles??[]).includes(r))
    return <form className="step" onSubmit={e=>{
      const decision = (e.nativeEvent as SubmitEvent).submitter?.getAttribute('value') ?? 'approve'
      submit(f=>({decision, comment:String(f.get('comment') ?? '')}))(e)}}>
      <b>{p.subject}</b>
      <p><small>Needs one of: {(p.approver_roles??[]).map(label).join(', ') || 'nobody (check the company settings)'}</small></p>
      {p.shown && <details><summary>What they are approving</summary><pre>{JSON.stringify(p.shown,null,2)}</pre></details>}
      {may ? <>
        <label>Comment<input name="comment" placeholder="Optional"/></label>{pin}
        <div className="actions"><button disabled={busy} value="approve">Approve</button>
          <button disabled={busy} className="danger" value="reject">Reject</button></div>
      </> : <p>Waiting for them to decide. This page updates by itself.</p>}
    </form>
  }
  return <p>Waiting…</p>
}

/** A check failed: follow the procedure's steps, or refer it to an officer. */
function Recover({run,busy,send,token}:{run:RunView,busy:boolean,send:(e:Record<string,unknown>)=>void,token:string}){
  const p = run.prompt
  const steps = p.steps ?? []
  const last = [...run.history].reverse().find(h=>h.block!=='escalate')   // an alert may come between the failed check and this step
  const output = last && run.outputs[last.step]
  const why:string[] = last?.block==='rule_check' ? (output?.results ?? []).filter((r:any)=>!r.passed).map((r:any)=>r.message)
    : last?.block==='approval' && output?.by ? [`Rejected by ${output.by.username}${output.comment ? ': '+output.comment : ''}`] : []
  return <div className="step recover">
    <p className="alert urgent">{p.title}</p>
    {why.length>0 && <ul className="why">{why.map((w,i)=><li key={i}>{w}</li>)}</ul>}
    {steps.length>0 && <form className="choice" onSubmit={e=>{e.preventDefault(); send({choice:'steps'})}}>
      <b>Fix it yourself: what the procedure says</b>
      <Procedure steps={steps} token={token}/>
      <label className="tick"><input type="checkbox" required/>I have read these steps and done what applies here</label>
      <button disabled={busy}>Done, check again</button></form>}
    <form className="choice" onSubmit={e=>{e.preventDefault(); send({choice:'refer', comment:String(new FormData(e.currentTarget).get('comment') ?? '')})}}>
      <b>{steps.length ? 'Or refer it to an officer' : 'Refer it to an officer'}</b>
      <label>What should they know?<input name="comment" placeholder="Optional"/></label>
      <button className={steps.length?'quiet':''} disabled={busy}>Refer to an officer</button></form>
  </div>
}

function Input({field}:{field:Field}){
  const text = field.label + (field.unit && !field.label.includes(field.unit) ? ` (${field.unit})` : '')
  if(field.type==='choice') return <label>{text}<select name={field.name} required={field.required!==false} defaultValue="">
    <option value="" disabled>Choose…</option>{(field.choices??[]).map(c=><option key={c}>{c}</option>)}</select></label>
  if(field.type==='yes_no') return <label>{text}<select name={field.name} defaultValue="yes">
    <option value="yes">Yes</option><option value="no">No</option></select></label>
  return <label>{text}<input name={field.name} required={field.required!==false}
    type={field.type==='date'?'date':'text'} inputMode={field.type==='number'?'decimal':undefined}/></label>
}
