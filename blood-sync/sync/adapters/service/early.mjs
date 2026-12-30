const low=(1n<<62n)-1n
export class Tail{
  constructor(cursor=0n){this.cursor=cursor;this.wanted=cursor;this.shown=new Map()}
  get unsaved(){return Array.from(this.shown.values(),entry=>entry.data)}
  get behind(){return this.wanted>this.cursor}
  save(seq,data,apply){
    if(seq>this.wanted)this.wanted=seq
    if(seq!==this.cursor+1n||!data)return
    this.cursor=seq;apply(seq,data)
  }
  expire(now=Date.now(),limit=20000){
    let gone=false
    for(const [tag,{at}] of this.shown)if(now-at>limit)gone=this.shown.delete(tag)
    return gone
  }
  take(frame,apply){
    if(frame.length<8)return
    const head=frame.readBigUInt64LE(),kind=head>>62n,number=head&low
    if(kind===2n)this.shown.set(number,{data:frame.subarray(8),at:Date.now()})
    else if(kind===3n)this.shown.delete(number)
    else if(kind===1n){
      if(frame.length!==16)return
      const tag=frame.readBigUInt64LE(8),data=this.shown.get(tag)?.data
      this.shown.delete(tag);this.save(number,data,apply)
    }else if(number)this.save(number,frame.subarray(8),apply)
  }
  page(after,deltas,head,apply){
    if(head>this.wanted)this.wanted=head
    deltas.forEach((data,i)=>this.save(after+BigInt(i)+1n,data,apply))
  }
  lost(){this.shown.clear();this.wanted=this.cursor}
}
