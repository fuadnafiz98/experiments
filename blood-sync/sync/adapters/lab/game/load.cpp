// load <port> <players> <threads> <ticks>: plays every player, decodes every frame and checks it.
#include <arpa/inet.h>
#include <netinet/tcp.h>
#include <sys/epoll.h>
#include <unistd.h>
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <thread>
#include <vector>
using u8=uint8_t;using u16=uint16_t;using u32=uint32_t;using u64=uint64_t;
static u64 now(){return std::chrono::duration_cast<std::chrono::nanoseconds>(std::chrono::steady_clock::now().time_since_epoch()).count();}
static u64 mix(u64 z){z+=0x9e3779b97f4a7c15;z=(z^(z>>30))*0xbf58476d1ce4e5b9;z=(z^(z>>27))*0x94d049bb133111eb;return z^(z>>31);}
struct Seen{u16 x,y;u8 aim,state;};
struct Player{int fd,id;std::vector<u8> in;std::map<u32,Seen> sees;u32 tick=0;u64 last=0;};
struct Result{u64 frames=0,bytes=0,bad=0,sight=0;std::vector<u32> gaps;};
static std::atomic<int> ended{0};
// Applies one frame. False when it makes no sense: an unknown player changes, a known one enters, or bytes are left over.
static bool apply(Player&p,const u8*b,const u8*e){
  u32 tick;memcpy(&tick,b,4);b+=4;if(tick!=p.tick+1)return false;p.tick=tick;
  auto varint=[&](u32&v){v=0;for(int s=0;s<35;s+=7){if(b>=e)return false;u8 c=*b++;v|=u32(c&127)<<s;if(c<128)return true;}return false;};
  u32 id=0;
  while(b<e){
    u32 v;if(!varint(v))return false;id+=v>>2;auto it=p.sees.find(id);
    if((v&3)==2){if(it==p.sees.end())return false;p.sees.erase(it);}
    else if((v&3)==1){if(it!=p.sees.end()||e-b<6)return false;Seen s;memcpy(&s.x,b,2);memcpy(&s.y,b+2,2);s.aim=b[4];s.state=b[5];b+=6;p.sees[id]=s;}
    else if((v&3)==0){
      if(it==p.sees.end()||b>=e)return false;u8 m=*b++;if(!m||m>15)return false;u32 d;auto un=[](u32 d){return int(d>>1)^-int(d&1);};
      if(m&1){if(!varint(d))return false;it->second.x+=un(d);}if(m&2){if(!varint(d))return false;it->second.y+=un(d);}
      if(m&4){if(b>=e)return false;it->second.aim=*b++;}if(m&8){if(b>=e)return false;it->second.state=*b++;}
    }else return false;
  }
  return p.sees.size()<=64;
}
int main(int argc,char**argv){
  int port=atoi(argv[1]),n=atoi(argv[2]),threads=atoi(argv[3]),ticks=atoi(argv[4]);
  std::vector<Player> all(n);
  for(int i=0;i<n;i++){
    sockaddr_in a{AF_INET,htons(port),{htonl(INADDR_LOOPBACK)},{}};int fd=socket(AF_INET,SOCK_STREAM,0),one=1;
    a.sin_addr.s_addr=htonl(0x7f000001+i%8);if(connect(fd,(sockaddr*)&a,sizeof a)){a.sin_addr.s_addr=htonl(0x7f000001);close(fd);fd=socket(AF_INET,SOCK_STREAM,0);if(connect(fd,(sockaddr*)&a,sizeof a)){perror("connect");return 1;}}
    setsockopt(fd,IPPROTO_TCP,TCP_NODELAY,&one,4);all[i].fd=fd;all[i].id=i;
  }
  std::vector<Result> results(threads);std::vector<std::thread> pool;u64 began=now();
  for(int t=0;t<threads;t++)pool.emplace_back([&,t]{
    Result&r=results[t];int ep=epoll_create1(0),left=0;std::vector<u8> buf(1<<18);
    for(int i=t;i<n;i+=threads){epoll_event e{EPOLLIN,{.u32=u32(i)}};epoll_ctl(ep,EPOLL_CTL_ADD,all[i].fd,&e);left++;}
    std::vector<epoll_event> ready(4096);auto ev=ready.data();
    while(left>0){
      // Once a millisecond, so that the server does not pay for waking a player on every frame, which it would not do over a network.
      usleep(1000);
      int got=epoll_wait(ep,ev,4096,5000);if(got<=0)break;
      for(int k=0;k<got;k++){
        Player&p=all[ev[k].data.u32];ssize_t m=recv(p.fd,buf.data(),buf.size(),0);
        if(m<=0){epoll_ctl(ep,EPOLL_CTL_DEL,p.fd,nullptr);left--;continue;}
        r.bytes+=m;p.in.insert(p.in.end(),buf.data(),buf.data()+m);size_t at=0;u64 t1=now();bool any=false;
        while(p.in.size()-at>=4){
          u32 size;memcpy(&size,&p.in[at],4);if(p.in.size()-at<size+4ull)break;
          if(!apply(p,&p.in[at+4],&p.in[at+4+size]))r.bad++;
          r.frames++;r.sight+=p.sees.size();at+=size+4;any=true;
          if(p.last)r.gaps.push_back((t1-p.last)/1000);p.last=t1;
        }
        p.in.erase(p.in.begin(),p.in.begin()+at);
        if(any){u64 h=mix(u64(p.id)<<32|p.tick>>4);u8 in[4]={u8(h),u8(h>>8),u8(u32(h>>16)+p.tick*3),u8(h>>24&1)};if(send(p.fd,in,4,MSG_NOSIGNAL)!=4)r.bad++;}
      }
    }
  });
  for(auto&t:pool)t.join();
  Result sum;for(auto&r:results){sum.frames+=r.frames;sum.bytes+=r.bytes;sum.bad+=r.bad;sum.sight+=r.sight;sum.gaps.insert(sum.gaps.end(),r.gaps.begin(),r.gaps.end());}
  std::sort(sum.gaps.begin(),sum.gaps.end());auto q=[&](double f){return sum.gaps.empty()?0:sum.gaps[size_t(sum.gaps.size()*f)];};
  printf("{\"frames\":%lu,\"expected\":%lu,\"bad\":%lu,\"sees\":%.1f,\"bytesPerFrame\":%.0f,\"gapP50Us\":%u,\"gapP99Us\":%u,\"gapP999Us\":%u}\n",sum.frames,u64(n)*ticks,sum.bad,double(sum.sight)/std::max<u64>(1,sum.frames),double(sum.bytes)/std::max<u64>(1,sum.frames),q(.5),q(.99),q(.999));
  (void)began;(void)ended;
}
