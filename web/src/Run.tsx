import {useEffect, useState} from 'react'
import {ApiError, SessionEnded, isSenior, request, type Field, type HistoryEntry, type RunView, type Session} from './api'

const label = (text:string) => text.replaceAll('_',' ')
const OUTCOME:Record<string,string> = {pass:'Pass', fail:'Fail', done:'Done'}

/** One run of an agent: what happened so far, and the form for the step it is waiting on. */
export function Run({runId,user,back,ended}:{runId:string,user:Session,back:()=>void,ended:(reason:string)=>void}){
  const [run,show] = useState<RunView>()
  const [error,fail] = useState('')
  const [busy,sending] = useState(false)
  const token = user.access_token

  async function load(){
    try { show(await request<RunView>('/runs/'+runId,token)); fail('') }
    catch(err){ if(err instanceof SessionEnded) return ended(err.message); fail((err as Error).message) }
  }
  async function send(event:Record<string,unknown>){
    sending(true); fail('')
    try { show(await request<RunView>('/runs/'+runId+'/events',token,event)) }
    catch(err){
      if(err instanceof SessionEnded) return ended(err.message)
      fail((err as Error).message)
      if(err instanceof ApiError && err.status===409) void load()
    } finally { sending(false) }
  }
  useEffect(()=>{void load()},[runId])
  // Someone else may answer (an approval or an acknowledgement): check every few seconds.
  const waitingOnOthers = !!run && (run.status==='waiting_event' || (run.status==='waiting_input' && run.prompt.block==='approval'))
  useEffect(()=>{
    if(!waitingOnOthers) return
    const timer = setInterval(()=>{void load()},4000)
    return ()=>clearInterval(timer)
  },[waitingOnOthers,run?.current_step,run?.status])

  if(!run) return <><button className="link" onClick={back}>← Back</button>{error ? <p role="alert">{error}</p> : <p>Loading…</p>}</>
  const documents = Object.entries(run.outputs).filter(([,o])=>o && typeof o.document==='string')
  return <>
    <button className="link" onClick={back}>← Back</button>
    <div className="bar"><h1>{run.agent_name ?? label(run.agent_id)}</h1><mark className={'status '+run.status}>{statusText(run.status)}</mark></div>
    <ol className="timeline">
      {run.history.map((h,i)=><Done key={i} entry={h} output={run.outputs[h.step]}/>)}
      {run.current_step && run.status!=='finished' && run.status!=='stopped' &&
        <li className="now"><b>{label(run.current_step)}</b> <small>/ {label(run.prompt.block ?? run.prompt.for_event ?? '')}</small>
          {run.message && <p>{run.message}</p>}
          <Step key={run.current_step+run.status} run={run} user={user} busy={busy} send={send}/>
        </li>}
    </ol>
    {run.status==='stopped' && <p role="alert">{run.message}</p>}
    {error && <p role="alert">{error} <button className="quiet" onClick={()=>void load()}>Reload</button></p>}
    {documents.map(([step,o])=><section key={step} className="document">
      <div className="bar"><h2>{label(o.template_id)}</h2>
        <button className="quiet" onClick={()=>download(o.document, `${run.agent_id}-${step}.md`)}>Download</button></div>
      <pre>{o.document}</pre>
    </section>)}
    {run.status==='finished' && <p className="ok">Run finished. Every step is in the audit log.</p>}
  </>
}

function statusText(status:string){
  return ({waiting_input:'Your turn', waiting_event:'Waiting', finished:'Finished', stopped:'Stopped', running:'Running'} as Record<string,string>)[status] ?? status
}

function download(text:string, name:string){
  const url = URL.createObjectURL(new Blob([text],{type:'text/markdown'}))
  const a = Object.assign(document.createElement('a'),{href:url,download:name}); a.click(); URL.revokeObjectURL(url)
}

/** A finished step: its outcome, message and the evidence behind it. */
function Done({entry,output}:{entry:HistoryEntry,output:any}){
  const go = output?.go
  return <li className={'done '+entry.outcome}>
    <b>{label(entry.step)}</b> <small>/ {label(entry.block)}</small> <span className="outcome">{OUTCOME[entry.outcome] ?? entry.outcome}</span>
    {entry.message && <p className={go===true?'go':go===false?'nogo':''}>{entry.message}</p>}
    {entry.block==='rule_check' && output?.results?.length>0 && <table><tbody>
      {output.results.map((r:any,i:number)=><tr key={i} className={r.passed?'':'bad'}>
        <td>{r.passed?'✓':'✗'}</td><td>{r.message}</td></tr>)}
    </tbody></table>}
    {entry.block==='search_docs' && output?.results?.length>0 && <div className="answers">
      {output.results.slice(0,3).map((r:any,i:number)=><blockquote key={i}>{r.text.slice(0,400)}{r.text.length>400?'…':''}
        <cite>{r.citation.doc_id} §{r.citation.section}{r.citation.page?' · p.'+r.citation.page:''}</cite></blockquote>)}
    </div>}
    {entry.block==='quiz' && output?.marked && <ul className="marked">{output.marked.map((m:any,i:number)=>
      <li key={i} className={m.right?'':'bad'}>{m.right?'✓':'✗'} {m.text}{!m.right && m.explanation && <small> — {m.explanation}</small>}</li>)}</ul>}
    {entry.block==='escalate' && output?.alert && <p className={'alert '+output.alert.severity}>
      {String(output.alert.severity).toUpperCase()} → {output.alert.to_roles.map(label).join(', ')}: {output.alert.message}</p>}
    {entry.block==='approval' && output?.by && <p><small>{output.approved?'Approved':'Rejected'} by {output.by.username}
      {output.comment && ' — “'+output.comment+'”'}</small></p>}
    {entry.citations?.length>0 && entry.block!=='search_docs' && <small>Sources: {entry.citations.map(c=>c.doc_id+' §'+c.section).join(', ')}</small>}
  </li>
}

/** The form for the step the run is waiting on, by block. */
function Step({run,user,busy,send}:{run:RunView,user:Session,busy:boolean,send:(e:Record<string,unknown>)=>void}){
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
    if(!senior) return <p className="step">Alert sent. Waiting for an officer to acknowledge it on their screen.
      This page updates by itself.</p>
    return <form className="step" onSubmit={submit(()=>({ack:true}))}>
      <p>An alert is waiting for someone to acknowledge it{p.timeout_min ? ` (response time ${p.timeout_min} min)` : ''}.
        The person running the agent can't acknowledge their own alert.</p>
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
    {(p.items??[]).map(it=><label key={it.id} className="tick"><input type="checkbox" name="ticked" value={it.id}/>{it.text}</label>)}
    <small>Leave a box empty if that item is not OK.</small>
    <button disabled={busy}>Submit checklist</button></form>
  if(p.block==='quiz') return <form className="step" onSubmit={submit(f=>({answers:(p.questions??[]).map((_,i)=>Number(f.get('q'+i)))}))}>
    <b>{p.title}</b>
    {(p.questions??[]).map((q,i)=><fieldset key={i}><legend>{i+1}. {q.text}</legend>
      {q.choices.map((c,j)=><label key={j} className="tick"><input type="radio" name={'q'+i} value={j} required/>{c}</label>)}</fieldset>)}
    <button disabled={busy}>Submit answers</button></form>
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

function Input({field}:{field:Field}){
  const text = field.label + (field.unit && !field.label.includes(field.unit) ? ` (${field.unit})` : '')
  if(field.type==='choice') return <label>{text}<select name={field.name} required={field.required!==false} defaultValue="">
    <option value="" disabled>Choose…</option>{(field.choices??[]).map(c=><option key={c}>{c}</option>)}</select></label>
  if(field.type==='yes_no') return <label>{text}<select name={field.name} defaultValue="yes">
    <option value="yes">Yes</option><option value="no">No</option></select></label>
  return <label>{text}<input name={field.name} required={field.required!==false}
    type={field.type==='date'?'date':'text'} inputMode={field.type==='number'?'decimal':undefined}/></label>
}
