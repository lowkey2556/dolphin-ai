export type Session = {access_token:string, roles:string[], username:string}
export type Summary = {id:string, name:string, status:string, version:number, risk_tier:string}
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
