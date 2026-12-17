# Dolphin web app

Start the API on port 8000 and seed development users as described in the project README.
From web/ with Node 22.12+ run `npm ci`, then `npm run dev`. Open the local URL printed by Vite.
The development server proxies /api to FastAPI. Run `npm run build` to check types and build dist/.

Sign in with a seeded builder account. Build with chat sends your request to the builder (POST /builds),
shows its clarifying questions, and ends with a draft or the reason it can't build one. It needs Ollama
with Qwen 2.5 7B and can take minutes on CPU. A blank answer is sent as "not sure, choose a default".
Review and save opens the draft in the editor; nothing is saved before that. Crew can't use the builder.
Drafts that use a draft rule set can't be saved until it is approved (or DOLPHIN_ALLOW_DRAFT_RULE_SETS=1).
Training example opens an unsaved workflow without calling a model.
Expand steps to inspect settings and routes. Saving the example publishes it to the connected database.
My agents lists database records only. Returning to the list discards unsaved edits.
Crew can inspect agents. The API checks permissions, versions and safety rules on save.
Sessions stay in memory and end on refresh.

Browser tests fake the API, so they need no model or database. Once: `npx playwright install chromium`.
Then `npm run test:e2e`.
