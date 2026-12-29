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
constexpr u64 kGreetNs=2'000'000;
constexpr int kPatience=8;
constexpr size_t kPackFrom=512;

[[noreturn]] void die(const char* why){perror(why);ERR_print_errors_fp(stderr);_exit(1);}
void check(bool ok,const char* why){if(!ok)die(why);}
u64 now(){timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec*1000000000ull+t.tv_nsec;}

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
struct Tunnel{u64 id=0;std::deque<std::string> mail;size_t at=0,bytes=0;std::string partial;u8 opcode=0;bool packed=false;};
struct Event{std::string plain,packed;size_t size()const{return plain.size()+packed.size();}};
enum class Phase:u8{tls,http,open,dead};
struct Conn{
  int fd;
  Phase phase=Phase::tls;
  bool greeted=false,blocked=false,mayWrite=false,mayTunnel=false,unpacks=false;
  u32 offset=0;
  u64 cursor=0,sent=0;
  Keys outbound{};
  u32 index=0;
  Room* room=nullptr;
  Keys inbound{};
  u64 received=0,since=0,credit=0,creditAt=0;
  std::string raw,plain,rest;
  std::unique_ptr<Secrets> secrets;
  std::unique_ptr<Tunnel> tunnel;
  SSL* ssl=nullptr;
  Digest who{};
};
struct Room{
  std::deque<Event> log;
  u32 id=0;
  u64 base=0,head=0,started=0;
  size_t bytes=0,position=0,unpacking=0;
  bool queued=false,again=false,waiting=false,held=false;
  u64 due=0;
  std::vector<Conn*> members;
};
struct Grant{u32 room;u8 access;};
struct Message{char type=0;u32 room=0;std::string frame;Conn* conn=nullptr;Digest who{};u64 id=0;};

struct Counters{std::atomic<u64> deliveries{0},records{0},bytes{0},events{0},live{0},slow{0},packed{0},handshakes{0},failed{0},open{0},dropped{0};};
Counters total;
void bump(std::atomic<u64>& n,u64 by=1){n.fetch_add(by,std::memory_order_relaxed);}
std::atomic<bool> stopping{false};
u64 liveNs=40'000'000;
int level=4;
SSL_CTX* tls;
bool behindProxy=false;
std::vector<std::unique_ptr<Lane>> lanes;
std::unordered_map<Digest,Grant,DigestHash> grants;
std::atomic<size_t> logged{0};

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
  std::deque<Conn*> greeting;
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
  int listener=-1;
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

  void close(Conn* c){
    if(c->phase==Phase::dead)return;
    if(auto r=c->room){
      auto last=r->members.back();
      r->members[c->index]=last;last->index=c->index;r->members.pop_back();
      r->again=true;r->unpacking-=c->unpacks;
      bump(total.open,-1ull);
    }
    if(c->tunnel){tunnels.erase(c->tunnel->id);upward.put('Q',c->tunnel->id,nullptr,0);}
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
      const auto piece=whole(t.mail.front(),t.at);
      if(!transmit(c,&piece,1))return false;
      t.at+=piece.size;t.bytes-=piece.size;
      if(piece.end){t.mail.pop_front();t.at=0;}
    }
    return true;
  }
  bool busy(Conn* c){return c->tunnel&&c->tunnel->mail.size()&&!c->offset;}
  size_t advance(Room& r,Conn* c){
    if(c->cursor<r.base){bump(total.slow);close(c);return 0;}
    if(busy(c)&&(!post(c)||c->blocked))return 0;
    Slice piece[64];int count=0,finished=0;size_t size=0;
    while(c->cursor+finished<r.head&&count<64&&size<kRecord){
      auto& event=r.log[c->cursor+finished-r.base];
      auto& f=c->unpacks&&event.packed.size()?event.packed:event.plain;
      const auto next=whole(f,count?0:c->offset,kRecord-size);
      if(count&&!next.end&&f.size()<=kRecord)break;
      piece[count++]=next;size+=next.size;
      if(!next.end){
        if(!transmit(c,piece,count))return 0;
        c->offset=(finished?0:c->offset)+next.size;
        c->cursor+=finished;bump(total.deliveries,finished);return size;
      }
      finished++;
    }
    if(!transmit(c,piece,count))return 0;
    c->offset=0;c->cursor+=finished;bump(total.deliveries,finished);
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
  void trim(Room& r){r.bytes-=r.log.front().size();logged-=r.log.front().size();r.log.pop_front();r.base++;}
  void mark(Room& r){if(!r.queued){r.queued=true;r.position=0;r.started=r.head;r.again=r.held=false;dirty.push_back(&r);}}
  void publish(u32 id,u8 opcode,const char* data,size_t n,bool live=false){
    auto& r=rooms[id];
    if(r.members.empty())return;
    Event event;
    if(!live&&n>=kPackFrom&&r.unpacking&&packer.pack(data,n)){
      event.packed=frame(0x40|opcode,packer.buffer.data(),packer.buffer.size());bump(total.packed);
    }
    if(event.packed.empty()||r.unpacking<r.members.size())event.plain=frame(opcode,data,n);
    r.bytes+=event.size();logged+=event.size();r.log.push_back(std::move(event));r.head++;
    while(r.log.size()>1&&(r.log.size()>kLogEvents||r.bytes>(logged<kLogTotal?kLogBurst:kLogBytes)))trim(r);
    if(!live||!liveNs){if(r.members.size())mark(r);}
    else if(!r.queued&&!r.waiting){r.waiting=true;r.due=now()+liveNs;gathering.push_back(&r);}
  }
  int release(){
    while(gathering.size()){
      auto& r=*gathering.front();const u64 t=now();
      if(r.due>t)return (r.due-t+999'999)/1'000'000;
      gathering.pop_front();r.waiting=false;
      if(r.members.size())mark(r);
    }
    return 500;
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
      r.queued=false;
      if((r.again||r.head!=r.started)&&r.members.size())mark(r);
      else if(!r.held)while(r.log.size())trim(r);
    }
  }

  void join(Conn* c,u32 id){
    auto& r=rooms[id];r.id=id;
    c->room=&r;c->index=r.members.size();c->cursor=r.head;c->phase=Phase::open;
    r.members.push_back(c);r.unpacking+=c->unpacks;bump(total.open);
    std::string hello=std::move(c->plain)+char(23);c->plain=std::string();
    const auto piece=whole(hello);
    if(!transmit(c,&piece,1))return;
    if(c->mayTunnel){
      c->tunnel=std::make_unique<Tunnel>();c->tunnel->id=(++nextTunnel)*64+this->id;
      tunnels[c->tunnel->id]=c;
      char opening[36];memcpy(opening,&id,4);memcpy(opening+4,c->who.data(),32);
      if(!upward.put('O',c->tunnel->id,opening,36)){close(c);return;}
    }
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
    if(token.empty()&&!c->plain.compare(0,path.size(),path))token=c->plain.substr(path.size(),c->plain.find(' ',path.size())-path.size());
    SHA256((const u8*)token.data(),token.size(),c->who.data());
    const auto grant=grants.find(c->who);
    if(end+4!=c->plain.size()||key.size()!=24||token.empty()||grant==grants.end()){bump(total.failed);close(c);return false;}
    const auto accept=key+"258EAFA5-E914-47DA-95CA-C5AB0DC85B11";
    c->unpacks=level&&negotiates(field("Sec-WebSocket-Extensions:"));
    u8 hash[20],text[32];
    SHA1((const u8*)accept.data(),accept.size(),hash);EVP_EncodeBlock(text,hash,20);
    c->plain=std::string("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: ")+(char*)text+(c->unpacks?"\r\nSec-WebSocket-Extensions: permessage-deflate; server_no_context_takeover; client_no_context_takeover":"")+"\r\n\r\n";
    c->mayWrite=grant->second.access&1;c->mayTunnel=grant->second.access&2;
    watched.erase(c);
    const u32 room=grant->second.room;
    auto& home=*lanes[room%lanes.size()];
    if(&home==this){join(c,room);return c->phase==Phase::open;}
    all.erase(c);epoll_ctl(poll,EPOLL_CTL_DEL,c->fd,nullptr);
    Message m;m.type='J';m.room=room;m.conn=c;home.post(std::move(m));
    return false;
  }
  void mail(Conn* c,std::string f){
    auto& t=*c->tunnel;
    if(t.bytes+f.size()>kMaxMail){bump(total.slow);close(c);return;}
    t.bytes+=f.size()-1;t.mail.push_back(std::move(f));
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
      if((p[0]&0x30)||(packed&&(!c->unpacks||control||!opcode))||!(p[1]&128)||(!final&&(control||!c->tunnel))||(control&&n>125)){close(c);return;}
      const size_t need=n==126?8:n==127?14:6;
      if(c->plain.size()-at<need)break;
      if(n==126){n=p[2]<<8|p[3];head=4;}
      else if(n==127){n=0;for(int i=2;i<10;i++)n=n<<8|p[i];head=10;}
      if(n>(c->tunnel?kMaxRequest:kMaxInbound)){close(c);return;}
      if(c->plain.size()-at<head+4+n)break;
      const u8* mask=p+head;char* data=(char*)mask+4;
      for(size_t i=0;i<n;i++)data[i]^=mask[i&3];
      at+=head+4+n;
      if(opcode==8){reply(c,8,data,n<125?n:0);close(c);return;}
      if(opcode==9){reply(c,10,data,n);continue;}
      if(opcode==10)continue;
      std::string joined;
      if(c->tunnel){
        auto& t=*c->tunnel;
        if((opcode==0)!=(t.opcode!=0)||opcode>2){close(c);return;}
        if(!final||!opcode){
          if(opcode){t.opcode=opcode;t.packed=packed;}
          if(t.partial.size()+n>kMaxRequest){close(c);return;}
          t.partial.append(data,n);
          if(!final)continue;
          opcode=t.opcode;t.opcode=0;packed=t.packed;joined.swap(t.partial);data=&joined[0];n=joined.size();
        }
        if(packed&&!expand(c,data,n,opcode==1?kMaxRequest:kMaxInbound,joined))return;
        packed=false;
        if(opcode==1){if(!upward.put('T',t.id,data,n)){close(c);return;}continue;}
        if(n>kMaxInbound){close(c);return;}
      }
      if((opcode!=1&&opcode!=2)||!c->mayWrite){close(c);return;}
      if(packed&&!expand(c,data,n,kMaxInbound,joined))return;
      const u64 t=now();
      c->credit=std::min<u64>(60'000'000'000,c->credit+(t-c->creditAt)*60);c->creditAt=t;
      if(c->credit<1'000'000'000){bump(total.dropped);continue;}
      c->credit-=1'000'000'000;bump(total.live);
      if(c->tunnel){const std::string marked=std::string(8,'\0')+std::string(data,n);publish(c->room->id,2,marked.data(),marked.size(),true);}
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
      const int fd=accept4(listener,nullptr,nullptr,SOCK_NONBLOCK|SOCK_CLOEXEC);
      if(fd<0)return;
      auto c=new Conn;c->fd=fd;c->since=c->creditAt=now();c->credit=60'000'000'000;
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
    else if(m.type=='J'){
      all.insert(m.conn);add(m.conn->fd,m.conn,EPOLLIN|EPOLLOUT|EPOLLRDHUP|EPOLLET);join(m.conn,m.room);
    }else if(m.type=='A'||m.type=='K'){
      const auto found=tunnels.find(m.id);
      if(found==tunnels.end())return;
      if(m.type=='K')close(found->second);else mail(found->second,std::move(m.frame));
    }else if(m.type=='X'){
      std::vector<Conn*> found;
      for(auto c:all)if(c->phase==Phase::open&&c->who==m.who)found.push_back(c);
      for(auto c:found)close(c);
    }
  }
  void upstreamReadable(){
    static char buffer[65536];
    const auto n=::read(0,buffer,sizeof buffer);
    if(n<0){if(errno==EAGAIN||errno==EINTR)return;die("upstream");}
    if(n==0){stopping=true;for(auto& l:lanes)if(l.get()!=this){Message m;m.type='S';l->post(std::move(m));}return;}
    upstream.append(buffer,n);
    size_t at=0;
    while(upstream.size()-at>=5){
      u32 size;memcpy(&size,upstream.data()+at,4);
      errno=EPROTO;check(size>=1&&size<=kMaxEvent+16,"upstream frame");
      if(upstream.size()-at<4+size)break;
      const char* p=upstream.data()+at+4;at+=4+size;
      Message m;m.type=*p;
      if(*p=='G'&&size==38){
        Grant g;memcpy(&g.room,p+1,4);g.access=p[5];
        Digest d;memcpy(d.data(),p+6,32);grants[d]=g;
      }else if(*p=='X'&&size==33){
        memcpy(m.who.data(),p+1,32);grants.erase(m.who);
        for(auto& l:lanes)if(l.get()==this)receive(m);else l->post(m);
      }else if((*p=='A'&&size>9)||(*p=='K'&&size==9)){
        memcpy(&m.id,p+1,8);if(*p=='A')m.frame=frame(1,p+9,size-9);
        errno=EPROTO;check(m.id%64<lanes.size(),"tunnel");
        auto& home=*lanes[m.id%64];
        if(&home==this)receive(m);else home.post(std::move(m));
      }else if(*p=='E'&&size>6){
        memcpy(&m.room,p+1,4);m.frame.assign(p+5,size-5);bump(total.events);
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
    for(auto c:watched)if(t-c->since>(c->phase==Phase::open?kStallNs:kSetupNs))expired.push_back(c);
    for(auto c:expired){bump(c->phase==Phase::open?total.slow:total.failed);close(c);}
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
      const int idle=release();
      const int n=epoll_wait(poll,events,dirty.empty()?256:16,dirty.empty()&&greeting.empty()?idle:0);
      if(n<0&&errno!=EINTR)die("epoll");
      for(int i=0;i<n;i++){
        const auto tag=events[i].data.ptr;
        if(tag==&wake){
          u64 skip;if(::read(wake,&skip,8)<0&&errno!=EAGAIN)die("wake read");
          std::vector<Message> batch;{std::lock_guard<std::mutex> hold(lock);batch.swap(inbox);}
          for(auto& m:batch)receive(m);
        }else if(tag==&listener)accept(8);
        else if(tag==&upstream)upstreamReadable();
        else{
          auto c=(Conn*)tag;
          if(c->phase==Phase::dead)continue;
          if(c->phase==Phase::tls){if(!c->greeted){c->greeted=true;greeting.push_back(c);}continue;}
          if(events[i].events&EPOLLOUT&&c->blocked)drain(c);
          if(c->phase!=Phase::dead&&events[i].events&(EPOLLIN|EPOLLRDHUP|EPOLLHUP|EPOLLERR))readable(c);
        }
      }
      greet();
      fan();
      if(graveyard.size()){
        if(greeting.size())greeting.erase(std::remove_if(greeting.begin(),greeting.end(),[](Conn* c){return c->phase==Phase::dead;}),greeting.end());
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
  printf("{\"deliveries\":%lu,\"records\":%lu,\"bytes\":%lu,\"events\":%lu,\"live\":%lu,\"open\":%lu,\"slow\":%lu,\"packed\":%lu,\"handshakes\":%lu,\"failed\":%lu,\"dropped\":%lu,"
    "\"userUs\":%lld,\"sysUs\":%lld,\"rssKiB\":%ld,\"peakKiB\":%ld,\"lanes\":%zu}\n",
    total.deliveries.load(),total.records.load(),total.bytes.load(),total.events.load(),total.live.load(),total.open.load(),total.slow.load(),total.packed.load(),
    total.handshakes.load(),total.failed.load(),total.dropped.load(),us(r.ru_utime),us(r.ru_stime),pages*(sysconf(_SC_PAGESIZE)/1024),r.ru_maxrss,lanes.size());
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
  check(bind(l,(sockaddr*)&a,sizeof a)==0&&getsockname(l,(sockaddr*)&a,&size)==0&&listen(l,1024)==0,"listen");
  if(getenv("LIVE_MS"))liveNs=std::min(1000,std::max(0,atoi(getenv("LIVE_MS"))))*1'000'000ull;
  if(getenv("DEFLATE_LEVEL"))level=std::min(9,std::max(0,atoi(getenv("DEFLATE_LEVEL"))));
  const int count=std::max(1,getenv("LANES")?atoi(getenv("LANES")):1);
  errno=EINVAL;check(count<=64,"lanes");
  for(int i=0;i<count;i++)lanes.push_back(std::make_unique<Lane>(i));
  fcntl(0,F_SETFL,fcntl(0,F_GETFL)|O_NONBLOCK);
  auto& first=*lanes[0];
  first.listener=l;first.add(l,&first.listener,EPOLLIN);first.add(0,&first.upstream,EPOLLIN);
  printf("{\"port\":%d}\n",ntohs(a.sin_port));fflush(stdout);
  std::thread uplink;
  if(getenv("TUNNEL_FD")){upward.fd=atoi(getenv("TUNNEL_FD"));uplink=std::thread([]{upward.run();});}
  std::vector<std::thread> threads;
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
