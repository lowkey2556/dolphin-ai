// Small line icons (24x24, stroke = currentColor), so the app needs no icon package or network.
const paths:Record<string,string> = {
  engine:'M4 9h3V6h6v3h2l2-2h3v10h-3l-2-2h-2v3H7v-3H4zM2 11v4M10 6V4h-2',
  lifeboat:'M3 14h18l-2 5H5zM6 14V9h12v5M9 9V6h6v3M2 21c2 0 2-1 4-1s2 1 4 1 2-1 4-1 2 1 4 1 2-1 4-1',
  fire:'M12 3c1 3 5 5 5 10a5 5 0 0 1-10 0c0-2 1-3 2-4 0 2 1 3 2 3 0-3-1-5 1-9z',
  galley:'M7 3v8M5 3v5a2 2 0 0 0 4 0V3M7 11v10M17 3c-2 0-3 3-3 6s1 4 3 4v8',
  space:'M4 20V8l8-5 8 5v12zM9 20v-6h6v6M12 8v2',
  quiz:'M4 5h16v11H8l-4 4zM9.5 9a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .8-1 1.4M12 15h.01',
  clipboard:'M9 4h6v3H9zM7 5H5v16h14V5h-2M8 12l2 2 5-5',
  plus:'M12 5v14M5 12h14',
  history:'M3 12a9 9 0 1 0 3-6.7L3 8M3 3v5h5M12 7v5l3 3',
  gear:'M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19.4 15l1.6 1-2 3.4-1.8-.7a7 7 0 0 1-2 1.2L15 22h-4l-.3-2.1a7 7 0 0 1-2-1.2l-1.8.7-2-3.4L6.6 15a7 7 0 0 1 0-2.3L5 11.6l2-3.4 1.8.7a7 7 0 0 1 2-1.2L11 5.6V2h4l.3 2.1',
  back:'M15 18l-6-6 6-6',
  arrow:'M5 12h14M13 6l6 6-6 6',
  search:'M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14zM21 21l-5-5',
  send:'M4 12l16-8-6 16-2-7z',
  bell:'M6 16V11a6 6 0 1 1 12 0v5l2 2H4zM10 21h4',
  check:'M5 12l5 5 9-10',
  cross:'M6 6l12 12M18 6L6 18',
  alert:'M12 3l10 18H2zM12 10v5M12 18h.01',
  doc:'M6 2h9l5 5v15H6zM14 2v6h6M9 13h6M9 17h6',
  download:'M12 4v12M6 11l6 6 6-6M4 20h16',
  print:'M7 8V3h10v5M6 18H4v-8h16v8h-2M7 14h10v7H7z',
  logout:'M15 4h4v16h-4M10 8l-4 4 4 4M6 12h10',
  info:'M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20zM12 11v6M12 7h.01',
  shield:'M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z',
  chat:'M4 5h16v11H9l-5 4z',
  book:'M4 4h7a2 2 0 0 1 2 2v14a2 2 0 0 0-2-2H4zM20 4h-5a2 2 0 0 0-2 2v14a2 2 0 0 1 2-2h5z',
  user:'M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21a8 8 0 0 1 16 0',
  play:'M7 4l13 8-13 8z',
  copy:'M8 8h12v12H8zM4 16V4h12',
}

export function Icon({name,size=20,className}:{name:string,size?:number,className?:string}){
  return <svg className={'icon '+(className??'')} width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor"
    strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={paths[name] ?? paths.clipboard}/></svg>
}

/** An icon for an agent, picked from words in its name or purpose. */
export function agentIcon(text:string){
  const t = text.toLowerCase()
  if(/enclosed|tank|hold|entry|permit|gas/.test(t)) return 'space'
  if(/lifeboat|rescue|boat/.test(t)) return 'lifeboat'
  if(/fire|extinguish/.test(t)) return 'fire'
  if(/galley|food|hygiene|meal/.test(t)) return 'galley'
  if(/quiz|train|learn/.test(t)) return 'quiz'
  if(/engine|machinery|rounds/.test(t)) return 'engine'
  return 'clipboard'
}

/** A short code for a run, e.g. "ESE-4FB7F8" for an enclosed space entry run. */
export function runCode(agentName:string, runId:string){
  const initials = agentName.split(/[\s(]+/).filter(w=>/^[A-Za-z]/.test(w) && !/^(the|of|and|a|before|each|on)$/i.test(w))
    .slice(0,3).map(w=>w[0].toUpperCase()).join('') || 'RUN'
  return initials + '-' + runId.slice(0,6).toUpperCase()
}

/** Banner art: a ship on the sea, drawn in SVG. */
export function ShipArt(){
  return <svg className="ship-art" viewBox="0 0 320 110" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
    <defs><linearGradient id="sky" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stopColor="#9fd3ff"/><stop offset="1" stopColor="#e6f4ff"/></linearGradient>
      <linearGradient id="sea" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stopColor="#2f86c9"/><stop offset="1" stopColor="#11558f"/></linearGradient></defs>
    <rect width="320" height="110" fill="url(#sky)"/>
    <circle cx="270" cy="26" r="14" fill="#fff6cf" opacity=".9"/>
    <rect y="78" width="320" height="32" fill="url(#sea)"/>
    <path d="M70 78l12 14h170l16-24H200v-8h-12v8h-60v-6H90v6H62z" fill="#1d3557"/>
    <path d="M82 92h170l4-6H78z" fill="#c0392b"/>
    <rect x="206" y="44" width="32" height="20" rx="2" fill="#f4f7fb"/><rect x="210" y="48" width="24" height="5" fill="#5b8bb5"/>
    <rect x="222" y="34" width="5" height="10" fill="#e2e8f0"/>
    {[0,1,2,3,4].map(i=><rect key={i} x={96+i*20} y={56} width={16} height={8} fill={['#e67e22','#2e86c1','#27ae60','#c0392b','#f1c40f'][i]}/>)}
    {[0,1,2,3].map(i=><rect key={i} x={104+i*20} y={48} width={16} height={8} fill={['#2e86c1','#16a085','#e67e22','#8e44ad'][i]}/>)}
    <path d="M0 96c20-4 40 4 60 0s40-4 60 0 40 4 60 0 40-4 60 0 40 4 80 0v14H0z" fill="#0d4a7e" opacity=".55"/>
  </svg>
}
