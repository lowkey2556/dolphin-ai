import {useEffect, useRef, useState} from 'react'
import {request, source, type Agent, type BuildResult, type Citation, type Question, type RecordView} from './api'

const label = (text:string) => text.replaceAll('_',' ')
const NOT_SURE = 'Not sure. Choose a sensible default.'

type Line = {from:'you'|'builder', text:string}

/** Chat with the builder: a request, up to three rounds of questions, then a draft or a plain "can't build". */
export function Builder({token,back,review}:{token:string,back:()=>void,review:(record:RecordView)=>void}){
  const [ask,setAsk] = useState('')               // the request as sent; empty until the first send
  const [draftText,type] = useState('')
  const [mode,setMode] = useState<'quick'|'detailed'>('quick')
  const [answers,setAnswers] = useState<Record<string,string>>({})
  const [questions,setQuestions] = useState<Question[]>([])
  const [lines,setLines] = useState<Line[]>([])
  const [result,setResult] = useState<BuildResult>()
  const [error,fail] = useState('')
  const [busy,working] = useState(false)
  const round = useRef(0)                          // ignores a reply that arrives after "Start over"
  const end = useRef<HTMLDivElement>(null)
  useEffect(()=>{end.current?.scrollIntoView?.({block:'nearest'})},[lines,busy,questions,result])

  const say = (...more:Line[]) => setLines(l=>[...l,...more])

  async function send(text:string, given:Record<string,string>){
    const mine = ++round.current
    working(true)
    fail('')
    try {
      const reply = await request<BuildResult>('/builds',token,{request:text,answers:given,mode})
      if(mine!==round.current) return
      setAnswers(given)
      setQuestions(reply.questions)
      setResult(reply.questions.length ? undefined : reply)
      if(reply.questions.length) say({from:'builder',text:reply.questions.length===1
        ? 'One question before I draft it:' : 'A few questions before I draft it:'})
      else if(reply.config && !reply.errors.length) say({from:'builder',text:'Here is a draft. Check it, then open it to review and save.'})
      else if(reply.config) say({from:'builder',text:'I drafted it, but it isn\'t ready to save. See below.'})
      else say({from:'builder',text:reply.errors.join('\n') || 'I could not build this.'})
    } catch(err){ if(mine===round.current) fail((err as Error).message) }
    finally { if(mine===round.current) working(false) }
  }

  function start(e:React.FormEvent){
    e.preventDefault()
    const text = draftText.trim()
    if(!text) return
    setAsk(text)
    say({from:'you',text})
    void send(text,{})
  }

  function answer(e:React.FormEvent<HTMLFormElement>){
    e.preventDefault()
    const form = new FormData(e.currentTarget)
    const given = {...answers}
    const shown:Line[] = []
    for(const q of questions){
      const value = String(form.get(q.id) ?? '').trim() || NOT_SURE
      given[q.id] = value
      shown.push({from:'builder',text:q.text},{from:'you',text:value})
    }
    setQuestions([])
    say(...shown)
    void send(ask,given)
  }

  function reset(){
    round.current++
    setAsk(''); type(''); setAnswers({}); setQuestions([]); setLines([]); setResult(undefined); fail(''); working(false)
  }

  const draft = result?.config
  return <>
    <button className="link" onClick={back}>← My agents</button>
    <div className="bar"><h1>Build an agent</h1>
      {ask && <button className="quiet" onClick={reset}>Start over</button>}</div>

    {!ask && <form className="chat-start" onSubmit={start}>
      <label>What should the agent do?<textarea name="request" value={draftText} onChange={e=>type(e.target.value)}
        placeholder="For example: guide crew through enclosed space entry and check gas readings before the permit"/></label>
      <small>Describe the job in plain words. Don't type safety limits: they come from approved rule sets.</small>
      <fieldset className="modes"><legend>How should I build it?</legend>
        <label><input type="radio" name="mode" checked={mode==='quick'} onChange={()=>setMode('quick')}/>
          <span><b>Fast</b><small>1 to 2 minutes. Checklists, quizzes and questions about the manuals. Tank entry uses the reviewed agent.</small></span></label>
        <label><input type="radio" name="mode" checked={mode==='detailed'} onChange={()=>setMode('detailed')}/>
          <span><b>Detailed</b><small>The AI writes every step. Slow without a graphics card: 10 minutes or more.</small></span></label>
      </fieldset>
      <button disabled={!draftText.trim()}>Send</button>
    </form>}

    <div className="chat" aria-live="polite">
      {lines.map((l,i)=><p key={i} className={'bubble '+l.from}>
        <small>{l.from==='you'?'You':'Builder'}</small>{l.text}</p>)}
      {busy && <p className="bubble builder" role="status"><small>Builder</small>
        {mode==='quick' ? 'Drafting… This usually takes 1 to 2 minutes.' : 'Drafting… On a ship\'s computer this can take 10 minutes or more.'}</p>}
    </div>

    {questions.length>0 && !busy && <form className="chat-answers" onSubmit={answer}>
      {questions.map((q,i)=><label key={q.id}>{q.text}
        <input name={q.id} autoFocus={i===0} placeholder="Leave blank if you're not sure"/></label>)}
      <button>Send answers</button>
    </form>}

    {error && <p role="alert">{error} <button onClick={()=>void send(ask,answers)}>Try again</button></p>}

    {draft && <DraftCard draft={draft} errors={result!.errors}
      review={()=>review({version:0,config:{...draft,status:'draft'}})}/>}
    {result && !draft && !busy && <section className="cannot">
      <b>Not built.</b> Change the request and try again.
      <button onClick={()=>{const text=ask; reset(); type(text)}}>Edit the request</button>
    </section>}
    <div ref={end}/>
  </>
}

function DraftCard({draft,errors,review}:{draft:Agent,errors:string[],review:()=>void}){
  const critical = draft.risk_tier==='safety_critical'
  const items = draft.rule_sets.length ? [] : draft.steps.filter(s=>s.block==='checklist')
    .flatMap(s=>Array.isArray(s.settings.items) ? s.settings.items as {citation?:Citation}[] : [])
  const aiItems = items.some(i=>!i.citation), quoted = items.some(i=>i.citation)
  return <section className="draft">
    <div className="bar"><h2>{draft.name}</h2><mark>{label(draft.risk_tier)} risk</mark></div>
    <small>For {draft.roles_allowed.map(label).join(', ')}
      {draft.rule_sets.length>0 && ' · Rule sets: '+draft.rule_sets.join(', ')}</small>
    <ol>{draft.steps.map(s=><li key={s.id}>{label(s.block)} <small>/ {s.id}</small>
      {s.block==='checklist' && Array.isArray(s.settings.items) && <ul>{(s.settings.items as {id?:string,text?:string,citation?:Citation}[]).map((it,i)=>
        <li key={it.id ?? i}>{it.text ?? String(it)}{it.citation && <small className="from"> {source(it.citation)}</small>}</li>)}</ul>}</li>)}</ol>
    {aiItems && <p className="alert">{quoted ? 'The AI wrote the items without a source.' : 'The AI wrote these items.'} Check each one: remove what is wrong and add what is missing before you save.</p>}
    {errors.length>0
      ? <p role="alert">This draft can't be saved yet:{'\n'+errors.join('\n')}</p>
      : <>
        <p>{critical ? 'Safety-critical: its safety limits come only from approved rule sets, and every run is audited.'
          : 'Low risk.'} Saving makes it ready to use. Nothing is saved until you review it.</p>
        <button onClick={review}>Review and save →</button>
      </>}
  </section>
}
