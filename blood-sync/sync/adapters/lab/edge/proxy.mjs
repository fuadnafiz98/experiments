import {spawn} from 'node:child_process'
import {createServer,connect} from 'node:net'
import {mkdirSync,readFileSync,writeFileSync} from 'node:fs'
import {once} from 'node:events'
import {setTimeout as sleep} from 'node:timers/promises'

const tools=process.env.TOOLS?process.env.TOOLS+'/tools/usr':'/usr'
const kinds={
  'nginx-pass':({listen,back})=>nginx(`stream{server{listen ${listen} backlog=1024 so_keepalive=on;proxy_pass ${back};proxy_timeout 1h;tcp_nodelay on;proxy_buffer_size 4k;}}`),
  'nginx-stream':({listen,back,dir})=>nginx(`stream{server{listen ${listen} ssl backlog=1024;${identity(dir)}proxy_pass ${back};proxy_timeout 1h;tcp_nodelay on;proxy_buffer_size 4k;}}`),
  'nginx-http':({listen,back,dir})=>nginx(`http{access_log off;${['client_body','proxy','fastcgi','uwsgi','scgi'].map(n=>n+'_temp_path front/'+n+';').join('')}server_tokens off;server{listen ${listen} ssl backlog=1024;${identity(dir)}ssl_buffer_size 4k;
    location /live{proxy_pass http://${back};proxy_http_version 1.1;proxy_set_header Upgrade $http_upgrade;proxy_set_header Connection "upgrade";proxy_read_timeout 1h;proxy_buffer_size 4k;tcp_nodelay on;}}}`),
  'haproxy-tcp':options=>haproxy('tcp',options),
  'haproxy-http':options=>haproxy('http',options)
}
const identity=dir=>`ssl_certificate ${dir}/cert;ssl_certificate_key ${dir}/key;ssl_protocols TLSv1.3;ssl_conf_command Ciphersuites TLS_AES_128_GCM_SHA256;ssl_session_cache off;ssl_session_tickets off;`
const workers=Number(process.env.FRONT_WORKERS??1)
function nginx(body){
  return {text:`load_module ${tools}/lib/nginx/modules/ngx_stream_module.so;daemon off;user root;worker_processes ${workers};worker_rlimit_nofile 60000;error_log stderr warn;pid front/pid;
events{worker_connections 30000;${workers>1?'accept_mutex on;':''}}\n${body}\n`,
    command:dir=>[tools+'/bin/nginx',['-p',dir,'-e','stderr','-c',dir+'/front/config']]}
}
function haproxy(mode,{listen,back,dir}){
  return {text:`global
  maxconn 12000
  nbthread ${workers}
  tune.bufsize 4096
  tune.ssl.cachesize 0
  tune.maxrewrite 512
  no-memory-trimming
defaults
  mode ${mode}
  timeout connect 5s
  timeout client 1h
  timeout server 1h
  timeout tunnel 1h
frontend front
  bind ${listen} ssl crt ${dir}/front/identity.pem ssl-min-ver TLSv1.3 ciphersuites TLS_AES_128_GCM_SHA256 no-tls-tickets backlog 1024
  default_backend relay
backend relay
  server relay ${back}
`,command:dir=>[tools+'/bin/haproxy',['-db','-f',dir+'/front/config']]}
}
async function freePort(host){
  const server=createServer().listen(0,host)
  await once(server,'listening')
  const {port}=server.address()
  server.close();await once(server,'close')
  return port
}
export async function proxy(kind,{dir,host,port}){
  if(!kinds[kind])throw Error('unknown front '+kind+', use '+Object.keys(kinds).join(', '))
  const outer=await freePort(host),{text,command}=kinds[kind]({listen:host+':'+outer,back:'127.0.0.1:'+port,dir})
  mkdirSync(dir+'/front')
  writeFileSync(dir+'/front/config',text)
  writeFileSync(dir+'/front/identity.pem',readFileSync(dir+'/cert','utf8')+readFileSync(dir+'/key','utf8'),{mode:0o600})
  const [file,args]=command(dir)
  const child=spawn(file,args,{stdio:['ignore','inherit','inherit'],env:{...process.env,...process.env.TOOLS&&{LD_LIBRARY_PATH:tools+'/lib'}}})
  for(let i=0;;i++){
    if(child.exitCode!==null||i===100)throw Error(kind+' did not start')
    const socket=connect(outer,host)
    if(await new Promise(done=>socket.once('connect',()=>done(true)).once('error',()=>done(false)))){socket.destroy();break}
    await sleep(50)
  }
  return {port:outer,stop:()=>child.kill()}
}
