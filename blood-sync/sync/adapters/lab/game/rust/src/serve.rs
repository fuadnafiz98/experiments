// serve <port> <players> <grid> <hz> <ticks>: waits for every player, then plays over TCP with io_uring on one thread.
use crate::{fast::Scratch, world::*};
use io_uring::{cqueue, opcode, squeue, types, IoUring};
use std::{os::fd::AsRawFd, sync::atomic::{AtomicU16, Ordering}, time::{Duration, Instant}};

const COUNT: u16 = 128;
const SIZE: usize = 16384;
const ACCEPT: u64 = 1 << 60;
const SEND: u64 = 1 << 61;
const FULL: usize = 65536;

struct Conn { fd: i32, rest: Vec<u8>, out: Vec<u8>, flight: Option<Vec<u8>>, from: usize }
struct Pool { ring: *mut types::BufRingEntry, mem: *mut u8, tail: u16 }
impl Pool {
    fn give(&mut self, id: u16) {
        unsafe { let e = &mut *self.ring.add((self.tail & (COUNT - 1)) as usize); e.set_addr(self.mem.add(id as usize * SIZE) as u64); e.set_len(SIZE as u32); e.set_bid(id) }
        self.tail = self.tail.wrapping_add(1);
    }
    fn publish(&self) { unsafe { (*(types::BufRingEntry::tail(self.ring) as *const AtomicU16)).store(self.tail, Ordering::Release) } }
}

fn push(ring: &mut IoUring, e: squeue::Entry) { while unsafe { ring.submission().push(&e) }.is_err() { ring.submit().unwrap(); } }
fn listen(ring: &mut IoUring, fd: i32, slot: usize) { push(ring, opcode::RecvMulti::new(types::Fd(fd), 0).build().user_data(slot as u64)) }
fn send(ring: &mut IoUring, c: &mut Conn, slot: usize) {
    if c.flight.is_some() || c.out.is_empty() || c.fd < 0 { return }
    let b = std::mem::take(&mut c.out);
    c.from = 0;
    push(ring, opcode::Send::new(types::Fd(c.fd), b.as_ptr(), b.len() as u32).flags(libc::MSG_NOSIGNAL).build().user_data(SEND | slot as u64));
    c.flight = Some(b);
}

pub fn serve(port: u16, players: usize, grid: i32, hz: u64, ticks: usize) {
    let l = std::net::TcpListener::bind(("127.0.0.1", port)).unwrap();
    unsafe { libc::listen(l.as_raw_fd(), 1024) };
    let mut ring: IoUring = IoUring::builder().setup_single_issuer().setup_defer_taskrun().setup_cqsize(8192).build(1024).unwrap();
    let map = |n: usize| unsafe { let p = libc::mmap(std::ptr::null_mut(), n, libc::PROT_READ | libc::PROT_WRITE, libc::MAP_PRIVATE | libc::MAP_ANONYMOUS, -1, 0); assert!(p != libc::MAP_FAILED); p };
    let mut pool = Pool { ring: map(4096) as *mut _, mem: map(COUNT as usize * SIZE) as *mut u8, tail: 0 };
    unsafe { ring.submitter().register_buf_ring_with_flags(pool.ring as u64, COUNT, 0, 0).unwrap() };
    for i in 0..COUNT { pool.give(i) }
    pool.publish();
    push(&mut ring, opcode::AcceptMulti::new(types::Fd(l.as_raw_fd())).build().user_data(ACCEPT));

    let mut world = World::new(players, grid);
    let mut scratch = Scratch::new(players);
    let mut inputs = vec![Input::default(); players];
    let mut clients: Vec<Client> = (0..players).map(|_| Client::default()).collect();
    let mut conns: Vec<Conn> = Vec::with_capacity(players);
    let period = Duration::from_nanos(1_000_000_000 / hz);
    let mut due: Option<Instant> = None;
    let (mut work, mut late) = (Vec::with_capacity(ticks), Vec::with_capacity(ticks));
    let mut skipped = 0u64;
    println!("ready");
    loop {
        pool.publish();
        let r = if let Some(t) = due {
            // Waiting for one event, even for no time at all, is what makes the kernel hand over what has arrived.
            let left = t.saturating_duration_since(Instant::now());
            let ts = types::Timespec::from(left);
            ring.submitter().submit_with_args(1, &types::SubmitArgs::new().timespec(&ts))
        } else { ring.submit_and_wait(1) };
        if let Err(e) = r { assert!([libc::ETIME, libc::EINTR, libc::EBUSY].contains(&e.raw_os_error().unwrap()), "{e}") }
        let mut heard = 0;
        while let Some(c) = { let c = ring.completion().next(); c } {
            let (data, res, flags) = (c.user_data(), c.result(), c.flags());
            if data & ACCEPT != 0 {
                if res >= 0 && conns.len() < players {
                    let one: i32 = 1;
                    unsafe { libc::setsockopt(res, libc::IPPROTO_TCP, libc::TCP_NODELAY, &one as *const _ as _, 4) };
                    conns.push(Conn { fd: res, rest: Vec::new(), out: Vec::new(), flight: None, from: 0 });
                    listen(&mut ring, res, conns.len() - 1);
                    if conns.len() == players { println!("play"); due = Some(Instant::now() + period) }
                }
                if !cqueue::more(flags) { push(&mut ring, opcode::AcceptMulti::new(types::Fd(l.as_raw_fd())).build().user_data(ACCEPT)) }
                continue
            }
            let slot = (data & 0xffff_ffff) as usize;
            let conn = &mut conns[slot];
            if data & SEND == 0 { heard += 1 }
            if data & SEND != 0 {
                let mut b = conn.flight.take().unwrap();
                if res <= 0 { continue }
                conn.from += res as usize;
                if conn.from < b.len() {
                    push(&mut ring, opcode::Send::new(types::Fd(conn.fd), unsafe { b.as_ptr().add(conn.from) }, (b.len() - conn.from) as u32).flags(libc::MSG_NOSIGNAL).build().user_data(SEND | slot as u64));
                    conn.flight = Some(b);
                    continue
                }
                if conn.out.is_empty() { b.clear(); conn.out = b } else { send(&mut ring, conn, slot) }
                continue
            }
            if res <= 0 {
                if res == -libc::ENOBUFS { listen(&mut ring, conn.fd, slot) }
                else if conn.fd >= 0 { unsafe { libc::close(conn.fd) }; conn.fd = -1 }
                continue
            }
            let id = cqueue::buffer_select(flags).unwrap();
            conn.rest.extend_from_slice(unsafe { std::slice::from_raw_parts(pool.mem.add(id as usize * SIZE), res as usize) });
            pool.give(id);
            let whole = conn.rest.len() & !3;
            if whole > 0 {
                let b = &conn.rest[whole - 4..whole];
                inputs[slot] = Input { dx: b[0] as i8, dy: b[1] as i8, aim: b[2], fire: b[3] };
                conn.rest.drain(..whole);
            }
            if !cqueue::more(flags) { listen(&mut ring, conn.fd, slot) }
        }
        let Some(t) = due else { continue };
        let now = Instant::now();
        // Every input that has arrived counts, so a tick waits until a pass brings none. A player sends one per frame.
        if now < t || heard > 0 { continue }
        late.push((now - t).as_nanos() as u64);
        world.step(&inputs);
        for i in 0..players {
            let conn = &mut conns[i];
            if conn.fd < 0 { continue }
            if conn.out.len() > FULL { skipped += 1; continue }
            unsafe { world.view_fast(&mut scratch, i, &mut clients[i], &mut conn.out) };
            send(&mut ring, conn, i);
        }
        // The sends belong to the tick, whichever way the ring hands them over.
        pool.publish();
        if let Err(e) = ring.submit() { assert!([libc::EINTR, libc::EBUSY].contains(&e.raw_os_error().unwrap()), "{e}") }
        work.push(now.elapsed().as_nanos() as u64);
        due = Some(t + period);
        if work.len() == ticks { break }
    }
    work.sort_unstable(); late.sort_unstable();
    println!("{{\"workP50Us\":{},\"workP99Us\":{},\"lateP50Us\":{},\"lateP99Us\":{},\"skipped\":{skipped}}}", work[ticks / 2] / 1000, work[ticks * 99 / 100] / 1000, late[ticks / 2] / 1000, late[ticks * 99 / 100] / 1000);
}
