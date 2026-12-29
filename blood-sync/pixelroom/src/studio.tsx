import { lazy, Suspense, useState, useEffect, useRef } from 'react'
import { createRoot } from 'react-dom/client'
import { JellyPlay, JellyBoard, JellyCopy, JellyEdit } from 'madeofjelly'
import { Pause, Play, Sparkles, Trophy, Sprout, ArrowUpRight } from 'lucide-react'
import { createReplica } from '../../browser/src/index'
import { useReplica } from '../../browser/src/react'
import type { Person } from './types'
import './studio.css'

const Notes=lazy(()=>import('./notes'))
const params=new URLSearchParams(location.search)
const invite=params.get('room')||'cabin'
const room=/^[-_a-zA-Z0-9]{1,64}$/.test(invite)?invite:'cabin'
const playing=params.get('mode')==='meadow'
const title=playing?'Meadow rush':'Field notes'
document.title=title+' · Pixelroom'

const teams=['Violet','Coral','Sky','Honey','Mint','Rose']
const palette=['#8753ef','#fa7547','#48a9fb','#ffbd27','#20bb84','#f765ac']
export function Flower({team}:{team:number}){
  return <svg viewBox="0 0 16 16" aria-hidden="true" shapeRendering="crispEdges">
    <path fill="#327952" d="M7 7h2v6h1v-2h3v2h-2v2H7v-2H4v-1H3v-2h3v1h1z"/>
    <path fill={palette[team]} stroke="#422c4630" d="M6 1h4v2h3v4h-2v3H8V9H7v1H4V7H2V3h4z"/>
    <path fill="#ffffff85" d="M6 1h4v1H6zM2 3h3v1H2z"/>
    <path fill="#fff5aa" d="M6 4h3v3H6z"/>
  </svg>
}

type Move={cell:number;team:number;name:string}
type Board={cells:Uint8Array;scores:number[];moves:Move[];total:number}
const bonus=(i:number)=>(i*31+7)%17===0
function claim(board:Board,move:Move){
  if(board.cells[move.cell])return board
  const cells=board.cells.slice(),scores=board.scores.slice()
  cells[move.cell]=move.team+1
  scores[move.team]+=bonus(move.cell)?3:1
  return {cells,scores,moves:[move,...board.moves.slice(0,4)],total:board.total+1}
}
export type Control={pause:()=>void;resume:()=>void;status:string;pending:number}
export type Props={me:Person;room:string;control:(x:Control)=>void}

function Meadow({me,room,control}:Props){
  const [replica]=useState(()=>createReplica<Board,Move>({endpoint:'/meadow',room,key:me.id+'-v1',
    initial:{cells:new Uint8Array(500),scores:teams.map(()=>0),moves:[],total:0},reduce:claim}))
  const {value:b,status,pending}=useReplica(replica)
  const [error,warn]=useState('')
  useEffect(()=>{void replica.start();return ()=>replica.stop()},[replica])
  useEffect(()=>control({pause:replica.pause,resume:replica.resume,status,pending}),[status,pending])
  const order=teams.map((_,i)=>i).sort((a,c)=>b.scores[c]-b.scores[a])
  const end=b.total===500
  const winners=order.filter(i=>b.scores[i]===b.scores[order[0]])
  const active=(!end&&['synced','syncing','offline'].includes(status))
  const choose=(cell:number)=>{
    warn('')
    void replica.send({cell,team:me.avatar,name:me.name}).catch(e=>warn(e.message))
  }
  return <main className="game">
    <section>
      <div className="heading"><div><small>TEAM GAME</small><h1>Meadow rush</h1></div>
        <div className="count"><b data-total={b.total}>{b.total}</b> / 500 planted<div><i style={{width:b.total/5+'%'}}/></div></div>
      </div>
      <div className="field">{Array.from(b.cells,(n,i)=>
        <button key={i} aria-label={'Plot '+(i+1)+(n?' · '+teams[n-1]:'')} disabled={!active||!!n}
          className={'plot tint'+((i*37^(i>>3))%5)} style={n?{background:palette[n-1]+'55'}:{}}
          onClick={()=>choose(i)}>{n?<Flower team={n-1}/>:bonus(i)?<Sparkles size={16}/>:i%9===1?'ˇ':''}</button>)}</div>
      <p className="rule">{error||'Plant an empty plot for 1 point. Sparkling plots are worth 3. First to plant keeps the plot.'}</p>
    </section>
    <aside><div className="team" style={{background:palette[me.avatar]+'26'}}><Flower team={me.avatar}/><div>
      <small>{end?'FINAL SCORE':'YOUR TEAM'}</small><h2>{end?winners.map(i=>teams[i]).join(' & ')+(winners.length>1?' tie':' wins!'):teams[me.avatar]}</h2></div></div>
      <div className="panel"><h3><Trophy/> Scoreboard</h3>
      {order.map(i=><div key={i} className="score"><Flower team={i}/>{teams[i]}{i===me.avatar&&<em>You</em>}<b>{b.scores[i]}</b></div>)}</div>
      {end?<a className="primary" href={'?mode=meadow&room='+crypto.randomUUID()}>New match <ArrowUpRight/></a>:
      <div className="panel feed"><h3><Sprout/> Latest plants</h3>
        {!b.total&&<p>Pick a plot to start your garden.</p>}
        {b.moves.map(m=><div key={m.cell}><span style={{color:palette[m.team]}}>●</span> {m.name} <b>+{bonus(m.cell)?3:1}</b></div>)}
      </div>}
    </aside>
  </main>
}

function Studio({me}:{me:Person}){
  const [state,control]=useState<Control>()
  const [copied,copy]=useState('Copy link')
  const timer=useRef(0)
  async function share(){
    try{await navigator.clipboard.writeText(location.href);copy('Copied!')}
    catch{window.prompt('Share this room',location.href)}
    clearTimeout(timer.current)
    timer.current=window.setTimeout(()=>copy('Copy link'),1800)
  }
  const offline=state?.status==='offline'
  const Page=playing?Meadow:Notes
  return <>
    <header><a className="logo" href={'/?room='+room}><svg width="25" height="25" viewBox="0 0 24 24"><path fillRule="evenodd" d="M6 4h3v3h6V4h3v3h3v3h2v9h-5v-3H6v3H1v-9h2V7h3V4Zm1 6v3h3v-3H7Zm7 0v3h3v-3h-3Z"/></svg>Pixelroom</a>
      <nav><a href={'/?room='+room}><JellyBoard size={18}/>Canvas</a>
        <a aria-current={!playing} href={'?mode=notes&room='+room}><JellyEdit size={18}/>Field notes</a>
        <a aria-current={playing} href={'?mode=meadow&room='+room}><JellyPlay size={18}/>Meadow rush</a></nav>
      <div className="actions"><button data-status={state?.status} title={offline?'Resume sync':'Pause sync'}
        onClick={offline?state?.resume:state?.pause}>{offline?<Play/>:<Pause/>}{state?.status||'Joining'}{state?.pending?' · '+state.pending:''}</button>
        <button className="primary" onClick={share}><JellyCopy size={17}/>{copied}</button></div>
    </header>
    <Suspense fallback={<p>Opening {title}…</p>}><Page me={me} room={room} control={control}/></Suspense>
  </>
}
const root=createRoot(document.getElementById('root')!)
fetch('/api/me').then(r=>r.json()).then(me=>root.render(<Studio me={me}/>)).catch(()=>root.render(<p>Unable to join. <a href="">Reconnect</a></p>))
