# The video

Real servers, recorded while they race, and filmed in Horizon's game client with the game's own look. None of the
game's files are in here: they come from your own copy of Minecraft.

1. `recorder/` is the players' program with one more option: `--tape FILE` keeps every packet the first player
   gets and every new chunk, with the time.
2. `tools/tape.py SERVER EVENT OUT` races one server and records it, with its CPU and RAM four times a second.
   `alltapes.sh` does all of them (about 25 minutes, nothing else may run).
3. `tools/mkreplay.py` turns a recording into a replay the client opens; `shoot.sh` films it with a camera path
   from `cams2.py`.
4. `filmall2.sh` films every scene, `split.sh` turns films into pictures, `data.py` collects the numbers.
5. `video.html` draws the film: footage, live numbers, results. `film.js` writes the file, `wind.py` the sound.

Paths in the scripts are those of the machine it was made on (/home/user/w).
