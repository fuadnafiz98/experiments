#include <openssl/ssl.h>
#include <openssl/err.h>
#include <arpa/inet.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <signal.h>
#include <sys/epoll.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <unistd.h>
#include <array>
#include <atomic>
#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <sstream>
#include <string>
#include <thread>
#include <vector>
[[noreturn]] void die(const char* why){perror(why);ERR_print_errors_fp(stderr);_exit(1);}
void check(bool ok,const char* why){if(!ok)die(why);}
long long now(){timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec*1000000000LL+t.tv_nsec;}
enum Phase{handshake,upgrade,streaming};
struct Peer{SSL* tls=nullptr;int fd=-1,seen=0;long long born=0;Phase phase=handshake;std::string input;};
int main(int argc,char** argv){
  check(argc==7,"arguments");
  prctl(PR_SET_PDEATHSIG,SIGTERM);signal(SIGPIPE,SIG_IGN);
  const int rooms=atoi(argv[3]),readers=atoi(argv[4]),events=atoi(argv[5]),threads=atoi(argv[6]),clients=rooms*readers;
  const char* host=getenv("HOST")?getenv("HOST"):"127.0.0.1";
  const size_t opening=getenv("OPENING")?atoi(getenv("OPENING")):200;
  const long long patience=(getenv("PATIENCE")?atoi(getenv("PATIENCE")):5)*1'000'000'000LL;
  std::vector<int> shares;std::string part;
  std::stringstream list(getenv("SHARES")?getenv("SHARES"):"100");
  while(std::getline(list,part,','))shares.push_back(atoi(part.c_str()));
  auto region=[&](int room,int reader){int k=(reader*61+room*17)%100,i=0;while(k>=shares[i])k-=shares[i++];return i;};
  sockaddr_in a{};a.sin_family=AF_INET;a.sin_port=htons(atoi(argv[1]));check(inet_pton(AF_INET,host,&a.sin_addr)==1,"host");
  auto ctx=SSL_CTX_new(TLS_client_method());
  check(ctx&&SSL_CTX_set_min_proto_version(ctx,TLS1_3_VERSION)==1&&SSL_CTX_set_ciphersuites(ctx,"TLS_AES_128_GCM_SHA256")==1&&
    SSL_CTX_load_verify_locations(ctx,argv[2],nullptr)==1,"client TLS");
  SSL_CTX_set_verify(ctx,SSL_VERIFY_PEER,nullptr);
  std::vector<std::array<char,43>> tokens(clients);
  check(fread(tokens.data(),43,clients,stdin)==(size_t)clients,"tokens");
  std::vector<long long> clocks((size_t)clients*events);
  std::atomic<int> ready{0},reconnects{0};
  auto accepted=[](std::string head){
    for(auto& c:head)c=tolower(c);
    return !head.compare(0,13,"http/1.1 101 ")&&head.find("\r\nsec-websocket-accept: s3pplmbitxaq9kygzzhzrbk+xoo=\r\n")!=std::string::npos;
  };
  auto work=[&](int lane){
    const int poll=epoll_create1(0);
    std::vector<int> mine;
    for(int j=0;j<readers;j++)for(int room=lane;room<rooms;room+=threads)mine.push_back(room*readers+j);
    std::vector<Peer> peers(clients);
    size_t started=0,open=0;long long wanted=(long long)mine.size()*events;
    auto start=[&](int i){
      auto& p=peers[i];p.born=now();p.fd=socket(AF_INET,SOCK_STREAM|SOCK_NONBLOCK,0);check(p.fd>=0,"socket");
      int on=1;setsockopt(p.fd,IPPROTO_TCP,TCP_NODELAY,&on,sizeof on);
      if(getenv("SHARES")){
        setsockopt(p.fd,IPPROTO_IP,IP_BIND_ADDRESS_NO_PORT,&on,sizeof on);
        sockaddr_in from{};from.sin_family=AF_INET;
        from.sin_addr.s_addr=htonl((10u<<24)|(9u<<16)|((region(i/readers,i%readers)+1)<<8)|1);
        check(bind(p.fd,(sockaddr*)&from,sizeof from)==0,"bind");
      }
      check(connect(p.fd,(sockaddr*)&a,sizeof a)==0||errno==EINPROGRESS,"connect");
      p.tls=SSL_new(ctx);
      check(p.tls&&SSL_set_fd(p.tls,p.fd)==1&&X509_VERIFY_PARAM_set1_ip_asc(SSL_get0_param(p.tls),host)==1,"TLS");
      SSL_set_connect_state(p.tls);
      epoll_event e{};e.events=EPOLLIN|EPOLLOUT|EPOLLET;e.data.u32=i;check(epoll_ctl(poll,EPOLL_CTL_ADD,p.fd,&e)==0,"watch");
    };
    auto again=[&](int i){
      check(++reconnects<=clients/100,"too many reconnects");
      SSL_free(peers[i].tls);close(peers[i].fd);peers[i]=Peer{};ERR_clear_error();start(i);
    };
    auto step=[&](int i){
      auto& p=peers[i];
      if(p.phase==handshake){
        const int r=SSL_do_handshake(p.tls);
        if(r!=1){const int e=SSL_get_error(p.tls,r);if(e==SSL_ERROR_WANT_READ||e==SSL_ERROR_WANT_WRITE)return;if(errno==ENOTCONN)return;again(i);return;}
        const std::string request="GET /live HTTP/1.1\r\nHost: "+std::string(host)+"\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\n"
          "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\nAuthorization: Bearer "+std::string(tokens[i].data(),43)+"\r\n\r\n";
        check(SSL_write(p.tls,request.data(),request.size())==(int)request.size(),"request");
        p.phase=upgrade;
      }
      for(;;){
        char buffer[16384];
        const int n=SSL_read(p.tls,buffer,sizeof buffer);
        if(n<=0){
          if(SSL_get_error(p.tls,n)==SSL_ERROR_WANT_READ)break;
          check(p.phase==upgrade,"read");again(i);return;
        }
        const auto at=now();
        p.input.append(buffer,n);
        if(p.phase==upgrade){
          const auto end=p.input.find("\r\n\r\n");
          if(end==std::string::npos)continue;
          check(accepted(p.input.substr(0,end+4)),"upgrade");
          p.input.erase(0,end+4);p.phase=streaming;open++;
        }
        size_t from=0;
        for(;p.input.size()-from>=260;from+=260){
          const auto f=(const unsigned char*)p.input.data()+from;
          const int r=p.seen++;check(r<events,"extra");
          unsigned char expected[256]{};
          const unsigned id=r*rooms+i/readers+1;
          for(int j=0;j<4;j++)expected[j]=id>>(8*j);
          check(f[0]==0x82&&f[1]==126&&f[2]==1&&f[3]==0&&!memcmp(f+4,expected,256),"wrong room, order or data");
          clocks[(size_t)r*clients+i]=at;wanted--;
        }
        p.input.erase(0,from);
      }
    };
    epoll_event e[256];bool told=false;long long heard=now(),swept=heard;
    while(wanted){
      while(started<mine.size()&&started-open<opening)start(mine[started++]);
      if(!told&&open==mine.size()){told=true;if(++ready==threads){putchar('R');fflush(stdout);}}
      const int n=epoll_wait(poll,e,256,500);
      check(n>=0,"wait");
      if(n)heard=now();
      check(now()-heard<20'000'000'000,"silence");
      if(open<mine.size()&&now()-swept>500'000'000){
        swept=now();
        for(size_t k=0;k<started;k++)if(peers[mine[k]].phase!=streaming&&swept-peers[mine[k]].born>patience)again(mine[k]);
      }
      for(int k=0;k<n;k++)step(e[k].data.u32);
    }
  };
  std::vector<std::thread> pool;
  for(int i=1;i<threads;i++)pool.emplace_back(work,i);
  work(0);
  for(auto& t:pool)t.join();
  check(fwrite(clocks.data(),sizeof(long long),clocks.size(),stdout)==clocks.size(),"metrics");
  fflush(stdout);fprintf(stderr,"reconnects %d\n",reconnects.load());_exit(0);
}
