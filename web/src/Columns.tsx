import {useRef, useState} from 'react'

const LEFT = {start:256, min:200, max:440}
const RIGHT = {start:360, min:280, max:720}
const CENTRE_MIN = 420        // the working column never gets narrower than this
const COLLAPSE_BELOW = 150    // dragging the left column in past this folds it away

type Saved = {left:number, right:number, collapsed:boolean}

function load():Saved {
  const fresh = {left:LEFT.start, right:RIGHT.start, collapsed:false}
  try { return {...fresh, ...JSON.parse(localStorage.getItem('dolphin-columns') ?? '{}')} } catch { return fresh }
}

/** Widths of the agent page's side columns: drag to resize, double-click to reset, remembered on this computer. */
export function useColumns(){
  const [cols,set] = useState(load)
  const change = (part:Partial<Saved>) => set(now=>{
    const next = {...now, ...part}
    try { localStorage.setItem('dolphin-columns',JSON.stringify(next)) } catch { /* storage blocked: lasts until reload */ }
    return next
  })
  const room = (other:number) => window.innerWidth - other - CENTRE_MIN - 112   // 112 = page padding and gaps
  const fit = (width:number, limit:{min:number,max:number}, other:number) =>
    Math.round(Math.max(limit.min, Math.min(width, limit.max, room(other))))
  const leftNow = cols.collapsed ? 56 : cols.left
  return {
    collapsed: cols.collapsed,
    toggle: () => change({collapsed:!cols.collapsed}),
    style: {'--left':leftNow+'px', '--right':cols.right+'px'} as React.CSSProperties,
    leftHandle: cols.collapsed ? null : <Handle side="left" width={cols.left} limit={LEFT} reset={()=>change({left:LEFT.start})}
      resize={w=>change(w<COLLAPSE_BELOW ? {collapsed:true} : {left:fit(w,LEFT,cols.right)})}/>,
    rightHandle: <Handle side="right" width={cols.right} limit={RIGHT} reset={()=>change({right:RIGHT.start})}
      resize={w=>change({right:fit(w,RIGHT,leftNow)})}/>,
  }
}

function Handle({side,width,limit,resize,reset}:{side:'left'|'right',width:number,limit:{min:number,max:number},
  resize:(w:number)=>void,reset:()=>void}){
  const from = useRef<{x:number,width:number} | null>(null)
  const grow = side==='left' ? 1 : -1   // the right column grows when dragged to the left
  return <div className={'handle '+side} role="separator" aria-orientation="vertical" tabIndex={0}
    aria-label={'Resize the '+side+' column'} aria-valuenow={width} aria-valuemin={limit.min} aria-valuemax={limit.max}
    title="Drag to resize, double-click to reset"
    onPointerDown={e=>{ e.preventDefault(); e.currentTarget.setPointerCapture(e.pointerId); from.current = {x:e.clientX,width} }}
    onPointerMove={e=>{ if(from.current) resize(from.current.width + grow*(e.clientX-from.current.x)) }}
    onPointerUp={()=>{ from.current = null }} onPointerCancel={()=>{ from.current = null }}
    onDoubleClick={reset}
    onKeyDown={e=>{
      const step = e.key==='ArrowRight' ? 16 : e.key==='ArrowLeft' ? -16 : 0
      if(step){ e.preventDefault(); resize(Math.max(limit.min, width + grow*step)) }
    }}/>
}
