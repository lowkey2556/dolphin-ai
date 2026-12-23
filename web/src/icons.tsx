// Symbols come from Lucide (lucide.dev, ISC licence). They are bundled into the app, so no network is needed.
import {AlertTriangle, ArrowRight, Bell, BookOpen, Check, ChevronLeft, ClipboardCheck, Cog, Copy, Download, FileText, Flame,
  History, Info, MessageSquareMore, LifeBuoy, LogOut, MessageCircleQuestion, Moon, PanelLeftClose, PanelLeftOpen, MessageSquare, Play, Plus, Printer, Search, Send, ShieldCheck,
  SlidersHorizontal, User, Utensils, Sun, Warehouse, X, type LucideIcon} from 'lucide-react'
import {mdiDolphin} from '@mdi/js'

const icons:Record<string,LucideIcon> = {
  engine:Cog, lifeboat:LifeBuoy, fire:Flame, galley:Utensils, space:Warehouse, quiz:MessageCircleQuestion,
  clipboard:ClipboardCheck, plus:Plus, history:History, gear:SlidersHorizontal, back:ChevronLeft, arrow:ArrowRight,
  search:Search, send:Send, bell:Bell, check:Check, cross:X, alert:AlertTriangle, doc:FileText, download:Download,
  print:Printer, logout:LogOut, info:Info, shield:ShieldCheck, chat:MessageSquare, book:BookOpen, user:User,
  play:Play, copy:Copy, sun:Sun, moon:Moon, fold:PanelLeftClose, open:PanelLeftOpen,
}

export function Icon({name,size=20,className}:{name:string,size?:number,className?:string}){
  const Symbol = icons[name] ?? ClipboardCheck
  return <Symbol className={'icon '+(className??'')} size={size} strokeWidth={1.8} aria-hidden="true"/>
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

/** The Dolphin AI mark: a dolphin (Material Design Icons) with a chat bubble (Lucide), and a ship's bow. */
export function Logo({size=38}:{size?:number}){
  return <span className="logo" aria-hidden="true">
    <span className="logo-dolphin">
      <svg width={size} height={size} viewBox="0 0 24 24"><path fill="currentColor" d={mdiDolphin}/></svg>
      <MessageSquareMore className="logo-bubble" size={Math.round(size*.45)} strokeWidth={2.2}/>
    </span>
    <svg className="logo-bow" width={size*.8} height={size} viewBox="0 0 20 26">
      <rect x="6.5" y="1" width="7" height="3" rx=".6" fill="currentColor"/>
      <path d="M2 5h16l-1 5H3z" fill="currentColor"/>
      <path d="M2 11h7.4v13.5L4 18.5z" fill="#1f6fd1"/>
      <path d="M10.6 11H18l-2 7.5-5.4 6z" fill="#1559ad"/>
    </svg>
  </span>
}
