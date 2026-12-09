#!/bin/bash
# Run inside the Flatpak by flatpak.yml's smoke test: the ffmpeg on PATH reads every input format podcastificator
# accepts (clips.AUDIO_EXT) and has the filters and encoders it renders with (formats/*.yaml, config.CODECS).
set -euo pipefail
cd "$(mktemp -d)"
ffmpeg -v error -f lavfi -i "sine=frequency=300:duration=2" -ac 1 -ar 48000 src.wav

# one clip per format, then ffprobe must read its length and ffmpeg decode it the way audio.load does
make() { ffmpeg -v error -y -i src.wav "${@:2}" "$1"; }
make a.m4a -c:a aac; make alac.m4a -c:a alac; make a.aac -c:a aac; make a.mp4 -c:a aac; make a.mp3 -c:a libmp3lame
make a.ogg -c:a libvorbis; make a.opus -c:a libopus; make a.webm -c:a libopus; make a.flac -c:a flac
make a.wav -c:a pcm_s16le
for f in a.m4a alac.m4a a.aac a.mp4 a.mp3 a.ogg a.opus a.webm a.flac a.wav; do
  d=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$f")
  n=$(ffmpeg -v error -i "$f" -ac 1 -ar 16000 -f f32le - | wc -c)
  [ "$n" -gt 100000 ] || { echo "$f: decoded only $n bytes"; exit 1; }
  echo "$f: $d s, decodes"
done
# .amr and .3gp: no AMR encoder to make one, so the decoders must at least be there
for c in amrnb amrwb; do ffmpeg -hide_banner -decoders | grep -qw "$c" || { echo "no $c decoder"; exit 1; }; done

# the bundled formats' chain (formats/bom-dia-cuite.yaml), the speed-up, then each output encoder
chain="highpass=f=80,adeclip,afftdn=nf=-25:tn=1,agate=threshold=0.003:ratio=4:range=0.05:attack=5:release=250"
chain="$chain,acompressor=threshold=-21dB:ratio=3:attack=5:release=120:makeup=2,loudnorm=I=-18:TP=-2:LRA=7,atempo=1.05"
make chain.wav -af "$chain" -c:a pcm_f32le
make out.mp3 -c:a libmp3lame -b:a 128k; make out.m4a -c:a aac -b:a 128k; make out.wav -c:a pcm_s16le
echo "filters and encoders ok"
