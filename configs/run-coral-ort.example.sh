#!/usr/bin/env bash
# Example production launcher for Frigate 0.18.4 on Orange Pi RV2 (riscv64)
# Hardware stack:
#   - Google Coral M.2 (/dev/apex_0)           -> YOLOv9 object detection (~11-15 ms)
#   - Linlon-V5 VPU (/dev/video0 + dma_heap)   -> h264_stcodec hardware decode
#   - SpacemiT 2 TOPS AI (/dev/tcm)            -> FaceNet face recognition (~280-330 ms)
#   - ORT 1.24.0+spacemit.a3 (RVV 1.0, 1 thr)  -> YAMNet INT8 audio detection (~124 ms)
set -euo pipefail

FRIGATE_DIR="${FRIGATE_DIR:-/opt/frigate}"
RECORDINGS_DIR="${RECORDINGS_DIR:-/mnt/frigate-usb/recordings}"
IMAGE="${IMAGE:-ghcr.io/sleonelo/frigate-riscv64:0.18.4-lite-vpu-ort}"

docker stop frigate 2>/dev/null || true
docker rm frigate 2>/dev/null || true

docker run -d \
  --name frigate \
  --restart unless-stopped \
  --shm-size=256m \
  --memory=2048m \
  --log-opt max-size=20m \
  --log-opt max-file=3 \
  --device-cgroup-rule="c 120:* rmw" \
  --device-cgroup-rule="c 189:* rmw" \
  --device=/dev/apex_0:/dev/apex_0 \
  --device=/dev/tcm:/dev/tcm \
  --device=/dev/video0:/dev/video0 \
  --device=/dev/dma_heap/linux,cma:/dev/dma_heap/linux,cma \
  --device=/dev/dma_heap/system:/dev/dma_heap/system \
  --device=/dev/bus/usb:/dev/bus/usb \
  -v /etc/localtime:/etc/localtime:ro \
  -v "${FRIGATE_DIR}/config:/config" \
  -v "${FRIGATE_DIR}/media:/media/frigate" \
  -v "${RECORDINGS_DIR}:/media/frigate/recordings" \
  -v "${FRIGATE_DIR}/models:/media/models:ro" \
  -v "${FRIGATE_DIR}/patches/cv2.cpython-312-riscv64-linux-gnu.so:/usr/local/lib/python3.12/dist-packages/cv2.cpython-312-riscv64-linux-gnu.so:ro" \
  -v "${FRIGATE_DIR}/patches/services.py:/opt/frigate/frigate/util/services.py:ro" \
  -v "${FRIGATE_DIR}/patches/ffmpeg_presets.py:/opt/frigate/frigate/ffmpeg_presets.py:ro" \
  -v "${FRIGATE_DIR}/patches/audio.py:/opt/frigate/frigate/events/audio.py:ro" \
  -v "${FRIGATE_DIR}/patches/face_embedding.py:/opt/frigate/frigate/embeddings/onnx/face_embedding.py:ro" \
  -v "${FRIGATE_DIR}/patches/edgetpu_tfl.py:/opt/frigate/frigate/detectors/plugins/edgetpu_tfl.py:ro" \
  -v "${FRIGATE_DIR}/lib/libedgetpu.so.1.0:/usr/lib/riscv64-linux-gnu/libedgetpu.so.1.0:ro" \
  -v "${FRIGATE_DIR}/lib/libedgetpu.so.1.0:/usr/local/lib/libedgetpu.so.1.0:ro" \
  --mount type=tmpfs,destination=/tmp/cache,tmpfs-size=134217728 \
  -p 5000:5000 \
  -p 8971:8971 \
  -p 1984:1984 \
  -p 8554:8554 \
  -p 8555:8555/tcp \
  -p 8555:8555/udp \
  "${IMAGE}"
