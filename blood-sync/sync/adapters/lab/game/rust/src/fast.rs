// World::view tuned by hand: AVX2 distances, a bitmap instead of a sort, and raw writes. Same bytes out.
use crate::world::*;
use std::arch::x86_64::*;

pub struct Scratch { dist: Vec<i32>, bands: Vec<u32>, edge: Vec<u64>, bits: Vec<u64>, out: Vec<u8> }
impl Scratch {
    pub fn new(players: usize) -> Scratch {
        Scratch { dist: vec![0; players + 16], bands: vec![0; 2048], edge: Vec::new(), bits: vec![0; players / 64 + 1], out: vec![0; 2048] }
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
    #[target_feature(enable = "avx2")]
    pub unsafe fn view_fast(&mut self, s: &mut Scratch, i: usize, client: &mut Client, out: &mut Vec<u8>) {
        let grid = self.side >> CELL;
        let (px, py) = (*self.x.get_unchecked(i), *self.y.get_unchecked(i));
        let (cx, cy) = (px >> CELL, py >> CELL);
        let (x0, x1) = ((cx - SEE).max(0), (cx + SEE).min(grid - 1));
        let (gx, gy, dist, bands) = (self.gx.as_ptr(), self.gy.as_ptr(), s.dist.as_mut_ptr(), s.bands.as_mut_ptr());
        let (vx, vy) = (_mm256_set1_epi32(px), _mm256_set1_epi32(py));
        // The distance to everybody in sight of the cells, row after row. Whole vectors run past the end of a row and are overwritten.
        let (mut rows, mut count, mut total) = ([(0usize, 0usize); 9], 0, 0);
        for y in (cy - SEE).max(0)..=(cy + SEE).min(grid - 1) {
            let (a, b) = self.row(grid, y, x0, x1);
            *rows.get_unchecked_mut(count) = (a, b); count += 1;
            let mut q = a;
            while q < b {
                let dx = _mm256_sub_epi32(vx, _mm256_loadu_si256(gx.add(q) as *const _));
                let dy = _mm256_sub_epi32(vy, _mm256_loadu_si256(gy.add(q) as *const _));
                let d = _mm256_add_epi32(_mm256_mullo_epi32(dx, dx), _mm256_mullo_epi32(dy, dy));
                _mm256_storeu_si256(dist.add(total + q - a) as *mut _, d);
                q += 8;
            }
            total += b - a;
        }
        let mut limit = (SEE2 as u64) << 32;
        if total > MOST {
            std::ptr::write_bytes(bands, 0, 257);
            for k in 0..total { *bands.add((*dist.add(k) >> 20) as usize) += 1 }
            let (mut band, mut sum) = (0usize, 0u32);
            while band < 256 && sum + *bands.add(band) <= MOST as u32 { sum += *bands.add(band); band += 1 }
            let want = MOST - sum as usize;
            limit = (band as u64) << 52;
            if band < 256 && want > 0 {
                // Only the band on the border needs an order.
                s.edge.clear();
                let wanted = _mm256_set1_epi32(band as i32);
                let mut k = 0;
                for &(a, b) in &rows[..count] {
                    let mut q = a;
                    while q < b {
                        let d = _mm256_loadu_si256(dist.add(k + q - a) as *const _);
                        let mut m = _mm256_movemask_ps(_mm256_castsi256_ps(_mm256_cmpeq_epi32(_mm256_srai_epi32(d, 20), wanted))) as u32;
                        if b - q < 8 { m &= (1 << (b - q)) - 1 }
                        while m != 0 { let t = q + m.trailing_zeros() as usize; s.edge.push((*dist.add(k + t - a) as u64) << 32 | t as u64); m &= m - 1 }
                        q += 8;
                    }
                    k += b - a;
                }
                s.edge.sort_unstable();
                limit = *s.edge.get_unchecked(want);
            }
        }
        let top = _mm256_set1_epi32((limit >> 32) as i32 + 1);
        let bits = s.bits.as_mut_ptr();
        let mut k = 0;
        for &(a, b) in &rows[..count] {
            let mut q = a;
            while q < b {
                let d = _mm256_loadu_si256(dist.add(k + q - a) as *const _);
                let mut m = _mm256_movemask_ps(_mm256_castsi256_ps(_mm256_cmpgt_epi32(top, d))) as u32;
                if b - q < 8 { m &= (1 << (b - q)) - 1 }
                while m != 0 {
                    let t = q + m.trailing_zeros() as usize; m &= m - 1;
                    if ((*dist.add(k + t - a) as u64) << 32 | t as u64) < limit { let id = *self.gid.get_unchecked(t); *bits.add(id as usize >> 6) |= 1 << (id & 63) }
                }
                q += 8;
            }
            k += b - a;
        }

        let base = s.out.as_mut_ptr();
        let mut pen = Pen(base.add(4));
        (pen.0 as *mut u32).write_unaligned(self.tick); pen.0 = pen.0.add(4);
        client.next.clear(); client.next.reserve(MOST);
        let next = client.next.as_mut_ptr();
        let (mut made, mut k, mut before) = (0, 0, 0);
        let known = &client.known;
        for w in 0..s.bits.len() {
            let mut word = *bits.add(w);
            if word == 0 { continue }
            *bits.add(w) = 0;
            while word != 0 {
                let id = (w * 64) as u32 + word.trailing_zeros(); word &= word - 1;
                let p = id as usize;
                let q = *self.place.get_unchecked(p) as usize;
                while k < known.len() && known.get_unchecked(k).id < id { let gone = known.get_unchecked(k).id; pen.varint((gone - before) << 2 | 2); before = gone; k += 1 }
                let now = Seen { id, x: (*gx.add(q) >> 4) as u16, y: (*gy.add(q) >> 4) as u16, aim: *self.aim.get_unchecked(p),
                    state: *self.hp.get_unchecked(p) as u8 | ((*self.cool.get_unchecked(p) == RELOAD) as u8) << 7 };
                *next.add(made) = now; made += 1;
                if k < known.len() && known.get_unchecked(k).id == id {
                    let old = *known.get_unchecked(k); k += 1;
                    let mask = (now.x != old.x) as u8 | ((now.y != old.y) as u8) << 1 | ((now.aim != old.aim) as u8) << 2 | ((now.state != old.state) as u8) << 3;
                    if mask == 0 { continue }
                    pen.varint((id - before) << 2); before = id;
                    pen.byte(mask);
                    if mask & 1 != 0 { pen.varint(zigzag(now.x as i32 - old.x as i32)) }
                    if mask & 2 != 0 { pen.varint(zigzag(now.y as i32 - old.y as i32)) }
                    if mask & 4 != 0 { pen.byte(now.aim) }
                    if mask & 8 != 0 { pen.byte(now.state) }
                } else {
                    pen.varint((id - before) << 2 | 1); before = id;
                    (pen.0 as *mut u16).write_unaligned(now.x); (pen.0.add(2) as *mut u16).write_unaligned(now.y); pen.0 = pen.0.add(4);
                    pen.byte(now.aim); pen.byte(now.state);
                }
            }
        }
        client.next.set_len(made);
        while k < known.len() { let gone = known.get_unchecked(k).id; pen.varint((gone - before) << 2 | 2); before = gone; k += 1 }
        std::mem::swap(&mut client.known, &mut client.next);
        let size = pen.0.offset_from(base) as usize;
        (base as *mut u32).write_unaligned(size as u32 - 4);
        out.extend_from_slice(s.out.get_unchecked(..size));
    }
}
