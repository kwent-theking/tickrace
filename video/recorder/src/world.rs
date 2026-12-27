//! Reads the blocks out of chunk packets and compares two worlds block by block.

use crate::wire::{Reader, bad};
use std::collections::HashMap;
use std::io::{self, Read, Write};

/// Sections in an overworld chunk.
const HEIGHT: usize = 24;

/// A chunk's block states, bottom section first, 4096 to a section.
pub fn blocks(packet_after_id: &[u8]) -> io::Result<Vec<u16>> {
    let mut r = Reader(packet_after_id);
    r.i32()?;
    r.i32()?;
    for _ in 0..r.len()? {
        r.varint()?;
        let longs = r.len()?;
        r.bytes(longs * 8)?;
    }
    let size = r.len()?;
    let data = r.bytes(size)?;
    // Biomes come 4 blocks at a time up to 26.3 and block by block since 26.4: only the right reading gives
    // the height of the overworld and ends exactly at the end of the data.
    sections(data, HEIGHT, 64, 3).or_else(|_| sections(data, HEIGHT, 4096, 8))
}

fn sections(data: &[u8], height: usize, biomes: usize, most: u8) -> io::Result<Vec<u16>> {
    let mut r = Reader(data);
    let mut out = Vec::with_capacity(height * 4096);
    for _ in 0..height {
        r.i16()?; // blocks that aren't air
        r.i16()?; // fluids
        container(&mut r, 4096, 8, &mut out)?;
        container(&mut r, biomes, most, &mut Vec::new())?;
    }
    if !r.0.is_empty() {
        return Err(bad("more in a chunk than its sections"));
    }
    Ok(out)
}

/// One paletted container of `n` entries; above `most` bits an entry is the id itself.
fn container(r: &mut Reader, n: usize, most: u8, out: &mut Vec<u16>) -> io::Result<()> {
    let bits = r.u8()?;
    if bits == 0 {
        let v = r.varint()? as u16;
        out.extend(std::iter::repeat_n(v, n));
        return Ok(());
    }
    if bits > 32 {
        return Err(bad(format!("{bits} bits an entry")));
    }
    let palette = if bits <= most {
        let len = r.len()?;
        (0..len).map(|_| r.varint().map(|v| v as u16)).collect::<io::Result<Vec<_>>>()?
    } else {
        Vec::new()
    };
    let each = 64 / usize::from(bits);
    let mask = (1u64 << bits) - 1;
    let mut left = n;
    while left > 0 {
        let mut word = r.i64()? as u64;
        for _ in 0..each.min(left) {
            let i = (word & mask) as usize;
            word >>= bits;
            out.push(if palette.is_empty() {
                i as u16
            } else {
                *palette.get(i).ok_or_else(|| bad("palette index out of range"))?
            });
        }
        left -= each.min(left);
    }
    Ok(())
}

/// Saved chunks: x, z, how many blocks, the blocks; all little-endian.
pub fn save(out: &mut impl Write, x: i32, z: i32, blocks: &[u16]) -> io::Result<()> {
    out.write_all(&x.to_le_bytes())?;
    out.write_all(&z.to_le_bytes())?;
    out.write_all(&(blocks.len() as u32).to_le_bytes())?;
    out.write_all(&blocks.iter().flat_map(|b| b.to_le_bytes()).collect::<Vec<_>>())
}

fn load(path: &str) -> io::Result<HashMap<(i32, i32), Vec<u8>>> {
    let mut data = Vec::new();
    std::fs::File::open(path)?.read_to_end(&mut data)?;
    let mut r = Reader(&data);
    let mut chunks = HashMap::new();
    while !r.0.is_empty() {
        let mut le = || Ok::<_, io::Error>(i32::from_le_bytes(r.bytes(4)?.try_into().expect("4 bytes")));
        let (x, z, n) = (le()?, le()?, le()?);
        chunks.insert((x, z), r.bytes(n as usize * 2)?.to_vec());
    }
    Ok(chunks)
}

/// How much of world `b` equals world `a`, over the chunks both have. Air in both worlds isn't counted, else
/// an empty world would already be more than half right.
pub fn compare(a: &str, b: &str, air: &[u16]) -> io::Result<String> {
    let (a, b) = (load(a)?, load(b)?);
    let (mut chunks, mut same, mut all) = (0u64, 0u64, 0u64);
    for (at, one) in &a {
        let Some(two) = b.get(at) else { continue };
        if one.len() != two.len() {
            return Err(bad(format!("chunk {at:?} has a different height")));
        }
        chunks += 1;
        for (p, q) in one.as_chunks::<2>().0.iter().zip(two.as_chunks::<2>().0) {
            let (p, q) = (u16::from_le_bytes(*p), u16::from_le_bytes(*q));
            if air.contains(&p) && air.contains(&q) {
                continue;
            }
            all += 1;
            same += u64::from(p == q);
        }
    }
    Ok(format!("{{\"chunks\":{chunks},\"blocks\":{all},\"same\":{same}}}"))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::wire::Packet;

    #[test]
    fn a_section_with_a_palette_is_read() {
        // 4 bits an entry, 16 entries a word, the first entry in the lowest bits.
        let section = Packet::new(0).raw(&[0, 0, 0, 0, 4]).varint(2).varint(7).varint(300);
        let mut section = section.raw(&0x10u64.to_be_bytes()).body()[1..].to_vec();
        section.extend(std::iter::repeat_n(0, 255 * 8));
        section.extend([0, 5]); // every biome is number 5
        let chunk: Vec<u8> = section.iter().copied().cycle().take(section.len() * HEIGHT).collect();
        let packet = Packet::new(0).raw(&[0; 7]).varint(1).varint(4).varint(1).raw(&[0; 8]);
        let packet = packet.varint(chunk.len() as i32).raw(&chunk);
        let got = blocks(packet.body()).unwrap();
        assert_eq!(got.len(), HEIGHT * 4096);
        assert_eq!(got[..3], [7, 300, 7]);
    }

    #[test]
    fn worlds_are_compared_without_shared_air() {
        let dir = std::env::temp_dir();
        let path = |n: &str| dir.join(format!("race-{}-{n}", std::process::id())).display().to_string();
        let (a, b) = (path("a"), path("b"));
        save(&mut std::fs::File::create(&a).unwrap(), 1, -2, &[0, 1, 2, 3]).unwrap();
        save(&mut std::fs::File::create(&b).unwrap(), 1, -2, &[0, 1, 0, 4]).unwrap();
        assert_eq!(compare(&a, &b, &[0]).unwrap(), r#"{"chunks":1,"blocks":3,"same":1}"#);
        for f in [a, b] {
            std::fs::remove_file(f).unwrap();
        }
    }
}
