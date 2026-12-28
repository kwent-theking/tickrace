//! `race-bots play`: N players join a server on this machine. When all of them see the whole view it prints
//! `ready X Y Z` (where the first one stands). Then it takes lines on stdin: `/command` is sent by the first
//! player, `go` starts the warm-up and after it the measured window. The results are one line of JSON.
//! `race-bots compare A B AIR,AIR…`: how much of two saved worlds is the same.

mod bot;
mod wire;
mod world;

use std::collections::{HashSet, VecDeque};
use std::fs::File;
use std::io::{BufWriter, Write};
use std::sync::atomic::{AtomicBool, AtomicU64, AtomicUsize, Ordering::Relaxed};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

#[derive(Clone, Copy)]
pub enum Move {
    Stand,
    Walk,
    Explore,
}

pub struct Options {
    pub port: u16,
    pub protocol: i32,
    pub bots: usize,
    pub view: u8,
    pub movement: Move,
    pub ground: bool,
    /// Time between two joins.
    join_every: Duration,
    seconds: u64,
    /// Moving, but not yet measured: a Java server needs a while to reach its speed.
    warmup: u64,
    /// How long all of them may take to join and see everything.
    patience: Duration,
}

#[derive(Default)]
pub struct Shared {
    pub joined: AtomicUsize,
    pub ready: AtomicUsize,
    pub moving: AtomicBool,
    pub measuring: AtomicBool,
    pub stop: AtomicBool,
    pub chunks: Mutex<HashSet<(i32, i32)>>,
    pub new_chunks: AtomicU64,
    pub home: Mutex<[f64; 3]>,
    pub commands: Mutex<VecDeque<String>>,
    pub dump: Option<Mutex<BufWriter<File>>>,
    lost: Mutex<Vec<String>>,
}

static TAPE: std::sync::OnceLock<Mutex<BufWriter<File>>> = std::sync::OnceLock::new();
pub fn tape(kind: u8, body: &[u8]) {
    let t = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).expect("after 1970").as_secs_f64();
    if let Some(f) = TAPE.get() {
        let mut f = f.lock().expect("no bot panics");
        let _ = f.write_all(&[kind]).and_then(|()| f.write_all(&t.to_le_bytes())).and_then(|()| f.write_all(&(body.len() as u32).to_le_bytes())).and_then(|()| f.write_all(body));
    }
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let done = match args.first().map(String::as_str) {
        Some("play") => play(&args[1..]),
        Some("compare") if args.len() == 4 => {
            let air: Vec<u16> = args[3].split(',').filter_map(|n| n.parse().ok()).collect();
            world::compare(&args[1], &args[2], &air).map_err(|e| e.to_string())
        }
        _ => Err("usage: race-bots play --port N --protocol N --ids FILE [--bots N] [--move stand|walk|explore] \
                  [--warmup S] [--seconds S] [--view N] [--join-every MS] [--patience S] [--dump FILE] | \
                  race-bots compare A B AIR_IDS"
            .into()),
    };
    match done {
        Ok(line) => println!("{line}"),
        Err(e) => {
            eprintln!("race-bots: {e}");
            std::process::exit(1);
        }
    }
}

fn play(args: &[String]) -> Result<String, String> {
    let find = |name: &str| args.iter().position(|a| a == name).and_then(|i| args.get(i + 1));
    let number = |name: &str, default: Option<u64>| match find(name) {
        Some(v) => v.parse::<u64>().map_err(|_| format!("{name} needs a number")),
        None => default.ok_or(format!("{name} is needed")),
    };
    let ids = std::fs::read_to_string(find("--ids").ok_or("--ids is needed")?).map_err(|e| e.to_string())?;
    let ids = Arc::new(wire::Ids::parse(&ids));
    let o = Arc::new(Options {
        port: number("--port", None)? as u16,
        protocol: number("--protocol", None)? as i32,
        bots: number("--bots", Some(1))? as usize,
        view: number("--view", Some(10))? as u8,
        movement: match find("--move").map_or("stand", String::as_str) {
            "stand" => Move::Stand,
            "walk" => Move::Walk,
            "explore" => Move::Explore,
            other => return Err(format!("no movement called {other}")),
        },
        ground: args.iter().any(|a| a == "--ground"),
        join_every: Duration::from_millis(number("--join-every", Some(200))?),
        seconds: number("--seconds", Some(30))?,
        warmup: number("--warmup", Some(0))?,
        patience: Duration::from_secs(number("--patience", Some(180))?),
    });
    let shared = Arc::new(Shared {
        dump: match find("--dump") {
            Some(f) => Some(Mutex::new(BufWriter::new(File::create(f).map_err(|e| e.to_string())?))),
            None => None,
        },
        ..Shared::default()
    });

    if let Some(f) = find("--tape") { let _ = TAPE.set(Mutex::new(BufWriter::with_capacity(1 << 20, File::create(f).map_err(|e| e.to_string())?))); }
    let began = Instant::now();
    let mut threads = Vec::new();
    for index in 0..o.bots {
        let (o2, ids, shared) = (o.clone(), ids.clone(), shared.clone());
        threads.push(std::thread::spawn(move || {
            let mut seen = bot::Seen::default();
            if let Err(e) = bot::run(&o2, &ids, &shared, index, &mut seen)
                && !shared.stop.load(Relaxed)
            {
                shared.lost.lock().expect("no bot panics").push(format!("Racer{index}: {e}"));
            }
            seen
        }));
        std::thread::sleep(o.join_every);
    }
    let lost = || shared.lost.lock().expect("no bot panics").len();
    while shared.ready.load(Relaxed) < o.bots && lost() == 0 && began.elapsed() < o.patience {
        std::thread::sleep(Duration::from_millis(5));
    }
    let load = began.elapsed().as_secs_f64();
    let [x, y, z] = *shared.home.lock().expect("no bot panics");
    println!("ready {x:.1} {y:.1} {z:.1}");
    std::io::stdout().flush().map_err(|e| e.to_string())?;
    for line in std::io::stdin().lines() {
        match line.map_err(|e| e.to_string())?.strip_prefix('/') {
            Some(command) => shared.commands.lock().expect("no bot panics").push_back(command.to_owned()),
            None => break,
        }
    }
    shared.moving.store(true, Relaxed);
    std::thread::sleep(Duration::from_secs(o.warmup));
    println!("measuring");
    std::io::stdout().flush().map_err(|e| e.to_string())?;

    let started = Instant::now();
    shared.measuring.store(true, Relaxed);
    std::thread::sleep(Duration::from_secs(o.seconds));
    shared.measuring.store(false, Relaxed);
    let took = started.elapsed().as_secs_f64();
    let (joined, ready, lost_n) = (shared.joined.load(Relaxed), shared.ready.load(Relaxed), lost());
    println!("measured");
    std::io::stdout().flush().map_err(|e| e.to_string())?;
    shared.stop.store(true, Relaxed);
    let seen: Vec<bot::Seen> = threads.into_iter().map(|t| t.join().expect("no bot panics")).collect();
    if let Some(f) = TAPE.get() { let _ = f.lock().expect("no bot panics").flush(); }
    if let Some(out) = &shared.dump {
        out.lock().expect("no bot panics").flush().map_err(|e| e.to_string())?;
    }

    // Two clocks: how fast the world's age moved on, and how often its time packets came (every 20 ticks).
    let mut age = Vec::new();
    let mut beat = Vec::new();
    let mut longest = 0f64;
    for s in &seen {
        let times: Vec<_> = s.times.iter().map(|(at, age)| ((*at - started).as_secs_f64(), *age)).collect();
        let (by_age, by_beat, gap) = pace(&times, took);
        age.push(by_age);
        beat.push(by_beat);
        longest = longest.max(gap);
    }
    let mut joins: Vec<f64> = seen.iter().map(|s| s.join).filter(|j| *j > 0.0).collect();
    let most = |f: fn(&bot::Seen) -> usize| seen.iter().map(f).max().unwrap_or(0);
    let reasons = shared.lost.lock().expect("no bot panics").iter().take(5).map(|r| quote(r)).collect::<Vec<_>>();
    Ok(format!(
        "{{\"seconds\":{took:.3},\"bots\":{},\"joined\":{joined},\"ready\":{ready},\"lost\":{lost_n},\
         \"load_s\":{load:.3},\"join_median_s\":{:.4},\"tps_age\":{:.3},\"tps_beat\":{:.3},\"longest_gap_s\":{longest:.3},\
         \"new_chunks\":{},\"chunks_seen\":{},\"entities\":{},\"moved\":{},\"mbit_s\":{:.2},\"reasons\":[{}]}}",
        o.bots,
        median(&mut joins),
        median(&mut age),
        median(&mut beat),
        shared.new_chunks.load(Relaxed),
        shared.chunks.lock().expect("no bot panics").len(),
        most(|s| s.entities.len()),
        most(|s| s.moved.len()),
        seen.iter().map(|s| s.bytes).sum::<u64>() as f64 * 8e-6 / took,
        reasons.join(",")
    ))
}

/// Ticks a second by the world's age and by the time packets, and the longest wait for one, out of
/// [(seconds since the start, world age)] in a window of `took` seconds.
fn pace(times: &[(f64, i64)], took: f64) -> (f64, f64, f64) {
    if let [first, .., last] = times {
        let gap = times.windows(2).map(|w| w[1].0 - w[0].0).fold(0.0, f64::max);
        return ((last.1 - first.1) as f64 / (last.0 - first.0), 20.0 * (times.len() - 1) as f64 / (last.0 - first.0), gap);
    }
    // It all but stood still. One packet stands for 20 ticks.
    let rate = 20.0 * times.len() as f64 / took;
    (rate, rate, times.first().map_or(took, |t| t.0.max(took - t.0)))
}

fn median(v: &mut [f64]) -> f64 {
    v.sort_by(f64::total_cmp);
    v.get(v.len() / 2).copied().unwrap_or(0.0)
}

fn quote(s: &str) -> String {
    let clean: String = s.chars().map(|c| if c.is_control() { ' ' } else { c }).collect();
    format!("\"{}\"", clean.replace('\\', "\\\\").replace('"', "\\\""))
}
