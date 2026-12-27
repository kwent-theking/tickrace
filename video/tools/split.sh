cd /home/user/w
for n in "$@"; do mkdir -p "f/$n"; ffmpeg -v error -y -i "o/$n/video.mp4" -vf "select='gte(n,60)'" -fps_mode passthrough -q:v 2 "f/$n/%05d.jpg"; echo "$n" "$(ls "f/$n" | wc -l)"; done
