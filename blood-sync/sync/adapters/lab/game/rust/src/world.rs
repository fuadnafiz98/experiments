// The rules of the arena. ../blood/world.blood does exactly the same, step by step,
// so that both servers send the same bytes for the same input.

pub const CELL: u32 = 12;
pub const SEE: i32 = 4;
pub const SEE2: i32 = 1 << 28;
pub const MOST: usize = 64;
pub const PUSH2: i32 = 1024 * 1024;
pub const HIT2: i32 = 700 * 700;
pub const RELOAD: u8 = 8;

#[derive(Clone, Copy, Default)]
pub struct Input { pub dx: i8, pub dy: i8, pub aim: u8, pub fire: u8 }
#[derive(Clone, Copy, Default)]
pub struct Seen { pub id: u32, pub x: u16, pub y: u16, pub aim: u8, pub state: u8 }
#[derive(Clone, Copy)]
pub struct Bullet { x: i32, y: i32, vx: i32, vy: i32, owner: u32, life: u32 }

#[derive(Default)]
pub struct Client { pub known: Vec<Seen>, pub next: Vec<Seen> }

pub struct World {
    pub side: i32, pub tick: u32, pub random: u64,
    pub x: Vec<i32>, pub y: Vec<i32>, pub vx: Vec<i32>, pub vy: Vec<i32>, pub hp: Vec<i32>, pub aim: Vec<u8>, pub cool: Vec<u8>, pub score: Vec<u32>,
    pub bullets: Vec<Bullet>,
    pub starts: Vec<u32>, pub cells: Vec<u32>, pub gx: Vec<i32>, pub gy: Vec<i32>, pub gid: Vec<u32>,
    pub keys: Vec<u64>, pub edge: Vec<u64>, pub chosen: Vec<u64>,
}

fn mix(mut z: u64) -> u64 {
    z = z.wrapping_add(0x9e3779b97f4a7c15);
    z = (z ^ (z >> 30)).wrapping_mul(0xbf58476d1ce4e5b9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94d049bb133111eb);
    z ^ (z >> 31)
}

pub fn bot(i: usize, tick: u32) -> Input {
    let h = mix(((i as u64) << 32) | (tick >> 4) as u64);
    Input { dx: h as i8, dy: (h >> 8) as i8, aim: ((h >> 16) as u32).wrapping_add(tick.wrapping_mul(3)) as u8, fire: ((h >> 24) & 1) as u8 }
}

fn direction(aim: u8) -> (i32, i32) {
    let k = (aim & 63) as i32;
    match aim >> 6 { 0 => (64 - k, k), 1 => (-k, 64 - k), 2 => (k - 64, -k), _ => (k, k - 64) }
}

fn varint(out: &mut Vec<u8>, mut v: u32) {
    while v >= 128 { out.push(v as u8 | 128); v >>= 7 }
    out.push(v as u8);
}
pub fn zigzag(v: i32) -> u32 { ((v << 1) ^ (v >> 31)) as u32 }

impl World {
    pub fn new(players: usize, grid: i32) -> World {
        let side = grid << CELL;
        let mut w = World { side, tick: 0, random: 1, x: vec![0; players], y: vec![0; players], vx: vec![0; players], vy: vec![0; players],
            hp: vec![100; players], aim: vec![0; players], cool: vec![0; players], score: vec![0; players], bullets: Vec::new(),
            starts: vec![0; (grid * grid) as usize + 1], cells: vec![0; players], gx: vec![0; players + 8], gy: vec![0; players + 8], gid: vec![0; players + 8],
            keys: vec![0; players], edge: Vec::new(), chosen: Vec::new() };
        for i in 0..players { let (x, y) = w.spot(); w.x[i] = x; w.y[i] = y }
        w
    }
    fn spot(&mut self) -> (i32, i32) {
        self.random = self.random.wrapping_add(1);
        let h = mix(self.random);
        let side = self.side as u64;
        (((h & 0xffff_ffff) * side >> 32) as i32, ((h >> 32) * side >> 32) as i32)
    }

    // Counting sort of the players by cell, with their positions laid out in cell order.
    fn sort(&mut self) {
        let grid = self.side >> CELL;
        let n = self.x.len();
        self.starts.fill(0);
        for i in 0..n {
            let c = (self.y[i] >> CELL) * grid + (self.x[i] >> CELL);
            self.cells[i] = c as u32;
            let s = self.starts[c as usize + 1]; self.starts[c as usize + 1] = s + 1;
        }
        let mut sum = 0;
        for s in &mut self.starts { sum += *s; *s = sum }
        // starts[c + 1] is the end of cell c. Filling backwards turns starts[c + 1] into the start of cell c.
        for i in (0..n).rev() {
            let c = self.cells[i] as usize + 1;
            let q = self.starts[c] - 1;
            self.starts[c] = q;
            let q = q as usize;
            self.gx[q] = self.x[i]; self.gy[q] = self.y[i]; self.gid[q] = i as u32;
        }
        self.starts.copy_within(1.., 0);
        let last = self.starts.len() - 1;
        self.starts[last] = n as u32;
    }

    // The players in cells x0..=x1 of one row.
    #[inline(always)]
    pub fn row(&self, grid: i32, y: i32, x0: i32, x1: i32) -> (usize, usize) {
        (self.starts[(y * grid + x0) as usize] as usize, self.starts[(y * grid + x1 + 1) as usize] as usize)
    }

    pub fn step(&mut self, inputs: &[Input]) {
        self.tick += 1;
        let (side, grid, n) = (self.side, self.side >> CELL, self.x.len());
        let inputs = &inputs[..n];
        for i in 0..n {
            let input = inputs[i];
            let vx = self.vx[i] + ((input.dx as i32 * 4 - self.vx[i]) >> 2);
            let vy = self.vy[i] + ((input.dy as i32 * 4 - self.vy[i]) >> 2);
            self.vx[i] = vx; self.vy[i] = vy;
            let (x, y) = ((self.x[i] + vx).clamp(0, side - 1), (self.y[i] + vy).clamp(0, side - 1));
            self.x[i] = x; self.y[i] = y; self.aim[i] = input.aim;
            if self.cool[i] > 0 { let c = self.cool[i] - 1; self.cool[i] = c }
            else if input.fire & 1 != 0 {
                self.cool[i] = RELOAD;
                let (dx, dy) = direction(input.aim);
                self.bullets.push(Bullet { x, y, vx: dx * 12, vy: dy * 12, owner: i as u32, life: 24 });
            }
        }
        self.sort();
        for y in 0..grid { for x in 0..grid {
            let (from, to) = self.row(grid, y, x, x);
            if from == to { continue }
            let (x0, x1) = ((x - 1).max(0), (x + 1).min(grid - 1));
            for p in from..to {
                let (px, py) = (self.gx[p], self.gy[p]);
                let (mut ax, mut ay) = (0, 0);
                for near in (y - 1).max(0)..=(y + 1).min(grid - 1) {
                    let (a, b) = self.row(grid, near, x0, x1);
                    for (x, y) in self.gx[a..b].iter().zip(&self.gy[a..b]) {
                        let (dx, dy) = (px - x, py - y);
                        if dx * dx + dy * dy < PUSH2 { ax += dx >> 3; ay += dy >> 3 }
                    }
                }
                let i = self.gid[p] as usize;
                self.x[i] = (px + ax).clamp(0, side - 1); self.y[i] = (py + ay).clamp(0, side - 1);
            }
        } }
        self.sort();
        let mut b = 0;
        while b < self.bullets.len() {
            let mut s = self.bullets[b];
            s.x += s.vx; s.y += s.vy; s.life -= 1;
            if s.life == 0 || s.x < 0 || s.y < 0 || s.x >= side || s.y >= side { self.bullets.swap_remove(b); continue }
            let (cx, cy) = (s.x >> CELL, s.y >> CELL);
            let (x0, x1) = ((cx - 1).max(0), (cx + 1).min(grid - 1));
            let mut hit = u32::MAX;
            'search: for near in (cy - 1).max(0)..=(cy + 1).min(grid - 1) {
                let (a, z) = self.row(grid, near, x0, x1);
                for ((x, y), id) in self.gx[a..z].iter().zip(&self.gy[a..z]).zip(&self.gid[a..z]) {
                    let (dx, dy) = (s.x - x, s.y - y);
                    if dx * dx + dy * dy < HIT2 && *id != s.owner { hit = *id; break 'search }
                }
            }
            if hit == u32::MAX { self.bullets[b] = s; b += 1; continue }
            self.bullets.swap_remove(b);
            let t = hit as usize;
            let hp = self.hp[t] - 25;
            self.hp[t] = hp;
            if hp <= 0 {
                let o = s.owner as usize;
                let score = self.score[o] + 1; self.score[o] = score;
                self.hp[t] = 100;
                let (x, y) = self.spot(); self.x[t] = x; self.y[t] = y;
            }
        }
    }

    // What this player sees now, as the difference from what they saw last time.
    pub fn view(&mut self, i: usize, client: &mut Client, out: &mut Vec<u8>) {
        let grid = self.side >> CELL;
        let (px, py) = (self.x[i], self.y[i]);
        let (cx, cy) = (px >> CELL, py >> CELL);
        let (x0, x1) = ((cx - SEE).max(0), (cx + SEE).min(grid - 1));
        let mut found = 0;
        for y in (cy - SEE).max(0)..=(cy + SEE).min(grid - 1) {
            let (a, b) = self.row(grid, y, x0, x1);
            for q in a..b {
                let (dx, dy) = (px - self.gx[q], py - self.gy[q]);
                let d = dx * dx + dy * dy;
                self.keys[found] = (d as u64) << 32 | q as u64;
                found += (d < SEE2) as usize;
            }
        }
        self.chosen.clear();
        // The nearest 64: count by distance, take whole bands, and sort only the band on the border.
        let mut limit = u64::MAX;
        if found > MOST {
            let mut bands = [0u32; 256];
            for k in 0..found { bands[(self.keys[k] >> 52) as usize & 255] += 1 }
            let (mut band, mut total) = (0, 0);
            while total + bands[band] <= MOST as u32 { total += bands[band]; band += 1 }
            let want = MOST - total as usize;
            if want == 0 { limit = (band as u64) << 52 }
            else {
                self.edge.clear();
                for k in 0..found { let key = self.keys[k]; if (key >> 52) as usize == band { self.edge.push(key) } }
                self.edge.sort_unstable();
                limit = self.edge[want];
            }
        }
        for k in 0..found {
            let key = self.keys[k];
            if key < limit { let q = key as u32; self.chosen.push((self.gid[q as usize] as u64) << 32 | q as u64) }
        }
        self.chosen.sort_unstable();

        let start = out.len();
        out.extend_from_slice(&[0; 4]);
        out.extend_from_slice(&self.tick.to_le_bytes());
        client.next.clear();
        let (mut k, mut before) = (0, 0);
        let known = &client.known;
        for &c in &self.chosen {
            let (id, q) = ((c >> 32) as u32, c as u32 as usize);
            while k < known.len() && known[k].id < id { let gone = known[k].id; varint(out, (gone - before) << 2 | 2); before = gone; k += 1 }
            let now = Seen { id, x: (self.gx[q] >> 4) as u16, y: (self.gy[q] >> 4) as u16, aim: self.aim[id as usize],
                state: self.hp[id as usize] as u8 | ((self.cool[id as usize] == RELOAD) as u8) << 7 };
            client.next.push(now);
            if k < known.len() && known[k].id == id {
                let old = known[k]; k += 1;
                let mask = (now.x != old.x) as u8 | ((now.y != old.y) as u8) << 1 | ((now.aim != old.aim) as u8) << 2 | ((now.state != old.state) as u8) << 3;
                if mask == 0 { continue }
                varint(out, (id - before) << 2); before = id;
                out.push(mask);
                if mask & 1 != 0 { varint(out, zigzag(now.x as i32 - old.x as i32)) }
                if mask & 2 != 0 { varint(out, zigzag(now.y as i32 - old.y as i32)) }
                if mask & 4 != 0 { out.push(now.aim) }
                if mask & 8 != 0 { out.push(now.state) }
            } else {
                varint(out, (id - before) << 2 | 1); before = id;
                out.extend_from_slice(&now.x.to_le_bytes()); out.extend_from_slice(&now.y.to_le_bytes());
                out.push(now.aim); out.push(now.state);
            }
        }
        while k < known.len() { let gone = known[k].id; varint(out, (gone - before) << 2 | 2); before = gone; k += 1 }
        std::mem::swap(&mut client.known, &mut client.next);
        let size = (out.len() - start - 4) as u32;
        out[start..start + 4].copy_from_slice(&size.to_le_bytes());
    }
}
