// rr: time N random 4 KiB preads from one file. usage: rr FILE COUNT [direct]
#define _GNU_SOURCE
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
int main(int c, char **v) {
  if (c < 3) return 2;
  int fl = O_RDONLY | (c > 3 && !strcmp(v[3], "direct") ? O_DIRECT : 0);
  int fd = open(v[1], fl); if (fd < 0) { perror("open"); return 1; }
  struct stat st; fstat(fd, &st);
  off_t size = st.st_size; if (S_ISBLK(st.st_mode)) size = lseek(fd, 0, SEEK_END);
  long n = atol(v[2]), blocks = size / 4096; void *buf; if (posix_memalign(&buf, 4096, 4096)) return 1;
  unsigned long long s = 88172645463325252ULL, sum = 0; struct timespec a, b;
  clock_gettime(CLOCK_MONOTONIC, &a);
  for (long i = 0; i < n; i++) {
    s ^= s << 13; s ^= s >> 7; s ^= s << 17;
    if (pread(fd, buf, 4096, (off_t)(s % blocks) * 4096) != 4096) { perror("pread"); return 1; }
    sum += *(unsigned char *)buf;
  }
  clock_gettime(CLOCK_MONOTONIC, &b);
  double t = (b.tv_sec - a.tv_sec) + (b.tv_nsec - a.tv_nsec) / 1e9;
  printf("rr %s n=%ld secs=%.3f iops=%.0f sum=%llu\n", v[1], n, t, n / t, sum);
  return 0;
}
