#!/bin/sh
# Frames folder -> clip, with a soft glow around the lights and a little film grain.
set -eu
ffmpeg -y -loglevel error -framerate 30 -i "$1/%04d.png" -filter_complex \
"[0:v]format=gbrp,split[a][b];[b]curves=all='0/0 0.72/0 1/1',gblur=sigma=14[g];[a][g]blend=all_mode=screen:all_opacity=0.65,noise=alls=3:allf=t,format=yuv420p" \
-c:v libx264 -preset slow -crf 15 -color_range tv -colorspace bt709 -color_primaries bt709 -color_trc bt709 -f mp4 "$2.part"
mv "$2.part" "$2"
