// fast.rs with every index checked, written like ../blood/fast.blood so that the compiler can prove most checks away.
// Only the vector instructions themselves are unsafe.
use crate::world::*;
use std::arch::x86_64::*;

pub const ROOM: usize = 16384;
const SLOTS: usize = 32768;
const FAR: i32 = 0x7fff_ffff;
const PLACE: [u32; 16] = [0x1282808, 0x2282810, 0x2282808, 0x3282810, 0x2280808, 0x3281010, 0x3281008, 0x4281810, 0x2082808, 0x3102810, 0x3102808, 0x4182810, 0x3100808, 0x4181010, 0x4181008, 0x5201810];

pub struct Sight {
    vis: Box<[u64; ROOM]>, dist: Box<[i32; SLOTS]>, slot: Box<[i32; SLOTS]>, who: Box<[u32; SLOTS]>, edge: Vec<u64>,
    pass: [u8; 4104], bands: [u32; 2048], now: [u64; 256], old: [u64; 256], sum: [u64; 4],
    wid: [u8; 256], wnow: [u64; 256], wold: [u64; 256], vals: [u64; 128], page: [u8; 4096],
}
#[derive(Clone)]
pub struct Known { words: usize, wid: [u8; 64], bits: [u64; 64], vals: [u64; 65] }
impl Default for Known { fn default() -> Known { Known { words: 0, wid: [0; 64], bits: [0; 64], vals: [0; 65] } } }

fn boxed<T: Copy, const N: usize>(v: T) -> Box<[T; N]> { vec![v; N].into_boxed_slice().try_into().ok().unwrap() }
impl Sight {
    pub fn new(players: usize) -> Sight {
        assert!(players <= ROOM);
        Sight { vis: boxed(0), dist: boxed(0), slot: boxed(0), who: boxed(0), edge: Vec::new(), pass: [0; 4104], bands: [0; 2048], now: [0; 256], old: [0; 256], sum: [0; 4],
            wid: [0; 256], wnow: [0; 256], wold: [0; 256], vals: [0; 128], page: [0; 4096] }
    }
}

#[inline(always)]
fn splat(v: i32) -> __m256i { unsafe { _mm256_set1_epi32(v) } }
#[inline(always)]
fn load<T: Copy>(from: &[T; 8]) -> __m256i { const { assert!(size_of::<T>() == 4) } unsafe { _mm256_loadu_si256(from.as_ptr() as *const _) } }
#[inline(always)]
fn store<T: Copy>(to: &mut [T; 8], v: __m256i) { const { assert!(size_of::<T>() == 4) } unsafe { _mm256_storeu_si256(to.as_mut_ptr() as *mut _, v) } }
#[inline(always)]
fn bits(m: __m256i) -> u32 { unsafe { _mm256_movemask_ps(_mm256_castsi256_ps(m)) as u32 } }
#[inline(always)]
fn put(page: &mut [u8; 4096], at: usize, v: u8) -> usize { page[at] = v; at + 1 }
#[inline(always)]
fn put_varint(page: &mut [u8; 4096], mut at: usize, mut v: u32) -> usize { while v >= 128 { page[at] = v as u8 | 128; at += 1; v >>= 7 } page[at] = v as u8; at + 1 }
#[inline(always)]
fn put_word(page: &mut [u8; 4096], at: usize, v: u64) { page[at..at + 8].copy_from_slice(&v.to_le_bytes()) }

impl Sight {
    /// The first key, as distance << 32 | place in the grid, that is too far to be among the nearest 64.
    #[inline(always)]
    fn reach(&mut self, slots: usize) -> u64 {
        let (dist, _) = self.dist[..slots].as_chunks::<8>();
        self.bands[..257].fill(0);
        self.bands[2047] = 0;
        for d in dist.as_flattened() { self.bands[(d >> 20) as usize & 2047] += 1 }
        let (mut band, mut sum) = (0usize, 0usize);
        while band < 256 && sum + self.bands[band] as usize <= MOST { sum += self.bands[band] as usize; band += 1 }
        let want = MOST - sum;
        if band == 256 || want == 0 { return (band as u64) << 52 }
        // Only the band on the border needs an order.
        self.edge.clear();
        let wanted = splat(band as i32);
        for (j, d) in dist.iter().enumerate() {
            let mut m = bits(unsafe { _mm256_cmpeq_epi32(_mm256_srai_epi32(load(d), 20), wanted) });
            while m != 0 { let lane = m.trailing_zeros() as usize & 7; self.edge.push((d[lane] as u64) << 32 | self.slot[j * 8 + lane] as u64); m &= m - 1 }
        }
        self.edge.sort_unstable();
        self.edge[want]
    }
}

impl World {
    pub fn look(&self, s: &mut Sight) {
        let n = self.x.len();
        let (gid, gx, gy) = (&self.gid[..n], &self.gx[..n], &self.gy[..n]);
        for q in 0..n {
            let p = gid[q] as usize;
            let state = self.hp[p] as u8 | ((self.cool[p] == RELOAD) as u8) << 7;
            s.vis[p & (ROOM - 1)] = ((gx[q] >> 4) as u16 as u64) | ((gy[q] >> 4) as u16 as u64) << 16 | (self.aim[p] as u64) << 32 | (state as u64) << 40;
        }
    }

    /// Unsafe only to have the same signature as the one in fast.rs.
    pub unsafe fn view_fast(&self, s: &mut Sight, i: usize, client: &mut Known, out: &mut Vec<u8>) { self.view_checked(s, i, client, out) }

    fn view_checked(&self, s: &mut Sight, i: usize, client: &mut Known, out: &mut Vec<u8>) {
        let grid = self.side >> CELL;
        let (px, py) = (self.x[i], self.y[i]);
        let (cx, cy) = (px >> CELL, py >> CELL);
        let (x0, x1) = ((cx - SEE).max(0), (cx + SEE).min(grid - 1));
        let (vx, vy, far, eight) = (splat(px), splat(py), splat(FAR), splat(8));
        let (mut slots, mut total) = (0, 0);
        for y in (cy - SEE).max(0)..=(cy + SEE).min(grid - 1) {
            let (a, b) = self.row(grid, y, x0, x1);
            let size = (b - a + 7) & !7;
            let (gx, gy, gid) = (self.gx[a..a + size].as_chunks::<8>().0, self.gy[a..a + size].as_chunks::<8>().0, self.gid[a..a + size].as_chunks::<8>().0);
            let (dist, slot, who) = (s.dist[slots..slots + size].as_chunks_mut::<8>().0, s.slot[slots..slots + size].as_chunks_mut::<8>().0, s.who[slots..slots + size].as_chunks_mut::<8>().0);
            let mut at = unsafe { _mm256_add_epi32(splat(a as i32), _mm256_setr_epi32(0, 1, 2, 3, 4, 5, 6, 7)) };
            let end = splat(b as i32);
            for (((gx, gy), gid), ((dist, slot), who)) in gx.iter().zip(gy).zip(gid).zip(dist.iter_mut().zip(slot).zip(who)) {
                let d = unsafe {
                    let (dx, dy) = (_mm256_sub_epi32(vx, load(gx)), _mm256_sub_epi32(vy, load(gy)));
                    _mm256_blendv_epi8(far, _mm256_add_epi32(_mm256_mullo_epi32(dx, dx), _mm256_mullo_epi32(dy, dy)), _mm256_cmpgt_epi32(end, at))
                };
                store(dist, d); store(slot, at); store(who, load(gid));
                at = unsafe { _mm256_add_epi32(at, eight) };
            }
            slots += size;
            total += b - a;
        }
        let limit = if total > MOST { s.reach(slots) } else { (SEE2 as u64) << 32 };
        // Who is near enough, as one bit a slot.
        let top = splat((limit >> 32) as i32 + 1);
        let last = slots / 8 & 4088;
        s.pass[last..last + 8].fill(0);
        let mut left = 0;
        for (j, d) in s.dist[..slots].as_chunks::<8>().0.iter().enumerate() {
            let m = bits(unsafe { _mm256_cmpgt_epi32(top, load(d)) });
            s.pass[j & 4095] = m as u8;
            left += m.count_ones();
        }
        // Who is seen now, as bits by id. `sum` has a bit for every word that is not empty.
        let word_at = |pass: &[u8; 4104], w: usize| u64::from_le_bytes(pass[(w & 511) * 8..(w & 511) * 8 + 8].try_into().unwrap());
        let (mut word, mut m) = (0, word_at(&s.pass, 0));
        while left > 0 {
            while m == 0 { word += 1; m = word_at(&s.pass, word) }
            let t = (word * 64 + m.trailing_zeros() as usize) & (SLOTS - 1);
            m &= m - 1; left -= 1;
            let near = (((s.dist[t] as u64) << 32 | s.slot[t] as u64) < limit) as u64;
            let id = s.who[t] as usize & (ROOM - 1);
            s.now[id >> 6] |= near << (id & 63); s.sum[id >> 12] |= near << (id >> 6 & 63);
        }
        self.tell(s, client, out);
    }

    #[inline(never)]
    fn tell(&self, s: &mut Sight, client: &mut Known, out: &mut Vec<u8>) {
        for j in 0..client.words.min(64) {
            let w = client.wid[j] as usize;
            s.old[w] = client.bits[j]; s.sum[w >> 6] |= 1 << (w & 63);
        }
        let (mut words, mut kept) = (0usize, 0usize);
        for g in 0..4 {
            let mut m = std::mem::take(&mut s.sum[g]);
            while m != 0 {
                let w = (g * 64 + m.trailing_zeros() as usize) & 255; m &= m - 1;
                let (n, o) = (std::mem::take(&mut s.now[w]), std::mem::take(&mut s.old[w]));
                s.wid[words & 255] = w as u8; s.wnow[words & 255] = n; s.wold[words & 255] = o;
                words += 1;
                if n != 0 { client.wid[kept & 63] = w as u8; client.bits[kept & 63] = n; kept += 1 }
            }
        }
        s.wnow[words & 255] = 0; s.wold[words & 255] = 0;
        client.words = kept;
        // No more than 128 words can have somebody in them; saying so lets the loop below go unchecked.
        let words = words.min(254);
        s.page[4..8].copy_from_slice(&self.tick.to_le_bytes());
        let (mut at, mut made, mut seen, mut before, mut cur) = (8usize, 0usize, 0usize, 0u32, 0usize);
        let mut u = s.wnow[0] | s.wold[0];
        while cur < words {
            let (n, o, after) = (s.wnow[cur], s.wold[cur], s.wnow[cur + 1] | s.wold[cur + 1]);
            let bit = u.trailing_zeros() & 63;
            let id = (s.wid[cur] as u32) << 6 | bit;
            let (isnow, isold) = (n >> bit & 1, o >> bit & 1);
            u &= u.wrapping_sub(1);
            let (v, w) = (s.vis[id as usize], client.vals[(seen & 127).min(64)]);
            s.vals[made & 127] = v;
            made += isnow as usize; seen += isold as usize;
            let head = id.wrapping_sub(before) << 2;
            if isnow & isold != 0 {
                let d = v ^ w;
                let zx = zigzag((v & 0xffff) as i32 - (w & 0xffff) as i32) as u64;
                let zy = zigzag((v >> 16 & 0xffff) as i32 - (w >> 16 & 0xffff) as i32) as u64;
                let mask = (zx != 0) as u64 | ((zy != 0) as u64) << 1 | ((d >> 32 & 0xff != 0) as u64) << 2 | ((d >> 40 & 0xff != 0) as u64) << 3;
                if mask != 0 {
                    before = id;
                    if (head as u64 | zx << 7 | zy << 7) < 1 << 14 {
                        let long = (head >= 128) as u64;
                        let t = PLACE[mask as usize & 15] as u64;
                        let rec = mask | zx << 8 | zy << (t & 63) | (v >> 32 & 0xff) << (t >> 8 & 63) | (v >> 40 & 0xff) << (t >> 16 & 63);
                        let start = (head as u64 & 0x7f) | (0x80 | (head as u64 >> 7) << 8) & long.wrapping_neg();
                        put_word(&mut s.page, at & 2047, start | rec << (8 + 8 * long));
                        at += (1 + long + (t >> 24)) as usize;
                    } else {
                        at = put_varint(&mut s.page, at, head);
                        at = put(&mut s.page, at, mask as u8);
                        if mask & 1 != 0 { at = put_varint(&mut s.page, at, zx as u32) }
                        if mask & 2 != 0 { at = put_varint(&mut s.page, at, zy as u32) }
                        if mask & 4 != 0 { at = put(&mut s.page, at, (v >> 32) as u8) }
                        if mask & 8 != 0 { at = put(&mut s.page, at, (v >> 40) as u8) }
                    }
                }
            } else if isnow != 0 {
                at = put_varint(&mut s.page, at, head | 1); before = id;
                put_word(&mut s.page, at & 2047, v); at += 6;
            } else {
                at = put_varint(&mut s.page, at, head | 2); before = id;
            }
            let done = u == 0;
            u = std::hint::select_unpredictable(done, after, u);
            cur += done as usize;
        }
        client.vals[..64].copy_from_slice(&s.vals[..64]);
        s.page[..4].copy_from_slice(&(at as u32 - 4).to_le_bytes());
        out.extend_from_slice(&s.page[..at]);
    }
}
