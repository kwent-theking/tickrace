# The rules of the race

The point is numbers that anyone can check, whoever they favour.

**The author of TickRace, [kwent-theking](https://github.com/kwent-theking), contributes to Horizon**, one of the
servers in the race. That is why nothing here depends on trust: the code is open, every raw run is in
[results/latest.json](../results/latest.json), and one command repeats all of it on your machine. If a rule favours
someone, open an issue.

## The same for everyone

- **One machine, one server at a time.** The server gets three quarters of the CPU cores. The players get the rest,
  so they never slow the server down.
- **The newest public build** of each server, downloaded from its own project.
- **Its own default settings**, as you would get them. Only these are changed, for all of them: the world's seed, a
  view and simulation distance of 10, creative mode, easy difficulty, 200 player slots, flying allowed, no account
  check (the players are bots) and the network port. Limits that stop many players joining from one address are off.
  Defaults can hold a server back: Paper makes new land with one thread on 3 cores. In a test with
  `worker-threads: 3` it made 78 chunks a second instead of 47.
- **Java servers get 4 GB of heap** (`-Xmx4G`) and no other flags. A bigger heap uses more RAM and may run smoother.
- **A fresh world every time**, from the same seed.
- **Several rounds.** Every other round runs in the opposite order. The site shows the middle round, and the file
  keeps every round with its lowest and highest value.

## Measured from the outside

No number comes from a server's own report.

- **TPS**: the server tells every player the time once every 20 ticks. The players note when it arrives. If it takes
  1.25 seconds instead of 1, the server runs at 16 TPS. For Folia this shows the part of the world the players are in.
- **CPU and RAM**: read from the operating system, for the server and everything it starts.
- **Chunks**: counted when they reach a player.
- **Blocks**: read from the chunks a player receives and compared with vanilla's, block by block.

## The events

| Event | What happens | What counts |
|---|---|---|
| Start | The server starts with a new world and one player joins | Seconds until the player sees the whole view; RAM after that |
| New land | 24 players fly outwards in all directions as fast as creative flight allows | New chunks a second that reach the players |
| Crowd | 100 players move about near the spawn | TPS, CPU, RAM |
| Mobs | 2,000 animals and zombies on one platform | TPS, CPU, and how many of them really move |

The players answer the server like a real game does, but they don't fight, build or open chests, and there is no
plugin or redstone. A real server does more.

## Fast, or unfinished?

A server that leaves things out has less to do. So the race also checks:

- **World**: how much of the land around the spawn is, block for block, what vanilla makes from the same seed.
  Vanilla against itself is the yardstick: it isn't at 100 % either.
- **Mobs that move**: a mob that stands still costs nothing.

These two don't cover everything. Pumpkin and SteelMC are still being written and say so themselves: a good time
of theirs is a promise, not yet a replacement for your server.

## Adding a server

It must be public, free to download, and let players join without an account check. Add a class to
[tickrace/servers.py](../tickrace/servers.py): how to find the newest build, install it and write the settings
above. Then run `python3 -m tickrace run --servers yours,vanilla --rounds 1 --accept-eula` and open a pull request.
