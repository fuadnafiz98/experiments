import assert from 'node:assert/strict'
import {once} from 'node:events'
import {WebSocket} from 'ws'
import {readFile} from 'node:fs/promises'

const saved = frame => frame.op === 'acks' ? frame.seqs.length : frame.op === 'ack' ? 1 : 0
// Without the offer in its greeting, a server gets one edit at a time.
const greet = (frame, text, batched) => frame.op === 'hello' && !batched ? JSON.stringify({ ...frame, batch: undefined }) : text

export async function checkRecovery(page,base) {
  const source = await readFile(new URL('../browser/dist/index.js', import.meta.url), 'utf8')
  await page.route('**/__test/recovery.js', route => route.fulfill({ contentType: 'text/javascript', body: source }))
  const room = 'offline-collision'
  const response = await fetch(base+'/api/me')
  const writer = new WebSocket(base.replace('http:', 'ws:')+'/socket/'+room, {
    headers: { Cookie: response.headers.get('set-cookie').split(';')[0], Origin: base }
  })
  try {
    const hello = JSON.parse((await once(writer,'message'))[0])
    const ids = await page.evaluate(async room => {
      const {createReplica} = await import('/__test/recovery.js')
      const replica = window.recovery = createReplica({
        endpoint: '/socket', room, key: 'collision', initial: [],
        reduce: (state, action) => [...state, action.pixels[1]]
      })
      await replica.start()
      await new Promise(resolve => {
        const off = replica.subscribe(() => {
          if (replica.getSnapshot().status === 'synced') {off(); resolve()}
        })
      })
      replica.pause()
      return [await replica.send({kind:'draw',pixels:[42,10]}), await replica.send({kind:'draw',pixels:[42,20]})]
    },room)
    // An independent writer commits both IDs first, one with identical bytes.
    for (const [i,id] of ids.entries()) {
      const packet = {id, action:{kind:'draw',pixels:[42,i ? 99 : 10]}}
      writer.send(JSON.stringify({v:1,room,g:hello.g,op:'push',id,data:Buffer.from(JSON.stringify(packet)).toString('base64')}))
      let reply
      do { reply = JSON.parse((await once(writer,'message'))[0]) } while (reply.op === 'event' || reply.op === 'changed')
      assert.equal(reply.op,'ack')
    }
    await page.evaluate(() => window.recovery.resume())
    await page.waitForFunction(() => window.recovery.getSnapshot().status === 'synced')
    assert.deepEqual(await page.evaluate(() => window.recovery.getSnapshot()),
      {status:'synced',pending:0,cursor:'4',value:[10,99,10,20]})
    await page.evaluate(() => window.recovery.stop())
    console.log('Offline collision with two authenticated writers passed, including identical payloads')
  } finally {writer.terminate()}

  let sockets = 0
  const attempts = {pull:[],push:[]}
  await page.routeWebSocket('**/socket/refusal', socket => {
    sockets++
    const upstream = socket.connectToServer()
    socket.onMessage(text => {
      const frame = JSON.parse(text)
      if (frame.op === 'pull' || frame.op === 'push') {
        const log = attempts[frame.op]
        log.push(text)
        if (log.length <= 3) {
          const {v,room,g,id} = frame
          socket.send(JSON.stringify({v,room,g,id,op:'error',error:['overload','busy','unavailable'][log.length-1]}))
          socket.send(JSON.stringify({v,room,g,op:'changed',head:'0'}))
          return
        }
      }
      upstream.send(text)
    })
  })
  await page.evaluate(async () => {
    const {createReplica} = await import('/__test/recovery.js')
    const replica = window.recovery = createReplica({
      endpoint:'/socket',room:'refusal',key:'test',initial:0,reduce:value => value+1
    })
    await replica.start()
  })
  await page.waitForFunction(() => window.recovery.getSnapshot().status === 'synced')
  await page.evaluate(() => window.recovery.send({kind:'draw',pixels:[42,1]}))
  await page.waitForFunction(() => window.recovery.getSnapshot().status === 'synced')
  assert.deepEqual(await page.evaluate(() => window.recovery.getSnapshot()),
    {status:'synced',pending:0,cursor:'1',value:1})
  assert.equal(sockets,1)
  for (const log of Object.values(attempts)) {
    assert.ok(log.length >= 4)
    assert.equal(new Set(log.slice(0,4)).size,1)
  }
  await page.evaluate(() => window.recovery.stop())
  console.log('Six transient refusals, one socket, byte-identical retries, one committed edit passed')

  for (const batched of [false, true]) {
  let receipts = 0, consecutive = 0, longest = 0
  await page.routeWebSocket('**/socket/window' + batched, socket => {
    const upstream = socket.connectToServer()
    upstream.onMessage(text => {
      const frame = JSON.parse(text)
      if (frame.op === 'page') consecutive = 0
      const count = saved(frame)
      if (count) {
        longest = Math.max(longest, consecutive += count)
        const before = receipts
        receipts += count
        if (before < 6 && receipts >= 6) { socket.close(); return }
      }
      socket.send(greet(frame, text, batched))
    })
  })
  await page.evaluate(async batched => {
    const {createReplica} = await import('/__test/recovery.js')
    const replica = window.recovery = createReplica({
      endpoint:'/socket',room:'window' + batched,key:'test',initial:[],reduce:(s,a) => [...s,a.pixels[1]]
    })
    await replica.start()
  }, batched)
  await page.waitForFunction(() => window.recovery.getSnapshot().status === 'synced')
  await page.evaluate(async () => {
    const replica = window.recovery
    replica.pause()
    for (let i=1;i<=18;i++) {
      const pixels = Array.from({length:200}, (_,n) => [n,i]).flat()
      await replica.send({kind:'draw',pixels})
    }
    replica.resume()
  })
  await page.waitForFunction(() => window.recovery.getSnapshot().status === 'synced')
  assert.deepEqual(await page.evaluate(() => window.recovery.getSnapshot()),
    {status:'synced',pending:0,cursor:'18',value:Array.from({length:18},(_,i)=>i+1)})
  assert.ok(longest > 8)
  assert.ok(receipts > 18)
  await page.evaluate(() => window.recovery.stop())
  console.log('Confirmed edits without a page, interrupted batch and multi-page recovery passed' + (batched ? ', in batches' : ''))

  let sinks = 0, gap = false
  consecutive = longest = 0
  await page.routeWebSocket('**/socket/gap' + batched, socket => {
    const upstream = socket.connectToServer(), other = sinks++ === 0
    upstream.onMessage(async text => {
      const frame = JSON.parse(text)
      if (!other && gap) {
        if (frame.op === 'event' || frame.op === 'changed') return
        longest = Math.max(longest, consecutive += saved(frame))
        if (frame.op === 'page') {
          if (!consecutive) await page.evaluate(() => window.other.send({kind:'draw',pixels:[1,0]}).then(() => new Promise(resolve => {
            const check = () => window.other.getSnapshot().pending ? setTimeout(check, 5) : resolve()
            check()
          })))
          consecutive = 0
        }
      }
      socket.send(greet(frame, text, batched))
    })
  })
  await page.evaluate(async batched => {
    const {createReplica} = await import('/__test/recovery.js')
    const open = async key => {
      const replica = createReplica({endpoint:'/socket',room:'gap' + batched,key,initial:[],reduce:(s,a) => [...s,a.pixels[1]]})
      await replica.start()
      await new Promise(resolve => {
        const check = () => replica.getSnapshot().status === 'synced' ? resolve() : setTimeout(check, 5)
        check()
      })
      return replica
    }
    window.other = await open('other')
    const replica = window.recovery = await open('test')
    replica.pause()
    for (let i=1;i<=12;i++) await replica.send({kind:'draw',pixels:[1,i]})
  }, batched)
  gap = true
  await page.evaluate(() => window.recovery.resume())
  await page.waitForFunction(() => window.recovery.getSnapshot().status === 'synced' && window.recovery.getSnapshot().cursor === '13')
  assert.deepEqual(await page.evaluate(() => window.recovery.getSnapshot().value), Array.from({length:13},(_,i)=>i))
  assert.equal(longest,batched ? 12 : 8)
  await page.evaluate(() => { window.recovery.stop(); window.other.stop() })
  console.log('Bounded eight-receipt window behind a missing edit passed' + (batched ? ', in batches' : ''))
  }

  let corrupt=true
  await page.routeWebSocket('**/socket/invalid-sequence', socket => {
    const upstream=socket.connectToServer()
    upstream.onMessage(text=>{
      const frame=JSON.parse(text)
      if(corrupt && frame.op==='ack'){
        corrupt=false
        frame.seq='9223372036854775808'
        socket.send(JSON.stringify(frame))
      }else socket.send(text)
    })
  })
  const restart=()=>page.evaluate(async()=>{
    const {createReplica}=await import('/__test/recovery.js')
    window.recovery?.stop()
    const replica=window.recovery=createReplica({
      endpoint:'/socket',room:'invalid-sequence',key:'test',initial:0,reduce:value=>value+1
    })
    await replica.start()
  })
  await restart()
  await page.waitForFunction(()=>window.recovery.getSnapshot().status==='synced')
  await page.evaluate(()=>window.recovery.send({kind:'draw',pixels:[34,3]}))
  await page.waitForFunction(()=>window.recovery.getSnapshot().status==='error')
  assert.equal(await page.evaluate(()=>window.recovery.getSnapshot().pending),1)
  await restart()
  await page.waitForFunction(()=>window.recovery.getSnapshot().status==='synced')
  assert.deepEqual(await page.evaluate(()=>window.recovery.getSnapshot()),{value:1,cursor:'1',pending:0,status:'synced'})
  await page.evaluate(()=>window.recovery.stop())
  console.log('Out-of-range receipt rejected, durable pending write replayed once')
}
