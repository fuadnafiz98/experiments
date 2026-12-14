import fs from 'node:fs'

// Match this project's Next CLI rather than another dev server on the host.
export function devServerPid(){
 const root=fs.realpathSync(process.cwd())
 const pid=fs.readdirSync('/proc').find(id=>{
   if(!/^\d+$/.test(id))return false
   try{
     const args=fs.readFileSync('/proc/'+id+'/cmdline','utf8').split('\0')
     return args[1]?.endsWith('/next') && args[2]==='dev' &&
       args[args.indexOf('-p')+1]==='3111' && fs.realpathSync('/proc/'+id+'/cwd')===root
   }catch{return false}
 })
 if(!pid)throw Error('Start npm run dev first in this directory')
 return pid
}
