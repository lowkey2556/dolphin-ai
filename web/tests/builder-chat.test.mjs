// Browser test for the builder chat screen. The API is faked with page.route, so no model,
// database or FastAPI is needed. Run from web/: npm run test:e2e
// First time only: npx playwright install chromium
import assert from 'node:assert/strict'
import {test, after, before} from 'node:test'
import {fileURLToPath} from 'node:url'
import {createServer} from 'vite'
import {chromium} from 'playwright'

const draft = {
  schema_version:'1.0', id:'engine_room_rounds', name:'Engine room rounds',
  purpose:'Help engineers do engine room rounds', roles_allowed:['crew'], knowledge_tags:['engine_room'],
  rule_sets:[], risk_tier:'low', status:'published',
  steps:[
    {id:'rounds',block:'search_docs',settings:{query:'engine room rounds',tags:['engine_room']},next:'done'},
    {id:'done',block:'checklist',settings:{items:['Bilges checked']},next:null},
  ],
}

let server, browser, base
before(async () => {
  server = await createServer({root:fileURLToPath(new URL('..', import.meta.url)), logLevel:'silent',
    server:{port:0, strictPort:false}})
  await server.listen()
  base = server.resolvedUrls.local[0]
  browser = await chromium.launch(process.env.CHROMIUM_PATH ? {executablePath:process.env.CHROMIUM_PATH} : {})
})
after(async () => { await browser?.close(); await server?.close() })

/** A page signed in as a builder, with /builds answered by reply(body) and every call recorded. */
async function signedIn(reply){
  const page = await browser.newPage()
  const calls = []
  await page.route('**/api/**', async route => {
    const path = new URL(route.request().url()).pathname.slice(4)
    const body = route.request().postDataJSON()
    calls.push({path, method:route.request().method(), body})
    const json = path === '/auth/login' ? {access_token:'t', token_type:'bearer', roles:['builder']}
      : path === '/agents' && route.request().method() === 'GET' ? [{id:'a1',name:'Lifeboat check',status:'published',version:1,risk_tier:'low',generated:true,made_at:'2026-12-29T08:29:12Z'}]
      : path === '/agents' ? {id:body.id, version:1, status:'published'}
      : path === '/runs' ? {mine:[], for_me:[]}
      : path === '/builds' ? reply(body) : null
    await route.fulfill(json === null ? {status:404, json:{detail:'not found'}} : {json})
  })
  await page.goto(base)
  await page.getByLabel('Username').fill('bosun')
  await page.getByLabel('Password').fill('pw')
  await page.getByRole('button', {name:'Sign in', exact:true}).click()
  await page.getByRole('button', {name:'New Agent', exact:true}).click()
  return {page, calls}
}

test('asks questions, sends the answers back, then saves the draft', async () => {
  const {page, calls} = await signedIn(body => Object.keys(body.answers).length
    ? {config:draft, questions:[], errors:[]}
    : {config:null, errors:[], questions:[{id:'who_uses_it', text:'Who will use this agent?'},
                                          {id:'checklist_items', text:'What should the checklist cover?'}]})
  await page.getByLabel('What should the agent do?').fill('Help engineers do engine room rounds')
  await page.getByRole('button', {name:'Send'}).click()
  await page.getByLabel('Who will use this agent?').fill('Engine crew')
  await page.getByRole('button', {name:'Send answers'}).click()
  await page.getByRole('heading', {name:'Engine room rounds'}).waitFor()

  const builds = calls.filter(c => c.path === '/builds')
  assert.equal(builds.length, 2)
  assert.deepEqual(builds[0].body, {request:'Help engineers do engine room rounds', answers:{}, mode:'quick'})
  assert.deepEqual(builds[1].body.answers, {who_uses_it:'Engine crew',
    checklist_items:'Not sure. Choose a sensible default.'})
  assert.equal(builds[1].body.request, 'Help engineers do engine room rounds')

  await page.getByRole('button', {name:/Review and save/}).click()
  await page.getByRole('button', {name:'Save agent'}).click()
  await page.getByRole('heading', {name:'Agents', exact:true}).waitFor()
  await page.getByRole('button', {name:/Lifeboat check.*Made .*2026.*Generated/}).waitFor()   // tag, date and time
  const saved = calls.find(c => c.path === '/agents' && c.method === 'POST')
  assert.equal(saved.body.id, 'engine_room_rounds')
  assert.equal(saved.body.steps.length, 2)
  await page.close()
})

test('shows "can\'t build this yet" and lets the person edit the request', async () => {
  const {page} = await signedIn(() => ({config:null, questions:[],
    errors:["I can't build this yet: no block can send emails."]}))
  await page.getByLabel('What should the agent do?').fill('Email the office every noon')
  await page.getByRole('button', {name:'Send'}).click()
  await page.getByText("I can't build this yet: no block can send emails.").waitFor()
  await page.getByRole('button', {name:'Edit the request'}).click()
  assert.equal(await page.getByLabel('What should the agent do?').inputValue(), 'Email the office every noon')
  await page.close()
})

test('a draft that uses an unapproved rule set cannot be saved', async () => {
  const {page} = await signedIn(() => ({config:{...draft, risk_tier:'safety_critical', rule_sets:['ese_atmosphere_v1']},
    questions:[], errors:["rule set 'ese_atmosphere_v1' is a draft; it must be approved before agents can use it"]}))
  await page.getByLabel('What should the agent do?').fill('Check gas readings before entry')
  await page.getByRole('button', {name:'Send'}).click()
  await page.getByText(/must be approved before agents can use it/).waitFor()
  assert.equal(await page.getByRole('button', {name:/Review and save/}).count(), 0)
  await page.close()
})

test('the detailed way is still there, and checklist items can be corrected before saving', async () => {
  const cite = {doc_id:'SMS-ER-01',section:'4.4',page:1,quote:'Boiler: check the water level.'}
  const made = {...draft, risk_tier:'safety_critical', rule_sets:[], steps:[{id:'checks',block:'checklist',next:null,settings:{title:'Gangway',
    items:[{id:'boiler',text:'Boiler: check the water level.',citation:cite},{id:'rails',text:'Rails are intact'},{id:'doors',text:'Gangway doors are locked'}]}}]}
  const {page, calls} = await signedIn(() => ({config:made, questions:[], errors:[]}))
  await page.getByLabel('What should the agent do?').fill('Gangway check')
  await page.getByRole('radio', {name:/Detailed/}).check()
  await page.getByRole('button', {name:'Send'}).click()
  await page.getByText(/The AI wrote the items without a source/).waitFor()
  await page.getByText('Gangway doors are locked').waitFor()
  assert.equal(calls.find(c => c.path === '/builds').body.mode, 'detailed')
  await page.getByRole('button', {name:/Review and save/}).click()
  await page.getByRole('button', {name:'Remove item 3'}).click()
  await page.getByText('SMS-ER-01 §4.4, page 1').waitFor()
  await page.getByRole('button', {name:'Add an item'}).click()
  assert.equal(await page.getByRole('button', {name:'Save agent'}).isDisabled(), true)
  await page.getByLabel('Item 3', {exact:true}).fill('Net is rigged')
  await page.getByRole('button', {name:'Save agent'}).click()
  await page.getByRole('heading', {name:'Agents', exact:true}).waitFor()
  const saved = calls.find(c => c.path === '/agents' && c.method === 'POST')
  assert.deepEqual(saved.body.steps[0].settings.items, [{id:'boiler',text:cite.quote,citation:cite},
    {id:'rails',text:'Rails are intact'},{id:'item_3',text:'Net is rigged'}])
  await page.close()
})

test('a model error offers a retry', async () => {
  let first = true
  const {page} = await signedIn(() => {
    if (first) { first = false; return null }   // 404 stands in for any API failure
    return {config:draft, questions:[], errors:[]}
  })
  await page.getByLabel('What should the agent do?').fill('Help engineers do engine room rounds')
  await page.getByRole('button', {name:'Send'}).click()
  await page.getByRole('alert').waitFor()
  await page.getByRole('button', {name:'Try again'}).click()
  await page.getByRole('heading', {name:'Engine room rounds'}).waitFor()
  await page.close()
})
