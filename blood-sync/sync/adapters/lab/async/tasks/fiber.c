#if !defined(__x86_64__) || !defined(__linux__)
#error "fibers need Linux on x86-64"
#endif
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>

enum { STACK = 1 << 20, PAGE = 4096, FRESH = 64 };
typedef struct {
    uint8_t *sp, *image;
    uint32_t used, room;
    uint64_t argument, wants;
    uint32_t done, live;
} Fiber;

extern __thread uint64_t __blood_arena_wm __attribute__((visibility("hidden")));
extern __thread void *__blood_active_scope __attribute__((visibility("hidden")));
extern void fiber_main(uint64_t argument);
void fiber_switch(uint8_t **save, uint8_t *load);
__asm__(
    ".text\n.globl fiber_switch\n.type fiber_switch,@function\nfiber_switch:\n"
    "  pushq %rbp\n  pushq %rbx\n  pushq %r12\n  pushq %r13\n  pushq %r14\n  pushq %r15\n"
    "  movq %rsp, (%rdi)\n  movq %rsi, %rsp\n"
    "  popq %r15\n  popq %r14\n  popq %r13\n  popq %r12\n  popq %rbx\n  popq %rbp\n  ret\n"
    ".size fiber_switch, .-fiber_switch\n");

static _Thread_local Fiber *fibers;
static _Thread_local uint64_t count, current, resident, arena;
static _Thread_local void *scope;
static _Thread_local uint8_t *home, *top;
static _Thread_local const uint8_t *given, *written;
static _Thread_local size_t given_size, written_size;

static void fail(const char *why) { fprintf(stderr, "fiber: %s\n", why); abort(); }

static void begin(void) {
    fiber_main(fibers[current - 1].argument);
    fibers[current - 1].done = 1;
    fiber_switch(&fibers[current - 1].sp, home);
    fail("resumed after it ended");
}

uint64_t fiber_spawn(uint64_t slot, uint64_t argument) {
    if (!top) {
        uint8_t *low = mmap(0, STACK + PAGE, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE, -1, 0);
        if (low == MAP_FAILED || mprotect(low, PAGE, PROT_NONE)) fail("no stack");
        top = low + PAGE + STACK;
    }
    if (current) fail("spawned from inside a fiber");
    if (slot >= count) {
        uint64_t more = count ? count * 2 : 64;
        while (more <= slot) more *= 2;
        fibers = realloc(fibers, more * sizeof(Fiber));
        if (!fibers) fail("out of memory");
        memset(fibers + count, 0, (more - count) * sizeof(Fiber));
        count = more;
    }
    Fiber *f = &fibers[slot];
    if (f->live) fail("slot in use");
    f->image = calloc(1, FRESH);
    if (!f->image) fail("out of memory");
    ((uint64_t *)f->image)[6] = (uint64_t)begin;
    f->used = f->room = FRESH;
    f->sp = top - FRESH;
    f->argument = argument;
    f->done = 0;
    f->live = 1;
    return slot + 1;
}

uint64_t fiber_resume(uint64_t id, const uint8_t *data, size_t size) {
    if (!id || id > count || !fibers[id - 1].live || current) fail("bad resume");
    Fiber *f = &fibers[id - 1];
    if (resident != id) {
        if (resident) {
            Fiber *r = &fibers[resident - 1];
            r->used = top - r->sp;
            if (r->used > r->room || r->used * 4 < r->room) {
                free(r->image);
                r->image = malloc(r->used);
                if (!r->image) fail("out of memory");
                r->room = r->used;
            }
            memcpy(r->image, r->sp, r->used);
        }
        memcpy(top - f->used, f->image, f->used);
        resident = id;
    }
    arena = __blood_arena_wm;
    scope = __blood_active_scope;
    given = data;
    given_size = size;
    current = id;
    fiber_switch(&home, f->sp);
    current = 0;
    if (given_size) fail("left data unread");
    if (!f->done) return f->wants;
    free(f->image);
    f->image = 0;
    f->live = 0;
    resident = 0;
    return 0;
}

uint64_t fiber_park(uint64_t wants) {
    if (!current) fail("parked outside a fiber");
    if (__blood_arena_wm != arena) fail("parked while an arena is in use");
    if (__blood_active_scope != scope) fail("parked inside a scope");
    fibers[current - 1].wants = wants;
    fiber_switch(&fibers[current - 1].sp, home);
    return given_size;
}

uint64_t fiber_take(uint8_t *into, size_t size) {
    if (!current || size < given_size) fail("took data it was not given");
    size = given_size;
    memcpy(into, given, size);
    given_size = 0;
    return size;
}

void fiber_write(uint64_t kind, const uint8_t *data, size_t size) {
    if (!size) return;
    written = data;
    written_size = size;
    fiber_park(kind | size);
}

uint64_t fiber_collect(uint8_t *into, size_t size) {
    if (current || size != written_size) fail("collected data that was not written");
    memcpy(into, written, size);
    written_size = 0;
    return size;
}
