# Orange Pi RV2 (SpacemiT K1 / Ky X1 `riscv64`) — Production Home Server, Home Assistant, Frigate NVR, Hardware VPU & 2 TOPS / Coral AI Guide

[![CI — Integrity, Lint & Tests](https://github.com/sleonelo/orange-pi-rv2-server-guide/actions/workflows/ci.yml/badge.svg)](https://github.com/sleonelo/orange-pi-rv2-server-guide/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Target: riscv64 / 6.6.63-ky](https://img.shields.io/badge/Target-Orange%20Pi%20RV2%20%7C%206.6.63--ky-orange.svg)](#hardware--kernel-compatibility-scope)

A complete, field-tested engineering guide to running a full smart-home, networking, and AI NVR stack on the **Orange Pi RV2** (`riscv64`, SpacemiT K1 / Ky X1 8-core SoC, 4 GB RAM, NVMe boot, hardware Linlon-V5 VPU, integrated 2 TOPS AI, and dual M.2 M-Key PCIe slots).

> **Why this guide exists:** While `riscv64` SBCs lack pre-built upstream Docker images for applications like Home Assistant and Frigate NVR—and vendor multimedia/AI stacks require specific library combinations—the Orange Pi RV2 is remarkably capable once properly compiled and tuned. Every version, workaround, and benchmark in this document was verified on live hardware running Ubuntu 24.04 (`noble`) with kernel `6.6.63-ky`.

### Hardware & Kernel Compatibility Scope

> [!IMPORTANT]
> **Read before using on other RISC-V boards:** Pre-compiled kernel modules and vendor multimedia/TCM recipes are tightly coupled to the **Orange Pi RV2 (SpacemiT K1 / Ky X1)** and kernel **`6.6.63-ky` (`PAGE_SIZE=4096`)**. Do not load `.ko` modules on a different kernel version without recompiling.

| Component Group | Orange Pi RV2 (`6.6.63-ky`) | Other SpacemiT K1 Boards (e.g. BPI-F3) | Generic Ubuntu 24.04 `riscv64` SBCs |
| :--- | :---: | :---: | :---: |
| Coral M.2 kernel modules (`drivers/6.6.63-ky/*.ko`) | Ready to install (`install-coral-m2.sh`) | Recompile for board kernel | Recompile for board kernel (`4 KB` page size required) |
| Linlon-V5 VPU (`h264_stcodec`, `preset-spacemit-h264`, `vputop`) | Verified | Compatible (SpacemiT MPP) | Not applicable (SoC-specific VPU) |
| 2 TOPS AI (`SpaceMITExecutionProvider`, `/dev/tcm`, `facenet.onnx`) | Verified | Compatible (SpacemiT TCM) | Falls back to ORT `CPUExecutionProvider` |
| `bin-riscv64/*` (`cv2 4.10.0`, `libedgetpu`, `tflite_runtime`, `vec0.so`) | Verified | Compatible | Compatible (Ubuntu 24.04 / Python 3.12) |
| Accelerated Audio (`yamnet_qdq_int8.onnx` + `patches/audio.py`) | Verified (`10×–14×` w/ RVV 1.0) | Compatible | Compatible (RVV 1.0 recommended) |
| Reproducible Frigate builder (`docker/frigate/build.sh`) | Verified | Compatible | Compatible |

All pre-compiled binaries, drivers, and models are SHA256-verified in [`SHA256SUMS`](SHA256SUMS), documented in [`PROVENANCE.md`](PROVENANCE.md), and tested automatically on every push in [`.github/workflows/ci.yml`](.github/workflows/ci.yml).

---

## Table of Contents

1. [Hardware & OS Baseline](#1-hardware--os-baseline)
2. [Full Service Architecture](#2-full-service-architecture)
3. [Storage & Kernel Tuning (NVMe + CMA)](#3-storage--kernel-tuning-nvme--cma)
4. [Networking, DNS, TLS & Dashboards](#4-networking-dns-tls--dashboards)
5. [Home Assistant & MQTT on `riscv64`](#5-home-assistant--mqtt-on-riscv64)
6. [Compiling Frigate `0.18.4` for `riscv64`](#6-compiling-frigate-0184-for-riscv64)
7. [Enabling Hardware Video Decode (Linlon-V5 VPU / `h264_stcodec`)](#7-enabling-hardware-video-decode-linlon-v5-vpu--h264_stcodec)
8. [Enabling the Integrated 2 TOPS AI (`SpaceMITExecutionProvider`), `/dev/tcm` & Benchmarks](#8-enabling-the-integrated-2-tops-ai-spacemitexecutionprovider-devtcm--benchmarks)
9. [Face Recognition on 2 TOPS AI & Custom OpenCV `4.10.0` (`riscv64`)](#9-face-recognition-on-2-tops-ai--custom-opencv-4100-riscv64)
10. [Accelerated Audio Detection (YAMNet INT8 ONNX on RVV 1.0)](#10-accelerated-audio-detection-yamnet-int8-onnx-on-rvv-10)
11. [Compiling Google Coral M.2 Kernel Drivers (`gasket.ko` + `apex.ko`)](#11-compiling-google-coral-m2-kernel-drivers-gasketko--apexko)
12. [Monitoring the VPU & 2 TOPS Hardware (`vputop`)](#12-monitoring-the-vpu--2-tops-hardware-vputop)
13. [Repository Assets & Pre-Built Docker Images](#13-repository-assets--pre-built-docker-images)

---

## 1. Hardware & OS Baseline

| Component | Specification |
| :--- | :--- |
| **Board** | Orange Pi RV2 |
| **SoC / ISA** | SpacemiT K1 / Ky X1 — 8× RISC-V cores (`riscv64`), RV64GC + Vector (RVV 1.0) |
| **Integrated AI** | 2 TOPS INT8 compute via `/dev/tcm` (Cluster 0 cores `0–3` coupled vector/TCM unit) |
| **Hardware VPU** | Linlon-V5 (`mvx` / `c0500000.linlon-v5`, 2 cores, 4 LSID HW slots, `819.2 MHz`) |
| **RAM / Swap** | `3810 MiB` LPDDR4X + `2047 MiB` swap on NVMe |
| **Kernel** | `6.6.63-ky` (`SMP preempt mod_unload riscv`, **`PAGE_SIZE=4096`**) |
| **CMA Video Pool** | `384 MiB` (`393216 kB` in `/proc/meminfo`) |
| **Boot / Root Disk** | `GIGABYTE GP-GSM2NE8128GNTD` (`119.2 GiB` M.2 2280 NVMe on PCIe `0001:01:00.0`) |
| **Second PCIe Slot** | Free M.2 M-Key slot on PCIe bridge `0002:00:00.0` (used for Coral M.2) |
| **Host OS** | Ubuntu 24.04 (`noble`, `riscv64`) |

---

## 2. Full Service Architecture

All of the following services run concurrently on the single Orange Pi RV2:

| Service | Deployment | Purpose | Ports | Observed Footprint |
| :--- | :--- | :--- | :--- | :--- |
| **Home Assistant** | Docker (`ghcr.io/sleonelo/homeassistant-riscv64:2026.12.3`) | Smart home automation core | `8123` (via HAProxy) | `~649 MiB` RAM, `~24%` of 1 core |
| **Frigate NVR + go2rtc** | Docker (`frigate-riscv64:0.18.4-lite-vpu-ort`) | RTSP restreaming, VPU decode, Coral + 2 TOPS + RVV AI, recordings | `5050`, `1985`, `8554`, `8555` | `~1.31 GiB` RAM (5 cams + recordings + Face + Audio) |
| **Mosquitto** | Docker (`mosquitto-riscv64:2`) | MQTT broker (`frigate` ↔ Home Assistant) | `1883` | `~2.4 MiB` RAM |
| **Portainer CE** | Docker (`portainer-ce-riscv64:2.45.6`) | Container management UI | `9000`, `9443` | `~37 MiB` RAM |
| **Pi-hole (`pihole-FTL`)** | Native systemd | Network DNS ad-blocking & local split-DNS | `53`, Apache `/admin` | Minimal |
| **HAProxy** | Native systemd | TLS termination (Tailscale + DuckDNS) & reverse proxy | `443`, `5000`, `1984`, `8123`, `8443` | Minimal |
| **Tailscale (`tailscaled`)** | Native systemd | Mesh VPN & public HTTPS Funnel (`*.ts.net`) | `41641/udp`, Funnel `443` | Minimal |
| **Cockpit** | Native systemd | Host OS, storage, logs & systemd web console | `9090` | On-demand |
| **Heimdall & Router Panel** | Apache2 (`www-data`) | Service launcher & custom panel (incl. Xilvio TV) | `80`, `8443` (proxied) | Minimal |

---

## 3. Storage & Kernel Tuning (NVMe + CMA)

1. **Migrate RootFS off microSD/eMMC to NVMe:**
   Moving `/` to the M.2 NVMe SSD (`nvme0n1p1`) drastically improves Docker image extraction, SQLite database responsiveness (Home Assistant recorder & Frigate events), and swap reliability.
2. **Prevent CMA Allocation Failures (`vm.min_free_kbytes`):**
   Because the kernel places movable page cache inside the `384 MiB` CMA region, opening or reconnecting multiple VPU streams can fail if free memory drops too low. Create `/etc/sysctl.d/99-vpu-cma.conf`:
   ```ini
   vm.min_free_kbytes = 49152
   ```
   Apply with `sudo sysctl --system`. This reserves a `48 MiB` free-memory floor so the kernel reclaims page cache before VPU CMA allocations fail.
3. **Recording Tmpfs & Docker Log Limits:**
   - Mount `/tmp/cache` with at least **`128 MiB`** (`tmpfs-size=134217728`) when recording 5+ streams concurrently (`64 MiB` reaches `~95%` utilization under bursty motion; `128 MiB` stays at `11%–41%`).
   - Enable Docker log rotation (`--log-opt max-size=20m --log-opt max-file=3`) to prevent container JSON logs from filling root storage.

---

## 4. Networking, DNS, TLS & Dashboards

- **Pi-hole (`pihole-FTL`):** Serves as LAN DNS and maps local hostnames (e.g., `ha.pc` and external DuckDNS/Funnel domains on the LAN) directly to `10.0.1.1` so internal traffic never hairpins out to the internet.
- **HAProxy:** Terminates SSL using both Tailscale certificates (`/etc/ssl/tailscale/<node>.ts.net.pem`) and DuckDNS certificates, routing:
  - Tailscale Funnel (`127.0.0.1:8123`) and LAN HTTPS (`443`) → Home Assistant (`127.0.0.1:8125`)
  - Frigate (`5000`) and go2rtc (`1984`) over TLS
  - Router Panel / Xilvio TV (`8443`) → `127.0.0.1:8080`
- **Cockpit & Apache2 (`/var/www/heimdall`):** Provide host-level administration and a unified web dashboard.

---

## 5. Home Assistant & MQTT on `riscv64`

Upstream Home Assistant Container images do not target `linux/riscv64`. To run **Home Assistant `2026.12.3`** cleanly:

1. **Cross-build / Native Wheel Strategy:**
   - Build a `riscv64` Docker image based on `ubuntu:24.04` / Python 3.12+ with system dependencies (`ffmpeg`, `libturbojpeg`, `libpcap`, `bluez`, `zlib`, `openssl`) and compile/install Python wheels for `homeassistant==2026.12.3`.
   - Use an `x86_64` host with `docker buildx` + QEMU (`binfmt_misc`) or an `riscv64` build environment, then push the resulting image to a registry (`ghcr.io/sleonelo/homeassistant-riscv64:2026.12.3`) so pulling/recreating on the Orange Pi takes seconds instead of rebuilding.
2. **Startup & Memory Optimization on 4 GB RAM:**
   - Disable unused auto-discovery integrations that spam network/mDNS scans (`nmap` tracker, `dlna_dmr` / `dlna_dms` if unused).
   - Keep `recorder` on the NVMe SSD and avoid running heavy add-ons (like ESPHome compilation or VS Code Server) inside the same memory-constrained host when Frigate is also active—offload firmware builds to a PC or run `mosquitto` (`2.4 MiB` RAM) as a lightweight standalone container.

---

## 6. Compiling Frigate `0.18.4` for `riscv64`

Frigate `0.18.4` has no official `riscv64` image. We built `frigate-riscv64:0.18.4-lite` from upstream `v0.18.4` using [`docker/frigate/Dockerfile.riscv64`](docker/frigate/Dockerfile.riscv64) and a reproducible build wrapper ([`docker/frigate/build.sh`](docker/frigate/build.sh)).

### Reproducible Build from a Clean Clone
Because `Dockerfile.riscv64` builds on top of the upstream `blakeblackshear/frigate` (`v0.18.4`) source tree (`docker/main/`, `frigate/`, `migrations/`, `web/dist/`), run the wrapper script from the root of this repository to assemble the complete build context, verify `SHA256SUMS`, compile the web UI on the host, and invoke `docker buildx`:

```bash
# Prepare context + build linux/riscv64 Docker image end-to-end
./docker/frigate/build.sh --tag frigate-riscv64:0.18.4-lite

# Or only stage the verified build context without invoking docker buildx
./docker/frigate/build.sh --prepare-only
```

### Key Build Adaptations
1. **System Python Packages over Pip Source Builds:**
   Install Ubuntu 24.04 native `riscv64` packages (`python3-opencv`, `python3-numpy` `1.26.4`, `python3-scipy`, `python3-pandas`, `python3-shapely`, `python3-pyclipper`, `python3-rapidfuzz`, `python3-lxml`, `python3-pil`, `python3-cryptography`, `python3-zmq`) via `apt` to avoid multi-hour C++/Cython compilations.
2. **Pre-built `riscv64` Native Binaries (`assets` stage):**
   - `s6-overlay-noarch` + `s6-overlay-riscv64` (`v3.2.1.0`)
   - `yq_linux_riscv64` (`v4.48.2`)
   - `go2rtc` (`linux_riscv64`) and `tempio` (`linux_riscv64`)
   - `nginx` (compiled with `build_nginx.sh`) and `sqlite-vec` (compiled with `build_sqlite_vec.sh`)
   - `libusb-1.0.26` compiled from source with `--disable-udev --enable-shared` (required for Coral USB inside containers)
3. **EdgeTPU Runtime & TFLite:**
   - `tflite_runtime-2.19.1-cp312-cp312-linux_riscv64.whl` installed with `--no-deps`
   - `libedgetpu.so.1.0` (`riscv64` build, both throttled and direct variants)
4. **Frontend (`web/dist/`):**
   Build the React/Vite UI natively on the `x86_64` host (`npm ci && npm run build`) and `COPY web/dist/ web/` into the `riscv64` image—this cuts build time dramatically and avoids Node.js memory limits under emulation.

---

## 7. Enabling Hardware Video Decode (Linlon-V5 VPU / `h264_stcodec`)

### Why Generic `h264_v4l2m2m` Fails
Standard Ubuntu `ffmpeg` with `h264_v4l2m2m` stalls on the Linlon-V5 `/dev/video0` node (`frame=0`, returning zero decoded frames on `-f rawvideo`).

### Working Stack
Inside the Frigate container (`frigate-riscv64:0.18.4-lite-vpu`), install SpacemiT's backported MPP and FFmpeg packages:
- **`mpp_0.1.6~bpo2+1`** (`libspacemit_mpp.so`)
  > **Critical:** Do **not** use `mpp_0.1.12` (triggers `SIGILL` / Illegal Instruction on Ky X1) or plain `mpp_0.1.6` (stalls on certain sub-streams). **`mpp_0.1.6~bpo2+1`** is the stable release.
- **SpacemiT `ffmpeg 6.1.1-3ubuntu5bb8`** providing the `h264_stcodec` decoder.

### Issue 1 — Corrupted / Shifted Debug Video (`pipe:3` Wrapper Fix)
`libspacemit_mpp.so` prints `[MPP-DEBUG]` and `[MPP-ERROR]` messages directly to **`stdout` (FD 1)**. Because Frigate reads decoded `rawvideo` frames from FFmpeg's `stdout`, those debug strings inject extra bytes into the YUV stream (e.g., `999,005` bytes instead of `995,328` bytes for 2 frames of `768x432`), shifting and tearing the image.

**Solution:** Wrap `/usr/lib/ffmpeg/8.0/bin/ffmpeg` in [`docker/frigate/ffmpeg-stcodec-wrapper.sh`](docker/frigate/ffmpeg-stcodec-wrapper.sh), which duplicates FD 1 to FD 3 (`exec 3>&1 1>/dev/null`), rewrites the final `pipe:` output target to `pipe:3` when `-c:v h264_stcodec` is used, and discards `[MPP-DEBUG]` noise cleanly.

### Issue 2 — `libswscale` `SIGSEGV` at 4 KB Page Boundaries (The `,copy` Filter Fix)
When `h264_stcodec` is paired with Frigate's default scaling pipeline (`-vf fps=...,scale=W:H:flags=fast_bilinear`), FFmpeg crashes immediately after `[h264_stcodec] Resolution changed.` with `unhandled signal 11` (`cause: 0xd`, load page fault) on common camera resolutions.

**Root Cause:**
`h264_stcodec` outputs frames in page-aligned DMA buffers. Whenever the luma plane size `W × H` is an **exact multiple of `4096` bytes** (`PAGE_SIZE`), the mapped buffer ends right on a page boundary with **zero trailing slack**:
- `1280 × 720 = 921,600 B = 225 × 4096 B` (exact multiple → crashes on row `y = 719`, `s1 = 0x2cf`)
- `768 × 432 = 331,776 B = 81 × 4096 B` (exact multiple → crashes on row `y = 431`, `s1 = 0x1af`)

When `libswscale` (`fast_bilinear`) reads the final scanline, a vector/interpolation overread crosses into the next unmapped page (`badaddr = ...000`), triggering `SIGSEGV`.

**Solution ([`docker/frigate/patches/ffmpeg_presets.py`](docker/frigate/patches/ffmpeg_presets.py)):**
Insert FFmpeg's `copy` filter immediately before `scale` to copy the decoded frame out of the page-aligned DMA buffer into a standard FFmpeg-allocated frame buffer, and expose two dedicated SpacemiT presets:

```python
PRESETS_HW_ACCEL_DECODE = {
    "preset-spacemit-h264": "-c:v h264_stcodec",
    "preset-spacemit-h264-scale2": "-c:v h264_stcodec -scale 2",
    ...
}

PRESETS_HW_ACCEL_SCALE = {
    "preset-spacemit-h264": "-r {0} -vf fps={0},copy,scale={1}:{2}:flags=fast_bilinear",
    "preset-spacemit-h264-scale2": "-r {0} -vf fps={0},copy,scale={1}:{2}:flags=fast_bilinear",
    ...
}
```

- **`preset-spacemit-h264`**: General hardware VPU decode with zero segfaults across all resolutions (`1280×720`, `768×432`, `640×360`, etc.).
- **`preset-spacemit-h264-scale2`**: Uses `h264_stcodec`'s hardware downscaler (`-scale 2`), decoding + halving high-res main streams inside the VPU (e.g., `3200×1800 → 1600×900` in **`38.7%` CPU** vs. `~95%` software-scaled).
- **Audio Recording Copy:** Set `ffmpeg.output_args.record: preset-record-generic-audio-copy` to eliminate redundant AAC→AAC CPU re-encoding on recording cameras (cut recording `ffmpeg` CPU from `~35%` to `14%–15%`).

### Verified VPU vs. CPU Benchmarks (Live 5-Camera Frigate NVR)

| Stream Profile | Software CPU Decode | VPU (`preset-spacemit-h264`) | CPU Reduction |
| :--- | :--- | :--- | :--- |
| `1280×720 @ 4 fps` (live w/ record) | `56.1%` (1 core) | **`21.0%`** (`13.5%` isolated) | **−63%** |
| `768×432 @ 3–4 fps` (per camera) | `17.0%–20.0%` | **`11.8%–12.9%`** (`8.3%` isolated) | **−35% to −40%** |
| `640×360 @ 2 fps` | `14.3%` | **`9.5%`** | **−34%** |
| **All 5 camera decoders combined** | `~130%+` | **`~67%` (< 1 core)** | **~2× lower decode CPU** |
| **Total `frigate` container CPU** | `714.2%` | **`570.7%`** | **−143.5% CPU freed** |

**Required Container Devices:**
```text
--device /dev/video0:/dev/video0
--device /dev/dma_heap/linux,cma:/dev/dma_heap/linux,cma
--device /dev/dma_heap/system:/dev/dma_heap/system
```

---

## 8. Enabling the Integrated 2 TOPS AI (`SpaceMITExecutionProvider`), `/dev/tcm` & Benchmarks

The SpacemiT K1 integrates **2 TOPS** of INT8 compute accessible via `/dev/tcm` and ONNX Runtime's `SpaceMITExecutionProvider`.

### Integration Steps (`frigate-riscv64:0.18.4-lite-vpu-ort`)
1. **Packages inside the container:**
   - `spacemit-tcm_3.0.0-bpo1+2_riscv64.deb` (provides `libspine_tcm.so.3`)
   - `python3-spacemit-ort_2.0.3-bpo1_riscv64.deb` (provides `onnxruntime 1.24.0+spacemit.a3` + `spacemit_ort` `libspacemit_ep.so.2.0.3`)
   > **Avoid library conflicts:**
   > - Do **not** upgrade `numpy 1.26.4` to `numpy 2.x` (breaks `python3-opencv`).
   > - Do **not** install `spacemit-onnxruntime`'s separate `/usr/lib/libonnxruntime.so.1.24.2+spacemit.a1` alongside `python3-spacemit-ort`'s bundled `capi/libonnxruntime.so.1.24.0+spacemit.a3`—mixing them causes segfaults. Register the bundled `capi/` directory via `/etc/ld.so.conf.d/spacemit-ort.conf` and run `ldconfig`.
2. **Container Device:** Pass `--device=/dev/tcm:/dev/tcm`.
3. **Model Quantization & Thread Tuning (when used as primary object detector):**
   - Quantize **YOLOv8n** to **`320x320` INT8** (`yolov8n_320.q.onnx`, `3.3 MiB`) using SpacemiT's **`xslim 2.1.4`** toolkit.
   - Set `intra_op_num_threads = 2` in Frigate's `detection_runners.py` to prevent thread thrashing across the 8 CPU cores.

### Critical Hardware Constraint: `/dev/tcm` v1 Single-Process Exclusivity
When running multiple Frigate AI workers (e.g., object detection + face recognition + audio detection), hardware inspection via `SPINE_TCM_RUNTIME_LOG=1` and `/proc/*/fd` reveals two key constraints of SpacemiT K1's `/dev/tcm` v1 driver:
1. **Only Cluster 0 (cores `0–3`) has TCM hardware** (`4 × 128 KiB` blocks); attempting to pin `SpaceMITExecutionProvider` to Cluster 1 cores (`4–7`) fails with `Invalid intra_thread_affinity id`.
2. **`/dev/tcm` is exclusive to a single process at a time:** if `frigate.embeddings_manager` holds `/dev/tcm` open for FaceNet, a second process (such as `frigate.audio_manager`) invoking `SpaceMITExecutionProvider` fails with `tcm buffer alloc failed for core id 0` and falls back to `CPUExecutionProvider`.

### Optimal Multi-Accelerator Split on Orange Pi RV2

| Frigate Workload | Assigned Accelerator | Runtime / Provider | Measured Latency |
| :--- | :--- | :--- | :--- |
| **Object Detection (YOLOv9-s `320×320`)** | **Google Coral M.2** (`/dev/apex_0`) | `tflite_runtime` + `libedgetpu` | **`11–15 ms`** |
| **Object Detection (fallback w/o Coral)** | **SpacemiT 2 TOPS** (`/dev/tcm`) | `SpaceMITExecutionProvider` (`yolov8n_320.q.onnx`) | **`49.6–63.5 ms`** |
| **Video Decoding (5× H.264 cameras)** | **Linlon-V5 VPU** (`/dev/video0`) | `h264_stcodec` (`preset-spacemit-h264`) | **`~67%` total CPU** |
| **Face Recognition (`facenet.onnx`)** | **SpacemiT 2 TOPS** (`/dev/tcm`) | `SpaceMITExecutionProvider` | **`277–329 ms` / face** |
| **Audio Detection (`yamnet_qdq_int8.onnx`)** | **RISC-V RVV 1.0 CPU** (1 thread) | `onnxruntime 1.24.0+spacemit.a3` (`CPUExecutionProvider`) | **`107–124 ms` / chunk** |

---

## 9. Face Recognition on 2 TOPS AI & Custom OpenCV `4.10.0` (`riscv64`)

Enabling Frigate's built-in **Face Recognition** (`face_recognition: enabled: true, model_size: small`) on `riscv64` hits two distinct library roadblocks:

### Roadblock 1 — Stock Ubuntu 24.04 `python3-opencv 4.6.0` Breaks YuNet Face Detection
Frigate uses OpenCV's `FaceDetectorYN` (YuNet) to locate faces inside person bounding boxes. Ubuntu 24.04 ships `python3-opencv 4.6.0`, which suffers from an **`EltwiseInt8` shape mismatch error** whenever a cropped person bounding box has height or width that is not a multiple of 32, and lacks newer `opencv_contrib` YuNet fixes.

There are two ways to solve this:

1. **Quick Patch (if keeping stock OpenCV `4.6.0`):**
   Mount [`docker/frigate/patches/face.py`](docker/frigate/patches/face.py) at `/opt/frigate/frigate/data_processing/real_time/face.py`. It pads the cropped input's bottom and right borders to a multiple of 32 via `cv2.copyMakeBorder` before calling `self.face_detector.setInputSize(...)`.
2. **Proper Solution (Recommended — Pre-Built Custom Static OpenCV `4.10.0` + `opencv_contrib` `4.10.0`):**
   We cross-compiled OpenCV `4.10.0` + `opencv_contrib-4.10.0` on an `x86_64` Ubuntu 24.04 / WSL2 host using `riscv64-linux-gnu-g++` (`13.3.0`) with static linkage (`-DBUILD_SHARED_LIBS=OFF -DWITH_FFMPEG=OFF`), producing a single self-contained Python 3.12 extension ([`bin-riscv64/cv2.cpython-312-riscv64-linux-gnu.so`](bin-riscv64/cv2.cpython-312-riscv64-linux-gnu.so), `18.25 MiB`, included in this repo) that mounts cleanly over the container's `cv2` without disturbing system libraries:
   ```text
   -v /opt/frigate/patches/cv2.cpython-312-riscv64-linux-gnu.so:/usr/local/lib/python3.12/dist-packages/cv2.cpython-312-riscv64-linux-gnu.so:ro
   ```
   Because this lean static build sets `WITH_FFMPEG=OFF`, also mount [`docker/frigate/patches/services.py`](docker/frigate/patches/services.py) at `/opt/frigate/frigate/util/services.py` (a 1-line patch forcing Frigate's stream prober to always use `ffprobe` instead of `cv2.VideoCapture`).

### Roadblock 2 — Offloading FaceNet Embeddings from Scalar TFLite to SpacemiT 2 TOPS
By default, Frigate's `model_size: small` runs `facenet.tflite` on CPU via `tflite_runtime`, which lacks RVV INT8 acceleration on `riscv64`.

**Solution ([`docker/frigate/patches/face_embedding.py`](docker/frigate/patches/face_embedding.py)):**
Mount `face_embedding.py` at `/opt/frigate/frigate/embeddings/onnx/face_embedding.py` and download the converted `facenet.onnx` (`89.6 MiB`, published as a GitHub Release asset to keep git lightweight) into `/config/model_cache/facedet/facenet.onnx`:

```bash
mkdir -p /opt/frigate/config/model_cache/facedet
curl -fsSL -o /opt/frigate/config/model_cache/facedet/facenet.onnx \
  https://github.com/sleonelo/orange-pi-rv2-server-guide/releases/download/v1.0-riscv64-models/facenet.onnx
curl -fsSL \
  https://github.com/sleonelo/orange-pi-rv2-server-guide/releases/download/v1.0-riscv64-models/facenet.onnx.sha256 \
  | (cd /opt/frigate/config/model_cache/facedet && sha256sum -c -)
```

The patch switches `FaceNetEmbedding` from `tflite_runtime` to Frigate's ONNX runner:

```python
self.runner = get_optimized_runner(
    os.path.join(MODEL_CACHE_DIR, "facedet/facenet.onnx"),
    device="GPU",
    model_type=EnrichmentModelTypeEnum.arcface.value,
)
```

Inside `frigate-riscv64:0.18.4-lite-vpu-ort`, `device="GPU"` dispatches to **`SpaceMITExecutionProvider` on `/dev/tcm`**, computing FaceNet embeddings in **`~277–329 ms` per detected face** while leaving the Google Coral M.2 dedicated to real-time object detection.

---

## 10. Accelerated Audio Detection (YAMNet INT8 ONNX on RVV 1.0)

### The Bottleneck in Stock Frigate on `riscv64`
Frigate's `AudioTfl` class (`frigate/events/audio.py`) classifies `0.975 s` (`15,600` samples @ `16 kHz`) audio chunks across 521 AudioSet classes using `/cpu_audio_model.tflite` (quantized INT8 YAMNet / MobileNetV1) via `tflite_runtime`.

On `riscv64`, `tflite_runtime` has **no RISC-V Vector (RVV) or IME INT8 kernels** and falls back to scalar reference loops:
- **1 thread:** **`2,153.5 ms`** per `0.975 s` chunk (more than 2× slower than real time)
- **2 threads:** **`1,021.5–1,477.6 ms`** per `0.975 s` chunk (still slower than real time!)
- **Live effect:** With audio enabled on multiple cameras (`min_volume: 500`), `frigate.audio_manager` pegs **`79.6%–89.8%` CPU** continuously and lags behind incoming audio.

### Why ONNX Runtime RVV 1.0 Beats Both TFLite and Contended TCM
1. We converted `/cpu_audio_model.tflite` into an exact **QDQ INT8 ONNX** model (`yamnet_qdq_int8.onnx`). It compiles cleanly into a `SpaceMITExecutionProvider_SpineSubgraph` on `/dev/tcm`.
2. However, because `frigate.embeddings_manager` already holds `/dev/tcm` exclusively for FaceNet (Section 8), running YAMNet in `frigate.audio_manager` on `SpaceMITExecutionProvider` hits `tcm buffer alloc failed` and falls back to CPU.
3. Crucially, SpacemiT's `onnxruntime 1.24.0+spacemit.a3` **`CPUExecutionProvider` is compiled with native RISC-V Vector (RVV 1.0) INT8 kernels**—achieving **`107–124 ms` per chunk** (10×–14× faster than `tflite_runtime`) with **zero `/dev/tcm` contention**!

### Exact Conversion & Drop-In Frigate Integration
1. **Reproducible Zero-Dependency Converter ([`tools/build_yamnet_ort.py`](tools/build_yamnet_ort.py)):**
   Extracts the exact Hann window (`400`), Mel filterbank (`64×257`), log offset (`0.001`), and all 28 quantized INT8 MobileNetV1 layers from `/cpu_audio_model.tflite` into `models/yamnet_mel.npz` (`67 KB`) and `models/yamnet_qdq_int8.onnx` (`3.65 MB`) using a self-contained pure-Python ONNX protobuf serializer (no `onnx` or `tf2onnx` packages needed):
   ```bash
   docker exec frigate python3 /media/models/build_yamnet_ort.py \
     --tflite /cpu_audio_model.tflite \
     --out-dir /media/models \
     --verify
   ```
   *(Pre-built `models/yamnet_qdq_int8.onnx` and `models/yamnet_mel.npz` are already included in this repository.)*
2. **Drop-In Frigate Patch ([`docker/frigate/patches/audio.py`](docker/frigate/patches/audio.py)):**
   Mount `audio.py` at `/opt/frigate/frigate/events/audio.py`. `AudioTfl` computes the log-Mel spectrogram via zero-copy `np.lib.stride_tricks.as_strided` + float32 `scipy.fft.rfft` (`12.5 ms`, max absolute error **`3.58 × 10⁻⁶`** vs. TFLite) and runs `yamnet_qdq_int8.onnx` on `CPUExecutionProvider` (`1` thread), falling back automatically to `/cpu_audio_model.tflite` if the model files are absent.

### Verified Accuracy & Live Benchmarks (Same `min_volume: 500`, 5 VPU Cameras + Coral + FaceNet + USB Recordings)

| Metric | Stock `tflite_runtime` (2 threads) | Patched `onnxruntime` QDQ INT8 RVV (1 thread) | Improvement |
| :--- | :--- | :--- | :--- |
| **Log-Mel Spectrogram** | Included in TFLite | **`12.5 ms`** (`max diff 3.58e-6` vs TFLite) | Exact match |
| **Per-Chunk Inference (`0.975 s`)** | `1,021.5–1,477.6 ms` (`2,153.5 ms` @ 1 thr) | **`124.2 ms`** (`107.3 ms` @ 2 thr) | **10×–14× faster** |
| **521-Class Numerical Equivalence** | Reference | **Cosine sim `0.99816`**, max diff `0.0156`, identical Top-3 | Exact |
| **`frigate.audio_manager` CPU** | `79.6%–89.8%` | **`14.4%`** (live `/api/stats`) | **−82% CPU** |
| **Host Total CPU (`sysstat` 10-min avg)** | `79.0%` (`21.0%` idle) | **`57.8%`** (`42.3%` idle) | **+21.3% host idle** |
| **Host Load Average / SoC Temp** | `14.8` / `72 °C+` | **`10.2` / `67–68 °C`** | Much cooler & snappier |

---

## 11. Compiling Google Coral M.2 Kernel Drivers (`gasket.ko` + `apex.ko`)

The Orange Pi RV2 provides two M.2 **M-Key** PCIe slots (`0001:00:00.0` used by NVMe, `0002:00:00.0` free) and uses **4 KB memory pages (`PAGE_SIZE=4096`)**, making it naturally compatible with the Coral `apex` driver—unlike boards defaulting to 16 KB pages.

> **Hardware Keying Note:** Coral M.2 **B+M Key** (single Edge TPU) fits directly into an M-Key slot. Coral **Dual Edge TPU** uses **E-Key** and requires a passive M-Key to A+E Key adapter (typically exposing 1 TPU unless the slot/adapter bifurcates PCIe lanes).

### Cross-Compiling `gasket.ko` and `apex.ko` for `6.6.63-ky`
Because the stock image omits `/lib/modules/6.6.63-ky/build`, cross-compile the modules on an `x86_64` Ubuntu 24.04 machine (or WSL2):

1. **Install toolchain & build dependencies:**
   ```bash
   sudo apt-get update && sudo apt-get install -y \
     gcc-riscv64-linux-gnu g++-riscv64-linux-gnu make git bc bison flex \
     libssl-dev libelf-dev dwarves kmod
   ```
2. **Clone vendor kernel (`orange-pi-6.6-ky`) and Linux 6.6-patched `gasket-driver`:**
   ```bash
   git clone --depth=1 --branch orange-pi-6.6-ky https://github.com/orangepi-xunlong/linux-orangepi.git
   git clone --depth=1 https://github.com/feranick/gasket-driver.git
   ```
3. **Match exact kernel `vermagic` (`6.6.63-ky SMP preempt mod_unload riscv`):**
   Copy `/boot/config-6.6.63-ky` from the Orange Pi to `linux-orangepi/.config`, set `CONFIG_LOCALVERSION="-ky"`, and move `.git` out of `linux-orangepi` so `scripts/setlocalversion` does not append `+` to `UTS_RELEASE`:
   ```bash
   cd linux-orangepi
   sed -i 's/^CONFIG_LOCALVERSION=.*/CONFIG_LOCALVERSION="-ky"/' .config
   sed -i 's/^CONFIG_LOCALVERSION_AUTO=y/# CONFIG_LOCALVERSION_AUTO is not set/' .config
   mv .git ../linux-orangepi.git
   make ARCH=riscv CROSS_COMPILE=riscv64-linux-gnu- olddefconfig
   make ARCH=riscv CROSS_COMPILE=riscv64-linux-gnu- modules_prepare -j$(nproc)
   ```
4. **Build and strip modules:**
   ```bash
   make -C /path/to/linux-orangepi M=/path/to/gasket-driver/src \
     ARCH=riscv CROSS_COMPILE=riscv64-linux-gnu- KBUILD_MODPOST_WARN=1 modules -j$(nproc)
   riscv64-linux-gnu-strip --strip-debug /path/to/gasket-driver/src/{gasket,apex}.ko
   ```
   Verify with `modinfo` that `vermagic` equals `6.6.63-ky SMP preempt mod_unload riscv`.
5. **Install on the Orange Pi RV2 (or use our pre-compiled modules in [`drivers/6.6.63-ky/`](drivers/6.6.63-ky/)):**
   ```bash
   cd drivers/6.6.63-ky
   sudo ./install-coral-m2.sh
   ```
   Or install manually:
   ```bash
   sudo mkdir -p /lib/modules/6.6.63-ky/extra
   sudo cp gasket.ko apex.ko /lib/modules/6.6.63-ky/extra/
   printf "gasket\napex\n" | sudo tee /etc/modules-load.d/apex.conf
   printf 'SUBSYSTEM=="apex", MODE="0660", GROUP="plugdev"\n' | sudo tee /etc/udev/rules.d/65-apex.rules
   sudo depmod -a
   sudo modprobe gasket && sudo modprobe apex
   ```
   Once the Coral M.2 is installed, verify PCIe inference with [`tools/test_coral_pci.py`](tools/test_coral_pci.py), pass `--device=/dev/apex_0:/dev/apex_0` to Frigate, mount [`docker/frigate/patches/edgetpu_tfl.py`](docker/frigate/patches/edgetpu_tfl.py) (adds `yolo-generic` + grouped NMS support for YOLOv9-s), and configure `type: edgetpu`, `device: pci`.

---

## 12. Monitoring the VPU & 2 TOPS Hardware (`vputop`)

To inspect VPU clock frequency, hardware LSID slots (`0..3`), IRQ/s, firmware RPC message rates, active `H264->NV12` sessions, CMA pool usage, SoC temperatures, and processes holding `/dev/video0` or `/dev/tcm` in real time, a custom `htop`-style Python/curses tool (`vputop`) was created at `/usr/local/bin/vputop`:

```bash
vputop         # Interactive TUI (q to quit, +/- to adjust refresh interval)
vputop --once  # Single 1-second snapshot to stdout
```

Sample output under 5 active VPU decode sessions + 2 TOPS ORT detector:

```text
Orange Pi RV2 - VPU Monitor (Linlon-V5 / mvx 0x56635002) | Temp: 57.0°C / 55.0°C
  Estado VPU : ACTIVE   | Reloj: 819.2 MHz | Nucleos VPU: 2 | Slots HW (LSID): 4/4 (cola: 0)
  Actividad  : [||||||..................  25.4%]   914.0 IRQs/s | RPC Firmware:  706.7 msgs/s
  Slots LSID : [|||||||||||||||||||||||| 100.0%]  Multiplexado HW activo (100.0% awake)
  CMA Pool   : [||||||||||||||||||||||||  98.5%]  378.2/  384 MiB (5.8 MiB libres + cache reclamable)
  RAM Host   : [|||||||||||||||||||.....  78.9%]    3006 /  3810 MiB
```

---

## 13. Repository Assets & Pre-Built Docker Images

| Path | Description |
| :--- | :--- |
| [`LICENSE`](LICENSE) & [`PROVENANCE.md`](PROVENANCE.md) | MIT license for original docs/scripts/tests + full upstream provenance and third-party license table for every binary and model |
| [`SHA256SUMS`](SHA256SUMS) | Complete SHA256 integrity manifest covering all 14 pre-compiled binaries, kernel modules, and ML models (verified in CI) |
| [`tests/test_repo.py`](tests/test_repo.py) & [`.github/workflows/ci.yml`](.github/workflows/ci.yml) | Automated CI verifying SHA256 checksums, `EM_RISCV` ELF headers, kernel `vermagic`, end-to-end YAMNet ONNX inference, protobuf wire format, shellcheck, YAML configs, and README links |
| [`tools/vputop.py`](tools/vputop.py) | `htop`-style live monitor for SpacemiT K1 Linlon-V5 VPU & `/dev/tcm` |
| [`tools/build_yamnet_ort.py`](tools/build_yamnet_ort.py) | Pure-Python converter extracting `yamnet_qdq_int8.onnx` & `yamnet_mel.npz` from Frigate's TFLite YAMNet |
| [`tools/test_coral_pci.py`](tools/test_coral_pci.py) | Latency smoke test for Google Coral M.2 PCIe (`/dev/apex_0`) on `riscv64` |
| [`drivers/6.6.63-ky/`](drivers/6.6.63-ky/) | Pre-compiled Coral M.2 `gasket.ko` & `apex.ko` (`vermagic: 6.6.63-ky SMP preempt mod_unload riscv`), `install-coral-m2.sh`, `apex.conf`, `65-apex.rules`, and `SHA256SUMS` |
| [`docker/frigate/`](docker/frigate/) | Reproducible `build.sh` wrapper, `Dockerfile.riscv64`, `requirements-riscv64.txt`, and `ffmpeg-stcodec-wrapper.sh` (`pipe:3` fix) |
| [`docker/frigate/patches/`](docker/frigate/patches/) | Production Frigate patches: `ffmpeg_presets.py` (VPU `,copy` SIGSEGV fix + `-scale 2`), `audio.py` (YAMNet ORT RVV INT8), `face_embedding.py` (FaceNet on SpaceMIT/TCM), `edgetpu_tfl.py` (YOLOv9 `yolo-generic` + grouped NMS for Coral), `services.py` (`ffprobe` w/ custom OpenCV 4.10.0), `face.py` (32-px pad for OpenCV 4.6.0) |
| [`bin-riscv64/`](bin-riscv64/) | Pre-compiled `riscv64` libraries & binaries: `cv2.cpython-312-riscv64-linux-gnu.so` (static OpenCV `4.10.0` + `opencv_contrib`), `libedgetpu.so.1.0` (direct & throttled), `libusb-1.0.so.0.3.0` (`--disable-udev`), `vec0.so` (`sqlite-vec`), `tflite_runtime 2.19.1` (`cp312` wheel), `go2rtc`, `tempio` |
| [`models/`](models/) | `yolov8n_320.q.onnx` (320×320 INT8 for 2 TOPS), `yolov9-s-relu6-best_320_int8_edgetpu.tflite`, `yamnet_qdq_int8.onnx` + `yamnet_mel.npz` (accelerated audio), `labels-coco17.txt` (+ `facenet.onnx` in GitHub Release `v1.0-riscv64-models`) |
| [`configs/`](configs/) | `99-vpu-cma.conf`, `spacemit-ort.conf`, `run-coral-ort.example.sh`, and sanitized Frigate configs (`frigate-coral-vpu.example.yml`, `frigate-2tops-ort.example.yml`) |

### Pre-Built `riscv64` Docker Images (GHCR)

```bash
# Home Assistant 2026.12.3 (riscv64)
docker pull ghcr.io/sleonelo/homeassistant-riscv64:2026.12.3

# Frigate 0.18.4-lite + Linlon-V5 VPU (h264_stcodec + Coral support)
docker pull ghcr.io/sleonelo/frigate-riscv64:0.18.4-lite-vpu

# Frigate 0.18.4-lite + Linlon-V5 VPU + SpacemiT 2 TOPS AI (SpaceMITExecutionProvider)
docker pull ghcr.io/sleonelo/frigate-riscv64:0.18.4-lite-vpu-ort
```
