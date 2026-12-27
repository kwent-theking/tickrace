cd /home/user/w/s
bash shoot.sh world-pumpkinmap mapp 2 2688x2688 map 0 rd=40 settle opts=renderClouds:false gfx=fog:false
( bash shoot.sh world-wide title 60 2560x1440 title 0 rd=40 settle; bash shoot.sh scene-crowd crowd 60 2560x1440 crowd 0 rd=24 settle; bash shoot.sh world-vanilla world-vanilla 60 2560x1440 world 0 rd=24 settle ) &
( bash shoot.sh world-wide join 60 640x720 join 0 rd=24 settle; bash shoot.sh scene-mobs mobs 60 2560x1440 mobs 0 rd=24 settle;  bash shoot.sh world-pumpkin world-pumpkin 60 2560x1440 world 0 rd=24 settle ) & wait
bash shoot.sh world-wide end 60 2560x1440 end 0 rd=40 settle
echo ALLFILMED
