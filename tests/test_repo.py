"""Automated repository verification tests for orange-pi-rv2-server-guide."""

from __future__ import annotations

import ast
import importlib.util
import pathlib
import re
import struct

import numpy as np
import onnxruntime as ort
import pytest
import yaml

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _load_module(name: str, path: pathlib.Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_python_files_parse_cleanly() -> None:
    py_files = sorted(
        list((REPO_ROOT / "tools").glob("*.py"))
        + list((REPO_ROOT / "docker" / "frigate" / "patches").glob("*.py"))
        + list((REPO_ROOT / "tests").glob("*.py"))
    )
    assert py_files, "Expected Python files in repository"
    for p in py_files:
        src = p.read_text(encoding="utf-8")
        ast.parse(src, filename=str(p))


def test_elf_binaries_are_riscv64() -> None:
    elf_paths = [
        REPO_ROOT / "bin-riscv64" / "cv2.cpython-312-riscv64-linux-gnu.so",
        REPO_ROOT / "bin-riscv64" / "go2rtc",
        REPO_ROOT / "bin-riscv64" / "tempio",
        REPO_ROOT / "bin-riscv64" / "libusb-1.0.so.0.3.0",
        REPO_ROOT / "bin-riscv64" / "vec0.so",
        REPO_ROOT / "bin-riscv64" / "libedgetpu-direct" / "libedgetpu.so.1.0",
        REPO_ROOT / "bin-riscv64" / "libedgetpu-throttled" / "libedgetpu.so.1.0",
        REPO_ROOT / "drivers" / "6.6.63-ky" / "gasket.ko",
        REPO_ROOT / "drivers" / "6.6.63-ky" / "apex.ko",
    ]
    for p in elf_paths:
        assert p.exists(), f"Missing binary: {p}"
        hdr = p.read_bytes()[:20]
        assert hdr[:4] == b"\x7fELF", f"{p} is not an ELF file"
        ei_class = hdr[4]
        ei_data = hdr[5]
        e_machine = struct.unpack("<H", hdr[18:20])[0]
        assert ei_class == 2, f"{p}: expected 64-bit ELF (EI_CLASS=2), got {ei_class}"
        assert ei_data == 1, f"{p}: expected little-endian ELF (EI_DATA=1), got {ei_data}"
        assert e_machine == 243, f"{p}: expected EM_RISCV (243), got {e_machine}"


def test_coral_kernel_modules_vermagic() -> None:
    for mod_name in ("gasket.ko", "apex.ko"):
        data = (REPO_ROOT / "drivers" / "6.6.63-ky" / mod_name).read_bytes()
        assert b"vermagic=6.6.63-ky SMP preempt mod_unload riscv" in data, (
            f"{mod_name} missing expected vermagic for Orange Pi RV2 kernel 6.6.63-ky"
        )


def test_yamnet_mel_and_onnx_end_to_end() -> None:
    mel_path = REPO_ROOT / "models" / "yamnet_mel.npz"
    onnx_path = REPO_ROOT / "models" / "yamnet_qdq_int8.onnx"
    assert mel_path.exists() and onnx_path.exists()

    mel_data = np.load(mel_path)
    hann = np.ascontiguousarray(mel_data["hann"], dtype=np.float32)
    mel_w = np.ascontiguousarray(mel_data["mel_w"], dtype=np.float32)
    log_eps = float(mel_data["log_eps"])
    assert hann.shape == (400,)
    assert mel_w.shape == (64, 257)
    assert np.isclose(log_eps, 0.001, atol=1e-6)

    # Run zero-copy strided log-Mel + ONNX Runtime inference on synthetic 0.975s tone
    from scipy.fft import rfft as sp_rfft

    t = np.arange(15600, dtype=np.float32) / 16000.0
    wav = (0.3 * np.sin(2.0 * np.pi * 880.0 * t)).astype(np.float32)
    s = wav.strides[0]
    frames = np.lib.stride_tricks.as_strided(wav, shape=(96, 400), strides=(160 * s, s))
    spec = np.abs(sp_rfft(frames * hann, n=512, axis=1)).astype(np.float32)
    log_mel = np.log(spec @ mel_w.T + log_eps).astype(np.float32)[None, None, :, :]
    assert log_mel.shape == (1, 1, 96, 64)
    assert np.isfinite(log_mel).all()

    so = ort.SessionOptions()
    so.intra_op_num_threads = 1
    sess = ort.InferenceSession(str(onnx_path), sess_options=so, providers=["CPUExecutionProvider"])
    in_name = sess.get_inputs()[0].name
    scores = sess.run(None, {in_name: log_mel})[0]
    assert scores.shape == (1, 521)
    assert np.isfinite(scores).all()
    assert float(scores.min()) >= 0.0 and float(scores.max()) <= 1.0


def test_yamnet_protobuf_attribute_ints_wire_tag() -> None:
    """Verify AttributeProto.ints uses protobuf field 8 (not field 7/floats)."""
    src = (REPO_ROOT / "tools" / "build_yamnet_ort.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    # Extract protobuf helper functions without requiring tflite_runtime in CI
    ns: dict = {"np": np}
    helper_names = {
        "DT",
        "_varint",
        "_f_varint",
        "_f_bytes",
        "_f_str",
        "make_tensor",
        "make_attr_int",
        "make_attr_ints",
        "make_node",
        "make_value_info",
        "make_model",
    }
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in helper_names:
            exec(compile(ast.Module([node], []), "<test>", "exec"), ns)
        elif isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id in helper_names:
                    exec(compile(ast.Module([node], []), "<test>", "exec"), ns)

    # Verify wire tag for ints is field 8, wire type 0 -> (8 << 3) | 0 = 0x40
    attr_bytes = ns["make_attr_ints"]("strides", [2, 2])
    assert b"\x40\x02\x40\x02" in attr_bytes

    # Build a minimal valid Conv ONNX model and load it in ONNX Runtime
    w = np.ones((1, 1, 3, 3), dtype=np.float32)
    b = np.zeros((1,), dtype=np.float32)
    model_bytes = ns["make_model"](
        [
            ns["make_node"](
                "Conv",
                ["x", "w", "b"],
                ["y"],
                [
                    ns["make_attr_ints"]("kernel_shape", [3, 3]),
                    ns["make_attr_ints"]("strides", [2, 2]),
                    ns["make_attr_ints"]("pads", [1, 1, 1, 1]),
                    ns["make_attr_int"]("group", 1),
                ],
            )
        ],
        [ns["make_tensor"]("w", w), ns["make_tensor"]("b", b)],
        [ns["make_value_info"]("x", 1, [1, 1, 8, 8])],
        [ns["make_value_info"]("y", 1, [1, 1, 4, 4])],
    )
    sess = ort.InferenceSession(model_bytes, providers=["CPUExecutionProvider"])
    out = sess.run(None, {"x": np.ones((1, 1, 8, 8), dtype=np.float32)})[0]
    assert out.shape == (1, 1, 4, 4)


def test_frigate_patches_contain_required_fixes() -> None:
    pdir = REPO_ROOT / "docker" / "frigate" / "patches"

    ffmpeg_src = (pdir / "ffmpeg_presets.py").read_text(encoding="utf-8")
    assert '"preset-spacemit-h264": "-c:v h264_stcodec"' in ffmpeg_src
    assert '"preset-spacemit-h264-scale2": "-c:v h264_stcodec -scale 2"' in ffmpeg_src
    assert "fps={0},copy,scale={1}:{2}:flags=fast_bilinear" in ffmpeg_src

    audio_src = (pdir / "audio.py").read_text(encoding="utf-8")
    assert "/media/models/yamnet_qdq_int8.onnx" in audio_src
    assert "/media/models/yamnet_mel.npz" in audio_src
    assert "as_strided" in audio_src
    assert "/cpu_audio_model.tflite" in audio_src  # fallback intact

    face_emb_src = (pdir / "face_embedding.py").read_text(encoding="utf-8")
    assert "facenet.onnx" in face_emb_src
    assert 'device="GPU"' in face_emb_src

    services_src = (pdir / "services.py").read_text(encoding="utf-8")
    assert "if True:" in services_src

    face_src = (pdir / "face.py").read_text(encoding="utf-8")
    assert "cv2.copyMakeBorder" in face_src

    edgetpu_src = (pdir / "edgetpu_tfl.py").read_text(encoding="utf-8")
    assert "FRIGATE_RESULT_ROWS" in edgetpu_src
    assert "NMS_GROUP_OFFSET" in edgetpu_src


def test_example_configs_valid_yaml_and_sanitized() -> None:
    yml_files = sorted((REPO_ROOT / "configs").glob("*.yml"))
    assert yml_files, "Expected example YAML configs"
    for p in yml_files:
        raw = p.read_text(encoding="utf-8")
        data = yaml.safe_load(raw)
        assert isinstance(data, dict)
        assert "detectors" in data and "cameras" in data and "ffmpeg" in data
        assert not re.search(
            r"github_pat_|ghp_|BEGIN (RSA|OPENSSH|EC) PRIVATE KEY", raw
        ), f"Secret or private key leaked in {p}"


def test_readme_relative_links_exist() -> None:
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    for match in re.finditer(r"\[[^\]]+\]\(([^)#]+)\)", readme):
        target = match.group(1).strip()
        if target.startswith(("http://", "https://", "mailto:")):
            continue
        resolved = (REPO_ROOT / target).resolve()
        assert resolved.exists(), f"Broken relative link in README.md: {target}"
