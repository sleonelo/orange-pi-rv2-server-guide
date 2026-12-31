#!/usr/bin/env bash
# Reproducible build wrapper for Frigate v0.18.4 on riscv64 (Orange Pi RV2)
#
# Assembles the complete Docker build context by cloning upstream Frigate,
# building the web UI natively on the host, verifying SHA256 checksums of all
# pre-built riscv64 assets in this repository, and invoking docker buildx.
#
# Usage:
#   ./docker/frigate/build.sh [--prepare-only] [--no-web] [--tag IMAGE_TAG]
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
FRIGATE_REPO="${FRIGATE_REPO:-https://github.com/blakeblackshear/frigate.git}"
FRIGATE_TAG="${FRIGATE_TAG:-v0.18.4}"
BUILD_DIR="${BUILD_DIR:-${REPO_ROOT}/.build/frigate-${FRIGATE_TAG}}"
IMAGE_TAG="${IMAGE_TAG:-frigate-riscv64:0.18.4-lite}"
PREPARE_ONLY=0
BUILD_WEB=1

while [[ $# -gt 0 ]]; do
  case "$1" in
    --prepare-only) PREPARE_ONLY=1; shift ;;
    --no-web)       BUILD_WEB=0; shift ;;
    --tag)          IMAGE_TAG="$2"; shift 2 ;;
    -h|--help)
      sed -n '2,10p' "$0"
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 1
      ;;
  esac
done

echo "==> Verifying SHA256 checksums of repository riscv64 assets..."
(cd "${REPO_ROOT}" && sha256sum -c SHA256SUMS --ignore-missing)

if [[ ! -d "${BUILD_DIR}/.git" ]]; then
  echo "==> Cloning upstream Frigate (${FRIGATE_TAG}) into ${BUILD_DIR}..."
  mkdir -p "$(dirname "${BUILD_DIR}")"
  git clone --depth=1 --branch "${FRIGATE_TAG}" "${FRIGATE_REPO}" "${BUILD_DIR}"
else
  echo "==> Reusing existing Frigate checkout at ${BUILD_DIR}"
fi

if [[ "${BUILD_WEB}" -eq 1 && ! -d "${BUILD_DIR}/web/dist" ]]; then
  echo "==> Building Frigate React/Vite frontend natively on host..."
  (cd "${BUILD_DIR}/web" && npm ci && npm run build)
fi

echo "==> Staging riscv64 Dockerfile, requirements, and pre-built binaries..."
cp "${REPO_ROOT}/docker/frigate/Dockerfile.riscv64" "${BUILD_DIR}/Dockerfile.riscv64"
cp "${REPO_ROOT}/docker/frigate/requirements-riscv64.txt" "${BUILD_DIR}/requirements-riscv64.txt"

mkdir -p "${BUILD_DIR}/coral-files/lib/throttled" "${BUILD_DIR}/coral-files/lib/direct"
cp "${REPO_ROOT}/bin-riscv64/tempio" "${BUILD_DIR}/coral-files/tempio"
cp "${REPO_ROOT}/bin-riscv64/go2rtc" "${BUILD_DIR}/coral-files/go2rtc"
cp "${REPO_ROOT}/bin-riscv64/libedgetpu-throttled/libedgetpu.so.1.0" "${BUILD_DIR}/coral-files/lib/throttled/libedgetpu.so.1.0"
cp "${REPO_ROOT}/bin-riscv64/libedgetpu-direct/libedgetpu.so.1.0" "${BUILD_DIR}/coral-files/lib/direct/libedgetpu.so.1.0"
cp "${REPO_ROOT}/bin-riscv64/tflite_runtime-2.19.1-cp312-cp312-linux_riscv64.whl" "${BUILD_DIR}/coral-files/tflite_runtime-2.19.1-cp312-cp312-linux_riscv64.whl"

echo "==> Build context ready at ${BUILD_DIR}"
if [[ "${PREPARE_ONLY}" -eq 1 ]]; then
  echo "Prepared build context (--prepare-only). Run manually with:"
  echo "  docker buildx build --platform linux/riscv64 -f ${BUILD_DIR}/Dockerfile.riscv64 -t ${IMAGE_TAG} --load ${BUILD_DIR}"
  exit 0
fi

echo "==> Building ${IMAGE_TAG} for linux/riscv64 via docker buildx..."
docker buildx build \
  --platform linux/riscv64 \
  -f "${BUILD_DIR}/Dockerfile.riscv64" \
  -t "${IMAGE_TAG}" \
  --load \
  "${BUILD_DIR}"

echo "==> Build complete: ${IMAGE_TAG}"
echo "Next steps for VPU + 2 TOPS AI:"
echo "  1. Install SpacemiT mpp_0.1.6~bpo2+1, ffmpeg 6.1.1-3ubuntu5bb8, spacemit-tcm, python3-spacemit-ort"
echo "  2. Install docker/frigate/ffmpeg-stcodec-wrapper.sh and configs/spacemit-ort.conf"
echo "  3. Mount docker/frigate/patches/* and bin-riscv64/cv2.cpython-312-riscv64-linux-gnu.so (see configs/run-coral-ort.example.sh)"
