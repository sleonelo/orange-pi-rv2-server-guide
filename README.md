# Orange Pi RV2 (SpacemiT K1 / Ky X1 `riscv64`) — Production Home Server, Home Assistant, Frigate NVR, Hardware VPU & 2 TOPS / Coral AI Guide

A complete, field-tested engineering guide to running a full smart-home, networking, and AI NVR stack on the **Orange Pi RV2** (`riscv64`, SpacemiT K1 / Ky X1 8-core SoC, 4 GB RAM, NVMe boot, hardware Linlon-V5 VPU, integrated 2 TOPS AI, and dual M.2 M-Key PCIe slots).

> **Why this guide exists:** While `riscv64` SBCs lack pre-built upstream Docker images for applications like Home Assistant and Frigate NVR—and vendor multimedia/AI stacks require specific library combinations—the Orange Pi RV2 is remarkably capable once properly compiled and tuned. Every version, workaround, and benchmark in this document was verified on live hardware running Ubuntu 24.04 (`noble`) with kernel `6.6.63-ky`.

---

## Table of Contents

1. [Hardware & OS Baseline](#1-hardware--os-baseline)
2. [Full Service Architecture](#2-full-service-architecture)
3. [Storage & Kernel Tuning (NVMe + CMA)](#3-storage--kernel-tuning-nvme--cma)
4. [Networking, DNS, TLS & Dashboards](#4-networking-dns-tls--dashboards)
5. [Home Assistant & MQTT on `riscv64`](#5-home-assistant--mqtt-on-riscv64)
6. [Compiling Frigate `0.18.4` for `riscv64`](#6-compiling-frigate-0184-for-riscv64)
7. [Enabling Hardware Video Decode (Linlon-V5 VPU / `h264_stcodec`)](#7-enabling-hardware-video-decode-linlon-v5-vpu--h264_stcodec)
8. [Enabling the Integrated 2 TOPS AI (`SpaceMITExecutionProvider`) & Benchmarks](#8-enabling-the-integrated-2-tops-ai-spacemitexecutionprovider--benchmarks)
9. [Compiling Google Coral M.2 Kernel Drivers (`gasket.ko` + `apex.ko`)](#9-compiling-google-coral-m2-kernel-drivers-gasketko--apexko)
10. [Monitoring the VPU & 2 TOPS Hardware (`vputop`)](#10-monitoring-the-vpu--2-tops-hardware-vputop)

---

## 1. Hardware & OS Baseline

| Component | Specification |
| :--- | :--- |
| **Board** | Orange Pi RV2 |
| **SoC / ISA** | SpacemiT K1 / Ky X1 — 8× RISC-V cores (`riscv64`), RV64GC + Vector |
| **Integrated AI** | 2 TOPS INT8 compute via `/dev/tcm` (CPU-coupled vector/TCM unit) |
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
| **Frigate NVR + go2rtc** | Docker (`frigate-riscv64:0.18.4-lite-vpu-ort`) | RTSP restreaming, motion & AI detection | `5050`, `1985`, `8554`, `8555` | `~1.31 GiB` RAM (with 5 cameras + ORT) |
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

Frigate `0.18.4` has no official `riscv64` image. We built `frigate-riscv64:0.18.4-lite` from upstream `v0.18.4` using a tailored `Dockerfile.riscv64`:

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

### The `pipe:3` Wrapper Fix (Fixing Corrupted / Shifted Debug Video)
`libspacemit_mpp.so` prints `[MPP-DEBUG]` and `[MPP-ERROR]` messages directly to **`stdout` (FD 1)**. Because Frigate reads decoded `rawvideo` frames from FFmpeg's `stdout`, those debug strings inject extra bytes into the YUV stream (e.g., `999,005` bytes instead of `995,328` bytes for 2 frames of `768x432`), shifting and tearing the image.

**Solution:** Wrap `/usr/lib/ffmpeg/8.0/bin/ffmpeg` in a lightweight shell script that duplicates FD 1 to FD 3 (`exec 3>&1 1>/dev/null`), rewrites the final `pipe:` output target to `pipe:3` when `-c:v h264_stcodec` is used, and drops `[MPP-DEBUG]` noise cleanly.

### Additional FFmpeg & Container Settings
- **Container Devices:**
  ```text
  --device /dev/video0:/dev/video0
  --device /dev/dma_heap/linux,cma:/dev/dma_heap/linux,cma
  --device /dev/dma_heap/system:/dev/dma_heap/system
  ```
- **Fast Scaling:** Patch Frigate's `ffmpeg_presets.py` to include `flags=fast_bilinear` when scaling decoded frames, lowering CPU overhead.
- **Observed CPU Usage (5 cameras decoding on VPU):**
  - `1280x720` stream (`entrada_sub`): `~10.4%–19.1%` CPU
  - `768x432` streams (`patio_sub`, `entrada_sub1`, `monitor_sub`, `comedor_sub`): `~4.2%–8.7%` CPU each

---

## 8. Enabling the Integrated 2 TOPS AI (`SpaceMITExecutionProvider`) & Benchmarks

The SpacemiT K1 integrates **2 TOPS** of INT8 compute accessible via `/dev/tcm` and ONNX Runtime's `SpaceMITExecutionProvider`.

### Integration Steps (`frigate-riscv64:0.18.4-lite-vpu-ort`)
1. **Packages inside the container:**
   - `spacemit-tcm_3.0.0-bpo1+2_riscv64.deb` (provides `libspine_tcm.so.3`)
   - `python3-spacemit-ort_2.0.3-bpo1_riscv64.deb` (provides `onnxruntime` + `spacemit_ort` `libspacemit_ep.so.2.0.3`)
   > **Avoid library conflicts:** Do **not** overwrite `numpy 1.26.4` with `numpy 2.x` (breaks `python3-opencv`), and do **not** install `spacemit-onnxruntime`'s separate `/usr/lib/libonnxruntime.so.1.24.2+spacemit.a1` alongside `python3-spacemit-ort`'s bundled `capi/libonnxruntime.so.1.24.0+spacemit.a3`—mixing them causes segfaults. Register the bundled `capi/` directory via `/etc/ld.so.conf.d/spacemit-ort.conf` and run `ldconfig`.
2. **Container Device:** Pass `--device=/dev/tcm:/dev/tcm` (note: `/dev/tcm` is exclusive to one process/container at a time).
3. **Model Quantization & Thread Tuning:**
   - A `640x640` FP32/INT8 model is ~3–4× too slow for real-time NVR usage on 2 TOPS.
   - Quantize **YOLOv8n** to **`320x320` INT8** (`yolov8n_320.q.onnx`, `3.3 MiB`) using SpacemiT's **`xslim 2.1.4`** toolkit.
   - Set `intra_op_num_threads = 2` in Frigate's `detection_runners.py` to prevent thread thrashing across the 8 CPU cores.

### Recorded Inference Benchmarks (Live inside Frigate `0.18.4-riscv64`)

| Detector | Model | Input Size | Inference Latency | Detector Process CPU | Notes |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`spacemit_ort` (2 TOPS)** | `yolov8n_320.q.onnx` (INT8) | `320x320` | **`49.59 ms` – `63.52 ms`** | `~42% – 75%` (of 1 core) | Smooth real-time detection at `2–5 fps` |

*(For multi-camera main-stream detection or lower CPU usage, offloading detection to a Google Coral M.2 frees the 2 TOPS unit for on-demand tasks such as Home Assistant Assist / wake-word or event-triggered secondary classification.)*

---

## 9. Compiling Google Coral M.2 Kernel Drivers (`gasket.ko` + `apex.ko`)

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
5. **Install on the Orange Pi RV2:**
   ```bash
   sudo mkdir -p /lib/modules/6.6.63-ky/extra
   sudo cp gasket.ko apex.ko /lib/modules/6.6.63-ky/extra/
   printf "gasket\napex\n" | sudo tee /etc/modules-load.d/apex.conf
   printf 'SUBSYSTEM=="apex", MODE="0660", GROUP="plugdev"\n' | sudo tee /etc/udev/rules.d/65-apex.rules
   sudo depmod -a
   sudo modprobe gasket && sudo modprobe apex
   ```
   Once the Coral M.2 is installed, pass `--device=/dev/apex_0:/dev/apex_0` to Frigate and configure `type: edgetpu`, `device: pci`.

---

## 10. Monitoring the VPU & 2 TOPS Hardware (`vputop`)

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

## 11. Repository Assets & Pre-Built Docker Images

| Path | Description |
| :--- | :--- |
| [`tools/vputop.py`](tools/vputop.py) | `htop`-style live monitor for SpacemiT K1 Linlon-V5 VPU & `/dev/tcm` |
| [`drivers/6.6.63-ky/`](drivers/6.6.63-ky/) | Pre-compiled `gasket.ko` & `apex.ko` (`vermagic: 6.6.63-ky SMP preempt mod_unload riscv`) |
| [`docker/frigate/`](docker/frigate/) | `Dockerfile.riscv64`, `requirements-riscv64.txt`, and `ffmpeg-stcodec-wrapper.sh` (`pipe:3` fix) |
| [`bin-riscv64/`](bin-riscv64/) | `tflite_runtime 2.19.1` (`cp312` wheel), `libedgetpu.so.1.0` (throttled/direct), `go2rtc`, `tempio` |
| [`models/`](models/) | `yolov8n_320.q.onnx` (320×320 INT8 for 2 TOPS), `yolov9-s-relu6-best_320_int8_edgetpu.tflite`, `labels-coco17.txt` |
| [`configs/`](configs/) | `99-vpu-cma.conf` sysctl and sanitized example Frigate configs for Coral + VPU and 2 TOPS ORT + VPU |

### Pre-Built `riscv64` Docker Images (GHCR)

```bash
# Home Assistant 2026.12.3 (riscv64)
docker pull ghcr.io/sleonelo/homeassistant-riscv64:2026.12.3

# Frigate 0.18.4-lite + Linlon-V5 VPU (h264_stcodec + Coral support)
docker pull ghcr.io/sleonelo/frigate-riscv64:0.18.4-lite-vpu

# Frigate 0.18.4-lite + Linlon-V5 VPU + SpacemiT 2 TOPS AI (SpaceMITExecutionProvider)
docker pull ghcr.io/sleonelo/frigate-riscv64:0.18.4-lite-vpu-ort
```

