//! The parts of Minecraft's wire format the bots need: VarInts, frames, and packet ids by name.

use flate2::{Compress, Compression, Decompress, FlushCompress, FlushDecompress, Status};
use std::collections::HashMap;
use std::io;

pub fn bad(what: impl Into<String>) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, what.into())
}

/// Reads fields from the front of a packet.
pub struct Reader<'a>(pub &'a [u8]);

impl<'a> Reader<'a> {
    pub fn bytes(&mut self, n: usize) -> io::Result<&'a [u8]> {
        let (head, rest) = self.0.split_at_checked(n).ok_or_else(|| bad("packet too short"))?;
        self.0 = rest;
        Ok(head)
    }
    fn array<const N: usize>(&mut self) -> io::Result<[u8; N]> {
        Ok(self.bytes(N)?.try_into().expect("bytes returns N bytes"))
    }
    pub fn u8(&mut self) -> io::Result<u8> {
        Ok(self.array::<1>()?[0])
    }
    pub fn i16(&mut self) -> io::Result<i16> {
        Ok(i16::from_be_bytes(self.array()?))
    }
    pub fn i32(&mut self) -> io::Result<i32> {
        Ok(i32::from_be_bytes(self.array()?))
    }
    pub fn i64(&mut self) -> io::Result<i64> {
        Ok(i64::from_be_bytes(self.array()?))
    }
    pub fn f32(&mut self) -> io::Result<f32> {
        Ok(f32::from_be_bytes(self.array()?))
    }
    pub fn f64(&mut self) -> io::Result<f64> {
        Ok(f64::from_be_bytes(self.array()?))
    }
    pub fn varint(&mut self) -> io::Result<i32> {
        let mut value = 0u32;
        for shift in (0..35).step_by(7) {
            let b = self.u8()?;
            value |= u32::from(b & 0x7f) << shift;
            if b & 0x80 == 0 {
                return Ok(value as i32);
            }
        }
        Err(bad("VarInt too long"))
    }
    pub fn len(&mut self) -> io::Result<usize> {
        usize::try_from(self.varint()?).map_err(|_| bad("negative length"))
    }
}

/// Builds a packet: its id, then its fields.
pub struct Packet(Vec<u8>);

impl Packet {
    pub fn new(id: i32) -> Self {
        Packet(Vec::new()).varint(id)
    }
    pub fn varint(mut self, v: i32) -> Self {
        put_varint(&mut self.0, v);
        self
    }
    pub fn raw(mut self, b: &[u8]) -> Self {
        self.0.extend_from_slice(b);
        self
    }
    pub fn string(self, s: &str) -> Self {
        self.varint(s.len() as i32).raw(s.as_bytes())
    }
    pub fn f64(self, v: f64) -> Self {
        self.raw(&v.to_be_bytes())
    }
    pub fn f32(self, v: f32) -> Self {
        self.raw(&v.to_be_bytes())
    }
    pub fn body(&self) -> &[u8] {
        &self.0
    }
}

fn put_varint(out: &mut Vec<u8>, v: i32) {
    let mut v = v as u32;
    while v >= 0x80 {
        out.push(v as u8 | 0x80);
        v >>= 7;
    }
    out.push(v as u8);
}

/// Wraps a packet in a frame, compressed when it reaches the server's threshold.
pub fn frame(body: &[u8], threshold: Option<usize>) -> Vec<u8> {
    let mut inner = Vec::with_capacity(body.len() + 8);
    match threshold {
        None => inner.extend_from_slice(body),
        Some(t) if body.len() < t => {
            inner.push(0);
            inner.extend_from_slice(body);
        }
        Some(_) => {
            put_varint(&mut inner, body.len() as i32);
            inner.reserve(body.len() + 64);
            Compress::new(Compression::fast(), true)
                .compress_vec(body, &mut inner, FlushCompress::Finish)
                .expect("deflate into memory cannot fail");
        }
    }
    let mut out = Vec::with_capacity(inner.len() + 5);
    put_varint(&mut out, inner.len() as i32);
    out.extend_from_slice(&inner);
    out
}

/// Takes the next whole frame off the front of `buf`: how many bytes it used, and where its content starts.
pub fn next_frame(buf: &[u8]) -> io::Result<Option<(usize, usize)>> {
    let mut len = 0usize;
    for i in 0..5 {
        let Some(b) = buf.get(i) else { return Ok(None) };
        len |= usize::from(b & 0x7f) << (7 * i);
        if b & 0x80 == 0 {
            let end = i + 1 + len;
            return Ok((buf.len() >= end).then_some((end, i + 1)));
        }
    }
    Err(bad("frame length too long"))
}

/// Unpacks frames. A bot that only needs the start of a packet asks for only that much: unpacking whole chunks
/// for a hundred bots would take CPU time from the server under test.
pub struct Unpacker {
    zlib: Decompress,
    out: Vec<u8>,
}

impl Unpacker {
    pub fn new() -> Self {
        Unpacker { zlib: Decompress::new(true), out: Vec::new() }
    }
    /// At least the first `want` bytes of the packet (all of it when it is shorter).
    pub fn open<'a>(&'a mut self, frame: &'a [u8], compressed: bool, want: usize) -> io::Result<&'a [u8]> {
        if !compressed {
            return Ok(frame);
        }
        let mut r = Reader(frame);
        let size = r.len()?;
        if size == 0 {
            return Ok(r.0);
        }
        self.zlib.reset(true);
        self.out.clear();
        self.out.reserve_exact(size.min(want));
        let target = size.min(want);
        while self.out.len() < target {
            let at = self.zlib.total_in() as usize;
            let before = self.out.len();
            let status = self
                .zlib
                .decompress_vec(&r.0[at..], &mut self.out, FlushDecompress::None)
                .map_err(|e| bad(e.to_string()))?;
            if status == Status::StreamEnd || self.out.len() == before {
                break;
            }
        }
        Ok(&self.out)
    }
}

/// Packet ids by `phase/direction/name`, as the server jar's own data generator lists them. A new Minecraft
/// version moves the ids about; nothing here has to change for that.
pub struct Ids(HashMap<String, i32>);

impl Ids {
    /// One `phase/direction/name id` a line.
    pub fn parse(text: &str) -> Self {
        Ids(text
            .lines()
            .filter_map(|l| l.rsplit_once(' '))
            .filter_map(|(k, v)| Some((k.to_owned(), v.parse().ok()?)))
            .collect())
    }
    /// The id, or -1 (which no packet has) when this version has no such packet.
    pub fn get(&self, name: &str) -> i32 {
        self.0.get(name).copied().unwrap_or(-1)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn varints_match_the_protocol_documentation() {
        for (value, bytes) in
            [(0, &[0u8][..]), (300, &[0xac, 0x02]), (25565, &[0xdd, 0xc7, 0x01]), (-1, &[0xff, 0xff, 0xff, 0xff, 0x0f])]
        {
            assert_eq!(Packet::new(value).body(), bytes);
            assert_eq!(Reader(bytes).varint().unwrap(), value);
        }
    }

    #[test]
    fn frames_come_back_whole_or_only_their_start() {
        let body: Vec<u8> = (0..5000u32).map(|i| (i % 251) as u8).collect();
        for threshold in [None, Some(256), Some(9000)] {
            let f = frame(&body, threshold);
            assert_eq!(next_frame(&f[..f.len() - 1]).unwrap(), None);
            let (end, start) = next_frame(&f).unwrap().unwrap();
            assert_eq!(end, f.len());
            let mut u = Unpacker::new();
            assert_eq!(u.open(&f[start..], threshold.is_some(), usize::MAX).unwrap(), body);
            assert_eq!(u.open(&f[start..], threshold.is_some(), 20).unwrap()[..20], body[..20]);
        }
    }
}
