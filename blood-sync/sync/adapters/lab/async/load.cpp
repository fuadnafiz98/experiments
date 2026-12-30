#include <algorithm>
#include <arpa/inet.h>
#include <atomic>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <errno.h>
#include <netinet/tcp.h>
#include <random>
#include <sys/epoll.h>
#include <sys/socket.h>
#include <thread>
#include <unistd.h>
#include <vector>
using u64 = unsigned long;
using u32 = unsigned;
static u64 now() {
  timespec t;
  clock_gettime(CLOCK_MONOTONIC, &t);
  return t.tv_sec * 1000000000ul + t.tv_nsec;
}
static void die(const char *m) {
  perror(m);
  exit(1);
}
struct Peer {
  int fd = -1;
  u64 sent = 0, seq = 0;
  size_t got = 0;
  std::vector<char> in;
  std::vector<u64> later;
};
int main(int c, char **v) {
  if (c < 7) {
    fprintf(stderr, "load HOST PORT CONNS BYTES RATE SECONDS THREADS DELAY_MS\n");
    return 2;
  }
  const int conns = atoi(v[3]), bytes = atoi(v[4]);
  const double rate = atof(v[5]), seconds = atof(v[6]);
  const int threads = atoi(v[7]);
  const u32 delay = c > 8 ? atoi(v[8]) : 0;
  std::vector<std::vector<u32>> lat(threads);
  std::atomic<int> ready{0};
  std::atomic<u64> begin{0}, done{0}, sentAll{0}, bad{0};
  auto work = [&](int id) {
    int ep = epoll_create1(0);
    std::vector<Peer> peers(conns / threads + (id < conns % threads));
    std::mt19937_64 rng(id + 1);
    for (size_t i = 0; i < peers.size(); i++) {
      int fd = socket(AF_INET, SOCK_STREAM, 0);
      if (fd < 0)
        die("socket");
      int on = 1;
      setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &on, 4);
      sockaddr_in from{};
      from.sin_family = AF_INET;
      from.sin_addr.s_addr = htonl(0x7f000002 + id);
      if (bind(fd, (sockaddr *)&from, sizeof from))
        die("bind");
      sockaddr_in to{};
      to.sin_family = AF_INET;
      to.sin_port = htons(atoi(v[2]));
      inet_pton(AF_INET, v[1], &to.sin_addr);
      if (connect(fd, (sockaddr *)&to, sizeof to))
        die("connect");
      epoll_event e{};
      e.events = EPOLLIN;
      e.data.u64 = i;
      epoll_ctl(ep, EPOLL_CTL_ADD, fd, &e);
      peers[i].fd = fd;
      peers[i].in.resize(bytes + 4);
    }
    ready++;
    while (!begin)
      usleep(1000);
    std::vector<char> out(bytes + 4);
    u32 n = bytes;
    memcpy(out.data(), &n, 4);
    for (int i = 4; i < bytes + 4; i++)
      out[i] = i * 31 + 7;
    memcpy(out.data() + 4, &delay, 4);
    const u64 origin = begin, end = origin + (u64)(seconds * 1e9), warm = origin + (u64)(seconds * 2e8);
    const bool closed = rate <= 0;
    std::exponential_distribution<double> gap(rate / threads / 1e9);
    std::uniform_int_distribution<size_t> pick(0, peers.size() - 1);
    auto fire = [&](size_t i, u64 at) {
      auto &p = peers[i];
      p.sent = at;
      p.seq++;
      memcpy(out.data() + 8, &p.seq, 8);
      if (send(p.fd, out.data(), out.size(), MSG_NOSIGNAL) != (ssize_t)out.size())
        die("send");
      sentAll++;
    };
    if (closed)
      for (size_t i = 0; i < peers.size(); i++)
        fire(i, now());
    double next = origin + (closed ? 0 : gap(rng));
    u64 mine = 0;
    epoll_event e[512];
    u64 inflight = closed ? peers.size() : 0;
    for (;;) {
      u64 t = now();
      if (!closed)
        while (next <= t && next < end) {
          size_t i = pick(rng);
          auto &p = peers[i];
          if (p.sent)
            p.later.push_back((u64)next);
          else {
            fire(i, (u64)next);
            inflight++;
          }
          next += gap(rng);
        }
      if (t > end && inflight == 0)
        break;
      if (t > end + 5000000000ul) {
        fprintf(stderr, "%lu unanswered\n", inflight);
        exit(3);
      }
      int k = epoll_wait(ep, e, 512, closed ? 100 : 0);
      for (int j = 0; j < k; j++) {
        auto &p = peers[e[j].data.u64];
        ssize_t r = recv(p.fd, p.in.data() + p.got, p.in.size() - p.got, MSG_DONTWAIT);
        if (r == 0 || (r < 0 && errno != EAGAIN))
          die("recv");
        if (r < 0)
          continue;
        p.got += r;
        if (p.got < p.in.size())
          continue;
        p.got = 0;
        u64 seq;
        memcpy(&seq, p.in.data() + 8, 8);
        if (seq != p.seq || p.in[bytes + 3] != (char)((bytes + 3) * 31 + 7))
          bad++;
        const u64 at = now();
        if (p.sent >= warm && at <= end) {
          lat[id].push_back((at - p.sent) / 1000);
          mine++;
        }
        p.sent = 0;
        if (closed) {
          if (at < end)
            fire(e[j].data.u64, at);
          else
            inflight--;
        } else if (p.later.size()) {
          u64 due = p.later.front();
          p.later.erase(p.later.begin());
          fire(e[j].data.u64, due);
        } else
          inflight--;
      }
    }
    done += mine;
  };
  std::vector<std::thread> pool;
  for (int i = 0; i < threads; i++)
    pool.emplace_back(work, i);
  while (ready < threads)
    usleep(1000);
  puts("ready");
  fflush(stdout);
  char line[8];
  if (!fgets(line, 8, stdin))
    return 1;
  begin = now();
  for (auto &t : pool)
    t.join();
  std::vector<u32> all;
  for (auto &l : lat)
    all.insert(all.end(), l.begin(), l.end());
  std::sort(all.begin(), all.end());
  auto q = [&](double x) { return all.empty() ? 0u : all[std::min(all.size() - 1, (size_t)(all.size() * x))]; };
  printf("{\"answered\":%lu,\"sent\":%lu,\"bad\":%lu,\"perSecond\":%.0f,\"p50us\":%u,\"p99us\":%u,\"p999us\":%u,"
         "\"maxus\":%u}\n",
         done.load(), sentAll.load(), bad.load(), done / (seconds * .8), q(.5), q(.99), q(.999),
         all.empty() ? 0 : all.back());
}
