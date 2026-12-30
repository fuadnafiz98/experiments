#include <openssl/ssl.h>
#include <openssl/err.h>
#include <openssl/evp.h>
#include <openssl/kdf.h>
#include <openssl/sha.h>
#include <sys/epoll.h>
#include <sys/eventfd.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <arpa/inet.h>
#include <fcntl.h>
#include <malloc.h>
#include <signal.h>
#include <unistd.h>
#include <zlib.h>
#include <algorithm>
#include <array>
#include <atomic>
#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <condition_variable>
#include <deque>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <unordered_map>
#include <unordered_set>
#include <vector>

using u8=unsigned char;
using u32=uint32_t;
using u64=uint64_t;
using Digest=std::array<u8,32>;
struct DigestHash{size_t operator()(const Digest& d)const{size_t n;memcpy(&n,d.data(),sizeof n);return n;}};

constexpr size_t kLogEvents=256,kLogBytes=256*1024,kLogBurst=2*1024*1024,kLogTotal=64*1024*1024;
constexpr size_t kRecord=16000;
constexpr size_t kMaxEvent=131072,kMaxInbound=2048,kMaxRequest=90000,kMaxMail=512*1024,kMaxUpward=16*1024*1024;
constexpr u64 kKeyLimit=1ull<<23;
constexpr u64 kStallNs=10'000'000'000,kSetupNs=10'000'000'000;
constexpr int kSlice=64;
constexpr u64 kGreetNs=2'000'000,kAdmitNs=250'000;
constexpr int kPatience=8;
constexpr u64 kTicketNs=1'000'000'000;
constexpr size_t kMaxAsking=1024;
constexpr size_t kPackFrom=512;
constexpr size_t kMaxTicket=16,kCrowdEvents=kLogEvents*3/4,kCrowdBytes=kLogBurst/2;
constexpr u64 kPastNs=60'000'000'000;

[[noreturn]] void die(const char* why){perror(why);ERR_print_errors_fp(stderr);_exit(1);}
void check(bool ok,const char* why){if(!ok)die(why);}
u64 now(){timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec*1000000000ull+t.tv_nsec;}
u64 wall(){timespec t;clock_gettime(CLOCK_REALTIME,&t);return t.tv_sec*1000ull+t.tv_nsec/1000000;}

struct Keys{std::array<u8,16> key;std::array<u8,12> iv;};
void expand(const u8* secret,const char* label,u8* out,size_t n){
  static EVP_KDF* kdf=EVP_KDF_fetch(nullptr,"HKDF",nullptr);
  u8 info[64];size_t at=0;
  const std::string full=std::string("tls13 ")+label;
  info[at++]=n>>8;info[at++]=n;info[at++]=full.size();
  memcpy(info+at,full.data(),full.size());at+=full.size();info[at++]=0;
  int mode=EVP_KDF_HKDF_MODE_EXPAND_ONLY;
  OSSL_PARAM p[]={OSSL_PARAM_construct_int("mode",&mode),
    OSSL_PARAM_construct_utf8_string("digest",(char*)"SHA256",0),
    OSSL_PARAM_construct_octet_string("key",(void*)secret,32),
    OSSL_PARAM_construct_octet_string("info",info,at),OSSL_PARAM_construct_end()};
  auto ctx=EVP_KDF_CTX_new(kdf);
  check(ctx&&EVP_KDF_derive(ctx,out,n,p)==1,"traffic key");
  EVP_KDF_CTX_free(ctx);
}
Keys derive(const u8* secret){Keys k;expand(secret,"key",k.key.data(),16);expand(secret,"iv",k.iv.data(),12);return k;}

struct Secrets{u8 client[32],server[32];int have=0;};
int secretIndex;
void keylog(const SSL* ssl,const char* line){
  auto s=(Secrets*)SSL_get_ex_data(ssl,secretIndex);
  if(!s)return;
  u8* target=!strncmp(line,"CLIENT_TRAFFIC_SECRET_0 ",24)?s->client:
             !strncmp(line,"SERVER_TRAFFIC_SECRET_0 ",24)?s->server:nullptr;
  if(!target)return;
  const char* hex=strrchr(line,' ')+1;
  if(strlen(hex)!=64)return;
  for(int i=0;i<32;i++){unsigned v;sscanf(hex+2*i,"%2x",&v);target[i]=v;}
  s->have++;
}

struct Lane;
struct Room;
struct Slice{const char* data;size_t size;bool end;};
struct Conn;
struct Event{std::string plain,packed;u8 audience=0;u64 author=0;size_t size()const{return plain.size()+packed.size();}};
struct Mail{std::string own;std::shared_ptr<const Event> event;};
struct Tunnel{double tokens=90;u64 id=0,last=0;std::deque<Mail> mail;size_t at=0,bytes=0;std::string partial;u8 opcode=0;bool packed=false;};
size_t keptLimit=256*1024*1024;
std::atomic<size_t> keptBytes{0},tenantLimit{keptLimit};
#include "memory.hpp"
enum class Phase:u8{tls,http,open,dead};
struct Conn{
  int fd;
  Phase phase=Phase::tls;
  bool greeted=false,blocked=false,mayWrite=false,mayTunnel=false,unpacks=false,returns=false,aware=false,saves=false;
  u32 offset=0;
  u64 cursor=0,sent=0,serial=0;
  Keys outbound{};
  u32 index=0;
  Room* room=nullptr;
  Keys inbound{};
  u64 received=0,since=0,credit=0,creditAt=0,after=0,asked=0,expires=0;
  u32 from=0;
  bool setup=false;
  std::string raw,plain,rest;
  std::unique_ptr<Secrets> secrets;
  std::unique_ptr<Tunnel> tunnel;
  std::unique_ptr<Member> member;
  SSL* ssl=nullptr;
  Digest who{};
};
struct Past{u64 seq;std::shared_ptr<const Event> event;};
struct Room{
  std::deque<std::shared_ptr<const Event>> log;
  std::deque<Past> past;
  u64 latest=0;
  u32 id=0;
  u64 base=0,head=0,started=0;
  size_t bytes=0,position=0,unpacking=0,aware=0;
  bool queued=false,again=false,waiting=false,held=false,durable=false,settling=false;
  u64 due=0,settleDue=0;
  size_t fresh=0,freshBytes=0,marked=0,markedBytes=0;
  std::vector<Conn*> members;
  std::unique_ptr<Kept> kept;
};
struct Grant{u32 room;u8 access;u64 expires=0;};
struct Message{char type=0;u32 room=0;std::string frame;Conn* conn=nullptr;Digest who{};u64 id=0;};

struct Counters{std::atomic<u64> deliveries{0},records{0},bytes{0},events{0},live{0},slow{0},resumed{0},missed{0},packed{0},handshakes{0},failed{0},open{0},dropped{0};};
Counters total;
void bump(std::atomic<u64>& n,u64 by=1){n.fetch_add(by,std::memory_order_relaxed);}
std::atomic<bool> stopping{false};
u64 liveNs=40'000'000,confirmNs=1'000'000'000;
int level=4;
size_t pastLimit=16*1024*1024,setupLimit=4096,setupShare=1024;
SSL_CTX* tls;
bool behindProxy=false;
std::vector<std::unique_ptr<Lane>> lanes;
std::unique_ptr<Lane> door;
std::mutex granting;
std::unordered_map<Digest,Grant,DigestHash> grants;
std::atomic<u64> granted{0};
std::atomic<size_t> logged{0};
const char* accessFile=nullptr;
u64 keptNs=3600'000'000'000;
std::atomic<u64> accepted{0};
std::unordered_map<Digest,std::shared_ptr<const Pass>,DigestHash> passes;

struct Upward{
  int fd=-1;
  std::mutex lock;
  std::condition_variable wake;
  std::string waiting;
  bool finished=false;
  bool put(char type,u64 id,const char* data,size_t n){
    std::lock_guard<std::mutex> hold(lock);
    if(fd<0||(type=='T'&&waiting.size()+n>kMaxUpward))return false;
    const u32 size=9+n;
    waiting.append((const char*)&size,4);waiting+=type;waiting.append((const char*)&id,8);waiting.append(data,n);
    wake.notify_one();return true;
  }
  void run(){
    std::string batch;
    for(;;){
      {std::unique_lock<std::mutex> hold(lock);wake.wait(hold,[&]{return finished||waiting.size();});
       if(waiting.empty())return;
       batch.clear();batch.swap(waiting);}
      for(size_t at=0;at<batch.size();){
        const auto n=::write(fd,batch.data()+at,batch.size()-at);
        if(n<0){if(errno==EINTR)continue;return;}
        at+=n;
      }
      if(batch.capacity()>1<<20)std::string().swap(batch);
    }
  }
  void finish(){std::lock_guard<std::mutex> hold(lock);finished=true;wake.notify_one();}
} upward;

bool negotiates(const std::string& offers){
  for(size_t at=0;at<offers.size();){
    const auto end=std::min(offers.find(',',at),offers.size());
    bool fits=true,named=false;u32 seen=0;
    for(size_t from=at;from<=end;){
      const auto stop=std::min({offers.find(';',from),end});
      std::string word;for(size_t i=from;i<stop;i++)if(offers[i]!=' '&&offers[i]!='\t'&&offers[i]!='"')word+=offers[i];
      from=stop+1;
      if(!named){named=true;fits=word=="permessage-deflate";continue;}
      const auto name=word.substr(0,word.find('='));
      const int bit=name=="server_no_context_takeover"?1:name=="client_no_context_takeover"?2:name=="client_max_window_bits"?4:word=="server_max_window_bits=15"?8:0;
      if(!bit||seen&bit)fits=false;
      seen|=bit;
    }
    if(fits)return true;
    at=end+1;
  }
  return false;
}
bool proper(const char* data,size_t n){
  const u8* p=(const u8*)data;
  for(size_t i=0;i<n;){
    const u8 c=p[i++];
    if(c<128)continue;
    const int more=c>=0xc2&&c<0xe0?1:c>=0xe0&&c<0xf0?2:c>=0xf0&&c<0xf5?3:0;
    if(!more||n-i<(size_t)more)return false;
    const u8 low=c==0xe0?0xa0:c==0xf0?0x90:0x80,high=c==0xed?0x9f:c==0xf4?0x8f:0xbf;
    if(p[i]<low||p[i]>high)return false;
    for(int k=1;k<more;k++)if((p[i+k]&0xc0)!=0x80)return false;
    i+=more;
  }
  return true;
}
struct Packer{
  z_stream out{},in{};
  std::string buffer;
  Packer(){check((!level||deflateInit2(&out,level,Z_DEFLATED,-15,8,Z_DEFAULT_STRATEGY)==Z_OK)&&inflateInit2(&in,-15)==Z_OK,"compression");}
  bool pack(const char* data,size_t n){
    deflateReset(&out);buffer.resize(n);
    out.next_in=(Bytef*)data;out.avail_in=n;out.next_out=(Bytef*)&buffer[0];out.avail_out=n;
    if(deflate(&out,Z_SYNC_FLUSH)!=Z_OK||out.avail_in||!out.avail_out)return false;
    buffer.resize(n-out.avail_out-4);
    return buffer.size()<n-n/8;
  }
  bool unpack(const char* data,size_t n,size_t most,std::string& to){
    std::string from(data,n);from.append("\0\0\xff\xff",4);
    if(buffer.size()<=most)buffer.resize(most+1);
    inflateReset(&in);
    in.next_in=(Bytef*)from.data();in.avail_in=from.size();in.next_out=(Bytef*)&buffer[0];in.avail_out=most+1;
    while(in.avail_in){
      const int r=inflate(&in,Z_SYNC_FLUSH);
      if(!in.avail_out)return false;
      if(r==Z_STREAM_END){if(!in.avail_in||inflateReset(&in)!=Z_OK)return false;}
      else if(r!=Z_OK)return false;
    }
    if(!(in.data_type&128)||in.data_type&64)return false;
    to.assign(buffer.data(),most+1-in.avail_out);
    return true;
  }
};
std::string frame(u8 opcode,const char* data,size_t n){
  std::string f;f.reserve(n+11);
  f+=char(0x80|opcode);
  if(n<126)f+=char(n);
  else if(n<65536){f+=char(126);f+=char(n>>8);f+=char(n);}
  else{f+=char(127);for(int i=7;i>=0;i--)f+=char(u64(n)>>(8*i));}
  f.append(data,n);f+=char(23);
  return f;
}

struct Lane{
  int id,poll,wake;
  std::mutex lock;
  std::vector<Message> inbox;
  std::unordered_map<u32,Room> rooms;
  std::deque<Room*> dirty,gathering;
  std::deque<std::pair<Room*,u64>> settling;
  std::deque<std::pair<Room*,u64>> recorded;
  size_t pastBytes=0;
  std::deque<Conn*> greeting;
  std::vector<Conn*> asking;
  std::deque<std::pair<Conn*,u32>> joining;
  u64 answered=0;
  int waited=0;
  std::unordered_map<u64,Conn*> tunnels;
  u64 nextTunnel=0;
  std::unordered_set<Conn*> watched;
  EVP_CIPHER_CTX* sealing=EVP_CIPHER_CTX_new();
  EVP_CIPHER_CTX* opening=EVP_CIPHER_CTX_new();
  std::vector<Conn*> graveyard;
  std::unordered_set<Conn*> all;
  std::array<u8,kRecord+64> out;
  std::array<char,17000> in;
  std::string upstream;
  int listener=-1,signals=-1,spare=-1;
  std::deque<Conn*> setups;
  size_t settingUp=0,sweeps=0;
  std::unordered_map<u32,u32> sources;
  std::unordered_map<Digest,u32,DigestHash> tickets;
  Packer packer;

  explicit Lane(int n):id(n),poll(epoll_create1(0)),wake(eventfd(0,EFD_NONBLOCK)){
    check(poll>=0&&wake>=0,"lane");
    check(sealing&&opening&&EVP_EncryptInit_ex2(sealing,EVP_aes_128_gcm(),nullptr,nullptr,nullptr)==1&&
      EVP_DecryptInit_ex2(opening,EVP_aes_128_gcm(),nullptr,nullptr,nullptr)==1,"cipher");
    add(wake,&wake,EPOLLIN);
  }
  void add(int fd,void* tag,u32 events){
    epoll_event e{};e.events=events;e.data.ptr=tag;
    check(epoll_ctl(poll,EPOLL_CTL_ADD,fd,&e)==0,"epoll add");
  }
  void post(Message m){
    {std::lock_guard<std::mutex> hold(lock);inbox.push_back(std::move(m));}
    u64 one=1;if(write(wake,&one,8)!=8&&errno!=EAGAIN)die("wake");
  }

  void settled(Conn* c){
    if(!c->setup)return;
    c->setup=false;settingUp--;
    const auto found=sources.find(c->from);if(!--found->second)sources.erase(found);
    setups.erase(std::find(setups.begin(),setups.end(),c));
  }
  void close(Conn* c){
    if(c->phase==Phase::dead)return;
    settled(c);
    if(auto r=c->room){
      const auto held=tickets.find(c->who);if(!--held->second)tickets.erase(held);
      auto last=r->members.back();
      r->members[c->index]=last;last->index=c->index;r->members.pop_back();
      r->again=true;r->unpacking-=c->unpacks;r->aware-=c->aware;
      if(r->members.empty())r->fresh=r->freshBytes=r->marked=r->markedBytes=0;
      if(r->kept&&r->members.empty())r->kept->emptyAt=now();
      bump(total.open,-1ull);
    }
    if(c->tunnel&&c->tunnel->id){tunnels.erase(c->tunnel->id);upward.put('Q',c->tunnel->id,nullptr,0);}
    c->phase=Phase::dead;
    epoll_ctl(poll,EPOLL_CTL_DEL,c->fd,nullptr);::close(c->fd);
    if(c->ssl)SSL_free(c->ssl);
    watched.erase(c);all.erase(c);graveyard.push_back(c);
  }

  bool transmit(Conn* c,const Slice* piece,int count){
    if(c->sent>=kKeyLimit){bump(total.dropped);close(c);return false;}
    size_t content=0;
    for(int i=0;i<count;i++)content+=piece[i].size;
    u8* p=out.data();
    size_t size=content;
    if(behindProxy){
      size_t at=0;
      for(int i=0;i<count;i++){memcpy(p+at,piece[i].data,piece[i].size);at+=piece[i].size;}
      c->sent++;
    }else{
      const size_t body=content+17;
      size=body+5;
      p[0]=23;p[1]=3;p[2]=3;p[3]=body>>8;p[4]=body;
      u8 iv[12];memcpy(iv,c->outbound.iv.data(),12);
      for(int i=0;i<8;i++)iv[11-i]^=c->sent>>(8*i);
      c->sent++;
      int n;u8* to=p+5;
      const bool typed=piece[count-1].end;
      static const u8 kind=23;
      bool ok=EVP_EncryptInit_ex2(sealing,nullptr,c->outbound.key.data(),iv,nullptr)==1&&EVP_EncryptUpdate(sealing,nullptr,&n,p,5)==1;
      for(int i=0;ok&&i<count;i++){
        ok=EVP_EncryptUpdate(sealing,to,&n,(const u8*)piece[i].data,piece[i].size+(typed&&i+1==count))==1;to+=n;
      }
      if(ok&&!typed){ok=EVP_EncryptUpdate(sealing,to,&n,&kind,1)==1;to+=n;}
      ok=ok&&EVP_EncryptFinal_ex(sealing,to,&n)==1&&EVP_CIPHER_CTX_ctrl(sealing,EVP_CTRL_AEAD_GET_TAG,16,to)==1;
      if(!ok)die("seal");
    }
    ssize_t wrote=::send(c->fd,p,size,MSG_DONTWAIT|MSG_NOSIGNAL);
    if(wrote<0){
      if(errno!=EAGAIN&&errno!=EWOULDBLOCK){close(c);return false;}
      wrote=0;
    }
    bump(total.records);bump(total.bytes,wrote);
    if((size_t)wrote<size){
      c->rest.assign((char*)p+wrote,size-wrote);
      c->blocked=true;c->since=now();watched.insert(c);
    }
    return true;
  }
  static Slice whole(const std::string& f,size_t from=0,size_t room=kRecord){
    const size_t left=f.size()-1-from;
    return {f.data()+from,std::min(left,room),left<=room};
  }
  bool post(Conn* c){
    auto& t=*c->tunnel;
    while(t.mail.size()&&!c->blocked&&!c->offset){
      Slice piece[64];int count=0;size_t size=0;
      while((size_t)count<t.mail.size()&&count<64&&size<kRecord){
        const auto& m=t.mail[count];
        const auto& f=!m.event?m.own:c->unpacks&&m.event->packed.size()?m.event->packed:m.event->plain;
        const auto next=whole(f,count?0:t.at,kRecord-size);
        if(count&&!next.end&&f.size()<=kRecord)break;
        piece[count++]=next;size+=next.size;
        if(!next.end)break;
      }
      if(!transmit(c,piece,count))return false;
      for(int i=0;i<count;i++){
        if(!t.mail.front().event)t.bytes-=piece[i].size;
        if(piece[i].end){t.mail.pop_front();t.at=0;}else t.at+=piece[i].size;
      }
    }
    return true;
  }
  bool busy(Conn* c){return c->tunnel&&c->tunnel->mail.size()&&!c->offset;}
  size_t advance(Room& r,Conn* c){
    if(c->cursor<r.base){bump(total.slow);close(c);return 0;}
    if(busy(c)&&(!post(c)||c->blocked))return 0;
    Slice piece[64];int count=0,finished=0,skipped=0;size_t size=0;
    while(c->cursor+finished<r.head&&count<64&&size<kRecord){
      auto& event=*r.log[c->cursor+finished-r.base];
      if((event.author==c->serial||(event.audience&&(event.audience==1)!=c->aware))&&(count||!c->offset)){finished++;skipped++;continue;}
      auto& f=c->unpacks&&event.packed.size()?event.packed:event.plain;
      const auto next=whole(f,count?0:c->offset,kRecord-size);
      if(count&&!next.end&&f.size()<=kRecord)break;
      piece[count++]=next;size+=next.size;
      if(!next.end){
        if(!transmit(c,piece,count))return 0;
        c->offset=(finished?0:c->offset)+next.size;
        c->cursor+=finished;bump(total.deliveries,finished-skipped);return size;
      }
      finished++;
    }
    if(count&&!transmit(c,piece,count))return 0;
    c->offset=0;c->cursor+=finished;bump(total.deliveries,finished-skipped);
    if(busy(c)&&!c->blocked)post(c);
    return size;
  }
  void drain(Conn* c){
    if(c->rest.size()){
      auto n=::send(c->fd,c->rest.data(),c->rest.size(),MSG_DONTWAIT|MSG_NOSIGNAL);
      if(n<0){if(errno!=EAGAIN)close(c);return;}
      bump(total.bytes,n);c->rest.erase(0,n);
      if(n)c->since=now();
      if(c->rest.size())return;
      std::string().swap(c->rest);
    }
    c->blocked=false;watched.erase(c);
    if(c->phase!=Phase::open||(busy(c)&&!post(c)))return;
    for(int turn=0;turn<4&&c->phase==Phase::open&&!c->blocked&&c->cursor<c->room->head;turn++)advance(*c->room,c);
    if(c->phase==Phase::open&&!c->blocked&&c->cursor<c->room->head){c->room->again=true;mark(*c->room);}
  }
  void trim(Room& r){r.bytes-=r.log.front()->size();logged-=r.log.front()->size();r.log.pop_front();r.base++;}
  static bool crowded(const Room& r){return r.fresh>=kCrowdEvents||r.freshBytes>=kCrowdBytes;}
  void mark(Room& r){if(!r.queued){r.queued=true;r.position=0;r.marked=r.fresh;r.markedBytes=r.freshBytes;r.started=r.head;r.again=r.held=r.settling=false;dirty.push_back(&r);}}
  void append(Room& r,const std::shared_ptr<const Event>& event){
    r.fresh++;r.freshBytes+=event->size();r.bytes+=event->size();logged+=event->size();r.log.push_back(event);r.head++;
    while(r.log.size()>1&&(r.log.size()>kLogEvents||r.bytes>(logged<kLogTotal?kLogBurst:kLogBytes)))trim(r);
  }
  void confirm(u32 id,const std::string& body,bool fresh){
    auto& r=rooms[id];
    std::string tag=body.substr(0,8),seq=body.substr(8,8);
    publish(id,2,body.data()+8,body.size()-8,false,!r.aware?0:r.aware<r.members.size()?2:3,fresh);
    seq[7]|=0x40;seq+=tag;if(r.aware)publish(id,2,seq.data(),seq.size(),true,1,true,true);
  }
  void publish(u32 id,u8 opcode,const char* data,size_t n,bool live=false,u8 audience=0,bool fresh=true,bool confirmation=false){
    auto& r=rooms[id];
    u64 seq=0;
    if(!live&&opcode==2&&n>=8&&pastLimit)memcpy(&seq,data,8);
    if(!live&&opcode==2)r.durable=true;
    if(!live&&!audience&&opcode==2&&n>=8&&(u8)data[7]>>6)audience=1;
    if(!fresh||audience==1)seq=0;
    if(audience==1&&!r.aware)return;
    if((r.members.empty()||audience==3)&&!seq)return;
    Event event;event.audience=audience;
    if(!live&&n>=kPackFrom&&(r.unpacking||r.members.empty())&&packer.pack(data,n)){
      event.packed=frame(0x40|opcode,packer.buffer.data(),packer.buffer.size());bump(total.packed);
    }
    if(event.packed.empty()||r.unpacking<r.members.size())event.plain=frame(opcode,data,n);
    const auto kept=std::make_shared<const Event>(std::move(event));
    if(seq)record(r,seq,kept);
    if(audience==3||r.members.empty())return;
    append(r,kept);
    if(confirmation&&confirmNs){
      if(r.log.size()>=kLogEvents/2)mark(r);
      else if(!r.queued&&!r.settling){r.settling=true;r.settleDue=now()+confirmNs;settling.push_back({&r,r.settleDue});}
    }
    else if(!live||!liveNs||r.fresh>=kLogEvents/2){if(r.members.size())mark(r);}
    else if(!r.queued&&!r.waiting){r.waiting=true;r.due=now()+liveNs;gathering.push_back(&r);}
  }
  void forget(){
    auto [r,at]=recorded.front();recorded.pop_front();
    pastBytes-=r->past.front().event->size();r->past.pop_front();
  }
  void clear(Room& r){
    if(r.past.empty())return;
    recorded.erase(std::remove_if(recorded.begin(),recorded.end(),[&](const auto& e){return e.first==&r;}),recorded.end());
    for(auto& p:r.past)pastBytes-=p.event->size();
    r.past.clear();
  }
  void record(Room& r,u64 seq,const std::shared_ptr<const Event>& event){
    if(r.latest&&seq!=r.latest+1)clear(r);
    r.latest=seq;r.past.push_back({seq,event});recorded.push_back({&r,now()});pastBytes+=event->size();
    while(pastBytes>pastLimit/lanes.size())forget();
  }
  void resume(Conn* c,Room& r){
    const bool level=r.latest&&c->after==r.latest;
    bool able=level||(r.past.size()&&c->after<r.latest&&c->after+1>=r.past.front().seq);
    const size_t from=able&&!level?c->after+1-r.past.front().seq:r.past.size();
    for(size_t i=from;able&&i<r.past.size();i++)able=r.past[i].event->plain.size()||c->unpacks;
    const auto say=able?"{\"v\":1,\"op\":\"resumed\",\"head\":\""+std::to_string(r.latest)+"\"}":std::string("{\"v\":1,\"op\":\"missed\"}");
    c->tunnel->mail.push_back({frame(1,say.data(),say.size()),nullptr});c->tunnel->bytes+=c->tunnel->mail.back().own.size()-1;
    for(size_t i=from;able&&i<r.past.size();i++)c->tunnel->mail.push_back({std::string(),r.past[i].event});
    bump(able?total.resumed:total.missed);
  }
  int release(){
    int idle=500;
    while(settling.size()){
      auto [r,due]=settling.front();const u64 t=now();
      const bool current=r->settling&&r->settleDue==due;
      if(current&&due>t){idle=std::min<u64>(idle,(due-t+999'999)/1'000'000);break;}
      settling.pop_front();
      if(current){r->settling=false;if(r->members.size())mark(*r);}
    }
    while(gathering.size()){
      auto& r=*gathering.front();const u64 t=now();
      if(r.due>t)return std::min<u64>(idle,(r.due-t+999'999)/1'000'000);
      gathering.pop_front();r.waiting=false;
      if(r.members.size())mark(r);
    }
    return idle;
  }
  void fan(){
    int budget=kSlice;
    while(budget>0&&dirty.size()){
      auto& r=*dirty.front();
      while(budget>0&&r.position<r.members.size()){
        const size_t i=r.position++;
        if(i+3<r.members.size())__builtin_prefetch(r.members[i+3]);
        if(i+1<r.members.size())__builtin_prefetch((char*)r.members[i+1]+64);
        auto c=r.members[i];
        if(c->blocked&&c->cursor<r.base){bump(total.slow);close(c);continue;}
        if(c->cursor>=r.head)continue;
        if(c->blocked){r.held=true;continue;}
        budget-=1+advance(r,c)/2048;
        if(c->phase!=Phase::dead&&c->cursor<r.head){if(c->blocked)r.held=true;else r.again=true;}
      }
      dirty.pop_front();
      if(r.position<r.members.size()){dirty.push_back(&r);continue;}
      r.queued=false;r.fresh-=r.marked;r.freshBytes-=r.markedBytes;r.marked=r.markedBytes=0;
      if((r.again||r.head!=r.started)&&r.members.size())mark(r);
      else if(!r.held)while(r.log.size())trim(r);
    }
  }

  void join(Conn* c,u32 id){
    auto& r=rooms[id];r.id=id;
    auto& same=tickets[c->who];
    if(same>=kMaxTicket){bump(total.failed);close(c);return;}
    same++;
    c->room=&r;c->index=r.members.size();c->cursor=r.head;c->phase=Phase::open;
    if(c->mayTunnel||c->saves)r.durable=true;
    r.members.push_back(c);r.unpacking+=c->unpacks;bump(total.open);
    std::string hello=std::move(c->plain)+char(23);c->plain=std::string();
    const auto piece=whole(hello);
    if(!transmit(c,&piece,1))return;
    if(c->returns||c->mayTunnel)c->tunnel=std::make_unique<Tunnel>();
    if(c->returns){resume(c,r);if(!c->blocked&&!post(c))return;}
    if(c->member)welcome(c);
    else if(c->mayTunnel){
      c->tunnel->id=(++nextTunnel)*64+this->id;
      tunnels[c->tunnel->id]=c;
      char opening[36];memcpy(opening,&id,4);memcpy(opening+4,c->who.data(),32);
      if(!upward.put('O',c->tunnel->id,opening,36)){close(c);return;}
    }
    if(c->phase!=Phase::open)return;
    readable(c);
    if(c->phase==Phase::open&&!c->mayWrite&&!c->mayTunnel){
      std::string().swap(c->raw);std::string().swap(c->plain);
    }
  }
  bool upgrade(Conn* c){
    const auto end=c->plain.find("\r\n\r\n");
    if(end==std::string::npos){if(c->plain.size()>4096){bump(total.failed);close(c);}return false;}
    auto field=[&](const char* name){
      const size_t n=strlen(name);
      for(size_t at=c->plain.find("\r\n");at<end;at=c->plain.find("\r\n",at+2)){
        if(strncasecmp(c->plain.data()+at+2,name,n))continue;
        size_t from=at+2+n;while(c->plain[from]==' ')from++;
        return c->plain.substr(from,c->plain.find("\r\n",from)-from);
      }
      return std::string();
    };
    const auto key=field("Sec-WebSocket-Key:");
    auto token=field("Authorization: Bearer");
    const std::string path="GET /live?t=";
    if(token.empty()&&!c->plain.compare(0,path.size(),path))token=c->plain.substr(path.size(),c->plain.find_first_of(" &",path.size())-path.size());
    const auto line=c->plain.substr(0,c->plain.find("\r\n"));
    const auto mark=line.find("after=");
    if(mark!=std::string::npos&&mark&&(line[mark-1]=='?'||line[mark-1]=='&')){
      const char* digits=line.c_str()+mark+6;char* stop;errno=0;c->after=strtoull(digits,&stop,10);
      if(*digits<'0'||*digits>'9'||errno||(*stop!=' '&&*stop!='&')){bump(total.failed);close(c);return false;}
      c->returns=true;
    }
    SHA256((const u8*)token.data(),token.size(),c->who.data());
    std::lock_guard<std::mutex> hold(granting);
    const auto grant=grants.find(c->who);
    const bool proper=end+4==c->plain.size()&&key.size()==24&&token.size();
    u32 room=0;
    if(accessFile){
      const auto pass=passes.find(c->who);
      const auto to=line.compare(0,4,"GET ")?std::string():line.substr(4,line.find_first_of(" ?",4)-4);
      const auto* rooms=pass==passes.end()?nullptr:&pass->second->rooms;
      const auto chosen=!rooms?std::map<std::string,u32>::const_iterator():to=="/live"&&rooms->size()==1?rooms->begin():to.compare(0,4,"/v1/")?rooms->end():rooms->find(to.substr(4));
      if(!proper||!rooms||chosen==rooms->end()||pass->second->expires<=wall()){bump(total.failed);close(c);return false;}
      c->member=std::make_unique<Member>();c->member->pass=pass->second;c->member->room=chosen->first;room=chosen->second;
    }else{
    if(c->asked)asking.erase(std::remove(asking.begin(),asking.end(),c),asking.end());
    if(proper&&grant==grants.end()&&asking.size()<kMaxAsking&&(!c->asked||now()-c->asked<kTicketNs)){
      if(!c->asked)c->asked=now();
      asking.push_back(c);return false;
    }
    if(!proper||grant==grants.end()||(grant->second.expires&&grant->second.expires<=wall())){bump(total.failed);close(c);return false;}
    room=grant->second.room;
    }
    const auto accept=key+"258EAFA5-E914-47DA-95CA-C5AB0DC85B11";
    c->unpacks=level&&negotiates(field("Sec-WebSocket-Extensions:"));
    u8 hash[20],text[32];
    SHA1((const u8*)accept.data(),accept.size(),hash);EVP_EncodeBlock(text,hash,20);
    c->plain=std::string("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: ")+(char*)text+(c->unpacks?"\r\nSec-WebSocket-Extensions: permessage-deflate; server_no_context_takeover; client_no_context_takeover":"")+"\r\n\r\n";
    c->saves=!c->member&&grant->second.access&4;c->expires=c->member?0:grant->second.expires;
    c->mayWrite=c->member?c->member->pass->write:grant->second.access&1;c->mayTunnel=c->member||grant->second.access&2;
    watched.erase(c);settled(c);
    auto& home=*lanes[room%lanes.size()];
    if(&home==this){join(c,room);return c->phase==Phase::open;}
    all.erase(c);epoll_ctl(poll,EPOLL_CTL_DEL,c->fd,nullptr);
    Message m;m.type='J';m.room=room;m.conn=c;home.post(std::move(m));
    return false;
  }
  void say(Conn* c,const std::string& body){
    const auto text="{\"v\":1,\"room\":\""+c->member->room+"\",\"g\":\""+c->room->kept->generation+"\","+body+"}";
    mail(c,frame(1,text.data(),text.size()));
  }
  void refuse(Conn* c,std::string_view id,const char* why){say(c,"\"op\":\"error\",\"id\":\""+std::string(id)+"\",\"error\":\""+why+"\"");}
  void welcome(Conn* c){
    auto& kept=c->room->kept;
    if(!kept){kept=std::make_unique<Kept>();kept->generation=randomName();kept->used=c->member->pass->used;}
    c->member->last=now();
    const auto& p=*c->member->pass;
    say(c,"\"op\":\"hello\",\"tenant\":\""+p.tenant+"\",\"user\":\""+p.user+"\",\"device\":\""+p.device+"\",\"live\":false");
  }
  void push(Conn* c,const Request& m){
    auto& r=*c->room;auto& kept=*r.kept;const auto& p=*c->member->pass;
    if(!p.write)return refuse(c,m.id,"forbidden");
    std::string body(8,0),data;
    if(!decode(m.data,data)){close(c);return;}
    Digest key;const auto name=p.user+'/'+p.device+'/'+std::string(m.id);
    SHA256((const u8*)name.data(),name.size(),key.data());
    u64 seq=kept.edits.size()+1;
    const auto found=kept.seen.find(key);
    if(found!=kept.seen.end()){
      const auto& f=kept.edits[found->second]->plain;
      if(f.size()<data.size()+1||f.size()-data.size()-1!=(data.size()+8<126?10u:data.size()+8<65536?12u:18u)||f.compare(f.size()-1-data.size(),data.size(),data))return refuse(c,m.id,"conflict");
      seq=found->second+1;
    }else{
      if(crowded(r))return refuse(c,m.id,"overload");
      const size_t cost=data.size()+(r.unpacking&&data.size()>=kPackFrom?data.size():0)+kEditOverhead;
      if(kept.bytes+cost>keptLimit/4||keptBytes+cost>keptLimit||*p.used+cost>tenantLimit||seq>UINT32_MAX)return refuse(c,m.id,"overload");
      memcpy(&body[0],&seq,8);body+=data;
      Event event;event.author=c->serial;
      if(body.size()>=kPackFrom&&r.unpacking&&packer.pack(body.data(),body.size())){
        event.packed=frame(0x42,packer.buffer.data(),packer.buffer.size());bump(total.packed);
      }
      event.plain=frame(2,body.data(),body.size());
      const auto edit=std::make_shared<const Event>(std::move(event));
      kept.seen.emplace(key,kept.edits.size());kept.edits.push_back(edit);
      kept.bytes+=cost;keptBytes+=cost;*p.used+=cost;bump(total.events);
      append(r,edit);mark(r);
    }
    say(c,"\"op\":\"ack\",\"id\":\""+std::string(m.id)+"\",\"seq\":\""+std::to_string(seq)+"\",\"replayed\":"+(found!=kept.seen.end()?"true":"false"));
  }
  void pull(Conn* c,const Request& m){
    auto& s=*c->member;const auto& edits=c->room->kept->edits;u64 after;
    if(!number(m.after,after)){close(c);return;}
    if(after>edits.size())return refuse(c,m.id,"resync");
    const size_t budget=edits.size()-after>=32?kBacklogBytes:kPageBytes;
    std::string deltas;size_t size=0;u64 next=after;
    for(;next<edits.size();next++){
      const auto& f=edits[next]->plain;
      const size_t head=8+((u8)f[1]<126?2:(u8)f[1]==126?4:10),n=f.size()-1-head;
      if(size&&size+n+4>budget)break;
      const size_t at=deltas.size()+(next>after?2:1);
      deltas+=next>after?",\"":"\"";
      deltas.resize(at+(n+2)/3*4+1);
      EVP_EncodeBlock((u8*)&deltas[at],(const u8*)f.data()+head,n);deltas.back()='"';
      size+=n+4;
    }
    s.paging=true;s.page=next;s.pageAt=now();
    say(c,"\"op\":\"page\",\"id\":\""+std::string(m.id)+"\",\"after\":\""+std::to_string(after)+"\",\"next\":\""+std::to_string(next)+"\",\"head\":\""+std::to_string(edits.size())+"\",\"deltas\":["+deltas+"]");
  }
  void serve(Conn* c,const char* data,size_t n){
    auto& s=*c->member;Request m;const u64 t=now();
    s.tokens=std::min(60.0,s.tokens+(t-s.last)*3e-8)-1;s.last=t;
    if(s.tokens<0||s.pass->expires<=wall()||!parse({data,n},m)||m.v!="1"||m.room!=s.room||m.g!=c->room->kept->generation){close(c);return;}
    if(m.op=="early")return;
    if(m.op=="applied"){
      u64 next;if(!s.paging||!number(m.next,next)||next!=s.page){close(c);return;}
      s.paging=false;return;
    }
    if(!valid(m.id)||(m.op!="push"&&m.op!="pull")){close(c);return;}
    if(s.paging)return refuse(c,m.id,"busy");
    if(m.op=="push")push(c,m);else pull(c,m);
  }
  void tidy(){
    const u64 t=now(),clock=wall();std::vector<Conn*> gone;
    for(auto c:all)if(c->member&&(c->member->pass->expires<=clock||(c->member->paging&&t-c->member->pageAt>kPageNs)))gone.push_back(c);
    for(auto c:gone)close(c);
    for(auto& [id,r]:rooms)if(r.kept&&r.members.empty()&&t-r.kept->emptyAt>keptNs){
      while(r.log.size())trim(r);
      keptBytes-=r.kept->bytes;*r.kept->used-=r.kept->bytes;r.kept.reset();
    }
  }
  void reload(){
    decltype(passes) next;
    if(!readAccess(accessFile,next)){fprintf(stderr,"access file refused, keeping the previous one\n");return;}
    std::vector<Digest> gone;
    {
      std::lock_guard<std::mutex> hold(granting);
      for(auto& [who,pass]:passes){const auto found=next.find(who);if(found==next.end()||!(*found->second==*pass))gone.push_back(who);}
      passes.swap(next);
    }
    for(const auto& who:gone)for(auto& l:lanes){Message m;m.type='X';m.who=who;l->post(std::move(m));}
  }
  void halt(){
    stopping=true;
    for(auto& l:lanes)if(l.get()!=this){Message m;m.type='S';l->post(std::move(m));}
    if(door){Message m;m.type='S';door->post(std::move(m));}
  }
  void mail(Conn* c,std::string f){
    auto& t=*c->tunnel;
    if(t.bytes+f.size()>kMaxMail){bump(total.slow);close(c);return;}
    t.bytes+=f.size()-1;t.mail.push_back({std::move(f),nullptr});
    if(!c->blocked&&!c->offset)post(c);
  }
  void reply(Conn* c,u8 opcode,const char* data,size_t n){
    if(c->blocked&&!c->tunnel){close(c);return;}
    auto f=frame(opcode,data,n);
    if(c->tunnel){mail(c,std::move(f));return;}
    if(c->offset){close(c);return;}
    const auto piece=whole(f);transmit(c,&piece,1);
  }
  bool expand(Conn* c,char*& data,size_t& n,size_t most,std::string& joined){
    std::string text;
    if(!packer.unpack(data,n,most,text)){close(c);return false;}
    joined.swap(text);data=&joined[0];n=joined.size();return true;
  }
  void frames(Conn* c){
    size_t at=0;
    while(c->phase==Phase::open&&c->plain.size()-at>=2){
      const u8* p=(const u8*)c->plain.data()+at;
      int opcode=p[0]&15;size_t n=p[1]&127,head=2;
      const bool final=p[0]&128,control=opcode>=8;
      bool packed=p[0]&0x40;
      if((p[0]&0x30)||(packed&&(!c->unpacks||control||!opcode))||!(p[1]&128)||(!final&&(control||!c->mayTunnel))||(control&&n>125)){close(c);return;}
      const size_t need=n==126?8:n==127?14:6;
      if(c->plain.size()-at<need)break;
      if(n==126){n=p[2]<<8|p[3];head=4;}
      else if(n==127){n=0;for(int i=2;i<10;i++)n=n<<8|p[i];head=10;}
      if(n>(c->mayTunnel?kMaxRequest:kMaxInbound)){close(c);return;}
      if(c->plain.size()-at<head+4+n)break;
      const u8* mask=p+head;char* data=(char*)mask+4;
      for(size_t i=0;i<n;i++)data[i]^=mask[i&3];
      at+=head+4+n;
      if(opcode==8){reply(c,8,data,n<125?n:0);close(c);return;}
      if(opcode==9){reply(c,10,data,n);continue;}
      if(opcode==10)continue;
      std::string joined;
      if(c->mayTunnel){
        auto& t=*c->tunnel;
        if((opcode==0)!=(t.opcode!=0)||opcode>2){close(c);return;}
        if(!final||!opcode){
          if(opcode){t.opcode=opcode;t.packed=packed;}
          if(t.partial.size()+n>kMaxRequest){close(c);return;}
          t.partial.append(data,n);
          if(!final)continue;
          opcode=t.opcode;t.opcode=0;packed=t.packed;joined.swap(t.partial);data=&joined[0];n=joined.size();
        }
        const u64 clock=now();
        t.tokens=std::min(90.0,t.tokens+(clock-t.last)*4e-8)-1;t.last=clock;
        if(t.tokens<0){bump(total.dropped);close(c);return;}
        if(packed&&!expand(c,data,n,opcode==1?kMaxRequest:kMaxInbound,joined))return;
        packed=false;
        if(opcode==1&&c->member){serve(c,data,n);continue;}
        if(opcode==1){if(!upward.put('T',t.id,data,n)){close(c);return;}continue;}
        if(n>kMaxInbound){close(c);return;}
      }
      if((opcode!=1&&opcode!=2)||!c->mayWrite){close(c);return;}
      if(packed&&!expand(c,data,n,kMaxInbound,joined))return;
      if(opcode==1&&!::proper(data,n)){close(c);return;}
      const u64 t=now();
      if(crowded(*c->room)){bump(total.dropped);continue;}
      c->credit=std::min<u64>(60'000'000'000,c->credit+(t-c->creditAt)*60);c->creditAt=t;
      if(c->credit<1'000'000'000){bump(total.dropped);continue;}
      c->credit-=1'000'000'000;bump(total.live);
      if(c->mayTunnel||c->room->durable){const std::string marked=std::string(8,'\0')+std::string(data,n);publish(c->room->id,2,marked.data(),marked.size(),true);}
      else publish(c->room->id,opcode,data,n,true);
    }
    if(c->phase!=Phase::dead)c->plain.erase(0,at);
  }
  bool unseal(Conn* c,const u8* p,size_t body){
    u8 iv[12];memcpy(iv,c->inbound.iv.data(),12);
    for(int i=0;i<8;i++)iv[11-i]^=c->received>>(8*i);
    c->received++;
    int n;std::string text(body-16,0);
    if(EVP_DecryptInit_ex2(opening,nullptr,c->inbound.key.data(),iv,nullptr)!=1||EVP_DecryptUpdate(opening,nullptr,&n,p,5)!=1||
       EVP_DecryptUpdate(opening,(u8*)&text[0],&n,p+5,body-16)!=1||
       EVP_CIPHER_CTX_ctrl(opening,EVP_CTRL_AEAD_SET_TAG,16,(void*)(p+5+body-16))!=1||
       EVP_DecryptFinal_ex(opening,(u8*)&text[0]+n,&n)!=1)return false;
    while(text.size()&&!text.back())text.pop_back();
    if(text.empty()||text.back()!=23)return false;
    text.pop_back();c->plain+=text;
    return true;
  }
  void readable(Conn* c){
    if(c->phase==Phase::tls){
      const int r=SSL_accept(c->ssl);
      if(r!=1){
        const int e=SSL_get_error(c->ssl,r);ERR_clear_error();
        if(e!=SSL_ERROR_WANT_READ&&e!=SSL_ERROR_WANT_WRITE){bump(total.failed);close(c);}
        return;
      }
      if(c->secrets->have!=2||SSL_has_pending(c->ssl)||SSL_version(c->ssl)!=TLS1_3_VERSION){bump(total.failed);close(c);return;}
      const auto server=derive(c->secrets->server);c->inbound=derive(c->secrets->client);
      OPENSSL_cleanse(c->secrets.get(),sizeof(Secrets));c->secrets.reset();
      c->outbound=server;
      SSL_set_quiet_shutdown(c->ssl,1);SSL_free(c->ssl);c->ssl=nullptr;
      c->phase=Phase::http;bump(total.handshakes);
    }
    for(;;){
      const auto n=recv(c->fd,in.data(),in.size(),MSG_DONTWAIT);
      if(n==0){close(c);return;}
      if(n<0){if(errno!=EAGAIN&&errno!=EINTR)close(c);return;}
      size_t at=0;
      if(behindProxy)c->plain.append(in.data(),n);
      else c->raw.append(in.data(),n);
      while(c->raw.size()-at>=5){
        const u8* p=(const u8*)c->raw.data()+at;
        const size_t body=p[3]<<8|p[4];
        if(body>16640||body<17||(p[0]!=23&&p[0]!=20)){close(c);return;}
        if(c->raw.size()-at<5+body)break;
        if(!unseal(c,p,body)){close(c);return;}
        at+=5+body;
      }
      c->raw.erase(0,at);if(c->raw.empty())c->raw.shrink_to_fit();
      if(c->phase==Phase::http){
        if(!upgrade(c))return;
      }else frames(c);
      if(c->phase==Phase::dead)return;
      if(c->plain.empty())c->plain.shrink_to_fit();
      if((size_t)n<in.size())return;
    }
  }
  void accept(int most){
    while(most--){
      sockaddr_in peer{};socklen_t size=sizeof peer;
      const int fd=accept4(listener,(sockaddr*)&peer,&size,SOCK_NONBLOCK|SOCK_CLOEXEC);
      if(fd<0){
        if((errno!=EMFILE&&errno!=ENFILE)||spare<0)return;
        ::close(spare);
        const int extra=accept4(listener,nullptr,nullptr,SOCK_CLOEXEC);if(extra>=0)::close(extra);
        spare=open("/dev/null",O_RDONLY|O_CLOEXEC);bump(total.failed);
        if(setups.size())close(setups.front());
        continue;
      }
      const u32 from=behindProxy?0:peer.sin_addr.s_addr;
      const auto held=sources.find(from);
      if(!behindProxy&&held!=sources.end()&&held->second>=setupShare){::close(fd);bump(total.failed);continue;}
      if(settingUp>=setupLimit){bump(total.failed);close(setups.front());}
      auto c=new Conn;c->fd=fd;c->serial=++accepted;c->from=from;c->setup=true;settingUp++;sources[from]++;setups.push_back(c);c->since=c->creditAt=now();c->credit=60'000'000'000;
      if(behindProxy)c->phase=Phase::http;
      else{
        c->secrets=std::make_unique<Secrets>();
        c->ssl=SSL_new(tls);check(c->ssl,"SSL");
        SSL_set_ex_data(c->ssl,secretIndex,c->secrets.get());
        SSL_set_fd(c->ssl,fd);BIO_set_close(SSL_get_rbio(c->ssl),BIO_NOCLOSE);
      }
      all.insert(c);watched.insert(c);
      add(fd,c,EPOLLIN|EPOLLOUT|EPOLLRDHUP|EPOLLET);
    }
  }
  void receive(Message& m){
    if(m.type=='E')publish(m.room,m.frame[0],m.frame.data()+1,m.frame.size()-1);
    else if(m.type=='C'||m.type=='R')confirm(m.room,m.frame,m.type=='C');
    else if(m.type=='U'){auto& r=rooms[m.room];clear(r);r.latest=0;if(m.frame.size())publish(m.room,1,m.frame.data(),m.frame.size());}
    else if(m.type=='J')joining.push_back({m.conn,m.room});
    else if(m.type=='A'||m.type=='K'||m.type=='W'){
      const auto found=tunnels.find(m.id);
      if(found==tunnels.end())return;
      if(m.type=='K')close(found->second);
      else if(m.type=='W'){auto c=found->second;if(!c->aware&&c->room){c->aware=true;c->room->aware++;}}
      else mail(found->second,std::move(m.frame));
    }else if(m.type=='X'){
      std::vector<Conn*> found;
      for(auto c:all)if(c->phase==Phase::open&&c->who==m.who)found.push_back(c);
      for(auto c:found)close(c);
      const auto rest=std::remove_if(joining.begin(),joining.end(),[&](const auto& j){
        if(j.first->who!=m.who)return false;
        ::close(j.first->fd);j.first->phase=Phase::dead;graveyard.push_back(j.first);return true;
      });
      joining.erase(rest,joining.end());
    }
  }
  void upstreamReadable(){
    static char buffer[65536];
    const auto n=::read(0,buffer,sizeof buffer);
    if(n<0){if(errno==EAGAIN||errno==EINTR)return;die("upstream");}
    if(n==0){halt();return;}
    upstream.append(buffer,n);
    size_t at=0;
    while(upstream.size()-at>=5){
      u32 size;memcpy(&size,upstream.data()+at,4);
      errno=EPROTO;check(size>=1&&size<=kMaxEvent+16,"upstream frame");
      if(upstream.size()-at<4+size)break;
      const char* p=upstream.data()+at+4;at+=4+size;
      Message m;m.type=*p;
      if(*p=='G'&&(size==38||size==46)){
        Grant g;memcpy(&g.room,p+1,4);g.access=p[5];if(size==46)memcpy(&g.expires,p+38,8);
        Digest d;memcpy(d.data(),p+6,32);std::lock_guard<std::mutex> hold(granting);grants[d]=g;granted++;
      }else if(*p=='X'&&size==33){
        memcpy(m.who.data(),p+1,32);
        std::lock_guard<std::mutex> hold(granting);grants.erase(m.who);
        for(auto& l:lanes)l->post(m);
      }else if((*p=='A'&&size>9)||((*p=='K'||*p=='W')&&size==9)){
        memcpy(&m.id,p+1,8);if(*p=='A')m.frame=frame(1,p+9,size-9);
        errno=EPROTO;check(m.id%64<lanes.size(),"tunnel");
        auto& home=*lanes[m.id%64];
        if(&home==this)receive(m);else home.post(std::move(m));
      }else if(*p=='E'&&size>6){
        memcpy(&m.room,p+1,4);m.frame.assign(p+5,size-5);bump(total.events);
        auto& home=*lanes[m.room%lanes.size()];
        if(&home==this)receive(m);else home.post(std::move(m));
      }else if(((*p=='S'||*p=='R')&&size>=21)||(*p=='U'&&size>=5)){
        memcpy(&m.room,p+1,4);if(*p=='S')m.type='C';m.frame.assign(p+5,size-5);bump(total.events);
        auto& home=*lanes[m.room%lanes.size()];
        if(&home==this)receive(m);else home.post(std::move(m));
      }else check(false,"upstream type");
    }
    upstream.erase(0,at);
  }
  void sweep(){
    static u64 seen=0;static bool settled=true;
    if(id==0){
      const u64 joined=total.handshakes;
      if(joined!=seen)settled=false;
      else if(!settled){malloc_trim(0);settled=true;}
      seen=joined;
    }
    const u64 t=now();std::vector<Conn*> expired;
    while(recorded.size()&&t-recorded.front().second>kPastNs)forget();
    const u64 clock=wall();
    const bool full=++sweeps%5==0;
    if(full)for(auto c:all)if(c->expires&&c->expires<=clock)expired.push_back(c);
    for(auto c:watched)if(t-c->since>(c->phase==Phase::open?kStallNs:kSetupNs))expired.push_back(c);
    for(auto c:expired){bump(c->phase==Phase::open?total.slow:total.failed);close(c);}
    if(accessFile&&full)tidy();
  }
  void admit(){
    const u64 until=now()+(dirty.empty()?kGreetNs:kAdmitNs);
    while(joining.size()){
      auto [c,room]=joining.front();joining.pop_front();
      all.insert(c);add(c->fd,c,EPOLLIN|EPOLLOUT|EPOLLRDHUP|EPOLLET);join(c,room);
      if(now()>until)return;
    }
  }
  void ask(){
    const u64 version=granted,t=now();std::vector<Conn*> ready;
    if(version==answered&&t-asking.front()->asked<kTicketNs)return;
    answered=version;
    {
      std::lock_guard<std::mutex> hold(granting);
      for(auto c:asking)if(t-c->asked>=kTicketNs||grants.count(c->who))ready.push_back(c);
    }
    for(auto c:ready)if(c->phase==Phase::http)upgrade(c);
  }
  void greet(){
    if(dirty.size()&&++waited<kPatience)return;
    waited=0;
    const u64 until=now()+(dirty.empty()?kGreetNs:0);
    while(greeting.size()){
      auto c=greeting.front();greeting.pop_front();c->greeted=false;
      if(c->phase!=Phase::dead)readable(c);
      if(now()>until)return;
    }
  }
  void run(){
    epoll_event events[256];u64 swept=now();
    while(!stopping){
      int idle=release();
      if(asking.size())idle=idle<0?2:std::min(idle,2);
      const int n=epoll_wait(poll,events,dirty.empty()?256:16,dirty.empty()&&greeting.empty()&&joining.empty()?idle:0);
      if(n<0&&errno!=EINTR)die("epoll");
      for(int i=0;i<n;i++){
        const auto tag=events[i].data.ptr;
        if(tag==&wake){
          u64 skip;if(::read(wake,&skip,8)<0&&errno!=EAGAIN)die("wake read");
          std::vector<Message> batch;{std::lock_guard<std::mutex> hold(lock);batch.swap(inbox);}
          for(auto& m:batch)receive(m);
        }else if(tag==&listener)accept(8);
        else if(tag==&upstream&&accessFile){
          signalfd_siginfo s;
          while(::read(signals,&s,sizeof s)==sizeof s)if(s.ssi_signo==SIGHUP)reload();else halt();
        }else if(tag==&upstream)upstreamReadable();
        else{
          auto c=(Conn*)tag;
          if(c->phase==Phase::dead)continue;
          if(c->phase==Phase::tls){if(!c->greeted){c->greeted=true;greeting.push_back(c);}continue;}
          if(events[i].events&EPOLLOUT&&c->blocked)drain(c);
          if(c->phase!=Phase::dead&&events[i].events&(EPOLLIN|EPOLLRDHUP|EPOLLHUP|EPOLLERR))readable(c);
        }
      }
      greet();
      if(asking.size())ask();
      admit();
      fan();
      if(graveyard.size()){
        if(greeting.size())greeting.erase(std::remove_if(greeting.begin(),greeting.end(),[](Conn* c){return c->phase==Phase::dead;}),greeting.end());
        if(asking.size())asking.erase(std::remove_if(asking.begin(),asking.end(),[](Conn* c){return c->phase==Phase::dead;}),asking.end());
        for(auto c:graveyard)delete c;
        graveyard.clear();
      }
      if(now()-swept>1'000'000'000){sweep();swept=now();}
    }
  }
};

void report(){
  rusage r{};getrusage(RUSAGE_SELF,&r);
  long pages=0,skip;if(auto f=fopen("/proc/self/statm","r")){if(fscanf(f,"%ld %ld",&skip,&pages)!=2)pages=0;fclose(f);}
  auto us=[](timeval t){return t.tv_sec*1000000ll+t.tv_usec;};
  printf("{\"deliveries\":%lu,\"records\":%lu,\"bytes\":%lu,\"events\":%lu,\"live\":%lu,\"open\":%lu,\"slow\":%lu,\"packed\":%lu,\"handshakes\":%lu,\"failed\":%lu,\"dropped\":%lu,\"resumed\":%lu,\"missed\":%lu,"
    "\"userUs\":%lld,\"sysUs\":%lld,\"rssKiB\":%ld,\"peakKiB\":%ld,\"lanes\":%zu}\n",
    total.deliveries.load(),total.records.load(),total.bytes.load(),total.events.load(),total.live.load(),total.open.load(),total.slow.load(),total.packed.load(),
    total.handshakes.load(),total.failed.load(),total.dropped.load(),total.resumed.load(),total.missed.load(),us(r.ru_utime),us(r.ru_stime),pages*(sysconf(_SC_PAGESIZE)/1024),r.ru_maxrss,lanes.size());
  fflush(stdout);
}
int main(int argc,char** argv){
  check(argc>=3,"cert and key required");
  signal(SIGPIPE,SIG_IGN);
  tls=SSL_CTX_new(TLS_server_method());
  secretIndex=SSL_get_ex_new_index(0,nullptr,nullptr,nullptr,nullptr);
  check(tls&&SSL_CTX_set_min_proto_version(tls,TLS1_3_VERSION)==1&&SSL_CTX_set_ciphersuites(tls,"TLS_AES_128_GCM_SHA256")==1,"TLS");
  SSL_CTX_set_num_tickets(tls,0);SSL_CTX_set_session_cache_mode(tls,SSL_SESS_CACHE_OFF);
  SSL_CTX_set_mode(tls,SSL_MODE_RELEASE_BUFFERS);SSL_CTX_set_keylog_callback(tls,keylog);
  check(SSL_CTX_use_certificate_chain_file(tls,argv[1])==1&&SSL_CTX_use_PrivateKey_file(tls,argv[2],SSL_FILETYPE_PEM)==1,"identity");
  const int l=socket(AF_INET,SOCK_STREAM|SOCK_NONBLOCK|SOCK_CLOEXEC,0);
  int on=1,buffer=32768;
  setsockopt(l,SOL_SOCKET,SO_REUSEADDR,&on,sizeof on);
  setsockopt(l,IPPROTO_TCP,TCP_NODELAY,&on,sizeof on);
  setsockopt(l,SOL_SOCKET,SO_SNDBUF,&buffer,sizeof buffer);
  sockaddr_in a{};a.sin_family=AF_INET;a.sin_port=htons(argc>3?atoi(argv[3]):0);
  check(inet_pton(AF_INET,argc>4?argv[4]:"127.0.0.1",&a.sin_addr)==1,"address");
  behindProxy=getenv("BEHIND_PROXY")!=nullptr;
  errno=EPERM;check(!behindProxy||ntohl(a.sin_addr.s_addr)>>24==127,"unencrypted mode is limited to loopback");
  socklen_t size=sizeof a;
  check(bind(l,(sockaddr*)&a,sizeof a)==0&&getsockname(l,(sockaddr*)&a,&size)==0&&listen(l,4096)==0,"listen");
  if(getenv("LIVE_MS"))liveNs=std::min(1000,std::max(0,atoi(getenv("LIVE_MS"))))*1'000'000ull;
  if(getenv("CONFIRM_MS"))confirmNs=std::min(5000,std::max(0,atoi(getenv("CONFIRM_MS"))))*1'000'000ull;
  if(getenv("DEFLATE_LEVEL"))level=std::min(9,std::max(0,atoi(getenv("DEFLATE_LEVEL"))));
  if(getenv("PAST_MIB"))pastLimit=std::min(1024,std::max(0,atoi(getenv("PAST_MIB"))))*size_t(1024*1024);
  if(getenv("NO_SAVE")){
    if(getenv("ROOMS_MIB"))keptLimit=std::min(65536,std::max(1,atoi(getenv("ROOMS_MIB"))))*size_t(1024*1024);
    accessFile=getenv("NO_SAVE");errno=EINVAL;check(readAccess(accessFile,passes),"access file");
    if(getenv("ROOM_IDLE_S"))keptNs=std::max(1,atoi(getenv("ROOM_IDLE_S")))*1'000'000'000ull;
  }
  const int count=std::max(1,getenv("LANES")?atoi(getenv("LANES")):1);
  errno=EINVAL;check(count<=64,"lanes");
  for(int i=0;i<count;i++)lanes.push_back(std::make_unique<Lane>(i));
  auto& first=*lanes[0];
  if(accessFile){
    sigset_t set;sigemptyset(&set);for(const int s:{SIGHUP,SIGTERM,SIGINT})sigaddset(&set,s);
    check(sigprocmask(SIG_BLOCK,&set,nullptr)==0&&(first.signals=signalfd(-1,&set,SFD_NONBLOCK|SFD_CLOEXEC))>=0,"signals");
  }else fcntl(0,F_SETFL,fcntl(0,F_GETFL)|O_NONBLOCK);
  if(!getenv("DOOR")||atoi(getenv("DOOR")))door=std::make_unique<Lane>(count);
  auto& host=door?*door:first;
  rlimit files{};
  if(getrlimit(RLIMIT_NOFILE,&files)==0&&files.rlim_cur<files.rlim_max){files.rlim_cur=files.rlim_max;setrlimit(RLIMIT_NOFILE,&files);}
  check(getrlimit(RLIMIT_NOFILE,&files)==0,"descriptor limit");
  setupLimit=std::min<size_t>(setupLimit,std::max<size_t>(16,files.rlim_cur/4));setupShare=setupLimit/4;
  if(getenv("SETUP_SHARE"))setupShare=std::max(1,atoi(getenv("SETUP_SHARE")));
  host.spare=open("/dev/null",O_RDONLY|O_CLOEXEC);
  host.listener=l;host.add(l,&host.listener,EPOLLIN);first.add(accessFile?first.signals:0,&first.upstream,EPOLLIN);
  printf("{\"port\":%d}\n",ntohs(a.sin_port));fflush(stdout);
  std::thread uplink;
  if(getenv("TUNNEL_FD")&&!accessFile){upward.fd=atoi(getenv("TUNNEL_FD"));uplink=std::thread([]{upward.run();});}
  std::vector<std::thread> threads;
  if(door)threads.emplace_back([]{setpriority(PRIO_PROCESS,gettid(),10);door->run();});
  for(int i=1;i<count;i++)threads.emplace_back([i]{lanes[i]->run();});
  const int period=getenv("STATS")?atoi(getenv("STATS")):0;
  std::thread clock;
  if(period>0)clock=std::thread([period]{while(!stopping){usleep(period*1000);if(!stopping)report();}});
  first.run();
  for(auto& t:threads)t.join();
  if(clock.joinable())clock.join();
  upward.finish();if(uplink.joinable())uplink.join();
  report();
  _exit(0);
}
