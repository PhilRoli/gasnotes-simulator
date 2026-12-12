#!/usr/bin/env bash
# One-off: convert echo GIFs to looping-friendly H.264 MP4 (muted, even dimensions, faststart).
set -euo pipefail
cd "$(dirname "$0")/../app/static/radiology/echo"
for gif in */*.gif; do
  ffmpeg -y -loglevel error -i "$gif" -movflags +faststart -pix_fmt yuv420p \
    -vf "scale=trunc(iw/2)*2:trunc(ih/2)*2" -c:v libx264 -crf 28 -an "${gif%.gif}.mp4"
done
