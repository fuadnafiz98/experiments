#include <openssl/err.h>
#include <openssl/evp.h>
#include <openssl/ssl.h>
#include <arpa/inet.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <signal.h>
#include <sys/epoll.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <unistd.h>
#include <zlib.h>
#include <array>
#include <atomic>
#include <algorithm>
#include <cerrno>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <memory>
#include <random>
#include <sstream>
#include <string>
#include <thread>
#include <vector>
using u64=uint64_t;
using u32=uint32_t;
[[noreturn]] void die(const char* why){perror(why);ERR_print_errors_fp(stderr);_exit(1);}
void check(bool ok,const char* why){if(!ok)die(why);}
u64 now(){timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec*1000000000ull+t.tv_nsec;}
u64 mix(u64 a,u64 b){a^=b+0x9e3779b97f4a7c15ull+(a<<6)+(a>>2);a*=0xff51afd7ed558ccdull;return a^(a>>33);}
u64 digest(const char* p,size_t n){u64 h=n;while(n>=8){u64 v;memcpy(&v,p,8);h=(h^v)*0x9fb21c651e98df25ull;h^=h>>28;p+=8;n-=8;}while(n--)h=mix(h,(unsigned char)*p++);return h;}
double setting(const char* name,double fallback){return getenv(name)?atof(getenv(name)):fallback;}
struct Times{
  std::vector<u32> bucket=std::vector<u32>(200000);u64 count=0;
  void add(u64 ns){bucket[std::min<u64>(ns/100000,bucket.size()-1)]++;count++;}
  void join(const Times& o){for(size_t i=0;i<bucket.size();i++)bucket[i]+=o.bucket[i];count+=o.count;}
  std::string text()const{
    std::string s="{\"n\":"+std::to_string(count)+",\"ms\":[";u64 seen=0;size_t i=0;
    for(double q:{.5,.95,.99,1.}){while(count&&seen<q*count)seen+=bucket[i++];char b[32];snprintf(b,32,"%s%.1f",q==.5?"":",",i/10.);s+=b;}
    return s+"]}";
  }
};
enum Phase{idle,handshake,upgrade,greeting,open};
struct Person{
  int room=0,fd=-1;Phase phase=idle;SSL* tls=nullptr;
  bool pulling=false,packs=false,resumed=false;
  u64 born=0,gone=0,seq=0,chain=0,number=0,head=0;
  std::string in,out,g;
  std::map<u64,u64> ahead;
  std::map<u64,std::string> unsent;
};
struct Room{int first,size;double rate;u64 next,edits;};
std::string base64(const char* p,size_t n){std::string s(4*((n+2)/3)+1,0);s.resize(EVP_EncodeBlock((unsigned char*)&s[0],(const unsigned char*)p,n));return s;}
std::string plain(const char* p,size_t n){
  std::string s(n/4*3+3,0);const int size=EVP_DecodeBlock((unsigned char*)&s[0],(const unsigned char*)p,n);check(size>=0,"base64");
  s.resize(size-(n&&p[n-1]=='=')-(n>1&&p[n-2]=='='));return s;
}
std::string field(const std::string& s,const char* name){
  const std::string key=std::string("\"")+name+"\":\"";const auto at=s.find(key);if(at==std::string::npos)return "";
  const auto from=at+key.size();return s.substr(from,s.find('"',from)-from);
}
int main(int argc,char** argv){
  check(argc==4,"port ca sizes");prctl(PR_SET_PDEATHSIG,SIGTERM);signal(SIGPIPE,SIG_IGN);
  const char* host=getenv("HOST")?getenv("HOST"):"127.0.0.1";
  const int threads=setting("READ_THREADS",4);
  const u64 length=setting("SPAN",30)*1e9;
  const double pace=setting("PACE",1);
  const int storm=setting("STORM",3000),movers=setting("MOVERS",500);
  const bool resume=setting("RESUME",1);
  const size_t opening=setting("OPENING",200)/threads+1;
  std::string text;
  if(getenv("CORPUS")){auto f=fopen(getenv("CORPUS"),"r");check(f,"corpus");char b[65536];size_t n;while((n=fread(b,1,sizeof b,f)))text.append(b,n);fclose(f);check(text.size()>200000,"corpus too small");}
  const double noise=text.empty()?1:setting("NOISE",.2);
  const bool direct=getenv("DIRECT")&&!strcmp(getenv("DIRECT"),"1");
  std::vector<int> shares;std::string part;
  std::stringstream list(getenv("SHARES")?getenv("SHARES"):"100");
  while(std::getline(list,part,','))shares.push_back(atoi(part.c_str()));
  std::vector<Room> rooms;std::vector<Person> people;std::vector<int> moving;
  std::stringstream sizes(argv[3]);
  while(std::getline(sizes,part,',')){
    const int n=atoi(part.c_str());
    rooms.push_back({(int)people.size(),n,pace*(n>=1000?5:n>=100?4:n>=20?3:2),0,0});
    for(int i=0;i<n;i++){people.emplace_back();people.back().room=rooms.size()-1;if(n<=40&&i<2&&(int)moving.size()<movers)moving.push_back(people.size()-1);}
  }
  const int total=people.size();
  std::vector<std::array<char,43>> tokens(total);check(fread(tokens.data(),43,total,stdin)==(size_t)total,"tokens");
  auto ctx=SSL_CTX_new(TLS_client_method());
  check(ctx&&SSL_CTX_set_min_proto_version(ctx,TLS1_3_VERSION)==1&&SSL_CTX_load_verify_locations(ctx,argv[2],nullptr)==1,"client TLS");
  SSL_CTX_set_ciphersuites(ctx,"TLS_AES_128_GCM_SHA256");SSL_CTX_set_verify(ctx,SSL_VERIFY_PEER,nullptr);SSL_CTX_set_mode(ctx,SSL_MODE_RELEASE_BUFFERS);
  sockaddr_in to{};to.sin_family=AF_INET;to.sin_port=htons(atoi(argv[1]));inet_pton(AF_INET,host,&to.sin_addr);
  struct Tally{Times small,large,giant,ack,live,back,rejoin;u64 events=0,bytes=0,edits=0,pages=0,replays=0,drops=0,lives=0,reconnects=0,unpacked=0,resumed=0,missed=0;std::map<std::string,u64> errors;};
  std::vector<Tally> tallies(threads);
  std::atomic<int> ready{0},finished{0};std::atomic<u64> begin{0};
  auto work=[&](int lane){
    std::mt19937_64 random(lane*7919+17);auto& tally=tallies[lane];
    auto chance=[&]{return std::uniform_real_distribution<double>(0,1)(random);};
    const int poll=epoll_create1(0);
    std::vector<int> mine,joining,movers;std::vector<int> local;
    for(size_t r=lane;r<rooms.size();r+=threads){local.push_back(r);for(int i=0;i<rooms[r].size;i++)mine.push_back(rooms[r].first+i);}
    for(int i:moving)if(people[i].room%threads==lane)movers.push_back(i);
    std::shuffle(mine.begin(),mine.end(),random);joining=mine;
    size_t pending=0,opened=0;std::string filler(66000,0);for(auto& c:filler)c=random();
    z_stream squeeze{},swell{};check(deflateInit2(&squeeze,1,Z_DEFLATED,-15,8,Z_DEFAULT_STRATEGY)==Z_OK&&inflateInit2(&swell,-15)==Z_OK,"zlib");
    struct Known{std::string packed,plain;};std::vector<Known> known(64);
    auto expand=[&](const char* data,size_t n)->const std::string&{
      auto& k=known[digest(data,n)%known.size()];
      if(k.packed.size()==n&&!memcmp(k.packed.data(),data,n))return k.plain;
      k.packed.assign(data,n);std::string from(data,n);from.append("\0\0\xff\xff",4);k.plain.resize(140000);
      inflateReset(&swell);swell.next_in=(Bytef*)from.data();swell.avail_in=from.size();swell.next_out=(Bytef*)&k.plain[0];swell.avail_out=k.plain.size();
      check(inflate(&swell,Z_SYNC_FLUSH)==Z_OK&&!swell.avail_in&&swell.avail_out,"compressed edit");
      k.plain.resize(k.plain.size()-swell.avail_out);tally.unpacked++;return k.plain;
    };
    auto flush=[&](Person& p){
      while(p.out.size()){
        const int n=SSL_write(p.tls,p.out.data(),p.out.size());
        if(n<=0)return;
        p.out.erase(0,n);
      }
    };
    auto say=[&](Person& p,int opcode,const char* data,size_t n){
      std::string& f=p.out;std::string small;
      if(p.packs&&opcode<8){
        small.resize(n+64);deflateReset(&squeeze);squeeze.next_in=(Bytef*)data;squeeze.avail_in=n;squeeze.next_out=(Bytef*)&small[0];squeeze.avail_out=small.size();
        check(deflate(&squeeze,Z_SYNC_FLUSH)==Z_OK&&!squeeze.avail_in&&squeeze.avail_out,"compress");
        n=small.size()-squeeze.avail_out-4;data=small.data();opcode|=64;
      }
      f+=char(128|opcode);
      if(n<126)f+=char(128|n);else if(n<65536){f+=char(254);f+=char(n>>8);f+=char(n);}
      else{f+=char(255);for(int i=7;i>=0;i--)f+=char(u64(n)>>(8*i));}
      f.append(4,0);f.append(data,n);flush(p);
    };
    auto request=[&](Person& p,const std::string& body){
      const std::string text="{\"v\":1,\"room\":\"r"+std::to_string(p.room)+"\",\"g\":\""+p.g+"\","+body+"}";say(p,1,text.data(),text.size());
    };
    auto pull=[&](Person& p){p.pulling=true;request(p,"\"op\":\"pull\",\"id\":\"p"+std::to_string(now())+"\",\"after\":\""+std::to_string(p.seq)+"\"");};
    auto start=[&](int i){
      auto& p=people[i];p.phase=handshake;p.born=now();pending++;
      p.fd=socket(AF_INET,SOCK_STREAM|SOCK_NONBLOCK,0);check(p.fd>=0,"socket");
      int on=1;setsockopt(p.fd,IPPROTO_TCP,TCP_NODELAY,&on,sizeof on);
      if(getenv("SHARES")){
        setsockopt(p.fd,IPPROTO_IP,IP_BIND_ADDRESS_NO_PORT,&on,sizeof on);
        int k=(i*61)%100,region=0;while(k>=shares[region])k-=shares[region++];
        sockaddr_in from{};from.sin_family=AF_INET;from.sin_addr.s_addr=htonl((10u<<24)|(9u<<16)|((region+1)<<8)|1);
        check(bind(p.fd,(sockaddr*)&from,sizeof from)==0,"bind");
      }
      check(connect(p.fd,(sockaddr*)&to,sizeof to)==0||errno==EINPROGRESS,"connect");
      p.tls=SSL_new(ctx);SSL_set_fd(p.tls,p.fd);X509_VERIFY_PARAM_set1_ip_asc(SSL_get0_param(p.tls),host);SSL_set_connect_state(p.tls);
      SSL_set_mode(p.tls,SSL_MODE_ENABLE_PARTIAL_WRITE|SSL_MODE_ACCEPT_MOVING_WRITE_BUFFER);
      epoll_event e{};e.events=EPOLLIN|EPOLLOUT|EPOLLET;e.data.u32=i;check(epoll_ctl(poll,EPOLL_CTL_ADD,p.fd,&e)==0,"watch");
    };
    auto drop=[&](int i){
      auto& p=people[i];if(p.phase==open)opened--;else pending--;
      SSL_free(p.tls);close(p.fd);p.tls=nullptr;p.fd=-1;p.phase=idle;p.in.clear();p.out.clear();p.ahead.clear();p.pulling=p.resumed=false;
      if(!p.gone)p.gone=now();
      ERR_clear_error();joining.push_back(i);
    };
    auto take=[&](Person& p,u64 seq,u64 hash){p.seq=seq;p.chain=mix(p.chain,hash);tally.events++;};
    auto verify=[&](Person& p,const char* data,size_t n)->u64{
      check(n>=24,"short edit");u32 room;u64 sum;memcpy(&room,data,4);memcpy(&sum,data+n-8,8);
      const u64 hash=digest(data,n-8);check((int)room==p.room&&sum==hash,"edit damaged or in the wrong room");tally.bytes+=n;return hash;
    };
    auto settle=[&](Person& p){
      while(p.ahead.size()&&p.ahead.begin()->first<=p.seq+1){
        const auto [seq,hash]=*p.ahead.begin();p.ahead.erase(p.ahead.begin());
        if(seq==p.seq+1)take(p,seq,hash);
      }
      if(p.ahead.size()||p.seq<p.head){pull(p);return;}
      if(p.gone){tally.back.add(now()-p.gone);p.gone=0;}
    };
    auto arrive=[&](Person& p,u64 seq,const char* data,size_t n){
      const u64 hash=verify(p,data,n);if(seq<=p.seq)return;
      p.head=std::max(p.head,seq);
      if(p.pulling||seq!=p.seq+1){p.ahead[seq]=hash;if(!p.pulling&&p.phase==open)pull(p);return;}
      take(p,seq,hash);if(p.gone)return;
      u64 sent;memcpy(&sent,data+8,8);
      const u64 took=now()-sent;(n>4096?tally.large:tally.small).add(took);if(rooms[p.room].size>=1000)tally.giant.add(took);
    };
    auto hear=[&](Person& p,int opcode,const char* data,size_t n){
      if(opcode==2){
        u64 seq;memcpy(&seq,data,8);
        if(seq)arrive(p,seq,data+8,n-8);
        else{u64 sent;memcpy(&sent,data+8,8);tally.live.add(now()-sent);tally.lives++;}
        return;
      }
      if(opcode==9){say(p,10,data,n);return;}
      check(opcode==1,"unexpected frame");
      const std::string text(data,n),op=field(text,"op");
      if(op=="resumed"){p.resumed=true;p.head=std::max<u64>(p.head,atoll(field(text,"head").c_str()));tally.resumed++;}
      else if(op=="missed")tally.missed++;
      else if(op=="hello"){
        p.g=field(text,"g");p.phase=open;pending--;opened++;
        for(auto& [number,body]:p.unsent)request(p,body);
        if(p.gone)tally.rejoin.add(now()-p.gone);
        if(p.resumed)settle(p);else if(p.gone||p.number||p.seq)pull(p);
      }else if(op=="ack"){
        const std::string id=field(text,"id");const u64 number=atoll(id.c_str()+1);
        if(p.unsent.erase(number))tally.ack.add(now()-strtoull(id.c_str()+id.rfind('-')+1,nullptr,10));
        p.head=std::max<u64>(p.head,atoll(field(text,"seq").c_str()));
        if(text.find("\"replayed\":true")!=std::string::npos)tally.replays++;
      }else if(op=="page"){
        tally.pages++;
        const u64 next=atoll(field(text,"next").c_str());p.head=std::max<u64>(p.head,atoll(field(text,"head").c_str()));
        u64 seq=atoll(field(text,"after").c_str());size_t at=text.find("\"deltas\":[")+10;
        while(text[at]=='"'){
          const auto end=text.find('"',at+1);const auto body=plain(text.data()+at+1,end-at-1);seq++;
          const u64 hash=verify(p,body.data(),body.size());if(seq==p.seq+1)take(p,seq,hash);
          at=end+1;if(text[at]==',')at++;
        }
        check(seq==next,"page");p.pulling=false;request(p,"\"op\":\"applied\",\"next\":\""+std::to_string(next)+"\"");settle(p);
      }else if(op=="error"){
        tally.errors[field(text,"error")]++;const std::string id=field(text,"id");
        if(id[0]=='p')pull(p);else{const auto it=p.unsent.find(atoll(id.c_str()+1));if(it!=p.unsent.end())request(p,it->second);}
      }else if(op=="event"){const auto body=plain(&text[text.find("\"data\":\"")+8],field(text,"data").size());arrive(p,atoll(field(text,"next").c_str()),body.data(),body.size());}
      else if(op=="changed"){p.head=std::max<u64>(p.head,atoll(field(text,"head").c_str()));if(!p.pulling)settle(p);}
      else check(false,"unknown reply");
    };
    auto step=[&](int i){
      auto& p=people[i];if(p.phase==idle)return;
      if(p.phase==handshake){
        const int r=SSL_do_handshake(p.tls);
        if(r!=1){const int e=SSL_get_error(p.tls,r);if(e==SSL_ERROR_WANT_READ||e==SSL_ERROR_WANT_WRITE||errno==ENOTCONN)return;tally.reconnects++;drop(i);return;}
        p.out="GET "+(direct?"/v1/r"+std::to_string(p.room):p.gone&&resume?"/live?after="+std::to_string(p.seq):std::string("/live"))+" HTTP/1.1\r\nHost: "+host+"\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\n"
          "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\nSec-WebSocket-Extensions: permessage-deflate; client_max_window_bits\r\nAuthorization: Bearer "+std::string(tokens[i].data(),43)+"\r\n\r\n";
        p.phase=upgrade;
      }
      flush(p);
      static thread_local std::vector<char> buffer(65536);
      for(;;){
        const int n=SSL_read(p.tls,buffer.data(),buffer.size());
        if(n<=0){
          if(SSL_get_error(p.tls,n)==SSL_ERROR_WANT_READ)break;
          tally.reconnects++;drop(i);return;
        }
        p.in.append(buffer.data(),n);
        if(p.phase==upgrade){
          const auto end=p.in.find("\r\n\r\n");if(end==std::string::npos)continue;
          check(!p.in.compare(0,13,"HTTP/1.1 101 "),"refused");p.packs=p.in.find("permessage-deflate")<end;p.in.erase(0,end+4);p.phase=greeting;
        }
        size_t at=0;
        while(p.in.size()-at>=2){
          const auto f=(const unsigned char*)p.in.data()+at;size_t size=f[1]&127,head=2;
          if(size==126){if(p.in.size()-at<4)break;size=f[2]<<8|f[3];head=4;}
          else if(size==127){if(p.in.size()-at<10)break;size=0;for(int k=2;k<10;k++)size=size<<8|f[k];head=10;}
          if(p.in.size()-at<head+size)break;
          check(f[0]&128,"fragment");
          if(f[0]&64){const auto& whole=expand(p.in.data()+at+head,size);hear(p,f[0]&15,whole.data(),whole.size());}
          else hear(p,f[0]&15,p.in.data()+at+head,size);
          at+=head+size;
        }
        p.in.erase(0,at);
      }
      if(p.in.empty()&&p.in.capacity()>32768)std::string().swap(p.in);
    };
    auto edit=[&](int r){
      auto& room=rooms[r];const int i=room.first+random()%std::min(room.size,20);auto& p=people[i];
      if(p.phase!=open||p.unsent.size()>=6)return;
      const double k=chance();
      const size_t n=k<.7?64+random()%340:k<.9?1024+random()%3000:k<.98?8192+random()%8192:32768+random()%27000;
      const std::string& source=chance()<noise?filler:text;std::string body=source.substr(random()%(source.size()-n),n);
      const u32 id=r,who=i;const u64 t=now();memcpy(&body[0],&id,4);memcpy(&body[4],&who,4);memcpy(&body[8],&t,8);
      const u64 number=++p.number,sum=digest(body.data(),n-8);memcpy(&body[n-8],&sum,8);
      const std::string text="\"op\":\"push\",\"id\":\"e"+std::to_string(number)+"-"+std::to_string(t)+"\",\"data\":\""+base64(body.data(),n)+"\"";
      request(p,text);p.unsent[number]=text;room.edits++;tally.edits++;
    };
    bool told=false,stormed=false,done=false;u64 cursorAt=0,heard=now(),swept=0;
    epoll_event e[256];
    while(finished<threads){
      while(joining.size()&&pending<opening){start(joining.back());joining.pop_back();}
      if(!told&&opened==mine.size()){told=true;ready++;}
      u64 t=now();const u64 origin=begin;int wait=20;
      if(origin&&t>=origin&&t<origin+length){
        for(int r:local){
          auto& room=rooms[r];
          if(!room.next)room.next=origin+chance()*1e9/room.rate;
          while(room.next<=t){edit(r);room.next+=-std::log(1-chance())*1e9/room.rate;}
        }
        if(t>=cursorAt){cursorAt=t+100000000;for(int i:movers)if(people[i].phase==open){char body[24]{};memcpy(body,&t,8);say(people[i],2,body,24);}}
        if(!stormed&&t>origin+length/3){
          stormed=true;int left=(u64)storm*mine.size()/total;
          for(int i:mine){if(!left)break;if(people[i].phase==open){drop(i);tally.drops++;left--;}}
        }
        wait=2;
      }else if(origin&&!done&&t>=origin+length+500000000){
        bool level=opened==mine.size();
        for(int r:local)for(int k=0;level&&k<rooms[r].size;k++){auto& p=people[rooms[r].first+k];level=p.unsent.empty()&&!p.pulling&&p.seq==rooms[r].edits;}
        if(level){done=true;finished++;}
      }
      if(t-swept>500000000){swept=t;for(int i:mine)if(people[i].phase!=idle&&people[i].phase!=open&&t-people[i].born>5000000000ull){tally.reconnects++;drop(i);}}
      const int n=epoll_wait(poll,e,256,wait);check(n>=0||errno==EINTR,"wait");
      if(n>0||done)heard=now();
      if(now()-heard>20000000000ull){for(int r:local)for(int k=0;k<rooms[r].size;k++){auto& p=people[rooms[r].first+k];if(p.seq!=rooms[r].edits||p.unsent.size()){fprintf(stderr,"room %d person %d has %lu of %lu, %zu unconfirmed\n",r,k,p.seq,rooms[r].edits,p.unsent.size());die("not everyone caught up");}}}
      for(int k=0;k<n;k++)step(e[k].data.u32);
    }
  };
  std::vector<std::thread> pool;for(int i=0;i<threads;i++)pool.emplace_back(work,i);
  while(ready<threads)usleep(10000);
  puts("ready");fflush(stdout);sleep(2);begin=now();
  u64 all=0;Tally sum;
  for(auto& t:pool)t.join();
  puts("done");fflush(stdout);
  for(auto& r:rooms){all+=r.edits;for(int i=0;i<r.size;i++)check(people[r.first+i].chain==people[r.first].chain&&people[r.first+i].seq==r.edits,"history differs");}
  for(auto& t:tallies){
    sum.small.join(t.small);sum.large.join(t.large);sum.giant.join(t.giant);sum.ack.join(t.ack);sum.live.join(t.live);sum.back.join(t.back);sum.rejoin.join(t.rejoin);
    sum.events+=t.events;sum.bytes+=t.bytes;sum.edits+=t.edits;sum.pages+=t.pages;sum.resumed+=t.resumed;sum.missed+=t.missed;sum.replays+=t.replays;sum.drops+=t.drops;sum.lives+=t.lives;sum.reconnects+=t.reconnects;sum.unpacked+=t.unpacked;
    for(auto& [k,v]:t.errors)sum.errors[k]+=v;
  }
  std::string errors;for(auto& [k,v]:sum.errors)errors+=(errors.empty()?"\"":",\"")+k+"\":"+std::to_string(v);
  printf("{\"people\":%d,\"rooms\":%zu,\"edits\":%lu,\"applied\":%lu,\"megabytes\":%lu,\"live\":%lu,\"dropped\":%lu,\"pages\":%lu,\"replayed\":%lu,\"reconnects\":%lu,\"unpacked\":%lu,\"resumed\":%lu,\"missed\":%lu,\"errors\":{%s},"
    "\"small\":%s,\"large\":%s,\"giant\":%s,\"ack\":%s,\"cursor\":%s,\"back\":%s,\"rejoin\":%s}\n",total,rooms.size(),all,sum.events,sum.bytes>>20,sum.lives,sum.drops,sum.pages,sum.replays,sum.reconnects,sum.unpacked,sum.resumed,sum.missed,errors.c_str(),
    sum.small.text().c_str(),sum.large.text().c_str(),sum.giant.text().c_str(),sum.ack.text().c_str(),sum.live.text().c_str(),sum.back.text().c_str(),sum.rejoin.text().c_str());
  fflush(stdout);_exit(0);
}
