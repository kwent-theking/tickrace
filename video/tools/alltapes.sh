cd /home/user/w/s
for s in horizon vanilla steelmc paper pumpkin purpur folia fabric; do timeout 200 python3 tape.py $s explore ../cap/$s-explore 2>&1 | tail -n 1; done
for e in crowd:crowdfly mobs:mobs start:start; do for s in horizon vanilla steelmc paper pumpkin purpur folia fabric; do timeout 260 python3 tape.py $s ${e%:*} ../cap/$s-${e#*:} 2>&1 | tail -n 1; [ $s = horizon -o $s = vanilla ] || rm -f ../cap/$s-${e#*:}/tape.bin; done; done
echo ALLTAPES
