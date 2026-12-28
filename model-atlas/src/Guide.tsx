import { useEffect, useMemo, useState } from "react";
import { Button } from "@workspace/ui/components/button";
import { Input } from "@workspace/ui/components/input";
import { NativeSelect, NativeSelectOption } from "@workspace/ui/components/native-select";
import type { Inventory, Tensor } from "./safetensors.ts";
import { canReadMatrix, readTile, type Tile } from "./weights.ts";
import { groupTensors, human } from "./ModelInternals.tsx";
import "./guide.css";

type Props = {
  inventory: Inventory;
  reader: Worker | null;
  demos: Map<string,string>;
  source: string;
  explore: (name:string)=>void;
};
const fmt = (n:number) => n.toLocaleString("en");
const size = (t:Tensor) => t.end-t.start;
const palette = ["#146c58","#4065cc","#a36bd5","#d97b27","#b94c67"];
const roles = [
  ["Embeddings","How does text become numbers?","GPT-2 stores a list of 768 numbers for each vocabulary entry. It adds a second list for the position in the text. These two tables give the model a starting representation."],
  ["Attention","Which positions matter?","Each of 12 repeated layers compares a query (what a position needs) with keys (what positions offer). Those comparisons determine how much of each value (the information to share) to mix in."],
  ["Feed-forward layers","Which features matter?","Each block expands 768 numbers to 3,072, applies a nonlinear function called GELU, then mixes them back into 768. This lets a block change features at each position."],
  ["Attention masks","What can a position see?","A fixed triangular table lets each position use itself and earlier positions. This checkpoint stores a copy for each block. These entries are rules, not learned parameters."],
  ["Normalization","Keeping features on scale","GPT-2 centers and rescales features, then applies a learned multiplier and offset to each one. The file stores those multipliers and offsets. The mean and variance depend on the input."],
];
function role(name:string) {
  if(name.startsWith("w")) return 0;
  if(name.endsWith(".attn.bias")) return 3;
  if(name.includes(".attn.")) return 1;
  if(name.includes(".mlp.")) return 2;
  return 4;
}

function explain(name:string) {
  if(name==="wte.weight") return "50,257 rows means one row per vocabulary entry. The 768 columns are learned features. GPT-2 also reuses this table to score possible next entries.";
  if(name==="wpe.weight") return "Row 0 describes the first position, row 1 the second, and so on through position 1,023.";
  if(name.endsWith(".attn.bias")) return "The last two axes index the current and visible positions. A one permits attention and a zero blocks it.";
  if(name.includes("ln_")) return name.endsWith("bias") ? "An offset added to each normalized feature." : "A multiplier for each normalized feature.";
  if(name.endsWith("bias")) return "A list of offsets. After multiplying by the weight matrix, the layer adds one offset per output.";
  if(name.includes(".c_attn.")) return "Each row belongs to one input feature. Columns 0–767 build queries, 768–1,535 build keys, and 1,536–2,303 build values.";
  if(name.includes(".attn.")) return "This matrix mixes the outputs of the attention heads back into 768 features.";
  return name.includes(".c_fc.") ? "Each of the 768 input features contributes to 3,072 intermediate features." : "This matrix combines the 3,072 intermediate features into 768 updates.";
}

let serial=0;
function Numbers({tensor,reader,demo,header}:{tensor:Tensor;reader:Worker|null;demo?:string;header:number}) {
  const [tile,setTile]=useState<Tile>();
  const [error,fail]=useState("");
  const [index,select]=useState(0);
  const [input,setInput]=useState(2);
  useEffect(()=>{
    const id="guide-"+ ++serial;
    let active=true;
    function receive({data}:MessageEvent) {
      if(data.id!==id) return;
      if(data.error) fail(data.error);
      else setTile(data.tile);
    }
    if(reader) {
      reader.addEventListener("message",receive);
      reader.postMessage({id,name:tensor.name,row:0,column:0});
    } else if(demo) {
      const file=new Blob([Uint8Array.from(atob(demo.split(",")[1]),c=>c.charCodeAt(0))]);
      const sample={...tensor,shape:[12,tensor.shape[1]],start:0,end:file.size};
      readTile(file,{headerBytes:0,payloadBytes:file.size,tensors:[sample]},tensor.name,0,0)
        .then(result=>{if(active)setTile({...result,offset:header+tensor.start});})
        .catch(e=>{if(active)fail(String(e));});
    }
    return ()=>{active=false;reader?.removeEventListener("message",receive);};
  },[tensor,reader,demo,header]);
  if(error) return <p role="alert">{error}</p>;
  if(!tile) return <p>Reading stored numbers…</p>;
  const cell=tile.values[index];
  const row=Math.floor(index/tile.columns),col=index%tile.columns;
  const offset=tile.offset+row*tile.stride+col*tile.bytes;
  const count=Math.min(tile.columns,5);
  const signed=(n:number)=>Object.is(n,-0)?"−0":String(n);
  return <div className="guide-numbers">
    {demo && tensor.name==="wte.weight" && <div className="guide-lookup">
      <h3>Try a vocabulary lookup</h3>
      <p>Pick a symbol. GPT-2’s tokenizer gives it an ID. That ID tells the model which row to copy.</p>
      <div className="guide-symbols">{Array.from({length:5},(_,i)=>
        <Button key={i} variant={row===i?"default":"outline"} aria-pressed={i===row}
          onClick={()=>select(i*tile.columns+col)}>{String.fromCharCode(33+i)}</Button>)}
        <strong>→ ID {row} → Row {row} → 768 numbers</strong>
      </div>
      <p>The table below shows the first five numbers in each row. The model learns how to use them together. A single column has no built-in dictionary definition.</p>
    </div>}
    <div>
      <h3>Pick a stored number</h3>
      <p>Top left of the matrix · row and column numbers start at zero. Values here are rounded.</p>
      <div className="guide-grid" style={{gridTemplateColumns:"1.6rem repeat("+count+",minmax(0,1fr))"}}>
        <span/>{Array.from({length:count},(_,i)=><span key={i}>{i}</span>)}
        {Array.from({length:Math.min(tile.rows,5)},(_,i)=>
          <div key={i} className="contents"><span>{i}</span>
            {tile.values.slice(i*tile.columns,i*tile.columns+count).map(({value},j)=>
              <Button key={j} size="sm" variant="ghost" data-sign={value<0?"negative":"positive"}
                data-row={row===i} aria-pressed={index===i*tile.columns+j} aria-label={`Row ${i} column ${j}`}
                onClick={()=>select(i*tile.columns+j)}>{value.toFixed(3)}</Button>)}
          </div>)}
      </div>
    </div>
    <div>
      <h3>Row {row}, column {col}</h3>
      <output>{signed(cell.value)}</output>
      <p>The file stores this {tensor.dtype} number as {tile.bytes} bytes. Each pair of hexadecimal digits below is one byte, in file order.</p>
      <div className="guide-hex">{cell.hex.split(" ").map((v,i)=><code key={i}>{v.toUpperCase()}</code>)}</div>
      <p>Starts at byte <strong>{fmt(offset)}</strong>, counting from zero.</p>
      <details><summary>How do the bytes encode a number?</summary>
        <p>SafeTensors stores the least significant byte first. Reverse the byte order to read the bits from the sign down to the fraction.</p>
        <code>{cell.hex.split(" ").reverse().map(v=>parseInt(v,16).toString(2).padStart(8,"0")).join(" ")}</code>
        <p>The first bit gives the sign. The next {tensor.dtype==="F16"?5:8} bits set the exponent, which controls scale. The last {tensor.dtype==="F32"?23:tensor.dtype==="F16"?10:7} bits store the fraction.</p>
      </details>
      <details><summary>How was that address calculated?</summary>
        <p>Matrix start + complete rows + columns skipped</p>
        <code>{fmt(tile.offset)} + {row} × {fmt(tile.stride)} + {col} × {tile.bytes} = {fmt(offset)}</code>
      </details>
    </div>
    {demo && tensor.name.includes("c_attn") && <div className="guide-experiment">
      <h3>What does this weight do?</h3>
      <p>Try one term in the first block’s query calculation. Input feature {row} is multiplied by this weight. The result is added to query feature {col}, alongside 767 other terms and a bias.</p>
      <div className="guide-multiply">
        <label>Example input<Input type="number" step=".5" value={input} onChange={e=>setInput(Number(e.target.value))}/></label>
        <span>×</span><div>Stored weight<strong>{cell.value.toFixed(6)}</strong></div>
        <span>=</span><div>Contribution<strong>{(input*cell.value).toFixed(6)}</strong></div>
      </div>
      <p>Try zero to remove this contribution, or a negative input to reverse its sign. The calculation uses the full stored value.</p>
    </div>}
  </div>;
}

export default function Guide({inventory,reader,demos,source,explore}:Props) {
  const groups=useMemo(()=>{
    if(reader) return groupTensors(inventory,false).sort((a,b)=>b.bytes-a.bytes);
    return roles.map(([name],i)=>{
      const tensors=inventory.tensors.filter(t=>role(t.name)===i);
      return {name,tensors,bytes:tensors.reduce((n,t)=>n+size(t),0)};
    });
  },[inventory,reader]);
  const [active,setActive]=useState(0);
  const [name,setName]=useState("");
  const group=groups[active];
  const available=(t:Tensor)=>canReadMatrix(t) && (reader!==null || demos.has(t.name));
  const tensor=group.tensors.find(t=>t.name===name) ?? group.tensors.find(available) ?? group.tensors[0];
  const n=tensor.shape.reduce((acc,x)=>acc*x,1);
  const percent=(bytes:number)=>100*bytes/(inventory.payloadBytes||1);
  const total=inventory.payloadBytes+inventory.headerBytes;
  const amount=inventory.tensors.reduce((sum,t)=>sum+t.shape.reduce((p,d)=>p*d,1),0);
  function choose(i:number) {setActive(i);setName("");}
  return <article className="guide">
    <header>
      <div className="guide-kicker">{reader?source:"GPT-2  /  SafeTensors"}</div>
      <h2>What’s inside {reader?"this file":"GPT-2"}?</h2>
      <p>This file holds <strong>{fmt(amount)} numbers</strong> in {fmt(inventory.tensors.length)} named arrays called <strong>tensors</strong>. A tensor can be a list, a table, or a stack of tables. The model’s code tells the computer how to use them.</p>
      <details><summary>Why does the file take up {human(total)}?</summary>
        <p>The first 8 bytes give the length of a {fmt(inventory.headerBytes-8)}-byte directory. It lists each tensor’s name, dimensions, number format and location. The remaining {fmt(inventory.payloadBytes)} bytes hold the numbers.</p>
        {!reader && <p>All {fmt(amount)} entries use 4 bytes each. Of these, {fmt(groups[3].bytes/4)} are fixed mask entries. The other {fmt(amount-groups[3].bytes/4)} are learned parameters. A 30 GB file storing 2-byte values could hold roughly 15 billion numbers before overhead.</p>}
        <code>{fmt(inventory.headerBytes)} + {fmt(inventory.payloadBytes)} = {fmt(total)} bytes</code>
      </details>
    </header>
    <section className="guide-map">
      <h3>Where the space goes</h3>
      <p>{reader?"Grouped by tensor names. Exact layer behavior depends on the model’s code.":"Select a part to see its job and the numbers it stores."}</p>
      <div className="guide-band" aria-hidden="true">{groups.map((g,i)=>
        <i key={g.name} style={{width:percent(g.bytes)+"%",background:palette[i%5],opacity:i===active?1:.64}}/>)}</div>
      <div className="guide-list">{groups.map((g,i)=>
        <Button key={g.name} variant="ghost" aria-pressed={i===active} onClick={()=>choose(i)}>
          <i style={{background:palette[i%5]}}/><span>{g.name}</span><small>{human(g.bytes)}</small>
          <b>{Number(percent(g.bytes).toPrecision(3))}%</b>
        </Button>)}</div>
    </section>
    <section className="guide-focus" style={{borderColor:palette[active%5]}}>
      <div className="guide-job">
        <div className="guide-kicker" style={{color:palette[active%5]}}>{group.name} · {group.tensors.length} tensors</div>
        <h3>{reader?"What’s stored here?":roles[active][1]}</h3>
        <p>{reader?"This group uses "+human(group.bytes)+" of the file. Choose a tensor to see how its dimensions determine its size.":roles[active][2]}</p>
      </div>
      <div className="guide-shape">
        <label>Choose a tensor<NativeSelect aria-label="Choose a tensor" value={tensor.name} onChange={e=>setName(e.target.value)}>
          {group.tensors.map(t=><NativeSelectOption value={t.name} key={t.name}>{t.name}</NativeSelectOption>)}
        </NativeSelect></label>
        <div className="guide-equation">{tensor.shape.map(fmt).join(" × ")||"Scalar"} = {fmt(n)} {n===1?"value":"values"}</div>
        <p>{tensor.dtype} · {n>0?size(tensor)*8/n+" bits per value · ":""}{fmt(size(tensor))} bytes</p>
        {!reader && <p>{explain(tensor.name)}</p>}
      </div>
    </section>
    {available(tensor) ? <Numbers key={tensor.name} tensor={tensor} reader={reader} demo={reader?undefined:demos.get(tensor.name)} header={inventory.headerBytes}/> :
      <p>{reader?"The value grid supports nonempty F32, F16 and BF16 matrices.":"The demo includes this tensor’s directory entry. To inspect stored values, choose Embeddings or Attention and use the first sampled matrix."}</p>}
    <footer>
      {!reader && <Button variant="outline" onClick={()=>{choose(active===1?0:1); document.querySelector(".guide-focus")?.scrollIntoView({block:"start"});}}>
        {active===1?"Try a vocabulary lookup":"Try an attention calculation"}</Button>}
      {available(tensor) && <Button onClick={()=>explore(tensor.name)}>Explore this matrix in 3D</Button>}
    </footer>
  </article>;
}
