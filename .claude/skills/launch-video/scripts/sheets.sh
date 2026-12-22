#!/usr/bin/env bash
# The pictures a reviewer needs from a finished video, in <folder>: seconds.png (one frame a second, timed), phone.png (every two seconds at
# the size of a feed thumbnail) and one cut-<time>.png per time given (twelve frames around it).
#   sheets.sh video.mp4 folder [cut time ...]
set -euo pipefail
video=$1 folder=$2
shift 2
mkdir -p "$folder"
length=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$video")
rows=$(awk -v s="$length" 'BEGIN { print int((s + 8) / 8) }')
ffmpeg -v error -y -i "$video" -vf "fps=1,scale=270:-1,drawtext=text='%{pts\:hms}':fontsize=18:fontcolor=red:x=4:y=4,tile=8x$rows:padding=4" -frames:v 1 "$folder/seconds.png"
ffmpeg -v error -y -i "$video" -vf "fps=0.5,scale=180:-1,tile=8x$rows:padding=4" -frames:v 1 "$folder/phone.png"
for cut in "$@"; do
  from=$(awk -v c="$cut" 'BEGIN { print (c > 0.2 ? c - 0.2 : 0) }')
  ffmpeg -v error -y -ss "$from" -t 0.4 -i "$video" -vf "scale=300:-1,tile=6x2:padding=4" -frames:v 1 "$folder/cut-$cut.png"
done
ls "$folder"
