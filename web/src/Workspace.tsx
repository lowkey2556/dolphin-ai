import {useEffect, useState} from 'react'
import {ApiError, SessionEnded, openDocument, request, type Agent, type Citation, type DocInfo, type RecordView, type RunItem, type RunLists,
  type RunView, type Session} from './api'
import {useColumns} from './Columns'
import {Editor} from './Editor'
import {Icon, ShipArt, agentIcon, runCode} from './icons'
import {Cite, Done, Step, download, label, outcomeText} from './Run'

export type Mode = {kind:'new'} | {kind:'history'} | {kind:'details'} | {kind:'run', runId:string}

const title = (id:string) => { const t = label(id).replace(/^ese\b/i,'enclosed space'); return t.charAt(0).toUpperCase() + t.slice(1) }
const when = (iso?:string | null) => iso ? new Date(iso).toLocaleString([], {day:'2-digit',month:'short',year:'numeric',hour:'2-digit',minute:'2-digit'}) : ''
const BLOCK_TEXT:Record<string,[string,string,string]> = {
  ask_inputs:['clipboard','Collect details','Asks for the right information, in the right format'],
  checklist:['check','Guide the checks','Step-by-step checklist from company procedures'],
  search_docs:['book','Explain from the manuals','Answers quoted from approved documents, with page numbers'],
  rule_check:['shield','Check against limits','Readings compared with the approved rule set: GO or NO-GO'],
  approval:['user','Get approval','The right officer approves with their PIN'],
  recover:['clipboard','Put it right','Steps from the procedures, or refer it to an officer'],
  escalate:['alert','Raise alerts','Alerts the responsible officer and waits for them to acknowledge'],
  quiz:['quiz','Test knowledge','A short quiz with a pass mark'],
  template:['doc','Generate the record','A filled record, ready to download or print'],
}

/** Everything about one agent: start a run, follow it step by step, see its history and details. */
export function Workspace({agentId,user,mode,go,home,ended}:{agentId:string,user:Session,mode:Mode,go:(m:Mode)=>void,
  home:()=>void,ended:(reason:string)=>void}){
  const token = user.access_token
  const [record,setRecord] = useState<RecordView>()
  const [runs,setRuns] = useState<RunItem[]>([])
  const [error,fail] = useState('')
  const cols = useColumns()
  const guard = (err:unknown) => { if(err instanceof SessionEnded) ended(err.message); else fail((err as Error).message) }
  async function loadRuns(){
    try { const r = await request<RunLists>('/runs',token); setRuns([...r.mine,...r.for_me].filter(x=>x.agent_id===agentId)) }
    catch(err){ guard(err) }
  }
  useEffect(()=>{
    request<RecordView>('/agents/'+encodeURIComponent(agentId),token).then(setRecord).catch(guard)
    void loadRuns()
  },[agentId,mode.kind==='run' ? mode.runId : mode.kind])
  async function start(){
    try { const r = await request<RunView>('/runs',token,{config_id:agentId}); go({kind:'run',runId:r.run_id}) }
    catch(err){ guard(err) }
  }
  if(!record) return <div className="page">{error ? <p role="alert">{error}</p> : <p>Loading…</p>}</div>
  const agent = record.config
  const icon = agentIcon(agent.name+' '+agent.purpose)
  return <div className="workspace" style={cols.style}>
    <aside className={'side'+(cols.collapsed?' collapsed':'')}>
      {cols.leftHandle}
      <div className="side-top"><button className="back" title="Back to agents" onClick={home}><Icon name="back" size={16}/> <span>Back to agents</span></button>
        <button className="fold" aria-expanded={!cols.collapsed} aria-label={cols.collapsed?'Open the side column':'Collapse the side column'}
          title={cols.collapsed?'Open':'Collapse'} onClick={cols.toggle}><Icon name={cols.collapsed?'open':'fold'} size={18}/></button></div>
      <div className={"agent-card hue-"+icon} title={agent.name}><span className={"agent-icon hue-"+icon}><Icon name={icon} size={26}/></span>
        <b>{agent.name}</b><p>{agent.purpose}</p></div>
      <nav className="side-nav">
        <button className={mode.kind==='new'||mode.kind==='run'?'on':''} title="New Execution" onClick={()=>go({kind:'new'})}><Icon name="plus"/><span>New Execution</span></button>
        <button className={mode.kind==='history'?'on':''} title="Execution History" onClick={()=>go({kind:'history'})}><Icon name="history"/><span>Execution History ({runs.length})</span></button>
        <button className={mode.kind==='details'?'on':''} title="Agent Details" onClick={()=>go({kind:'details'})}><Icon name="gear"/><span>Agent Details</span></button>
      </nav>
      {runs.length>0 && <div className="recent"><h4>Recent Executions</h4>
        {runs.slice(0,4).map(r=><button key={r.run_id} className={'recent-row'+(mode.kind==='run'&&mode.runId===r.run_id?' on':'')}
          onClick={()=>go({kind:'run',runId:r.run_id})}>
          <span><b className="code">{runCode(r.agent_name,r.run_id)}</b><small>{when(r.started_at)}</small></span><StatusDot status={r.status}/></button>)}
        <button className="link" onClick={()=>go({kind:'history'})}>View All History <Icon name="arrow" size={14}/></button></div>}
    </aside>

    <div className="center">
      {error && <p role="alert">{error}</p>}
      {mode.kind==='new' && <NewExecution agent={agent} icon={icon} start={start}/>}
      {mode.kind==='run' && <RunPanel key={mode.runId} runId={mode.runId} agent={agent} icon={icon} user={user}
        ended={ended} again={start} changed={loadRuns} handle={cols.rightHandle}/>}
      {mode.kind==='history' && <History agent={agent} runs={runs} open={id=>go({kind:'run',runId:id})} start={start}/>}
      {mode.kind==='details' && <div className="card pad"><Editor record={record} user={user} back={()=>go({kind:'new'})}
        start={()=>void start()} ended={ended}
        reload={async()=>setRecord(await request<RecordView>('/agents/'+encodeURIComponent(agentId),token))}/></div>}
    </div>

    {mode.kind!=='run' && <aside className="right">{cols.rightHandle}
      <AskDolphin agent={agent} token={token} ended={ended}/>
      <Capabilities agent={agent}/>
      <References agent={agent} token={token} ended={ended}/>
    </aside>}
  </div>
}

/** A repeated step (a gas retest) overwrites its output, so only its latest entry may show the readings.
    Earlier entries keep their own recorded message, which names what failed. */
const outputOf = (run:RunView, h:RunView['history'][number]) =>
  run.history.filter(x=>x.step===h.step).pop()===h ? run.outputs[h.step] : undefined

function StatusDot({status}:{status:string}){
  const kind = status==='finished' ? 'ok' : status==='stopped' ? 'bad' : 'wait'
  return <span className={'dot '+kind} title={label(status)}><Icon name={kind==='ok'?'check':kind==='bad'?'cross':'history'} size={13}/></span>
}

function Banner({agent,icon,heading,sub,children}:{agent:Agent,icon:string,heading:string,sub?:string,children?:React.ReactNode}){
  return <div className="banner">
    <span className={"agent-icon big hue-"+icon}><Icon name={icon} size={30}/></span>
    <div className="banner-text"><h1>{heading}</h1><p>{sub ?? agent.purpose}</p></div>
    <ShipArt/>
    {children}
  </div>
}

function NewExecution({agent,icon,start}:{agent:Agent,icon:string,start:()=>void}){
  const blocks = [...new Set(agent.steps.map(s=>s.block))]
  const docs = agent.steps.filter(s=>s.block==='template')
  const approvals = agent.steps.filter(s=>s.block==='approval')
  return <>
    <Banner agent={agent} icon={icon} heading={agent.name+' — New Execution'}/>
    <div className="card pad">
      <h2>Ready when you are</h2>
      <p className="muted">This agent walks you through {agent.steps.length} steps. Your answers are saved after every step, so you can stop and continue later.</p>
      <ol className="preview-steps">{agent.steps.filter(s=>s.block!=='escalate' && s.block!=='recover').map((s,i)=><li key={s.id}>
        <span className="num">{i+1}</span><b>{title(s.id)}</b><small>{BLOCK_TEXT[s.block]?.[1] ?? label(s.block)}</small></li>)}</ol>
      <div className="what-you-get"><b><Icon name="check"/> What you will get</b>
        <ul>{blocks.includes('rule_check') && <li>GO / NO-GO against approved limits</li>}
          {blocks.includes('search_docs') && <li>Explanations quoted from company procedures</li>}
          {approvals.length>0 && <li>{approvals.length} PIN-confirmed approval{approvals.length>1?'s':''}</li>}
          {blocks.includes('recover') && <li>If something fails: steps from the procedures to put it right, or refer it to an officer</li>}
          {agent.steps.some(s=>s.id==='gas_alert') && <li>Officer alerted automatically if the gas test fails</li>}
          {blocks.includes('escalate') && !blocks.includes('recover') && <li>Instant alert to the officer if something fails</li>}
          {docs.map(d=><li key={d.id}>{title(String(d.settings.template_id))}</li>)}
          <li>Every step recorded in the audit log</li></ul></div>
      <div className="actions end"><button className="primary" disabled={agent.status!=='published'} onClick={start}>
        Start Execution <Icon name="arrow" size={16}/></button></div>
      {agent.status!=='published' && <p className="muted">This agent is {label(agent.status)}, so it can't be run yet.</p>}
    </div>
  </>
}

/** The steps on this run's path: done, current, then the steps ahead on the "pass" route. */
function path(agent:Agent, run:RunView){
  const ids:string[] = []
  for(const h of run.history) if(!ids.includes(h.step)) ids.push(h.step)
  let next:string | null = run.current_step
  while(next && !ids.includes(next)){
    ids.push(next)
    const step = agent.steps.find(s=>s.id===next)
    if(!step) break
    next = !step.next ? null : typeof step.next==='string' ? step.next : step.next.pass
  }
  return ids
}

function RunPanel({runId,agent,icon,user,ended,again,changed,handle}:{handle:React.ReactNode,runId:string,agent:Agent,icon:string,user:Session,
  ended:(r:string)=>void,again:()=>void,changed:()=>void}){
  const token = user.access_token
  const [run,show] = useState<RunView>()
  const [error,fail] = useState('')
  const [busy,sending] = useState(false)
  async function load(){
    try { show(await request<RunView>('/runs/'+runId,token)); fail('') }
    catch(err){ if(err instanceof SessionEnded) return ended(err.message); fail((err as Error).message) }
  }
  async function send(event:Record<string,unknown>){
    sending(true); fail('')
    try { show(await request<RunView>('/runs/'+runId+'/events',token,event)); changed() }
    catch(err){
      if(err instanceof SessionEnded) return ended(err.message)
      fail((err as Error).message)
      if(err instanceof ApiError && err.status===409) void load()
    } finally { sending(false) }
  }
  useEffect(()=>{void load()},[runId])
  const waiting = !!run && (run.status==='waiting_event' || (run.status==='waiting_input' && run.prompt.block==='approval'))
  useEffect(()=>{
    if(!waiting) return
    const t = setInterval(()=>{void load()},4000)
    return ()=>clearInterval(t)
  },[waiting,run?.current_step,run?.status])
  if(!run) return error ? <p role="alert">{error}</p> : <p>Loading…</p>
  const code = runCode(agent.name,run.run_id)
  if(run.status==='finished' || run.status==='stopped') return <>
    <Summary run={run} agent={agent} icon={icon} code={code} again={again} token={token} handle={handle}/>
  </>
  const steps = path(agent,run)
  const at = Math.max(0, steps.indexOf(run.current_step ?? ''))
  return <div className="run-layout">
    <div>
      <Banner agent={agent} icon={icon} heading={agent.name+' — Execution'}>
        <div className="exec-id"><small>Execution ID</small><b>{code}</b></div></Banner>
      <ol className="stepper">{steps.map((s,i)=><li key={s} className={i<at?'done':i===at?'now':''}>
        <span className="num">{i<at ? <Icon name="check" size={14}/> : i+1}</span><small>{title(s)}</small></li>)}</ol>
      <div className="card pad step-card">
        <h2>Step {at+1} of {steps.length}: {title(run.current_step ?? '')}</h2>
        {run.message && <p className="muted">{run.message}</p>}
        <Step key={run.current_step+run.status} run={run} user={user} busy={busy} send={send}/>
        {error && <p role="alert">{error} <button className="quiet" onClick={()=>void load()}>Reload</button></p>}
      </div>
      {run.history.length>0 && <details className="card pad earlier" open>
        <summary>All steps · {run.history.length} done</summary>
        <ol className="timeline">{run.history.map((h,i)=><Done key={i} entry={h} output={outputOf(run,h)} token={token}/>)}
          {steps.slice(at).map((s,i)=><li key={s} className={i===0?'now':'ahead'}><span className="mark"/><b>{title(s)}</b>
            {i===0 && <span className="outcome">Now</span>}</li>)}</ol>
      </details>}
    </div>
    <aside className="right">{handle}
      <div className="card pad"><h3>Execution Progress <small className="muted">Step {at+1} of {steps.length}</small></h3>
        <div className="progress"><span style={{width:Math.round(100*at/steps.length)+'%'}}/></div></div>
      <AskDolphin agent={agent} token={token} ended={ended}/>
      <div className="card pad"><h3><Icon name="info"/> Guidance</h3><ul className="guide">
        <li>Follow the company's procedure for this job; Dolphin quotes it where it helps.</li>
        {agent.rule_sets.length>0 && <li>Limits come only from the approved rule sets: {agent.rule_sets.join(', ')}. Nobody types a limit.</li>}
        {agent.steps.some(s=>s.block==='approval') && <li>Approvals go to the officer named in company policy and need their PIN.</li>}
        <li>If something is not OK, say so. {agent.steps.some(s=>s.block==='recover') ? 'You can follow the procedure to put it right, or refer it to an officer.' : agent.steps.some(s=>s.block==='escalate') ? 'The agent alerts the right person.' : 'Tell the responsible officer and write it down.'}{agent.steps.some(s=>s.id==='gas_alert') && ' A failed gas test always alerts an officer.'}</li></ul></div>
      <div className="card pad"><h3><Icon name="doc"/> Documents to be Generated</h3>
        {agent.steps.filter(s=>s.block==='template').map(s=><div key={s.id} className="doc-row"><Icon name="doc"/>
          {title(String(s.settings.template_id))}</div>)}
        {!agent.steps.some(s=>s.block==='template') && <p className="muted">No documents for this agent.</p>}</div>
    </aside>
  </div>
}

type Reading = {name:string, result:string, limit:string, ok:boolean}
const NAMES:Record<string,string> = {O2:'Oxygen (O₂)', CO2:'Carbon dioxide (CO₂)', LFL:'Flammable gas (LFL)', H2S:'Hydrogen sulphide (H₂S)',
  CO:'Carbon monoxide (CO)', CAL_DAYS_LEFT:'Detector calibration', PERMIT_HOURS:'Permit validity', PERMIT_HOURS_LEFT:'Permit time left'}
function readings(output:any):Reading[]{
  return (output?.results ?? []).map((r:any)=>{
    const m = /^(\S+) (.+?): \w+, (.*)$/.exec(r.message)
    return m ? {name:NAMES[m[1]] ?? m[1], result:m[2], limit:m[3].replace(/\.$/,''), ok:r.passed}
      : {name:r.rule_id, result:'', limit:r.message, ok:r.passed}
  })
}

function Summary({run,agent,icon,code,again,token,handle}:{handle:React.ReactNode,run:RunView,agent:Agent,icon:string,code:string,again:()=>void,token:string}){
  const [tab,setTab] = useState<'summary'|'docs'|'inputs'|'history'>('summary')
  const entries = run.history
  const docs = Object.entries(run.outputs).filter(([,o])=>o && typeof o.document==='string')
  const inputs = agent.steps.filter(s=>s.block==='ask_inputs' && run.outputs[s.id]?.values)
  const checks = agent.steps.filter(s=>s.block==='rule_check' && run.outputs[s.id]?.results)
  const lists = agent.steps.filter(s=>s.block==='checklist' && run.outputs[s.id])
  const approvals = agent.steps.filter(s=>s.block==='approval' && run.outputs[s.id]?.by)
  const alerts = entries.filter(h=>h.block==='escalate')
  const quiz = agent.steps.find(s=>s.block==='quiz' && run.outputs[s.id])
  const failed = entries.filter(h=>h.outcome==='fail')
  const approved = approvals.length>0 && approvals.every(s=>run.outputs[s.id].approved)
  const badge = run.status==='stopped' ? ['bad','Stopped'] : approved ? ['ok','Approved and completed']
    : alerts.length ? ['warn','Completed with alerts'] : ['ok','Completed']
  const first = (inputs[0] && run.outputs[inputs[0].id].values) as Record<string,unknown> | undefined
  // The summary is put together from the recorded steps by plain code, not by the AI model.
  const said = [
    `${entries.length} steps recorded${run.status==='stopped' ? ', then stopped: '+run.message : ''}.`,
    checks.length ? (checks.every(s=>run.outputs[s.id].go)
      ? 'The final readings were within the approved limits.' : 'Some readings were outside the approved limits (NO-GO), so the agent stopped the job'+(alerts.length ? ' and alerted the officer.' : '.')) : '',
    lists.length ? (lists.every(s=>!run.outputs[s.id].missing?.length) ? 'All checklist items were confirmed.'
      : `${lists.reduce((n,s)=>n+(run.outputs[s.id].missing?.length ?? 0),0)} checklist item(s) were not OK${alerts.length ? ' and an officer was alerted' : ''}.`) : '',
    approvals.length ? 'Approved by '+approvals.map(s=>run.outputs[s.id].by.username).join(' and ')+'.' : '',
    quiz ? `Quiz score ${run.outputs[quiz.id].score_percent}% (pass mark ${run.outputs[quiz.id].pass_mark_percent}%).` : '',
    docs.length ? `${docs.length} document${docs.length>1?'s are':' is'} attached for your records.` : '',
  ].filter(Boolean).join(' ')
  return <>
    <div className="banner summary-banner">
      <span className={"agent-icon big hue-"+icon}><Icon name={icon} size={30}/></span>
      <div className="banner-text"><h1><span className="code-h">{code}</span> <span className={'pill '+badge[0]}>{badge[1]}</span></h1>
        <p>{agent.name}{first && Object.values(first)[0] ? ' — '+String(Object.values(first)[0]) : ''}</p></div>
      <ShipArt/>
      <div className="banner-actions"><button className="white" onClick={again}><Icon name="play" size={15}/> Run Again</button>
        <button className="white" onClick={()=>window.print()}><Icon name="print" size={15}/> Print</button></div>
    </div>
    <div className="tabs">
      {([['summary','clipboard','Execution Summary'],['docs','doc',`Documents (${docs.length})`],['inputs','book','Input Details'],
        ['history','history','Approvals & History']] as const).map(([k,i,t])=>
        <button key={k} className={tab===k?'on':''} onClick={()=>setTab(k)}><Icon name={i} size={16}/>{t}</button>)}
    </div>
    {tab==='summary' && <div className="summary-grid">
      <div>
        <div className="card pad"><h3>Execution Summary</h3>
          <div className="two-col">
            {first && <div><h4><Icon name="clipboard"/> Details</h4><table className="kv"><tbody>
              {Object.entries(first).map(([k,v])=><tr key={k}><th>{fieldLabel(agent,inputs[0].id,k)}</th><td>{String(v)}</td></tr>)}</tbody></table></div>}
            <div><h4><Icon name="user"/> People involved</h4><table className="kv"><tbody>
              {approvals.map(s=><tr key={s.id}><th>{title(s.id)}</th><td>{run.outputs[s.id].by.username} ({run.outputs[s.id].approved?'approved':'rejected'})</td></tr>)}
              {alerts.map((h,i)=><tr key={i}><th>Alert</th><td>{run.outputs[h.step]?.alert?.to_roles?.map(label).join(', ')}</td></tr>)}
              {!approvals.length && !alerts.length && <tr><td className="muted">Done by the person who ran it; no approvals needed.</td></tr>}
            </tbody></table></div>
          </div>
        </div>
        {checks.map(s=>{const rows = readings(run.outputs[s.id]); const ok = run.outputs[s.id].go
          return <div key={s.id} className="card pad"><h3><Icon name="shield"/> {title(s.id)} results
            <span className={'pill '+(ok?'ok':'bad')}>{ok?'Within safe limits':'Outside limits'}</span></h3>
            <table className="grid"><thead><tr><th>Parameter</th><th>Result</th><th>Limit (approved)</th><th>Status</th></tr></thead><tbody>
              {rows.map((r,i)=><tr key={i}><td>{r.name}</td><td>{r.result}</td><td>{r.limit}</td>
                <td><span className={'dot '+(r.ok?'ok':'bad')}><Icon name={r.ok?'check':'cross'} size={13}/></span></td></tr>)}</tbody></table></div>})}
        {lists.map(s=>{const out = run.outputs[s.id]; const items = (s.settings.items as {id:string,text:string}[]) ?? []
          return <div key={s.id} className="card pad"><h3><Icon name="check"/> {String(s.settings.title ?? title(s.id))}</h3>
            <ul className="checks">{items.map(it=>{const ok = out.ticked?.includes(it.id)
              return <li key={it.id} className={ok?'':'bad'}><span className={'dot '+(ok?'ok':'bad')}><Icon name={ok?'check':'cross'} size={12}/></span>{it.text}</li>})}</ul></div>})}
        <div className="card pad ai-summary"><span className="agent-icon hue-chat"><Icon name="chat" size={22}/></span>
          <div><b>Dolphin AI — Summary</b><p>{said}</p><small className="muted">Written from the recorded steps by plain rules; no AI model decides any result.</small></div></div>
      </div>
      <div className="right-col">{handle}
        <div className="card pad"><h3><Icon name="doc"/> Documents ({docs.length})</h3>
          {docs.map(([step,o])=><div key={step} className="doc-row"><Icon name="doc"/><span>{title(String(o.template_id))}<small>{code}_{step}.md</small></span>
            <button className="icon-btn" title="Download" onClick={()=>download(o.document,`${code}_${step}.md`)}><Icon name="download" size={16}/></button></div>)}
          {!docs.length && <p className="muted">No documents.</p>}</div>
        <div className="card pad"><h3><Icon name="history"/> Execution Timeline</h3>
          <ol className="mini-timeline">{entries.map((h,i)=><li key={i} className={h.outcome}>
            <span className={'dot '+(h.outcome==='fail'?'bad':'ok')}><Icon name={h.outcome==='fail'?'cross':'check'} size={11}/></span>
            <div><b>{title(h.step)}</b><small>{when(h.at)}{h.outcome!=='done' ? ' · '+(h.block==='recover' ? outcomeText(h).toLowerCase() : h.outcome) : ''}</small></div></li>)}
            {failed.length===0 && run.status==='finished' && <li className="pass"><span className="dot ok"><Icon name="check" size={11}/></span><div><b>Execution completed</b></div></li>}
          </ol></div>
      </div>
    </div>}
    {tab==='docs' && <>{docs.map(([step,o])=><div key={step} className="card pad document">
      <div className="bar"><h3>{title(String(o.template_id))}</h3><span className="actions">
        <button className="quiet" onClick={()=>download(o.document,`${code}_${step}.md`)}><Icon name="download" size={15}/> Download</button>
        <button className="quiet" onClick={()=>printDoc(o.document,code)}><Icon name="print" size={15}/> Print / PDF</button></span></div>
      <pre>{o.document}</pre></div>)}{!docs.length && <p className="muted">No documents.</p>}</>}
    {tab==='inputs' && <>{inputs.map(s=><div key={s.id} className="card pad"><h3>{title(s.id)}</h3><table className="kv"><tbody>
      {Object.entries(run.outputs[s.id].values as Record<string,unknown>).map(([k,v])=><tr key={k}><th>{fieldLabel(agent,s.id,k)}</th><td>{String(v)}</td></tr>)}
      </tbody></table></div>)}{!inputs.length && <p className="muted">This agent asked for no details.</p>}</>}
    {tab==='history' && <div className="card pad"><ol className="timeline">{entries.map((h,i)=><Done key={i} entry={h} output={outputOf(run,h)} token={token}/>)}</ol></div>}
  </>
}

function fieldLabel(agent:Agent, stepId:string, name:string){
  const fields = (agent.steps.find(s=>s.id===stepId)?.settings.fields as {name:string,label:string}[] | undefined) ?? []
  return fields.find(f=>f.name===name)?.label ?? title(name)
}

function printDoc(text:string, code:string){
  const w = window.open('','_blank')
  if(!w) return
  w.document.title = code
  const pre = w.document.createElement('pre')
  pre.textContent = text
  pre.style.cssText = 'font:13px/1.5 Consolas,monospace;white-space:pre-wrap;padding:24px'
  w.document.body.appendChild(pre)
  w.print()
}

function History({agent,runs,open,start}:{agent:Agent,runs:RunItem[],open:(id:string)=>void,start:()=>void}){
  return <div className="card pad">
    <div className="bar"><h2>Execution History</h2><button className="primary" onClick={start}><Icon name="plus" size={16}/> New Execution</button></div>
    {runs.length===0 ? <p className="muted">No executions yet.</p> :
    <table className="grid clickable"><thead><tr><th>Execution ID</th><th>Started</th><th>By</th><th>Where it is</th><th>Status</th></tr></thead><tbody>
      {runs.map(r=><tr key={r.run_id} onClick={()=>open(r.run_id)}><td><b className="code">{runCode(agent.name,r.run_id)}</b></td><td>{when(r.started_at)}</td>
        <td>{r.owner}</td><td>{r.current_step ? title(r.current_step) : '—'}</td><td><span className={'pill '+pillFor(r.status)}>{label(r.status)}</span></td></tr>)}
    </tbody></table>}
  </div>
}

export const pillFor = (status:string) => status==='finished'||status==='published' ? 'ok' : status==='stopped' ? 'bad' : 'warn'

type Answer = {text:string, citation:Citation}

// An example this agent's own documents can answer; an agent on another topic gets no example.
const exampleFor = (tags:string[]) => tags.includes('gas_testing') ? 'e.g. Should the fans run during gas testing?'
  : tags.includes('engine_room') ? 'e.g. What PPE do I need for engine room rounds?' : 'Type your question'

function AskDolphin({agent,token,ended}:{agent:Agent,token:string,ended:(r:string)=>void}){
  const [q,setQ] = useState('')
  const [found,set] = useState<{answers:Answer[], own?:Set<string>}>()
  const [busy,working] = useState(false)
  const [error,failed] = useState('')
  async function ask(e:React.FormEvent){
    e.preventDefault()
    if(!q.trim()) return
    working(true)
    try {
      // This agent's own documents come first; the server looks in the ship's other procedures
      // when one of them is clearly a better match. Those lines are marked.
      const tagged = (name:string) => agent.knowledge_tags.map(t=>'&'+name+'='+encodeURIComponent(t)).join('')
      const [answers,docs] = await Promise.all([request<Answer[]>('/search?k=3&q='+encodeURIComponent(q)+tagged('prefer'),token),
        agent.knowledge_tags.length ? request<DocInfo[]>('/documents?'+tagged('tags').slice(1),token) : undefined])
      set({answers, own:docs && new Set(docs.map(d=>d.doc_id))})
      failed('')
    } catch(err){ if(err instanceof SessionEnded) ended(err.message); else { set(undefined); failed('The search did not work. Try again.') } }
    finally { working(false) }
  }
  return <div className="card pad ask">
    <h3><span className="agent-icon small hue-chat"><Icon name="chat" size={16}/></span> Ask Dolphin</h3>
    <p className="muted">Ask about any step: its purpose, how to do it, or what the procedure says.</p>
    <form onSubmit={ask} className="ask-form"><input value={q} onChange={e=>setQ(e.target.value)} placeholder={exampleFor(agent.knowledge_tags)}/>
      <button className="primary" disabled={busy} aria-label="Ask"><Icon name="send" size={16}/></button></form>
    {busy && <p className="muted">Searching the manuals…</p>}
    {error && !busy && <p role="alert">{error}</p>}
    {found && !busy && (found.answers.length ? found.answers.map((a,i)=><blockquote key={i}>
      {found.own && !found.own.has(a.citation.doc_id) && <p className="ask-note"><b>From another procedure</b></p>}{a.text.slice(0,260)}{a.text.length>260?'…':''}
      <Cite c={a.citation} token={token}/></blockquote>)
      : <p className="muted">No approved document answers this. Ask a responsible officer.</p>)}
  </div>
}

function Capabilities({agent}:{agent:Agent}){
  const blocks = [...new Set(agent.steps.map(s=>s.block))]
  return <div className="card pad"><h3>Agent Capabilities</h3>
    {blocks.map(b=>{const [i,t,d] = BLOCK_TEXT[b] ?? ['clipboard',label(b),'']
      return <div key={b} className="cap"><span className={"cap-icon cap-"+b}><Icon name={i} size={18}/></span><div><b>{t}</b><small>{d}</small></div></div>})}
  </div>
}

function References({agent,token,ended}:{agent:Agent,token:string,ended:(r:string)=>void}){
  const [docs,set] = useState<DocInfo[]>()
  useEffect(()=>{
    if(!agent.knowledge_tags.length){ set([]); return }
    request<DocInfo[]>('/documents?'+agent.knowledge_tags.map(t=>'tags='+encodeURIComponent(t)).join('&'),token).then(set)
      .catch(err=>{ if(err instanceof SessionEnded) ended(err.message); else set([]) })
  },[agent.id])
  return <div className="card pad"><h3>References</h3>
    {docs?.map(d=><button key={d.doc_id} type="button" className="doc-row doc-link" onClick={()=>void openDocument(token,d.doc_id)}>
      <Icon name="doc"/><span>{d.title}<small>{d.doc_id} · {d.revision}</small></span><Icon name="arrow" size={14}/></button>)}
    {docs && !docs.length && <p className="muted">No company documents for this agent's topics.</p>}
    {agent.rule_sets.length>0 && <><h4 className="ref-sub">Approved rule sets</h4>
      <div className="chips">{agent.rule_sets.map(r=><span key={r} className="chip plain"><Icon name="shield" size={14}/>{r}</span>)}</div></>}
    <small className="muted">Risk: {label(agent.risk_tier)} · For {agent.roles_allowed.map(label).join(', ')}</small>
  </div>
}
