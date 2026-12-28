/* fusermount3 - what programs with a file system of their own (libfuse) start to have it mounted.
 *
 * The usual program of this name runs as root for everybody and mounts such a file system wherever its user may write. PrivOS does not have it. This one has no
 * rights: it passes on the one thing the desktop needs, the place where an app from Flathub finds the files that were chosen for it (/run/user/UID/doc), to the
 * root side (docs-mount.py), and refuses everything else.
 *
 *   fusermount3 [-o OPTIONS] [--] PLACE       with _FUSE_COMMFD: the socket on which libfuse waits for the open /dev/fuse
 *   fusermount3 -u [-q] [-z] [--] PLACE */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <getopt.h>
#include <limits.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <sys/un.h>
#include <unistd.h>

#define SOCKET "/run/privos/docs.sock"

static int quiet;

static int no(const char *why) {
  if (!quiet) fprintf(stderr, "fusermount3: %s\n", why);
  return 1;
}

/* one word to the root side -> 0, and what comes with the answer (or -1) in *fd */
static int ask(const char *word, int *fd) {
  struct sockaddr_un a = { .sun_family = AF_UNIX, .sun_path = SOCKET };
  int s = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
  struct timeval wait = { 10, 0 };
  setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, &wait, sizeof wait);
  if (s < 0 || connect(s, (struct sockaddr *)&a, sizeof a) || send(s, word, strlen(word), MSG_NOSIGNAL) < 0) {
    if (s >= 0) close(s);
    return no("the service for this does not answer");
  }
  char text[256] = "";
  union { struct cmsghdr h; char room[CMSG_SPACE(sizeof(int))]; } c;
  struct iovec v = { text, sizeof text - 1 };
  struct msghdr m = { .msg_iov = &v, .msg_iovlen = 1, .msg_control = &c, .msg_controllen = sizeof c };
  ssize_t n = recvmsg(s, &m, MSG_CMSG_CLOEXEC);
  close(s);
  if (n < 2 || strncmp(text, "ok", 2)) return no(n > 3 ? text + 3 : "no answer");
  struct cmsghdr *h = CMSG_FIRSTHDR(&m);
  if (fd) {
    *fd = -1;
    if (h && h->cmsg_level == SOL_SOCKET && h->cmsg_type == SCM_RIGHTS && h->cmsg_len == CMSG_LEN(sizeof(int))) memcpy(fd, CMSG_DATA(h), sizeof(int));
  }
  return 0;
}

/* the open /dev/fuse to libfuse, the way it expects it: one byte */
static int hand_over(int to, int fd) {
  char byte = 0;
  union { struct cmsghdr h; char room[CMSG_SPACE(sizeof(int))]; } c;
  memset(&c, 0, sizeof c);
  struct iovec v = { &byte, 1 };
  struct msghdr m = { .msg_iov = &v, .msg_iovlen = 1, .msg_control = &c, .msg_controllen = sizeof c };
  struct cmsghdr *h = CMSG_FIRSTHDR(&m);
  h->cmsg_level = SOL_SOCKET;
  h->cmsg_type = SCM_RIGHTS;
  h->cmsg_len = CMSG_LEN(sizeof(int));
  memcpy(CMSG_DATA(h), &fd, sizeof(int));
  return sendmsg(to, &m, MSG_NOSIGNAL) == 1 ? 0 : no("nobody waits for the result");
}

int main(int argc, char **argv) {
  static const struct option names[] = { { "unmount", 0, 0, 'u' }, { "quiet", 0, 0, 'q' }, { "lazy", 0, 0, 'z' }, { "options", 1, 0, 'o' }, { "version", 0, 0, 'V' }, { "help", 0, 0, 'h' }, { 0 } };
  const char *options = "";
  int o, away = 0;
  while ((o = getopt_long(argc, argv, "uqzo:Vh", names, NULL)) != -1) switch (o) {
    case 'u': away = 1; break;
    case 'q': quiet = 1; break;
    case 'z': break;
    case 'o': options = optarg; break;
    case 'V': puts("fusermount3 version: PrivOS (it mounts nothing but /run/user/UID/doc)"); return 0;
    default: return no("[-u] [-q] [-z] [-o OPTIONS] PLACE");
  }
  if (optind != argc - 1) return no("which place?");
  char place[64], real[PATH_MAX], *up;
  snprintf(place, sizeof place, "/run/user/%u/doc", (unsigned)getuid());
  /* (the place itself may be a file system without its program: nothing can be asked of it, only the folder around it) */
  if (strcmp(argv[optind], place) && !(realpath(argv[optind], real) && !strcmp(real, place)))
    return no("PrivOS mounts file systems of programs only where apps find the files that were chosen for them");
  if (away) return ask("umount", NULL);

  up = getenv("_FUSE_COMMFD");
  char *end;
  long to = up ? strtol(up, &end, 10) : -1;
  if (!up || *end || to < 0 || to > INT_MAX || fcntl(to, F_GETFD) < 0) return no("only libfuse can use this");
  int fd;
  if (ask("mount", &fd)) return 1;
  if (fd < 0) return no("no file system came back");
  if (hand_over(to, fd)) { ask("umount", NULL); return 1; }
  close(fd);
  if (!strstr(options, "auto_unmount")) return 0;

  /* stay until the program has ended, whatever way it ended, and clean up behind it */
  switch (fork()) { case -1: return 1; case 0: break; default: return 0; }
  setsid();
  if (chdir("/")) return 1;
  for (int s = 1; s < 32; s++) if (s != SIGKILL && s != SIGSTOP && s != SIGCHLD) signal(s, SIG_IGN);
  int nothing = open("/dev/null", O_RDWR);
  for (int i = 0; i < 3; i++) if (i != to) dup2(nothing, i);
  quiet = 1;
  char byte;
  while (recv(to, &byte, 1, 0) > 0 || errno == EINTR) errno = 0;
  ask("umount", NULL);
  return 0;
}
