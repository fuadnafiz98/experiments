// serve <port> <players> <grid> <hz> <ticks>: waits for every player, then plays over TCP on one thread.
// Every tick reads what each player has sent, plays, and writes to each player. Nothing happens in between.
use crate::{fast::*, world::*};
use socket2::SockRef;
use std::{io::{ErrorKind, Read, Write}, net::{TcpListener, TcpStream}, thread, time::{Duration, Instant}};

/// The most a player may have waiting before they miss a frame.
const FULL: usize = 65536;
/// Linux sends what we have received along with the next frame, as long as that goes out within 40 ms. Once it does not,
/// Linux acknowledges every input on its own. That costs about 13 ms a tick with 6,000 players, which keeps a slow server slow.
const SLOW: Duration = Duration::from_millis(36);

/// `unsent` is what did not fit last time.
struct Conn { stream: TcpStream, open: bool, rest: [u8; 4], kept: usize, unsent: Vec<u8> }

impl Conn {
    /// The last whole input that has arrived.
    fn hear(&mut self, input: &mut Input) {
        let mut buffer = [0; 1024];
        loop {
            buffer[..4].copy_from_slice(&self.rest);
            match self.stream.read(&mut buffer[self.kept..]) {
                Ok(0) => return self.open = false,
                Ok(size) => {
                    let (size, room) = (self.kept + size, buffer.len());
                    let whole = size & !3;
                    if whole > 0 {
                        let b = &buffer[whole - 4..whole];
                        *input = Input { dx: b[0] as i8, dy: b[1] as i8, aim: b[2], fire: b[3] };
                    }
                    self.kept = size - whole;
                    self.rest[..self.kept].copy_from_slice(&buffer[whole..size]);
                    if size < room { return }
                }
                Err(e) if e.kind() == ErrorKind::WouldBlock => return,
                Err(e) if e.kind() == ErrorKind::Interrupted => {}
                Err(_) => return self.open = false,
            }
        }
    }

    /// Writes what fits. The rest goes out with the next tick.
    fn tell(&mut self, out: &[u8]) {
        let mut from = 0;
        while from < out.len() {
            match self.stream.write(&out[from..]) {
                Ok(size) => from += size,
                Err(e) if e.kind() == ErrorKind::WouldBlock => break,
                Err(e) if e.kind() == ErrorKind::Interrupted => {}
                Err(_) => { self.open = false; break }
            }
        }
        self.unsent.clear();
        self.unsent.extend_from_slice(&out[from..]);
    }
}

pub fn serve(port: u16, players: usize, grid: i32, hz: u64, ticks: usize) {
    let listener = TcpListener::bind(("127.0.0.1", port)).unwrap();
    let mut world = World::new(players, grid);
    let mut sight = Sight::new(players);
    let mut inputs = vec![Input::default(); players];
    let mut clients = vec![Known::default(); players];
    let mut out = Vec::new();
    println!("ready");
    let mut conns: Vec<Conn> = (0..players).map(|_| {
        let (stream, _) = listener.accept().unwrap();
        stream.set_nodelay(true).unwrap();
        stream.set_nonblocking(true).unwrap();
        Conn { stream, open: true, rest: [0; 4], kept: 0, unsent: Vec::new() }
    }).collect();
    println!("play");

    let period = Duration::from_nanos(1_000_000_000 / hz);
    let mut due = Instant::now() + period;
    let (mut work, mut late) = (Vec::with_capacity(ticks), Vec::with_capacity(ticks));
    let (mut skipped, mut last) = (0, due);
    for _ in 0..ticks {
        thread::sleep(due.saturating_duration_since(Instant::now()));
        let now = Instant::now();
        late.push((now - due).as_micros());
        // After a slow tick, ask for acknowledgements to go along with the frames again.
        if now - last > SLOW { for conn in &conns { let _ = SockRef::from(&conn.stream).set_tcp_quickack(false); } }
        last = now;
        for (conn, input) in conns.iter_mut().zip(&mut inputs) { if conn.open { conn.hear(input) } }
        world.step(&inputs);
        world.look(&mut sight);
        for (i, (conn, client)) in conns.iter_mut().zip(&mut clients).enumerate() {
            if !conn.open { continue }
            out.clear();
            out.extend_from_slice(&conn.unsent);
            if out.len() > FULL { skipped += 1 } else { world.view_fast(&mut sight, i, client, &mut out) }
            conn.tell(&out);
        }
        work.push(now.elapsed().as_micros());
        due += period;
    }
    work.sort_unstable(); late.sort_unstable();
    println!("{{\"workP50Us\":{},\"workP99Us\":{},\"lateP50Us\":{},\"lateP99Us\":{},\"skipped\":{skipped}}}", work[ticks / 2], work[ticks * 99 / 100], late[ticks / 2], late[ticks * 99 / 100]);
}
