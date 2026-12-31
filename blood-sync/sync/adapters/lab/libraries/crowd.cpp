#include <algorithm>
#include <arpa/inet.h>
#include <atomic>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <fstream>
#include <iterator>
#include <netinet/tcp.h>
#include <openssl/evp.h>
#include <openssl/ssl.h>
#include <random>
#include <string>
#include <sys/epoll.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <thread>
#include <unistd.h>
#include <vector>
using u64 = uint64_t;
using u32 = uint32_t;
static u64 now() {
  timespec t;
  clock_gettime(CLOCK_MONOTONIC, &t);
  return t.tv_sec * 1000000000ull + t.tv_nsec;
}
static void die(const std::string &m) {
  fprintf(stderr, "%s: %s\n", m.c_str(), strerror(errno));
  exit(1);
}
struct Frame {
  int op;
  size_t at;
  bool coded;
  std::string body;
};
struct Peer {
  SSL *ssl = nullptr;
  int fd = -1;
  u32 room, size;
  std::string path, header, in, out;
  std::vector<Frame> init, edits;
  size_t used = 0;
  u64 seen = 0, last = 0, spoke = 0;
  bool open = false;
};
static SSL_CTX *secure = nullptr;
static ssize_t outcome(Peer &p, int n) {
  if (n > 0)
    return n;
  const int why = SSL_get_error(p.ssl, n);
  if (why == SSL_ERROR_ZERO_RETURN)
    return 0;
  errno = why == SSL_ERROR_WANT_READ || why == SSL_ERROR_WANT_WRITE ? EAGAIN : ECONNRESET;
  return -1;
}
static ssize_t take(Peer &p, char *to, size_t n) {
  return p.ssl ? outcome(p, SSL_read(p.ssl, to, n)) : recv(p.fd, to, n, MSG_DONTWAIT);
}
static ssize_t give(Peer &p, const char *from, size_t n) {
  return p.ssl ? outcome(p, SSL_write(p.ssl, from, n)) : send(p.fd, from, n, MSG_NOSIGNAL | MSG_DONTWAIT);
}
static bool greet(Peer &p) {
  p.ssl = SSL_new(secure);
  SSL_set_fd(p.ssl, p.fd);
  if (SSL_connect(p.ssl) != 1)
    return false;
  return fcntl(p.fd, F_SETFL, fcntl(p.fd, F_GETFL) | O_NONBLOCK) == 0;
}
static std::string masked(int op, const std::string &b) {
  std::string f;
  f += char(0x80 | op);
  if (b.size() < 126)
    f += char(0x80 | b.size());
  else if (b.size() < 65536) {
    f += char(0xfe);
    f += char(b.size() >> 8);
    f += char(b.size());
  } else {
    f += char(0xff);
    for (int i = 7; i >= 0; i--)
      f += char((u64)b.size() >> (8 * i));
  }
  f.append(4, 0);
  return f + b;
}
int main(int c, char **v) {
  if (getenv("TLS") && *getenv("TLS")) {
    secure = SSL_CTX_new(TLS_client_method());
    SSL_CTX_set_min_proto_version(secure, TLS1_3_VERSION);
    SSL_CTX_set_mode(secure, SSL_MODE_ENABLE_PARTIAL_WRITE | SSL_MODE_ACCEPT_MOVING_WRITE_BUFFER);
    if (getenv("SMALL"))
      SSL_CTX_set_mode(secure, SSL_MODE_RELEASE_BUFFERS);
    SSL_CTX_set_ciphersuites(secure, "TLS_AES_128_GCM_SHA256");
    signal(SIGPIPE, SIG_IGN);
  }
  if (c < 6)
    return 2;
  std::ifstream file(v[1], std::ios::binary);
  std::string all((std::istreambuf_iterator<char>(file)), {});
  size_t at = 0;
  auto word = [&] {
    u32 n;
    memcpy(&n, &all[at], 4);
    at += 4;
    return n;
  };
  auto blob = [&] {
    u32 n = word();
    std::string s = all.substr(at, n);
    at += n;
    return s;
  };
  const char *remote = getenv("REMOTE");
  const int port = atoi(v[2]);
  const u32 ports = getenv("PORTS") ? std::max(1, atoi(getenv("PORTS"))) : 1;
  const double rate = atof(v[3]), seconds = atof(v[4]);
  const int threads = atoi(v[5]);
  const u32 conns = word(), each = word();
  std::vector<Peer> peers(conns);
  for (auto &p : peers) {
    p.room = word();
    p.size = word();
    p.path = blob();
    p.header = blob();
    for (u32 n = word(); n; n--) {
      Frame f;
      f.op = word();
      f.body = blob();
      p.init.push_back(f);
    }
    for (u32 k = 0; k < each; k++) {
      Frame f;
      f.op = word();
      f.at = word();
      f.coded = word();
      f.body = blob();
      p.edits.push_back(f);
    }
  }
  std::string().swap(all);
  std::vector<std::vector<u32>> lat(threads);
  std::atomic<u32> opened{0};
  std::atomic<u64> begin{0}, sent{0}, expected{0}, got{0}, closedEarly{0};
  std::atomic<bool> stop{false};
  const u64 warm = getenv("WARM") ? atof(getenv("WARM")) * 1e9 : 0;
  const u64 beat = getenv("BEAT") ? atof(getenv("BEAT")) * 1e9 : 0;
  auto work = [&](int id) {
    int ep = epoll_create1(0);
    std::vector<u32> mine;
    for (u32 i = id; i < conns; i += threads)
      mine.push_back(i);
    auto flush = [&](Peer &p) {
      while (p.out.size()) {
        auto n = give(p, p.out.data(), p.out.size());
        if (n < 0) {
          if (errno == EAGAIN)
            return;
          closedEarly++;
          p.out.clear();
          return;
        }
        p.out.erase(0, n);
      }
    };
    u64 looked = 0;
    std::minstd_rand rng0(id + 1);
    auto remind = [&] {
      const u64 t = now();
      if (!beat || t - looked < 50000000)
        return;
      looked = t;
      for (u32 i : mine) {
        auto &p = peers[i];
        if (!p.open || t - p.spoke < beat)
          continue;
        p.spoke = t;
        p.out += masked(9, "");
        flush(p);
      }
    };
    auto step = [&](u32 i) {
      auto &p = peers[i];
      char b[65536];
      for (;;) {
        auto n = take(p, b, sizeof b);
        if (n == 0) {
          if (!stop)
            closedEarly++;
          epoll_ctl(ep, EPOLL_CTL_DEL, p.fd, nullptr);
          p.open = false;
          return;
        }
        if (n < 0) {
          if (errno == EAGAIN)
            break;
          closedEarly++;
          epoll_ctl(ep, EPOLL_CTL_DEL, p.fd, nullptr);
          return;
        }
        p.in.append(b, n);
        if (n < (ssize_t)sizeof b)
          break;
      }
      if (!p.open) {
        auto e = p.in.find("\r\n\r\n");
        if (e == std::string::npos)
          return;
        if (p.in.compare(0, 12, "HTTP/1.1 101"))
          die("upgrade refused: " + p.in.substr(0, 300));
        p.in.erase(0, e + 4);
        p.open = true;
        p.spoke = now() - (beat ? rng0() % beat : 0);
        for (auto &f : p.init)
          p.out += masked(f.op, f.body);
        flush(p);
        opened++;
      }
      size_t k = 0;
      const u64 t = now();
      while (p.in.size() - k >= 2) {
        const auto *h = (const unsigned char *)p.in.data() + k;
        size_t n = h[1] & 127, head = 2;
        if (n == 126) {
          if (p.in.size() - k < 4)
            break;
          n = h[2] << 8 | h[3];
          head = 4;
        } else if (n == 127) {
          if (p.in.size() - k < 10)
            break;
          n = 0;
          for (int j = 0; j < 8; j++)
            n = n << 8 | h[2 + j];
          head = 10;
        }
        if (p.in.size() - k < head + n)
          break;
        const char *d = p.in.data() + k + head;
        const int op = h[0] & 15;
        if (op == 9) {
          p.out += masked(10, std::string(d, n));
          flush(p);
        } else if ((op == 1) && n == 1 && *d == '2') {
          p.out += masked(1, "3");
          flush(p);
        } else if (op == 1 && n == 2 && !memcmp(d, "{}", 2)) {
          p.out += masked(1, "{}");
          flush(p);
        }
        const char *s = d;
        const char *end = d + n;
        while ((s = (const char *)memmem(s, end - s, "@@T", 3))) {
          s += 3;
          if (end - s < 18)
            break;
          u64 when = 0;
          for (int j = 0; j < 18; j++)
            when = when * 10 + (s[j] - '0');
          if (when > 1000) {
            got++;
            peers[i].seen++;
            peers[i].last = t;
            if (when <= t && when >= begin + warm)
              lat[id].push_back((t - when) / 1000);
          }
          s += 18;
        }
        k += head + n;
      }
      p.in.erase(0, k);
      if (p.in.empty() && p.in.capacity() > 4096)
        std::string().swap(p.in);
    };
    epoll_event e[512];
    size_t next = 0;
    auto dial = [&] {
      const u32 i = mine[next++];
      auto &p = peers[i];
      p.fd = socket(AF_INET, SOCK_STREAM, 0);
      if (p.fd < 0)
        die("socket");
      int on = 1;
      setsockopt(p.fd, IPPROTO_TCP, TCP_NODELAY, &on, 4);
      sockaddr_in f{};
      f.sin_family = AF_INET;
      f.sin_addr.s_addr = htonl(0x7f000002 + id);
      setsockopt(p.fd, IPPROTO_IP, 24, &on, 4);
      if (!remote && bind(p.fd, (sockaddr *)&f, sizeof f))
        die("bind");
      sockaddr_in to{};
      to.sin_family = AF_INET;
      to.sin_port = htons(port + (u64)i * ports / conns);
      to.sin_addr.s_addr = remote ? inet_addr(remote) : htonl(0x7f000001);
      if (connect(p.fd, (sockaddr *)&to, sizeof to))
        die("connect");
      std::string q = "GET " + p.path +
                      " HTTP/1.1\r\nHost: 127.0.0.1\r\nUpgrade: websocket\r\nConnection: "
                      "Upgrade\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n" +
                      p.header + "\r\n";
      if ((secure && !greet(p)) || give(p, q.data(), q.size()) < 0)
        die("ask");
      epoll_event w{};
      w.events = EPOLLIN;
      w.data.u32 = i;
      epoll_ctl(ep, EPOLL_CTL_ADD, p.fd, &w);
    };
    while (!begin) {
      remind();
      for (int j = 0; j < 4 && next < mine.size() && next * threads < opened + 400; j++)
        dial();
      int k = epoll_wait(ep, e, 512, 1);
      for (int j = 0; j < k; j++)
        step(e[j].data.u32);
    }
    std::mt19937_64 rng(id + 1);
    std::exponential_distribution<double> gap(rate / threads / 1e9);
    const u64 end = begin + (u64)(seconds * 1e9);
    double due = begin + gap(rng);
    while (!stop) {
      remind();
      const u64 t = now();
      while (due <= t && due < end) {
        for (int tries = 0; tries < 50; tries++) {
          auto &p = peers[mine[rng() % mine.size()]];
          if (p.used >= p.edits.size() || !p.open)
            continue;
          auto &f = p.edits[p.used++];
          char m[32];
          snprintf(m, 32, "@@T%018lu", (u64)due);
          if (f.coded) {
            unsigned char o[40];
            EVP_EncodeBlock(o, (unsigned char *)m, 21);
            f.body.replace(f.at, 28, (char *)o, 28);
          } else
            f.body.replace(f.at, 21, m);
          p.out += masked(f.op, f.body);
          p.spoke = t;
          flush(p);
          sent++;
          expected += p.size;
          break;
        }
        due += gap(rng);
      }
      const u64 ahead = now();
      const long rest = due < end ? std::clamp<double>(due - ahead, 0, 1e6) : 1000000;
      timespec nap{0, rest};
      int k = epoll_pwait2(ep, e, 512, &nap, nullptr);
      for (int j = 0; j < k; j++)
        step(e[j].data.u32);
    }
  };
  std::vector<std::thread> pool;
  for (int i = 0; i < threads; i++)
    pool.emplace_back(work, i);
  while (opened < conns)
    usleep(1000);
  puts("ready");
  fflush(stdout);
  char line[8];
  if (!fgets(line, 8, stdin))
    return 1;
  begin = now();
  usleep(seconds * 1e6);
  usleep(100000);
  puts("sent");
  fflush(stdout);
  for (int i = 0; i < 150 && got < expected; i++)
    usleep(100000);
  stop = true;
  for (auto &t : pool)
    t.join();
  if (got < expected) {
    std::vector<u64> rooms(conns);
    for (auto &p : peers)
      rooms[p.room] += p.used;
    std::vector<u32> people(conns);
    for (auto &p : peers)
      people[p.room]++;
    const u64 t = now();
    for (u32 i = 0; i < conns; i++) {
      auto &p = peers[i];
      const u64 want = rooms[p.room] - (p.size < people[p.room] ? p.used : 0);
      if (p.seen < want) {
        sockaddr_in own{};
        socklen_t size = sizeof own;
        getsockname(p.fd, (sockaddr *)&own, &size);
        fprintf(stderr, "short person %u room %u port %u from %u got %lu of %lu last %.1f s ago open %d waiting out %zu in %zu\n", i, p.room,
                port + (u32)((u64)i * ports / conns), ntohs(own.sin_port), p.seen, want, p.last ? (t - p.last) / 1e9 : -1., p.open, p.out.size(), p.in.size());
      }
    }
  }
  std::vector<u32> every;
  for (auto &l : lat)
    every.insert(every.end(), l.begin(), l.end());
  std::sort(every.begin(), every.end());
  auto q = [&](double x) {
    return every.empty() ? 0. : every[std::min(every.size() - 1, (size_t)(every.size() * x))] / 1000.;
  };
  printf("{\"conns\":%u,\"sent\":%lu,\"expected\":%lu,\"got\":%lu,\"closed\":%lu,\"p50\":%.3f,\"p95\":%.3f,\"p99\":%."
         "3f,\"max\":%.3f,\"cipher\":\"%s\",\"samples\":%zu}\n",
         conns, sent.load(), expected.load(), got.load(), closedEarly.load(), q(.5), q(.95), q(.99), q(1),
         secure ? SSL_get_cipher_name(peers[0].ssl) : "none", every.size());
  fflush(stdout);
  _exit(0);
}
