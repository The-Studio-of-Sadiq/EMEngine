/* Windows (MinGW-w64) compatibility shim for building unmodified nec2c 1.3.1.
   Written for EMEngine; MIT. The upstream sources are not edited. */
#ifndef EMENGINE_NEC2C_WIN_COMPAT_H
#define EMENGINE_NEC2C_WIN_COMPAT_H
#include <time.h>
#include <signal.h>
struct tms { clock_t tms_utime, tms_stime, tms_cutime, tms_cstime; };
static inline clock_t times(struct tms *b)
{ b->tms_utime = clock(); b->tms_stime = 0; b->tms_cutime = 0; b->tms_cstime = 0; return b->tms_utime; }
#ifndef _SC_CLK_TCK
#define _SC_CLK_TCK 2
#endif
#define sysconf(name) ((long)CLOCKS_PER_SEC)
struct sigaction { void (*sa_handler)(int); int sa_mask; int sa_flags; };
#define sigemptyset(set) (*(set) = 0)
static inline int sigaction(int sig, const struct sigaction *act, struct sigaction *old)
{ void (*prev)(int) = signal(sig, act->sa_handler); if (old) old->sa_handler = prev; return prev == SIG_ERR ? -1 : 0; }
#endif
