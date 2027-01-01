#[cfg(feature = "unchecked")]
#[path = "fast.rs"]
mod tuned;
#[cfg(not(feature = "unchecked"))]
#[path = "safe.rs"]
mod tuned;
mod serve;
mod world;
use std::time::Instant;
use world::*;

// sim|fast <players> <grid> <ticks> [hash]: plays the bots without a network.
fn sim(players: usize, grid: i32, ticks: usize, check: bool, fast: bool) {
    let mut world = World::new(players, grid);
    let mut inputs = vec![Input::default(); players];
    let mut clients: Vec<Client> = (0..players).map(|_| Client::default()).collect();
    let mut out: Vec<Vec<u8>> = vec![Vec::new(); players];
    let (mut hash, mut bytes, mut steps, mut views) = (0xcbf29ce484222325u64, 0u64, 0u64, 0u64);
    let mut sight = tuned::Sight::new(players);
    let mut known = vec![tuned::Known::default(); players];
    let mut times = Vec::with_capacity(ticks);
    for _ in 0..ticks {
        for i in 0..players { inputs[i] = bot(i, world.tick) }
        let began = Instant::now();
        world.step(&inputs);
        let stepped = Instant::now();
        if fast { world.look(&mut sight) }
        for i in 0..players {
            out[i].clear();
            if fast { unsafe { world.view_fast(&mut sight, i, &mut known[i], &mut out[i]) } } else { world.view(i, &mut clients[i], &mut out[i]) }
        }
        let done = Instant::now();
        steps += (stepped - began).as_nanos() as u64; views += (done - stepped).as_nanos() as u64;
        times.push((done - began).as_nanos() as u64);
        for frame in &out {
            bytes += frame.len() as u64;
            if check { for &b in frame { hash = (hash ^ b as u64).wrapping_mul(0x100000001b3) } }
        }
    }
    times.sort_unstable();
    println!("{{\"hash\":\"{hash:x}\",\"bytes\":{bytes},\"kills\":{},\"stepUs\":{},\"viewUs\":{},\"p50Us\":{},\"p99Us\":{}}}", world.score.iter().sum::<u32>(),
        steps / ticks as u64 / 1000, views / ticks as u64 / 1000, times[ticks / 2] / 1000, times[ticks * 99 / 100] / 1000);
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let number = |i: usize| args[i].parse::<usize>().unwrap();
    if args[0] == "serve" { return serve::serve(number(1) as u16, number(2), number(3) as i32, number(4) as u64, number(5)) }
    sim(number(1), number(2) as i32, number(3), args.len() > 4, args[0] == "fast");
}
