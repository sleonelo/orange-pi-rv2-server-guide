# Binary, Driver, and Model Provenance & Verification

Every pre-compiled binary, kernel module, and quantized ML model in this repository is listed below with its upstream source, license, build environment, reproduction steps, and SHA256 integrity verification procedure.

## Verifying Integrity

From the repository root:

```bash
# Verify all repository binaries, drivers, and models
sha256sum -c SHA256SUMS

# Verify Coral M.2 kernel modules specifically
(cd drivers/6.6.63-ky && sha256sum -c SHA256SUMS)

# Run full automated integrity, ELF architecture, model, and lint test suite
pytest -v tests/test_repo.py
```

These checks run automatically on every commit in GitHub Actions (`.github/workflows/ci.yml`).

---

## Asset Provenance Table

| Artifact | Target Arch / Kernel | Upstream Source & Version | Upstream License | Build / Reproduction Method |
| :--- | :--- | :--- | :--- | :--- |
| `bin-riscv64/cv2.cpython-312-riscv64-linux-gnu.so` | `riscv64` ELF (Python 3.12) | OpenCV `4.10.0` + `opencv_contrib` `4.10.0` (`opencv/opencv`) | Apache-2.0 | Cross-compiled on `x86_64` Ubuntu 24.04 with `riscv64-linux-gnu-g++` `13.3.0` (`-DBUILD_SHARED_LIBS=OFF -DWITH_FFMPEG=OFF -DBUILD_opencv_python3=ON`) |
| `bin-riscv64/libedgetpu-direct/libedgetpu.so.1.0` | `riscv64` ELF | `google-coral/libedgetpu` (max-clock / direct variant) | Apache-2.0 | Compiled for `linux/riscv64` against `flatbuffers` & `libusb-1.0` |
| `bin-riscv64/libedgetpu-throttled/libedgetpu.so.1.0` | `riscv64` ELF | `google-coral/libedgetpu` (throttled variant) | Apache-2.0 | Compiled for `linux/riscv64` against `flatbuffers` & `libusb-1.0` |
| `bin-riscv64/libusb-1.0.so.0.3.0` | `riscv64` ELF | `libusb/libusb` `v1.0.26` | LGPL-2.1 | Built in `Dockerfile.riscv64` (`./configure --disable-udev --enable-shared`) |
| `bin-riscv64/vec0.so` | `riscv64` ELF | `asg017/sqlite-vec` (via Frigate `docker/main/build_sqlite_vec.sh`) | MIT / Apache-2.0 | Built natively for `riscv64` inside `Dockerfile.riscv64` (`sqlite-vec` stage) |
| `bin-riscv64/tflite_runtime-2.19.1-cp312-cp312-linux_riscv64.whl` | `riscv64` Python 3.12 wheel | TensorFlow Lite Runtime `2.19.1` (`tensorflow/tensorflow`) | Apache-2.0 | Pre-built `cp312-linux_riscv64` wheel installed with `--no-deps` |
| `bin-riscv64/go2rtc` | `riscv64` ELF (Go static) | `AlexxIT/go2rtc` (`linux_riscv64` release) | MIT | Official upstream `linux_riscv64` build |
| `bin-riscv64/tempio` | `riscv64` ELF (Go static) | `home-assistant/tempio` (`linux_riscv64`) | Apache-2.0 | Compiled from upstream Go source with `GOARCH=riscv64` |
| `drivers/6.6.63-ky/gasket.ko` | `riscv64` kernel `6.6.63-ky` | `feranick/gasket-driver` (Linux 6.6 port of Google Gasket) | GPL-2.0 | Cross-compiled against `orangepi-xunlong/linux-orangepi` branch `orange-pi-6.6-ky` (see README Section 11) |
| `drivers/6.6.63-ky/apex.ko` | `riscv64` kernel `6.6.63-ky` | `feranick/gasket-driver` (Google Apex PCIe driver) | GPL-2.0 | Cross-compiled against `orangepi-xunlong/linux-orangepi` branch `orange-pi-6.6-ky` (see README Section 11) |
| `models/yamnet_qdq_int8.onnx` & `models/yamnet_mel.npz` | Architecture-independent ONNX / NumPy | Google YAMNet (`cpu_audio_model.tflite` from Frigate / AudioSet) | Apache-2.0 | Deterministically extracted from `/cpu_audio_model.tflite` using `tools/build_yamnet_ort.py` (`cos = 0.99816` vs TFLite) |
| `models/yolov8n_320.q.onnx` | SpacemiT QDQ INT8 ONNX | Ultralytics YOLOv8n (`320×320`) | AGPL-3.0 | Quantized to INT8 (`320×320`) via SpacemiT `xslim 2.1.4` |
| `models/yolov9-s-relu6-best_320_int8_edgetpu.tflite` | Google Coral EdgeTPU TFLite | YOLOv9-s ReLU6 (`320×320` INT8) | GPL-3.0 | Quantized INT8 and compiled with `edgetpu_compiler` |
| `facenet.onnx` *(GitHub Release `v1.0-riscv64-models`)* | Architecture-independent ONNX | `NickM-27/facenet-onnx` (`facenet.tflite` v1.0) | MIT | Converted from `facenet.tflite` to ONNX for `SpaceMITExecutionProvider` (`sha256: 4ad2701c18e653e7eeac54be97af6aeba0984b89a880726f53015a00278611f8`) |
| `docker/frigate/patches/*.py` | Python 3.12 | Derived from `blakeblackshear/frigate` `v0.18.4` | MIT | Minimal targeted patches for SpacemiT VPU, 2 TOPS FaceNet, ORT RVV YAMNet, OpenCV 4.10.0, and YOLOv9 EdgeTPU |

---

## Hardware & Kernel Scope

- **Kernel-exact artifacts (`6.6.63-ky` only):** `drivers/6.6.63-ky/gasket.ko` and `apex.ko` carry `vermagic=6.6.63-ky SMP preempt mod_unload riscv` and will only load on Orange Pi RV2 images running kernel `6.6.63-ky` with `PAGE_SIZE=4096`. For any other kernel or RISC-V board, cross-compile them against your target kernel headers following README Section 11.
- **SpacemiT K1 / Ky X1 specific:** `h264_stcodec` (`mpp_0.1.6~bpo2+1`), `preset-spacemit-h264`, `/dev/tcm` (`spacemit-tcm`), `python3-spacemit-ort`, and `tools/vputop.py` target the SpacemiT K1 / Ky X1 SoC (Orange Pi RV2, Banana Pi BPI-F3, LicheePi 3A).
- **Portable across Ubuntu 24.04 `riscv64` SBCs:** `bin-riscv64/cv2.cpython-312-riscv64-linux-gnu.so`, `libedgetpu.so.1.0`, `libusb-1.0.so.0.3.0`, `vec0.so`, `tflite_runtime`, `go2rtc`, `tempio`, `models/yamnet_qdq_int8.onnx`, `tools/build_yamnet_ort.py`, `docker/frigate/build.sh`, and `docker/frigate/patches/{audio,edgetpu_tfl,face,services}.py` work on standard `riscv64` Ubuntu 24.04 systems (with RVV 1.0 recommended for ONNX Runtime speed).
