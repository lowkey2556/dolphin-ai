export type Session = {access_token:string, roles:string[], username:string}
export type Summary = {id:string, name:string, status:string, version:number, risk_tier:string,
  made_at?:string | null, generated?:boolean}
export type Step = {id:string, block:string, settings:Record<string,unknown>, next:string | null | {pass:string, fail:string}, wait?:unknown}
export type Agent = Omit<Summary,'version'> & {
  purpose:string, roles_allowed:string[], knowledge_tags:string[], rule_sets:string[], steps:Step[]
}
export type RecordView = {config:Agent, version:number}
export type Question = {id:string, text:string}
export type BuildResult = {config:Agent | null, questions:Question[], errors:string[]}

// Thrown when the API refuses the token (expired or invalid): the app returns to sign-in.
export class SessionEnded extends Error {}
export class ApiError extends Error { constructor(message:string, readonly status:number){ super(message) } }

export async function request<T>(path:string, token = '', body?:unknown, method = body ? 'POST' : 'GET'):Promise<T> {
  const response = await fetch('/api' + path, {
    method, headers:{'Content-Type':'application/json', ...(token ? {Authorization:'Bearer '+token} : {})},
    body: JSON.stringify(body)
  })
  const data = await response.json().catch(() => null)
  if (response.status === 401 && token) throw new SessionEnded('Your session has ended. Sign in again.')
  if (!response.ok || !data) {
    const detail = data?.detail
    const message = Array.isArray(detail)
      ? detail.map(e => e.loc.join(' › ') + ' — ' + e.msg).join('\n')
      : typeof detail === 'string' ? detail : detail?.errors?.join('\n')
    throw new ApiError(message || (data ? 'Dolphin could not do that (error ' + response.status + ').'
      : 'Cannot reach Dolphin. Check that the API is running.'), response.status)
  }
  return data
}

// crypto.randomUUID only exists on https or localhost; the app is also opened over plain
// http from other computers on the ship network, where getRandomValues still works.
function shortId(){
  return Array.from(crypto.getRandomValues(new Uint8Array(4)), b => b.toString(16).padStart(2,'0')).join('')
}

export function example():RecordView {
  return {version:0, config:{
    id:'training_'+shortId(), name:'Engine room inspection training',
    purpose:'Train junior engineers on engine room inspections with quizzes',
    roles_allowed:['crew','officer'], knowledge_tags:['engine_room','inspection','training'],
    risk_tier:'low', status:'draft', rule_sets:[],
    steps:[
      {id:'trainee',block:'ask_inputs',settings:{fields:[{name:'trainee_name',label:'Your name',type:'text'}]},next:'rounds'},
      {id:'rounds',block:'search_docs',settings:{query:'What do I check on engine room inspection rounds?',tags:['engine_room']},next:'quiz'},
      {id:'quiz',block:'quiz',settings:{title:'Engine room rounds',source:'from_docs',tags:['engine_room'],num_questions:5,pass_mark_percent:80},next:{pass:'record',fail:'rounds'}},
      {id:'record',block:'template',settings:{template_id:'training_record',fields_from:['trainee','quiz']},next:null}
    ]
  }}
}

export type Citation = {doc_id:string, section:string, page:number | null, quote:string}
export const source = (c:Citation) => c.doc_id+' §'+c.section+(c.page ? ', page '+c.page : '')
export type Passage = {text:string, score:number, citation:Citation}
export type HistoryEntry = {step:string, block:string, outcome:string, message:string, citations:Citation[], at?:string}
export type Field = {name:string, label:string, type:string, unit?:string, choices?:string[], required?:boolean}
export type Prompt = {kind?:'input'|'wait', step?:string, block?:string, for_event?:string, timeout_min?:number | null,
  fields?:Field[], errors?:string[], title?:string, items?:{id:string,text:string,required?:boolean,citation?:Citation}[],
  questions?:{text:string,choices:string[]}[], steps?:Passage[], subject?:string, approver_roles?:string[], shown?:Record<string,unknown>}
export type RunView = {run_id:string, agent_id:string, status:string, current_step:string | null, message:string,
  prompt:Prompt, history:HistoryEntry[], outputs:Record<string,any>, yours:boolean, agent_name:string}
export type RunItem = {run_id:string, agent_id:string, agent_name:string, status:string, current_step:string | null,
  message:string, owner:string | null, started_at:string | null}
export type RunLists = {mine:RunItem[], for_me:RunItem[]}

// Officers, masters and admins confirm safety decisions with their PIN (records/second_factor.py).
export const SENIOR = ['officer','master','admin']
export const isSenior = (roles:string[]) => roles.some(r => SENIOR.includes(r))

// DEV/DEMO ONLY: test logins from configs/dev_users.yaml, shown on the sign-in screen when the
// app is built with VITE_DEMO=1. Never build a ship image with it.
export const DEMO_LOGINS = import.meta.env.VITE_DEMO === '1' ? [
  {username:'dev_crew', password:'dev-crew-pass-1', who:'Crew'},
  {username:'dev_officer', password:'dev-officer-pass-1', who:'Officer · PIN 1111'},
  {username:'dev_chief_officer', password:'dev-chief-officer-pass-1', who:'Chief officer · PIN 2222'},
  {username:'dev_chief_engineer', password:'dev-chief-engineer-pass-1', who:'Chief engineer · PIN 3333'},
  {username:'dev_master', password:'dev-master-pass-1', who:'Master · PIN 4444'},
  {username:'dev_admin', password:'dev-admin-pass-1', who:'Admin · PIN 5555'},
] : []

export type DocInfo = {doc_id:string, title:string, revision:string, tags:string[]}

/** Opens an approved PDF in a new tab, at a page when given. Fetched with the sign-in token, so it never sits on an open URL. */
export async function openDocument(token:string, docId:string, page?:number | null){
  const tab = window.open('', '_blank')   // open now, inside the click, so the browser does not block it as a pop-up
  const response = await fetch('/api/documents/' + encodeURIComponent(docId) + '/pdf', {headers:{Authorization:'Bearer ' + token}})
  if(!response.ok){ tab?.close(); alert('Could not open ' + docId + ' (error ' + response.status + ').'); return }
  const url = URL.createObjectURL(await response.blob())
  if(tab) tab.location.href = url + (page ? '#page=' + page : '')
  else window.location.href = url
}
