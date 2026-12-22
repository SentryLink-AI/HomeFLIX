/*
 * Workaround for a deadlock of NTFS/exFAT (FUSE) drives on NVIDIA Jetson kernels (L4T 4.9, JetPack 4.x).
 *
 * The Jetson kernel carries Android's FUSE_CANONICAL_PATH patch: on some file operations it asks the
 * FUSE daemon for a file's "canonical path" (opcode 2016). ntfs-3g doesn't know that request and
 * answers ENOSYS. The patched kernel ignores the error and calls kern_path() on the reply buffer,
 * an uninitialized page. When that stale page happens to hold a path on the same FUSE mount, the
 * lookup needs the daemon, which is still busy sending this very reply: the daemon and everything
 * reading the drive hang forever.
 *
 * This preload library answers opcode 2016 itself with a path that doesn't exist (and isn't on a FUSE
 * filesystem). kern_path() fails cleanly with ENOENT, the kernel falls back to the normal path, and
 * the stale buffer is never read. Every other request goes to ntfs-3g untouched.
 *
 * Build: gcc -O2 -shared -fPIC -o ntfs3g-canonical-fix.so ntfs3g-canonical-fix.c -ldl
 * Use:   LD_PRELOAD=/path/ntfs3g-canonical-fix.so ntfs-3g ...   (linux-setup/jetson-fuse-fix/install.sh)
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/uio.h>
#include <syslog.h>
#include <unistd.h>

#define FUSE_CANONICAL_PATH 2016

struct fuse_in_header { uint32_t len, opcode; uint64_t unique, nodeid; uint32_t uid, gid, pid, padding; };
struct fuse_out_header { uint32_t len; int32_t error; uint64_t unique; };

static const char NO_PATH[] = "/proc/homeflix-no-canonical-path";
static signed char fd_kind[1024];   /* 0 unknown, 1 /dev/fuse, -1 something else */
static unsigned long answered;

static int is_fuse(int fd) {
    if (fd < 0 || fd >= (int)sizeof fd_kind) return 0;
    if (!fd_kind[fd]) {
        char link[64], target[32];
        snprintf(link, sizeof link, "/proc/self/fd/%d", fd);
        ssize_t n = readlink(link, target, sizeof target - 1);
        target[n > 0 ? n : 0] = 0;
        fd_kind[fd] = strcmp(target, "/dev/fuse") == 0 ? 1 : -1;
    }
    return fd_kind[fd] == 1;
}

/* Returns 1 if the request in buf was a canonical-path request that has been answered here. */
static int handled(int fd, const void *buf, ssize_t r) {
    if (r < (ssize_t)sizeof(struct fuse_in_header) || !is_fuse(fd)) return 0;
    const struct fuse_in_header *in = buf;
    if (in->opcode != FUSE_CANONICAL_PATH) return 0;
    struct fuse_out_header out = { sizeof out + sizeof NO_PATH, 0, in->unique };
    struct iovec v[2] = { { &out, sizeof out }, { (void *)NO_PATH, sizeof NO_PATH } };
    if (writev(fd, v, 2) < 0) return 0;   /* couldn't answer: let ntfs-3g reply as before */
    if (++answered <= 3 || answered % 10000 == 0)
        syslog(LOG_INFO, "homeflix ntfs-3g fix: answered %lu canonical-path request(s)", answered);
    /* Closing a fd (fd reuse) is rare in ntfs-3g; re-check the kind if it ever changes. */
    return 1;
}

static ssize_t (*real_read)(int, void *, size_t);
static ssize_t (*real_read_chk)(int, void *, size_t, size_t);

ssize_t read(int fd, void *buf, size_t count) {
    if (!real_read) real_read = (ssize_t (*)(int, void *, size_t))dlsym(RTLD_NEXT, "read");
    for (;;) {
        ssize_t r = real_read(fd, buf, count);
        if (!handled(fd, buf, r)) return r;
    }
}

ssize_t __read_chk(int fd, void *buf, size_t count, size_t buflen) {
    if (!real_read_chk) real_read_chk = (ssize_t (*)(int, void *, size_t, size_t))dlsym(RTLD_NEXT, "__read_chk");
    for (;;) {
        ssize_t r = real_read_chk(fd, buf, count, buflen);
        if (!handled(fd, buf, r)) return r;
    }
}
