#include <openssl/ssl.h>
#include <openssl/rand.h>
#include <openssl/err.h>
#include <sys/epoll.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sched.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <unistd.h>
#include <array>
#include <thread>
#include <vector>
#include <algorithm>
#include <cstdio>
#include <cstring>
#include <cerrno>
#include <cstdlib>
bool pairs=false,local=false,grouped=false;

constexpr int rooms=100, readers=99, clients=rooms*readers;
int rounds=10;
using Token=std::array<unsigned char,32>;
using Payload=std::array<unsigned char,256>;
std::vector<Token> tokens(clients);
std::vector<SSL*> sessions(clients);
sockaddr_in addr{};
sockaddr_un unixAddr{};
sockaddr* address;
socklen_t addressLen;
int family;
void check(bool ok,const char* why){
  if(!ok){perror(why);ERR_print_errors_fp(stderr);_exit(1);}
}
long long now(){
  timespec t;clock_gettime(CLOCK_MONOTONIC,&t);
  return t.tv_sec*1000000000LL+t.tv_nsec;
}
SSL* stream(SSL_CTX* ctx,int fd){
  check(fd>=0,"socket");
  int on=1;
  timeval timeout{10,0};
  if(!local)setsockopt(fd,IPPROTO_TCP,TCP_NODELAY,&on,sizeof on);
  setsockopt(fd,SOL_SOCKET,SO_RCVTIMEO,&timeout,sizeof timeout);
  setsockopt(fd,SOL_SOCKET,SO_SNDTIMEO,&timeout,sizeof timeout);
  auto s=SSL_new(ctx);
  check(s&&SSL_set_fd(s,fd)==1,"SSL fd");
  return s;
}
void receive(SSL* s,void* p,int n){
  while(n){
    int r=SSL_read(s,p,n);
    check(r>0,"TLS read");
    p=(char*)p+r;n-=r;
  }
}
void measure(SSL_CTX* ctx,const char* ca){
  check(SSL_CTX_load_verify_locations(ctx,ca,nullptr)==1,"fixture trust");
  SSL_CTX_set_verify(ctx,SSL_VERIFY_PEER,nullptr);
  int poll=epoll_create1(0);
  for(int i=0;i<clients;i++){
    int fd=socket(family,SOCK_STREAM,0);
    check(connect(fd,address,addressLen)==0,"connect");
    auto s=sessions[i]=stream(ctx,fd);
    check(X509_VERIFY_PARAM_set1_ip_asc(SSL_get0_param(s),"127.0.0.1")==1,"IP");
    check(SSL_connect(s)==1,"handshake");
    check(SSL_write(s,tokens[i].data(),32)==32,"auth");
    int quick=0;
    if(!local&&!getenv("DEFAULT_ACK"))check(setsockopt(fd,IPPROTO_TCP,TCP_QUICKACK,&quick,sizeof quick)==0,"ACK pacing");
    if(grouped&&i%readers!=readers-1)continue;
    epoll_event ev{};ev.events=EPOLLIN;ev.data.u32=i;
    check(epoll_ctl(poll,EPOLL_CTL_ADD,fd,&ev)==0,"add");
  }
  if(getenv("PRIME")){
    Payload marker;
    for(auto s:sessions){
      receive(s,marker.data(),marker.size());
      check(marker==Payload{},"primer");
    }
  }
  std::vector<int> seen(clients);
  std::vector<long long> clocks(clients*rounds);
  epoll_event events[512];
  int total=0;
  while(total<clients*rounds){
    int n=epoll_wait(poll,events,512,15000);
    check(n>0,"wait");
    for(int k=0;k<n;k++){
      int last=events[k].data.u32;
      for(int i=grouped?last-readers+1:last;i<=last;i++){
        const int first=seen[i];
        const int count=pairs&&first<rounds-1&&(first>0||i/readers<rooms/2)?2:1;
        std::array<Payload,2> frames;
        receive(sessions[i],frames.data(),count*256);
        const auto received=now();
        for(int f=0;f<count;f++){
          Payload expected{};
          int r=seen[i]++;
          check(r<rounds,"extra");
          unsigned id=r*rooms+i/readers+1;
          for(int j=0;j<4;j++)expected[j]=id>>(8*j);
          check(frames[f]==expected,"wrong room, order or data");
          clocks[r*clients+i]=received;
          total++;
        }
      }
    }
  }
  check(fwrite(clocks.data(),sizeof(long long),clocks.size(),stdout)==clocks.size(),"metrics");
  fflush(stdout);
}
int main(int argc,char** argv){
  check(argc==3,"cert and key required");
  if(getenv("WARM"))rounds=20;
  signal(SIGPIPE,SIG_IGN);pairs=getenv("PAIRS")!=nullptr;
  local=getenv("LOCAL_STREAM")!=nullptr;
  grouped=getenv("GROUP_POLL")!=nullptr;
  family=local?AF_UNIX:AF_INET;
  int l=socket(family,SOCK_STREAM,0);
  addr.sin_family=AF_INET;addr.sin_addr.s_addr=htonl(INADDR_LOOPBACK);
  unixAddr.sun_family=AF_UNIX;
  snprintf(unixAddr.sun_path+1,sizeof(unixAddr.sun_path)-1,"blood-%ld",(long)getpid());
  address=local?(sockaddr*)&unixAddr:(sockaddr*)&addr;
  addressLen=local?sizeof unixAddr:sizeof addr;
  check(bind(l,address,addressLen)==0&&getsockname(l,address,&addressLen)==0&&listen(l,16)==0,"listen");
  check(RAND_bytes((unsigned char*)tokens.data(),clients*32)==1,"tokens");
  int child=fork();check(child>=0,"fork");
  if(getenv("PIN")){
    cpu_set_t cores;CPU_ZERO(&cores);CPU_SET(child?2:0,&cores);
    check(sched_setaffinity(0,sizeof cores,&cores)==0,"affinity");
  }
  if(!child){
    prctl(PR_SET_PDEATHSIG,SIGTERM);close(l);close(0);
    dup2(2,0);
  }
  auto ctx=SSL_CTX_new(child?TLS_server_method():TLS_client_method());
  check(ctx&&SSL_CTX_set_min_proto_version(ctx,TLS1_3_VERSION),"TLS");
  check(SSL_CTX_set_ciphersuites(ctx,"TLS_AES_128_GCM_SHA256")==1,"cipher");
  if(child||!getenv("REUSE"))SSL_CTX_set_mode(ctx,SSL_MODE_RELEASE_BUFFERS|SSL_MODE_ACCEPT_MOVING_WRITE_BUFFER);
  if(!child){measure(ctx,argv[1]);return 0;}
  check(SSL_CTX_set_max_send_fragment(ctx,512),"fragment");
  SSL_CTX_set_num_tickets(ctx,0);
  check(SSL_CTX_use_certificate_file(ctx,argv[1],SSL_FILETYPE_PEM)==1&&
        SSL_CTX_use_PrivateKey_file(ctx,argv[2],SSL_FILETYPE_PEM)==1,"identity");
  for(int i=0;i<clients;i++){
    auto s=sessions[i]=stream(ctx,accept(l,nullptr,nullptr));
    check(SSL_accept(s)==1,"accept");
    Token t;receive(s,t.data(),32);
    check(CRYPTO_memcmp(t.data(),tokens[i].data(),32)==0,"token");
    if(getenv("CACHE_TX"))SSL_clear_mode(s,SSL_MODE_RELEASE_BUFFERS);
  }
  close(l);
  if(getenv("PRIME")){
    Payload marker{};
    for(auto s:sessions)
      check(SSL_write(s,marker.data(),256)==256,"primer");
  }
  putchar('R');fflush(stdout);
  struct Job { int room,bytes; std::array<Payload,2> frames; };
  auto broadcast=[](const Job& job){
    for(int i=job.room*readers;i<(job.room+1)*readers;i++)
      check(SSL_write(sessions[i],job.frames.data(),job.bytes)==job.bytes,"broadcast");
  };
  int lane[2]{};
  std::thread worker;
  if(getenv("PARALLEL")){
    check(pipe(lane)==0,"pipe");
    worker=std::thread([&]{
      Job job;
      for(;;){
        auto n=read(lane[0],&job,sizeof job);
        if(n==0)break;
        check(n==sizeof job,"lane read");
        broadcast(job);
      }
    });
  }
  std::array<int,rooms> next{},held{};
  std::array<std::array<Payload,2>,rooms> batch{};
  for(int j=0;j<rooms*rounds;j++){
    Payload data;
    check(fread(data.data(),1,256,stdin)==256,"upstream");
    int id=data[0]+256*data[1]-1;
    check(id>=0&&id<rooms*rounds&&next[id%rooms]++==id/rooms,"sequence");
    const int room=id%rooms,round=id/rooms;
    auto& count=held[room];
    batch[room][count++]=data;
    if(pairs&&round<rounds-1&&count==1&&(round>0||room<rooms/2))continue;
    int bytes=256*count;count=0;
    Job job{room,bytes,batch[room]};
    if(worker.joinable()&&room%2)check(write(lane[1],&job,sizeof job)==sizeof job,"lane write");
    else broadcast(job);
  }
  if(worker.joinable()){close(lane[1]);worker.join();close(lane[0]);}
  int result;
  check(waitpid(child,&result,0)==child&&result==0,"receiver");
  rusage usage{};getrusage(RUSAGE_SELF,&usage);
  printf("%ld\n",usage.ru_maxrss);
}
