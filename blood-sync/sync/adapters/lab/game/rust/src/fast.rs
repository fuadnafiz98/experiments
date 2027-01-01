// World::view tuned by hand, same bytes out, without any checks. Once a tick, `look` packs what every player looks like into one word.
// A view measures everybody around into padded slots, so that every later pass is one flat loop. It marks who is seen now and who
// was seen before in two bitmaps by id and walks their union once. The usual record, somebody still there who moved a little,
// is put together in a register without a branch that depends on the data and written with one store.
use crate::world::*;
use std::arch::x86_64::*;

/// The most players there can be: ids fit in 14 bits, so a word of the bitmaps is named by one byte.
pub const ROOM: usize = 16384;
const FAR: i32 = 0x7fff_ffff;
/// For every mask: where y, aim and state go in the record, in bits, and how many bytes the record has.
const PLACE: [u32; 16] = { let mut t = [0u32; 16]; let mut m = 0u32; while m < 16 {
    let (x, y, a) = (m & 1, m >> 1 & 1, m >> 2 & 1);
    t[m as usize] = (8 + 8 * x) | (if a != 0 { 8 + 8 * (x + y) } else { 40 }) << 8 | (if m >> 3 != 0 { 8 + 8 * (x + y + a) } else { 40 }) << 16 | (1 + m.count_ones()) << 24;
    m += 1 } t };
pub struct Sight {
    vis: Vec<u64>, dist: Vec<i32>, place: Vec<u32>, who: Vec<u32>, pass: Vec<u64>, bands: Vec<u32>, edge: Vec<u64>,
    now: Vec<u64>, old: Vec<u64>, sum: Vec<u64>,
    wid: [u8; 2 * MOST + 8], wnow: [u64; 2 * MOST + 8], wold: [u64; 2 * MOST + 8],
    vals: [u64; MOST + 8], page: [u8; 2048],
}
#[derive(Clone)]
pub struct Known { words: usize, wid: [u8; MOST], bits: [u64; MOST], vals: [u64; MOST + 1] }
impl Default for Known { fn default() -> Known { Known { words: 0, wid: [0; MOST], bits: [0; MOST], vals: [0; MOST + 1] } } }

impl Sight {
    pub fn new(players: usize) -> Sight {
        assert!(players <= ROOM);
        let words = players / 64 + 2;
        Sight { vis: vec![0; players + 1], dist: vec![0; players + 88], place: vec![0; players + 88], who: vec![0; players + 88], pass: vec![0; players / 64 + 4], bands: vec![0; 2048], edge: Vec::new(),
            now: vec![0; words], old: vec![0; words], sum: vec![0; words / 64 + 1],
            wid: [0; 2 * MOST + 8], wnow: [0; 2 * MOST + 8], wold: [0; 2 * MOST + 8],
            vals: [0; MOST + 8], page: [0; 2048] }
    }
}

struct Pen(*mut u8);
impl Pen {
    #[inline(always)]
    unsafe fn byte(&mut self, b: u8) { *self.0 = b; self.0 = self.0.add(1) }
    #[inline(always)]
    unsafe fn varint(&mut self, mut v: u32) { while v >= 128 { self.byte(v as u8 | 128); v >>= 7 } self.byte(v as u8) }
}

impl World {
    /// What every player looks like this tick: x, y, aim and state in one word. Call after `step`.
    pub fn look(&self, s: &mut Sight) {
        let n = self.x.len();
        for q in 0..n {
            unsafe {
                let p = *self.gid.get_unchecked(q) as usize;
                let state = *self.hp.get_unchecked(p) as u8 | ((*self.cool.get_unchecked(p) == RELOAD) as u8) << 7;
                *s.vis.get_unchecked_mut(p) = ((*self.gx.get_unchecked(q) >> 4) as u16 as u64) | ((*self.gy.get_unchecked(q) >> 4) as u16 as u64) << 16
                    | (*self.aim.get_unchecked(p) as u64) << 32 | (state as u64) << 40;
            }
        }
    }

    #[target_feature(enable = "avx2,bmi1,bmi2,lzcnt,popcnt")]
    pub unsafe fn view_fast(&self, s: &mut Sight, i: usize, client: &mut Known, out: &mut Vec<u8>) {
        let grid = self.side >> CELL;
        let (px, py) = (*self.x.get_unchecked(i), *self.y.get_unchecked(i));
        let (cx, cy) = (px >> CELL, py >> CELL);
        let (x0, x1) = ((cx - SEE).max(0), (cx + SEE).min(grid - 1));
        let (gx, gy, gid, dist, place, who, bands) = (self.gx.as_ptr(), self.gy.as_ptr(), self.gid.as_ptr(), s.dist.as_mut_ptr(), s.place.as_mut_ptr(), s.who.as_mut_ptr(), s.bands.as_mut_ptr());
        let (vx, vy) = (_mm256_set1_epi32(px), _mm256_set1_epi32(py));
        let (lanes, far, eight) = (_mm256_setr_epi32(0, 1, 2, 3, 4, 5, 6, 7), _mm256_set1_epi32(FAR), _mm256_set1_epi32(8));
        // The distance to everybody in the cells around, row after row. A row fills whole vectors; what is past its end is far away.
        let (mut slots, mut total) = (0, 0);
        for y in (cy - SEE).max(0)..=(cy + SEE).min(grid - 1) {
            let (a, b) = self.row(grid, y, x0, x1);
            let mut q = a;
            let mut at = _mm256_add_epi32(_mm256_set1_epi32(a as i32), lanes);
            let end = _mm256_set1_epi32(b as i32);
            while q < b {
                let dx = _mm256_sub_epi32(vx, _mm256_loadu_si256(gx.add(q) as *const _));
                let dy = _mm256_sub_epi32(vy, _mm256_loadu_si256(gy.add(q) as *const _));
                let d = _mm256_add_epi32(_mm256_mullo_epi32(dx, dx), _mm256_mullo_epi32(dy, dy));
                _mm256_storeu_si256(dist.add(slots) as *mut _, _mm256_blendv_epi8(far, d, _mm256_cmpgt_epi32(end, at)));
                _mm256_storeu_si256(place.add(slots) as *mut _, at);
                _mm256_storeu_si256(who.add(slots) as *mut _, _mm256_loadu_si256(gid.add(q) as *const _));
                at = _mm256_add_epi32(at, eight);
                q += 8; slots += 8;
            }
            total += b - a;
        }
        let mut limit = (SEE2 as u64) << 32;
        if total > MOST {
            std::ptr::write_bytes(bands, 0, 257);
            *bands.add(2047) = 0;
            for k in 0..slots { *bands.add((*dist.add(k) >> 20) as usize) += 1 }
            let (mut band, mut sum) = (0usize, 0u32);
            while band < 256 && sum + *bands.add(band) <= MOST as u32 { sum += *bands.add(band); band += 1 }
            let want = MOST - sum as usize;
            limit = (band as u64) << 52;
            if band < 256 && want > 0 {
                // Only the band on the border needs an order.
                s.edge.clear();
                let wanted = _mm256_set1_epi32(band as i32);
                let mut k = 0;
                while k < slots {
                    let d = _mm256_loadu_si256(dist.add(k) as *const _);
                    let mut m = _mm256_movemask_ps(_mm256_castsi256_ps(_mm256_cmpeq_epi32(_mm256_srai_epi32(d, 20), wanted))) as u32;
                    while m != 0 { let t = k + m.trailing_zeros() as usize; s.edge.push((*dist.add(t) as u64) << 32 | *place.add(t) as u64); m &= m - 1 }
                    k += 8;
                }
                s.edge.sort_unstable();
                limit = *s.edge.get_unchecked(want);
            }
        }
        // Who is near enough, as one bit a slot.
        let pass = s.pass.as_mut_ptr() as *mut u8;
        let top = _mm256_set1_epi32((limit >> 32) as i32 + 1);
        *(pass.add(slots / 8 & !7) as *mut u64) = 0;
        let (mut k, mut left) = (0, 0);
        while k < slots {
            let m = _mm256_movemask_ps(_mm256_castsi256_ps(_mm256_cmpgt_epi32(top, _mm256_loadu_si256(dist.add(k) as *const _)))) as u32;
            *pass.add(k / 8) = m as u8;
            left += m.count_ones();
            k += 8;
        }
        // Who is seen now, as bits by id. `sum` has a bit for every word that is not empty.
        let (now, sum, pass) = (s.now.as_mut_ptr(), s.sum.as_mut_ptr(), s.pass.as_ptr());
        let (mut word, mut m) = (0, *pass);
        while left > 0 {
            while m == 0 { word += 1; m = *pass.add(word) }
            let t = word * 64 + m.trailing_zeros() as usize;
            m &= m - 1; left -= 1;
            let q = *place.add(t) as usize;
            let near = (((*dist.add(t) as u64) << 32 | q as u64) < limit) as u64;
            let id = *who.add(t) as usize;
            *now.add(id >> 6) |= near << (id & 63); *sum.add(id >> 12) |= near << (id >> 6 & 63);
        }
        self.tell(s, client, out);
    }

    #[inline(never)]
    #[target_feature(enable = "avx2,bmi1,bmi2,lzcnt,popcnt")]
    unsafe fn tell(&self, s: &mut Sight, client: &mut Known, out: &mut Vec<u8>) {
        let (now, old, sum) = (s.now.as_mut_ptr(), s.old.as_mut_ptr(), s.sum.as_mut_ptr());
        // Who was seen last time, a word at a time.
        for j in 0..client.words {
            let w = *client.wid.get_unchecked(j) as usize;
            *old.add(w) = *client.bits.get_unchecked(j); *sum.add(w >> 6) |= 1 << (w & 63);
        }
        // The words that are not empty, in order, taken out and wiped, and one empty word to stop at.
        // Those with somebody seen now are what the client remembers for next time.
        let (mut words, mut kept) = (0, 0);
        for g in 0..s.sum.len() {
            let mut m = *sum.add(g);
            *sum.add(g) = 0;
            while m != 0 {
                let w = g * 64 + m.trailing_zeros() as usize; m &= m - 1;
                let (n, o) = (*now.add(w), *old.add(w));
                *now.add(w) = 0; *old.add(w) = 0;
                *s.wid.get_unchecked_mut(words) = w as u8; *s.wnow.get_unchecked_mut(words) = n; *s.wold.get_unchecked_mut(words) = o;
                words += 1;
                if n != 0 { *client.wid.get_unchecked_mut(kept) = w as u8; *client.bits.get_unchecked_mut(kept) = n; kept += 1 }
            }
        }
        *s.wnow.get_unchecked_mut(words) = 0; *s.wold.get_unchecked_mut(words) = 0;
        client.words = kept;
        let base = s.page.as_mut_ptr();
        (base.add(4) as *mut u32).write_unaligned(self.tick);
        let mut pen = Pen(base.add(8));
        let vis = s.vis.as_ptr();
        let (mut made, mut seen, mut before, mut at) = (0usize, 0usize, 0u32, 0usize);
        let mut u = s.wnow[0] | s.wold[0];
        while at < words {
            // The word after this one is fetched ahead, so that going on to it does not wait for memory.
            let (word, n, o) = (*s.wid.get_unchecked(at), *s.wnow.get_unchecked(at), *s.wold.get_unchecked(at));
            let after = *s.wnow.get_unchecked(at + 1) | *s.wold.get_unchecked(at + 1);
            let bit = u.trailing_zeros();
            let id = (word as u32) << 6 | bit;
            let (isnow, isold) = (n >> bit & 1, o >> bit & 1);
            u &= u - 1;
            let (v, w) = (*vis.add(id as usize), *client.vals.get_unchecked(seen));
            *s.vals.get_unchecked_mut(made) = v;
            made += isnow as usize; seen += isold as usize;
            let head = id.wrapping_sub(before) << 2;
            if isnow & isold != 0 {
                let d = v ^ w;
                let zx = zigzag((v & 0xffff) as i32 - (w & 0xffff) as i32) as u64;
                let zy = zigzag((v >> 16 & 0xffff) as i32 - (w >> 16 & 0xffff) as i32) as u64;
                let (turned, changed) = ((d >> 32 & 0xff != 0) as u64, (d >> 40 & 0xff != 0) as u64);
                let mask = (zx != 0) as u64 | ((zy != 0) as u64) << 1 | turned << 2 | changed << 3;
                if mask != 0 {
                    before = id;
                    if (head as u64 | zx << 7 | zy << 7) < 1 << 14 {
                        // One or two bytes of id, the mask, and a byte for each thing that changed: seven bytes at most.
                        let long = (head >= 128) as u64;
                        // What did not change goes past the end of the record, where the next record overwrites it.
                        let t = *PLACE.get_unchecked(mask as usize) as u64;
                        let rec = mask | zx << 8 | zy << (t & 63) | (v >> 32 & 0xff) << (t >> 8 & 63) | (v >> 40 & 0xff) << (t >> 16 & 63);
                        let start = (head as u64 & 0x7f) | (0x80 | (head as u64 >> 7) << 8) & long.wrapping_neg();
                        (pen.0 as *mut u64).write_unaligned(start | rec << (8 + 8 * long));
                        pen.0 = pen.0.add((1 + long + (t >> 24)) as usize);
                    } else {
                        pen.varint(head);
                        pen.byte(mask as u8);
                        if mask & 1 != 0 { pen.varint(zx as u32) }
                        if mask & 2 != 0 { pen.varint(zy as u32) }
                        if mask & 4 != 0 { pen.byte((v >> 32) as u8) }
                        if mask & 8 != 0 { pen.byte((v >> 40) as u8) }
                    }
                }
            } else if isnow != 0 {
                pen.varint(head | 1); before = id;
                (pen.0 as *mut u64).write_unaligned(v); pen.0 = pen.0.add(6);
            } else {
                pen.varint(head | 2); before = id;
            }
            // On to the next word when this one is used up.
            let done = u == 0;
            u = std::hint::select_unpredictable(done, after, u);
            at += done as usize;
        }
        std::ptr::copy_nonoverlapping(s.vals.as_ptr(), client.vals.as_mut_ptr(), MOST);
        let size = pen.0.offset_from(base) as usize;
        (base as *mut u32).write_unaligned(size as u32 - 4);
        out.extend_from_slice(s.page.get_unchecked(..size));
    }
}
