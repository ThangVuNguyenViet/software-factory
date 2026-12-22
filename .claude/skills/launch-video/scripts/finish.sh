#!/usr/bin/env bash
# Puts the sound under a silent render at the level the video apps expect, then measures the result.
#   finish.sh silent.mp4 sound.wav out.mp4
# Two-pass loudness to -14 LUFS with the true peak under -1 dBTP. Fails when the result misses it, or holds a black frame.
set -euo pipefail
silent=$1 sound=$2 out=$3
measured=$(ffmpeg -hide_banner -nostats -i "$sound" -af loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json -f null - 2>&1 | sed -n '/^{/,/^}/p')
of() { sed -n "s/.*\"$1\" : \"\(.*\)\".*/\1/p" <<<"$measured"; }
ffmpeg -v error -y -i "$silent" -i "$sound" -map 0:v -map 1:a -c:v copy \
  -af "loudnorm=I=-14:TP=-1.5:LRA=11:measured_I=$(of input_i):measured_TP=$(of input_tp):measured_LRA=$(of input_lra):measured_thresh=$(of input_thresh):offset=$(of target_offset),aresample=48000" \
  -c:a aac -b:a 192k -shortest -movflags +faststart "$out"
report=$(ffmpeg -hide_banner -nostats -i "$out" -af ebur128=peak=true:framelog=quiet -vf blackdetect=d=0.03 -f null - 2>&1)
loudness=$(sed -n 's/^ *I: *\(-[0-9.]*\) LUFS.*/\1/p' <<<"$report" | tail -1)
peak=$(sed -n 's/^ *Peak: *\(-*[0-9.]*\) dBFS.*/\1/p' <<<"$report" | tail -1)
echo "$out: $loudness LUFS, peak $peak dBTP"
if grep -q black_start <<<"$report"; then echo "black frames:" >&2; grep black_start <<<"$report" >&2; exit 1; fi
awk -v i="$loudness" -v p="$peak" 'BEGIN { exit !(i >= -15 && i <= -13 && p <= -1) }' || { echo "loudness is outside -14 +/- 1 LUFS or the peak is over -1 dBTP" >&2; exit 1; }
