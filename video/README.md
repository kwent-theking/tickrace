# The film

After every daily race GitHub Actions makes a film of it and shows it on the site. All of it is real: the servers are
recorded while they race, and the recordings are filmed in Horizon's game client with the game's own look. None of the
game's files are in here: they are fetched from Mojang while the film is made, and only the finished film is kept.

    python3 -m tickrace run --accept-eula
    python3 video/make.py

`make.py` runs these steps:

1. **Record** (`record.py`, `recorder/`): each server that raced runs short extra races. The recorder is the players'
   program with one more option, `--tape FILE`: it keeps every packet the first player gets and every new chunk, with the
   time. CPU and RAM are read four times a second.
2. **Make replays** (`replay.py`): recordings become `.mcpr` files that the client opens.
3. **Film** (`camera.py`): the client draws each scene at exactly 60 pictures a second of the game, without a graphics
   card. The camera paths belong to the race's world, so another seed needs other paths.
4. **Draw** (`video.html`, `film.js`, `wind.py`): the page puts the live numbers and the results over the footage, and
   the sound is made from noise and sine waves.

Results in the film are those of the race. The moving CPU numbers before them come from the one recorded run.
A server whose recording fails is left out of the film.

Needed besides what a race needs: ffmpeg, xvfb, libxkbcommon-x11, a Vulkan driver (`mesa-vulkan-drivers` will do), Node
with `playwright-core`, and Chrome (its path in `CHROME`). It takes about an hour on 4 cores. `--reuse` keeps the
recordings and films that are there already, which helps when only the page changes.
