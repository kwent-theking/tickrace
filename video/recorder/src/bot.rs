//! One player: joins, answers what a real client answers, moves, and notes what the server sends.

use crate::wire::{Ids, Packet, Reader, Unpacker, bad, frame, next_frame};
use crate::{Move, Options, Shared, world};
use std::collections::HashSet;
use std::io::{self, Read, Write};
use std::net::TcpStream;
use std::sync::atomic::Ordering::Relaxed;
use std::time::{Duration, Instant};

const TICK: Duration = Duration::from_millis(50);

struct Conn {
    tcp: TcpStream,
    buf: Vec<u8>,
    start: usize,
    /// The server's compression threshold, once it is in use.
    threshold: Option<usize>,
    tape: bool,
}

impl Conn {
    fn send(&mut self, p: Packet) -> io::Result<()> {
        self.tcp.write_all(&frame(p.body(), self.threshold))
    }
    /// The next frame's place in `buf`, or None when `until` comes first.
    fn frame(&mut self, until: Instant) -> io::Result<Option<(usize, usize)>> {
        loop {
            if let Some((end, content)) = next_frame(&self.buf[self.start..])? {
                let at = (self.start + content, self.start + end);
                self.start += end;
                return Ok(Some(at));
            }
            self.buf.drain(..self.start);
            self.start = 0;
            let left = until.saturating_duration_since(Instant::now());
            if left.is_zero() {
                return Ok(None);
            }
            self.tcp.set_read_timeout(Some(left.max(Duration::from_micros(100))))?;
            let old = self.buf.len();
            self.buf.resize(old + 65536, 0);
            let got = self.tcp.read(&mut self.buf[old..]);
            self.buf.truncate(old + *got.as_ref().unwrap_or(&0));
            match got {
                Ok(0) => return Err(bad("the server closed the connection")),
                Ok(_) => {}
                Err(e) if matches!(e.kind(), io::ErrorKind::WouldBlock | io::ErrorKind::TimedOut) => return Ok(None),
                Err(e) => return Err(e),
            }
        }
    }
    /// The next whole packet, while joining.
    fn packet(&mut self, un: &mut Unpacker, until: Instant) -> io::Result<(i32, Vec<u8>)> {
        let (from, to) = self.frame(until)?.ok_or_else(|| bad("the server stopped answering"))?;
        let mut r = Reader(un.open(&self.buf[from..to], self.threshold.is_some(), usize::MAX)?);
        if self.tape { crate::tape(0, r.0); }
        Ok((r.varint()?, r.0.to_vec()))
    }
}

/// Opens a connection and logs in, up to the start of play.
fn join(o: &Options, ids: &Ids, name: &str, un: &mut Unpacker) -> io::Result<Conn> {
    let tcp = TcpStream::connect(("127.0.0.1", o.port))?;
    tcp.set_nodelay(true)?;
    let mut c = Conn { tcp, buf: Vec::new(), start: 0, threshold: None, tape: name == "Racer0" };
    let until = Instant::now() + Duration::from_secs(60);
    c.send(
        Packet::new(ids.get("handshake/serverbound/intention"))
            .varint(o.protocol)
            .string("127.0.0.1")
            .raw(&o.port.to_be_bytes())
            .varint(2),
    )?;
    // Any UUID does: an offline server makes its own from the name.
    c.send(Packet::new(ids.get("login/serverbound/hello")).string(name).raw(&[0; 16]))?;
    let login = |n: &str| ids.get(&format!("login/clientbound/{n}"));
    // Until 26.3 compression starts with its packet; since 26.4 it starts once login has finished.
    let mut waiting = None;
    loop {
        let (id, body) = c.packet(un, until)?;
        if id == login("login_compression") {
            c.threshold = usize::try_from(Reader(&body).varint()?).ok();
        } else if id == login("setup_compression") {
            waiting = usize::try_from(Reader(&body).varint()?).ok();
        } else if id == login("login_finished") {
            c.send(Packet::new(ids.get("login/serverbound/login_acknowledged")))?;
            const COMPRESSION: u8 = 2;
            if waiting.is_some() && body.last().is_some_and(|options| options & COMPRESSION != 0) {
                c.threshold = waiting;
            }
            break;
        } else if id == login("login_disconnect") {
            return Err(bad(format!("refused: {}", String::from_utf8_lossy(&body))));
        } else if id == login("custom_query") {
            let n = Reader(&body).varint()?;
            c.send(Packet::new(ids.get("login/serverbound/custom_query_answer")).varint(n).raw(&[0]))?;
        } else if id == login("key") || id == login("hello") {
            return Err(bad("the server wants a paid account: it must run in offline mode"));
        }
    }
    configure(o, ids, &mut c, un)?;
    Ok(c)
}

/// The configuration phase: at a join, and whenever the server asks for it again.
fn configure(o: &Options, ids: &Ids, c: &mut Conn, un: &mut Unpacker) -> io::Result<()> {
    let until = Instant::now() + Duration::from_secs(60);
    let to = |n: &str| ids.get(&format!("configuration/serverbound/{n}"));
    let from = |n: &str| ids.get(&format!("configuration/clientbound/{n}"));
    // Language, view distance, chat shown, colours, skin parts, right hand, no text filter, listed, all particles.
    c.send(Packet::new(to("client_information")).string("en_us").raw(&[o.view, 0, 1, 127, 1, 0, 1, 0]))?;
    loop {
        let (id, body) = c.packet(un, until)?;
        if id == from("finish_configuration") {
            return c.send(Packet::new(to("finish_configuration")));
        } else if id == from("select_known_packs") {
            c.send(Packet::new(to("select_known_packs")).raw(&body))?;
        } else if id == from("keep_alive") {
            c.send(Packet::new(to("keep_alive")).raw(&body))?;
        } else if id == from("ping") {
            c.send(Packet::new(to("pong")).raw(&body))?;
        } else if id == from("code_of_conduct") {
            c.send(Packet::new(to("accept_code_of_conduct")))?;
        } else if id == from("disconnect") {
            return Err(bad(format!("refused: {}", String::from_utf8_lossy(&body))));
        }
    }
}

/// What one bot saw while the race was measured.
#[derive(Default)]
pub struct Seen {
    /// When each time packet came, and the world's age in it.
    pub times: Vec<(Instant, i64)>,
    pub entities: HashSet<i32>,
    pub moved: HashSet<i32>,
    pub bytes: u64,
    /// Seconds from connecting to standing in the world.
    pub join: f64,
}

struct Play {
    accept: i32,
    batch: i32,
    keep: i32,
    pong: i32,
    respawn: i32,
    loaded: i32,
    end_tick: i32,
    fly: i32,
    step: i32,
}

/// Plays until the race ends. An error means that the server dropped the bot.
pub fn run(o: &Options, ids: &Ids, shared: &Shared, index: usize, seen: &mut Seen) -> io::Result<()> {
    let mut un = Unpacker::new();
    let began = Instant::now();
    let mut c = join(o, ids, &format!("Racer{index}"), &mut un)?;
    let play = |n: &str| ids.get(&format!("play/clientbound/{n}"));
    let to = |n: &str| ids.get(&format!("play/serverbound/{n}"));
    let (chunk, forget, position, keep_alive, ping, batch, time, health, reconfigure, kick) = (
        play("level_chunk_with_light"),
        play("forget_level_chunk"),
        play("player_position"),
        play("keep_alive"),
        play("ping"),
        play("chunk_batch_finished"),
        play("set_time"),
        play("set_health"),
        play("start_configuration"),
        play("disconnect"),
    );
    let (add, moves) = (
        play("add_entity"),
        [play("move_entity_pos"), play("move_entity_pos_rot"), play("entity_position_sync"), play("teleport_entity")],
    );
    let send = Play {
        accept: to("accept_teleportation"),
        batch: to("chunk_batch_received"),
        keep: to("keep_alive"),
        pong: to("pong"),
        respawn: to("client_command"),
        loaded: to("player_loaded"),
        end_tick: to("client_tick_end"),
        fly: to("player_abilities"),
        step: to("move_player_pos"),
    };
    let mut have = HashSet::new();
    let mut land = std::collections::HashMap::<(i32, i32), [i32; 256]>::new();
    let mut last_look = 0f32;
    let mut pos: Option<[f64; 3]> = None;
    let mut home = [0.0; 3];
    let mut in_world = false;
    let mut ready = false;
    let mut next = Instant::now() + TICK;
    let mut ticks = 0u64;
    let mut rng = 0x9E37_79B9_7F4A_7C15u64.wrapping_mul(index as u64 + 1);
    let mut goal = None;
    // Servers differ in what they send at the edge of the view; every one of them sends this circle inside it.
    let reach = i32::from(o.view) - 1;
    let view: Vec<(i32, i32)> = (-reach..=reach)
        .flat_map(|x| (-reach..=reach).map(move |z| (x, z)))
        .filter(|(x, z)| x * x + z * z <= reach * reach)
        .collect();

    while !shared.stop.load(Relaxed) {
        if let Some((from, end)) = c.frame(next)? {
            let measuring = shared.measuring.load(Relaxed);
            if measuring {
                seen.bytes += (end - from) as u64;
            }
            let compressed = c.threshold.is_some();
            let mut r = Reader(un.open(&c.buf[from..end], compressed, 72)?);
            let id = r.varint()?;
            if index == 0 && c.tape { let whole = un.open(&c.buf[from..end], compressed, usize::MAX)?; crate::tape(1, whole); }
            let mut r = Reader(un.open(&c.buf[from..end], compressed, if o.ground && id == chunk { 4000 } else { 72 })?);
            let id = r.varint()?;
            if id == chunk {
                let at = (r.i32()?, r.i32()?);
                have.insert(at);
                if o.ground { let n = r.varint()?; for _ in 0..n { let kind = r.varint()?; let longs = r.len()?; let mut v = Vec::new(); for _ in 0..longs { v.push(r.i64()? as u64); } if kind == 5 { let mut h = [0i32; 256]; for (i, h) in h.iter_mut().enumerate() { *h = ((v[i / 7] >> (i % 7 * 9)) & 511) as i32 - 64; } land.insert(at, h); } } }
                let first = shared.chunks.lock().expect("no bot panics").insert(at);
                if first && measuring {
                    shared.new_chunks.fetch_add(1, Relaxed);
                }
                if first && index != 0 { let whole = un.open(&c.buf[from..end], compressed, usize::MAX)?; crate::tape(2, whole); }
                if let (true, Some(out)) = (first, &shared.dump) {
                    let whole = un.open(&c.buf[from..end], compressed, usize::MAX)?;
                    let mut r = Reader(whole);
                    r.varint()?;
                    let blocks = world::blocks(r.0)?;
                    world::save(&mut *out.lock().expect("no bot panics"), at.0, at.1, &blocks)?;
                }
            } else if id == forget {
                // Packed into one number: z in the high half, x in the low.
                let both = r.i64()?;
                have.remove(&(both as i32, (both >> 32) as i32));
            } else if moves.contains(&id) {
                if measuring {
                    seen.moved.insert(r.varint()?);
                }
            } else if id == add {
                seen.entities.insert(r.varint()?);
            } else if id == time {
                if measuring {
                    seen.times.push((Instant::now(), r.i64()?));
                }
            } else if id == batch {
                // Like a quick client: as many chunks a tick as the protocol lets it ask for.
                c.send(Packet::new(send.batch).f32(64.0))?;
            } else if id == position {
                let n = r.varint()?;
                let mut p = [r.f64()?, r.f64()?, r.f64()?];
                r.bytes(3 * 8)?; // speed
                let look = r.bytes(2 * 4)?.to_vec();
                let relative = r.i32()?;
                let old = pos.unwrap_or_default();
                for (axis, v) in p.iter_mut().enumerate() {
                    if relative & (1 << axis) != 0 {
                        *v += old[axis];
                    }
                }
                let answer = Packet::new(send.accept).varint(n).f64(p[0]).f64(p[1]).f64(p[2]);
                c.send(answer.raw(&look))?;
                if !in_world {
                    in_world = true;
                    seen.join = began.elapsed().as_secs_f64();
                    home = p;
                    if index == 0 {
                        *shared.home.lock().expect("no bot panics") = p;
                    }
                    shared.joined.fetch_add(1, Relaxed);
                }
                pos = Some(p);
            } else if id == keep_alive {
                let n = r.i64()?;
                c.send(Packet::new(send.keep).raw(&n.to_be_bytes()))?;
            } else if id == ping {
                let n = r.i32()?;
                c.send(Packet::new(send.pong).raw(&n.to_be_bytes()))?;
            } else if id == health {
                if r.f32()? <= 0.0 {
                    c.send(Packet::new(send.respawn).varint(0))?;
                }
            } else if id == reconfigure {
                c.send(Packet::new(to("configuration_acknowledged")))?;
                configure(o, ids, &mut c, &mut un)?;
                have.clear();
            } else if id == kick {
                let whole = un.open(&c.buf[from..end], compressed, 2000)?;
                return Err(bad(format!("kicked: {}", printable(whole))));
            }
        }
        if Instant::now() < next {
            continue;
        }
        next += TICK;
        if next < Instant::now() {
            next = Instant::now() + TICK;
        }
        let Some(p) = &mut pos else { continue };
        let under = (p[0].floor() as i32 >> 4, p[2].floor() as i32 >> 4);
        if !ready && view.iter().all(|(x, z)| have.contains(&(under.0 + x, under.1 + z))) {
            ready = true;
            c.send(Packet::new(send.loaded))?;
            c.send(Packet::new(send.fly).raw(&[2]))?;
            shared.ready.fetch_add(1, Relaxed);
        }
        if ready && index == 0 {
            let some: Vec<String> = {
                let mut all = shared.commands.lock().expect("no bot panics");
                let n = all.len().min(10);
                all.drain(..n).collect()
            };
            for command in some {
                c.send(Packet::new(to("chat_command")).string(&command))?;
            }
        }
        if ready {
            ticks += 1;
            let mut goes = *p;
            match o.movement {
                Move::Stand => {}
                // Outwards, each in its own direction, as fast as sprint-flying.
                Move::Explore => {
                    if goes[1] < 200.0 {
                        goes[1] = (goes[1] + 1.0).min(200.0);
                    } else if shared.moving.load(Relaxed) {
                        let angle = std::f64::consts::TAU * index as f64 / o.bots as f64;
                        goes[0] += angle.cos() * 1.09;
                        goes[2] += angle.sin() * 1.09;
                    }
                }
                // Here and there above the spawn, at walking speed.
                Move::Walk => {
                    if !o.ground && goes[1] < 140.0 {
                        goes[1] = (goes[1] + 1.0).min(140.0);
                    } else {
                        let (gx, gz) = *goal.get_or_insert_with(|| {
                            let mut unit = || {
                                rng ^= rng << 13;
                                rng ^= rng >> 7;
                                rng ^= rng << 17;
                                (rng >> 11) as f64 / (1u64 << 53) as f64 - 0.5
                            };
                            (home[0] + unit() * 160.0, home[2] + unit() * 160.0)
                        });
                        let (dx, dz) = (gx - goes[0], gz - goes[2]);
                        let far = dx.hypot(dz);
                        if far < 0.5 {
                            goal = None;
                        } else {
                            goes[0] += dx / far * 0.216;
                            goes[2] += dz / far * 0.216;
                            last_look = (-dx).atan2(dz).to_degrees() as f32;
                        }
                    }
                }
            }
            if o.ground && matches!(o.movement, Move::Walk) {
                let at = (goes[0].floor() as i32, goes[2].floor() as i32);
                if let Some(h) = land.get(&(at.0 >> 4, at.1 >> 4)) {
                    let y = f64::from(h[((at.1 & 15) * 16 + (at.0 & 15)) as usize]);
                    if (y - goes[1]).abs() > 2.5 { goes = *p; goal = None; }
                    else if y > goes[1] { goes[1] = (goes[1] + 0.42).min(y) } else { goes[1] = (goes[1] - 0.6).max(y) }
                }
            }
            // A client waits at the edge of what it has been sent.
            let into = (goes[0].floor() as i32 >> 4, goes[2].floor() as i32 >> 4);
            if into == under || have.contains(&into) {
                *p = goes;
            }
            if goes != home || ticks.is_multiple_of(20) {
                if o.ground { c.send(Packet::new(to("move_player_pos_rot")).f64(p[0]).f64(p[1]).f64(p[2]).f32(last_look).f32(0.0).raw(&[1]))?; } else { c.send(Packet::new(send.step).f64(p[0]).f64(p[1]).f64(p[2]).raw(&[0]))?; }
            }
        }
        c.send(Packet::new(send.end_tick))?;
    }
    Ok(())
}

fn printable(b: &[u8]) -> String {
    String::from_utf8_lossy(b).chars().filter(|c| !c.is_control() && *c != '\u{fffd}').take(200).collect()
}
