# TickRace

**Which Minecraft server is fastest?** One command downloads Horizon, Paper, Purpur, Folia, Fabric, Pumpkin, SteelMC
and vanilla, runs the same race with each of them on your machine, and writes down who was how fast.

- **The same for everyone:** the same world, players, machine and settings, and the newest build of each server.
- **Measured from the outside:** what the players receive and what the operating system counts. Nothing comes from a
  server's own reports.
- **Fast, or unfinished?** The race also checks whether the world is the one vanilla makes, block by block, and
  whether the mobs really move.
- **Always the newest:** when a server publishes a new build, everyone races again and the site updates itself.

RESULTS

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
