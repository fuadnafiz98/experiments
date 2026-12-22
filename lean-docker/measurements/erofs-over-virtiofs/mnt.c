// mnt: call mount(2) directly, with no loop-device setup (util-linux and busybox mount both attach a
// loop device when the source is a regular file). usage: mnt SOURCE TARGET FSTYPE [ro] [fs-options]
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <sys/mount.h>
int main(int c, char **v) {
  if (c < 4) return 2;
  unsigned long fl = 0; const char *data = 0;
  for (int i = 4; i < c; i++) { if (!strcmp(v[i], "ro")) fl |= MS_RDONLY; else data = v[i]; }
  if (mount(v[1], v[2], v[3], fl, data)) { printf("mount(2) %s on %s type %s data=%s: errno=%d %s\n", v[1], v[2], v[3], data ? data : "", errno, strerror(errno)); return 1; }
  printf("mount(2) %s on %s type %s data=%s: ok\n", v[1], v[2], v[3], data ? data : "");
  return 0;
}
