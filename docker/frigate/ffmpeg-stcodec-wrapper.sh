#!/bin/bash
# Wrapper for SpacemiT FFmpeg (h264_stcodec) inside Frigate.
# libspacemit_mpp.so writes [MPP-DEBUG] messages to stdout (FD 1), which
# would otherwise corrupt Frigate's rawvideo pipe. Redirect video to pipe:3.
has_stcodec=0
for arg in "$@"; do
  case "$arg" in
    *stcodec*) has_stcodec=1 ;;
  esac
done
if [ "$has_stcodec" -eq 1 ]; then
  args=("$@")
  last_idx=$((${#args[@]} - 1))
  if [ "$last_idx" -ge 0 ] && { [ "${args[$last_idx]}" = "pipe:" ] || [ "${args[$last_idx]}" = "pipe:1" ]; }; then
    args[$last_idx]="pipe:3"
    exec 3>&1 1>/dev/null
    exec /usr/bin/ffmpeg "${args[@]}"
  fi
fi
exec /usr/bin/ffmpeg "$@"
