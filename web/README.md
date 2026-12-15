# Dolphin web app

Start the API on port 8000 and seed development users as described in the project README.
From web/ with Node 22.12+ run `npm ci`, then `npm run dev`. Open the local URL printed by Vite.
The development server proxies /api to FastAPI. Run `npm run build` to check types and build dist/.

Sign in with a seeded builder account. Training example opens an unsaved workflow without calling a model.
Expand steps to inspect settings and routes. Saving the example publishes it to the connected database.
My agents lists database records only. Returning to the list discards unsaved edits.
Crew can inspect agents. The API checks permissions, versions and safety rules on save.
Sessions stay in memory and end on refresh.
