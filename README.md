# TickRace

**Which Minecraft server is fastest?** One command downloads Horizon, Paper, Purpur, Folia, Fabric, Pumpkin, SteelMC
and vanilla, runs the same race with each of them on your machine, and writes down who was how fast.

- **The same for everyone:** the same world, players, machine and settings, and the newest build of each server.
- **Measured from the outside:** what the players receive and what the operating system counts. Nothing comes from a
  server's own reports.
- **Fast, or unfinished?** The race also checks whether the world is the one vanilla makes, block by block, and
  whether the mobs really move.
- **Always the newest:** every day everyone races again, each with its newest build. Then the race is filmed in the game,
  and [the site](https://kwent-theking.github.io/tickrace/) updates itself.

## Results of 27 December 2026

Three rounds on a cloud machine with 4 cores (3 for the server), Java servers with 4 GB of heap. The middle round:

| Server | Start to play | New chunks a second | CPU cores for 100 players | TPS with 2,000 mobs | CPU cores for them | RAM, one player | Same world as vanilla |
|---|---|---|---|---|---|---|---|
| SteelMC | 2.2 s | 335 | 0.65 | 20.0 | 0.59 | 290 MB | 99.7 % |
| Pumpkin | 3.9 s | 143 | 1.07 | 20.0 | 0.71 | 215 MB | 91.5 % |
| Horizon | 4.6 s | 244 | 0.41 | 20.0 | 0.47 | 383 MB | 99.5 % |
| Vanilla | 18.2 s | 52 | 2.50 | 17.6 | 1.24 | 1005 MB | 99.6 % |
| Paper | 19.2 s | 47 | 1.78 | 20.0 | 0.90 | 1142 MB | 99.5 % |
| Purpur | 19.8 s | 46 | 1.62 | 20.0 | 0.97 | 1190 MB | 99.5 % |
| Folia | 20.9 s | 42 | 0.96 | 20.0 | 0.96 | 1089 MB | 99.7 % |
| Fabric + mods | 21.5 s | 47 | 2.11 | 20.0 | 0.99 | 1048 MB | 99.5 % |

Two starts of vanilla itself agree on 99.6 % of the blocks, so anything near that is as good as it gets. Pumpkin and
SteelMC are still being written: SteelMC spawned the 1,600 animals but not the 400 zombies. Paper, Purpur and Folia make
new land with one thread on 3 cores by default. In a test with `worker-threads: 3`, Paper made 78 chunks a second. Also, SteelMC and Folia run Minecraft 26.3, the others 26.4.1.

## Race them yourself

You need Linux with 4 CPU cores and 8 GB of RAM, Python 3.11, Java 25 and [Rust](https://rustup.rs).

```sh
git clone https://github.com/kwent-theking/tickrace
cd tickrace
python3 -m tickrace run --accept-eula
```

`--accept-eula` says that you agree to [Minecraft's licence](https://aka.ms/MinecraftEULA). A full race takes about
two hours. A quick look at two servers takes a few minutes:

```sh
python3 -m tickrace run --servers paper,horizon --rounds 1 --accept-eula
```

| Option | What it does |
|---|---|
| `--servers a,b` | only these: `horizon`, `paper`, `purpur`, `folia`, `fabric`, `pumpkin`, `steelmc`, `vanilla` |
| `--events a,b` | only these: `start`, `explore`, `crowd`, `mobs` |
| `--rounds N` | how often everything is repeated (3) |
| `--heap 4G` | memory for the Java servers |
| `--use NAME=PATH@LABEL` | race your own build of a server |
| `--out FILE` | where the results go (`results/latest.json`) |

To look at your own results, copy them next to the page: `cp results/*.json site/ && python3 -m http.server -d site`

## Is it fair?

I'm [kwent-theking](https://github.com/kwent-theking), and I contribute to Horizon, one of the servers in the race.
So don't take my word for it: [the rules](docs/rules.md) are written down, every single run is in
[results/latest.json](results/latest.json), and Horizon doesn't win everything. If you make one of these servers and
think that something is set up wrong, please open an issue.

## How it works

`tickrace/` (Python, no packages needed) downloads and starts the servers and reads CPU and RAM. `bots/` (Rust) is up
to a hundred players in one small program. They speak the real protocol, and they learn a new Minecraft version's
packet numbers from the official server itself, so most updates need no change here.

## Licence

[MIT](LICENSE). TickRace ships no server and no file of Mojang's: your machine downloads them from their makers.
It is not an official Minecraft product and is not approved by or associated with Mojang or Microsoft.
