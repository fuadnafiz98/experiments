#include <openssl/ssl.h>
#include <openssl/err.h>
#include <sys/epoll.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <signal.h>
#include <unistd.h>
#include <atomic>
#include <array>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <thread>
#include <vector>
void check(bool ok,const char* why){if(!ok){perror(why);ERR_print_errors_fp(stderr);_exit(1);}}
long long now(){timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec*1000000000LL+t.tv_nsec;}
void receive(SSL* s,void* p,int n){
  while(n){const int r=SSL_read(s,p,n);check(r>0,"TLS read");p=(char*)p+r;n-=r;}
}
int main(int argc,char** argv){
  check(argc==7,"arguments");
  prctl(PR_SET_PDEATHSIG,SIGTERM);signal(SIGPIPE,SIG_IGN);
  const int rooms=atoi(argv[3]),readers=atoi(argv[4]),events=atoi(argv[5]),threads=atoi(argv[6]),clients=rooms*readers;
  sockaddr_in a{};a.sin_family=AF_INET;a.sin_port=htons(atoi(argv[1]));a.sin_addr.s_addr=htonl(INADDR_LOOPBACK);
  auto ctx=SSL_CTX_new(TLS_client_method());
  check(ctx&&SSL_CTX_set_min_proto_version(ctx,TLS1_3_VERSION)==1&&SSL_CTX_set_ciphersuites(ctx,"TLS_AES_128_GCM_SHA256")==1&&
    SSL_CTX_load_verify_locations(ctx,argv[2],nullptr)==1,"client TLS");
  SSL_CTX_set_verify(ctx,SSL_VERIFY_PEER,nullptr);
  std::vector<std::array<char,43>> tokens(clients);
  check(fread(tokens.data(),43,clients,stdin)==(size_t)clients,"tokens");
  std::vector<SSL*> peers(clients);
  std::vector<int> seen(clients);
  std::vector<long long> clocks((size_t)clients*events);
  std::atomic<int> ready{0};
  auto work=[&](int lane){
    const int poll=epoll_create1(0);
    int wanted=0;
    for(int room=lane;room<rooms;room+=threads)for(int j=0;j<readers;j++){
      const int i=room*readers+j,fd=socket(AF_INET,SOCK_STREAM,0);
      timeval limit{20,0};int on=1;setsockopt(fd,IPPROTO_TCP,TCP_NODELAY,&on,sizeof on);setsockopt(fd,SOL_SOCKET,SO_RCVTIMEO,&limit,sizeof limit);
      check(fd>=0&&connect(fd,(sockaddr*)&a,sizeof a)==0,"connect");
      auto s=peers[i]=SSL_new(ctx);
      check(s&&SSL_set_fd(s,fd)==1&&X509_VERIFY_PARAM_set1_ip_asc(SSL_get0_param(s),"127.0.0.1")==1&&SSL_connect(s)==1,"handshake");
      const std::string request="GET /live HTTP/1.1\r\nHost: 127.0.0.1\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\n"
        "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\nAuthorization: Bearer "+std::string(tokens[i].data(),43)+"\r\n\r\n";
      check(SSL_write(s,request.data(),request.size())==(int)request.size(),"request");
      const std::string reply="HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: s3pPLMBiTxaQ9kYGzzhZRbK+xOo=\r\n\r\n";
      std::string got(reply.size(),0);receive(s,&got[0],got.size());
      check(got==reply,"upgrade");
      wanted+=events;
      if(j==readers-1){epoll_event e{};e.events=EPOLLIN;e.data.u32=i;check(epoll_ctl(poll,EPOLL_CTL_ADD,fd,&e)==0,"watch");}
    }
    if(++ready==threads){putchar('R');fflush(stdout);}
    auto one=[&](int i){
      unsigned char f[260],expected[256]{};
      receive(peers[i],f,260);
      const auto at=now();
      const int r=seen[i]++;
      check(r<events,"extra");
      const unsigned id=r*rooms+i/readers+1;
      for(int j=0;j<4;j++)expected[j]=id>>(8*j);
      check(f[0]==0x82&&f[1]==126&&f[2]==1&&f[3]==0&&!memcmp(f+4,expected,256),"wrong room, order or data");
      clocks[(size_t)r*clients+i]=at;wanted--;
    };
    epoll_event e[256];
    while(wanted){
      const int n=epoll_wait(poll,e,256,20000);
      check(n>0,"wait");
      for(int k=0;k<n;k++){
        const int last=e[k].data.u32;
        do one(last);while(SSL_pending(peers[last]));
        for(int i=last-readers+1;i<last;i++)
          while(seen[i]<seen[last]||SSL_pending(peers[i]))one(i);
      }
    }
  };
  std::vector<std::thread> pool;
  for(int i=1;i<threads;i++)pool.emplace_back(work,i);
  work(0);
  for(auto& t:pool)t.join();
  check(fwrite(clocks.data(),sizeof(long long),clocks.size(),stdout)==clocks.size(),"metrics");
  fflush(stdout);_exit(0);
}
