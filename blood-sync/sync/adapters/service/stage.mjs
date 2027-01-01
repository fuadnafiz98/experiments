// What a room is showing right now: who is in it, and the latest server values.
// Nothing here is stored. Slow members skip updates and later get the whole picture.
export class Stage{
  constructor({frame,wrap,every=100,now=()=>performance.now(),later=setTimeout,cancel=clearTimeout}){
    Object.assign(this,{frame,wrap,every,now,later,cancel})
    this.users=new Map();this.connections=0;this.watchers=new Set()
    this.values=new Map();this.changed=new Set();this.moved=false
    this.joined=0;this.left=0;this.sent=-Infinity;this.timer=undefined;this.full=null
    this.skipped=0;this.frames=0
  }
  get idle(){return !this.connections&&!this.values.size}
  people(){return {connections:this.connections,users:this.users.size,joined:this.joined,left:this.left}}
  join(user){
    this.users.set(user,(this.users.get(user)??0)+1)
    this.connections++;this.joined++;this.touch()
  }
  leave(user,member){
    this.watchers.delete(member)
    const left=this.users.get(user)-1
    if(left)this.users.set(user,left)
    else this.users.delete(user)
    this.connections--;this.left++;this.touch()
  }
  touch(){this.moved=true;this.full=null;this.schedule()}
  watch(member){
    if(this.watchers.has(member))return
    this.watchers.add(member)
    member.behind=!this.refresh(member)
  }
  refresh(member){
    this.full??=this.wrap(this.frame({op:'stage',all:true,people:this.people(),values:Object.fromEntries(this.values)}))
    return member.write(this.full)
  }
  set(values){
    for(const [key,value] of Object.entries(values)){
      if(value===undefined)this.values.delete(key)
      else this.values.set(key,value)
      this.changed.add(key)
    }
    this.full=null;this.schedule()
  }
  schedule(){
    if(this.timer!==undefined)return
    this.timer=this.later(()=>{this.timer=undefined;this.flush()},Math.max(0,this.every-(this.now()-this.sent)))
  }
  flush(){
    this.sent=this.now()
    if(!this.watchers.size){this.changed.clear();this.moved=false;return}
    const news=this.moved||this.changed.size>0,values={}
    for(const key of this.changed)values[key]=this.values.get(key)??null
    const packet=news&&this.wrap(this.frame({op:'stage',...this.moved&&{people:this.people()},...this.changed.size&&{values}}))
    this.changed.clear();this.moved=false
    for(const member of this.watchers){
      if(member.behind)member.behind=!this.refresh(member)
      else if(!packet)continue
      else if(!member.write(packet))member.behind=true
      if(member.behind)this.skipped++
      else this.frames++
    }
    if([...this.watchers].some(member=>member.behind))this.schedule()
  }
  stop(){this.cancel(this.timer);this.timer=undefined}
}
