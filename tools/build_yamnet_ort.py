#!/usr/bin/env python3
"""Convert Frigate's quantized YAMNet TFLite model to QDQ INT8 ONNX + Mel params.

Extracts the exact STFT Hann window, Mel filterbank matrix, log offset, and all
28 quantized INT8 MobileNetV1 layers from Frigate's `/cpu_audio_model.tflite`
into:
  - `yamnet_mel.npz`       (hann[400], mel_w[64, 257], log_eps=0.001)
  - `yamnet_qdq_int8.onnx` (opset 13 QDQ INT8 MobileNetV1 backbone)
  - `yamnet_fp32.onnx`     (optional, with `--fp32`)

Uses a minimal pure-Python ONNX protobuf serializer so it runs directly inside
the `riscv64` Frigate container without requiring `onnx` or `tf2onnx`.

Usage:
    python3 build_yamnet_ort.py \
        --tflite /cpu_audio_model.tflite \
        --out-dir /media/models \
        --verify
"""

import argparse
import os
import time

import numpy as np

try:
    from tflite_runtime.interpreter import Interpreter
except ModuleNotFoundError:
    from ai_edge_litert.interpreter import Interpreter


# ---- Minimal pure-Python ONNX protobuf serializer (ir_version=8, opset=13) ----

DT = {
    np.float32: 1,
    np.uint8: 2,
    np.int8: 3,
    np.int32: 6,
    np.int64: 7,
}


def _varint(n: int) -> bytes:
    if n < 0:
        n &= (1 << 64) - 1
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def _f_varint(fn: int, val: int) -> bytes:
    return _varint((fn << 3) | 0) + _varint(val)


def _f_bytes(fn: int, data: bytes) -> bytes:
    return _varint((fn << 3) | 2) + _varint(len(data)) + data


def _f_str(fn: int, s: str) -> bytes:
    return _f_bytes(fn, s.encode("utf-8"))


def make_tensor(name: str, arr: np.ndarray) -> bytes:
    arr = np.ascontiguousarray(arr)
    parts = [_f_varint(1, int(d)) for d in arr.shape]
    parts.append(_f_varint(2, DT[arr.dtype.type]))
    parts.append(_f_str(8, name))
    parts.append(_f_bytes(9, arr.tobytes()))
    return b"".join(parts)


def make_attr_int(name: str, v: int) -> bytes:
    # AttributeProto: name=1, i=3, type=20 (INT=2)
    return _f_str(1, name) + _f_varint(3, v) + _f_varint(20, 2)


def make_attr_ints(name: str, vs: list[int]) -> bytes:
    # AttributeProto: name=1, ints=8 (repeated int64), type=20 (INTS=7)
    return _f_str(1, name) + b"".join(_f_varint(8, v) for v in vs) + _f_varint(20, 7)


def make_node(op: str, inputs: list[str], outputs: list[str], attrs: list[bytes] = ()) -> bytes:
    parts = (
        [_f_str(1, i) for i in inputs]
        + [_f_str(2, o) for o in outputs]
        + [_f_str(4, op)]
        + [_f_bytes(5, a) for a in attrs]
    )
    return b"".join(parts)


def make_value_info(name: str, dtype_code: int, shape: list[int]) -> bytes:
    dims = b"".join(_f_bytes(1, _f_varint(1, d)) for d in shape)
    tensor_type = _f_varint(1, dtype_code) + _f_bytes(2, dims)
    type_proto = _f_bytes(1, tensor_type)
    return _f_str(1, name) + _f_bytes(2, type_proto)


def make_model(
    nodes: list[bytes],
    inits: list[bytes],
    inputs: list[bytes],
    outputs: list[bytes],
    opset: int = 13,
) -> bytes:
    graph = (
        b"".join(_f_bytes(1, n) for n in nodes)
        + _f_str(2, "yamnet")
        + b"".join(_f_bytes(5, i) for i in inits)
        + b"".join(_f_bytes(11, x) for x in inputs)
        + b"".join(_f_bytes(12, o) for o in outputs)
    )
    opset_import = _f_str(1, "") + _f_varint(2, opset)
    return _f_varint(1, 8) + _f_bytes(7, graph) + _f_bytes(8, opset_import)


# MobileNetV1 layer layout in Frigate's `/cpu_audio_model.tflite`:
# (layer_num, is_depthwise, stride, weight_idx, bias_idx, output_idx)
LAYERS = [
    (1, False, 2, 33, 34, 35),
    (2, True, 1, 36, 37, 38),
    (3, False, 1, 39, 40, 41),
    (4, True, 2, 42, 43, 44),
    (5, False, 1, 45, 46, 47),
    (6, True, 1, 48, 49, 50),
    (7, False, 1, 51, 52, 53),
    (8, True, 2, 54, 55, 56),
    (9, False, 1, 57, 58, 59),
    (10, True, 1, 60, 61, 62),
    (11, False, 1, 63, 64, 65),
    (12, True, 2, 66, 67, 68),
    (13, False, 1, 69, 70, 71),
    (14, True, 1, 72, 73, 74),
    (15, False, 1, 75, 76, 77),
    (16, True, 1, 78, 79, 80),
    (17, False, 1, 81, 82, 83),
    (18, True, 1, 84, 85, 86),
    (19, False, 1, 87, 88, 89),
    (20, True, 1, 90, 91, 92),
    (21, False, 1, 93, 94, 95),
    (22, True, 1, 96, 97, 98),
    (23, False, 1, 99, 100, 101),
    (24, True, 2, 102, 103, 104),
    (25, False, 1, 105, 106, 107),
    (26, True, 1, 108, 109, 110),
    (27, False, 1, 111, 112, 113),
]


def build_yamnet_onnx(interp: Interpreter, quant_mode: str = "qdq_int8") -> bytes:
    """Serialize MobileNetV1 YAMNet backbone from a loaded TFLite Interpreter."""
    td = {d["index"]: d for d in interp.get_tensor_details()}
    nodes: list[bytes] = []
    inits: list[bytes] = [
        make_tensor("c0", np.array(0.0, dtype=np.float32)),
        make_tensor("c6", np.array(6.0, dtype=np.float32)),
        make_tensor("flat_shape", np.array([1, 1024], dtype=np.int64)),
    ]

    cur = "log_mel"
    if quant_mode == "qdq_int8":
        s0 = td[28]["quantization_parameters"]["scales"][0].astype(np.float32)
        z0 = td[28]["quantization_parameters"]["zero_points"][0].astype(np.int8)
        inits.append(make_tensor("in_s", np.array(s0, dtype=np.float32)))
        inits.append(make_tensor("in_z", np.array(z0, dtype=np.int8)))
        nodes.append(make_node("QuantizeLinear", [cur, "in_s", "in_z"], ["in_q"]))
        nodes.append(make_node("DequantizeLinear", ["in_q", "in_s", "in_z"], ["in_dq"]))
        cur = "in_dq"

    for num, is_dw, stride, w_idx, b_idx, o_idx in LAYERS:
        wq = interp.get_tensor(w_idx)
        bq = interp.get_tensor(b_idx)
        ws = td[w_idx]["quantization_parameters"]["scales"].astype(np.float32)
        wz = td[w_idx]["quantization_parameters"]["zero_points"].astype(np.int8)
        bs = td[b_idx]["quantization_parameters"]["scales"].astype(np.float32)
        os_ = td[o_idx]["quantization_parameters"]["scales"][0].astype(np.float32)
        oz_ = td[o_idx]["quantization_parameters"]["zero_points"][0].astype(np.int8)

        if is_dw:
            # TFLite DepthwiseConv2D [1, 3, 3, C] -> ONNX [C, 1, 3, 3]
            wq_o = np.transpose(wq, (3, 0, 1, 2))
            groups = int(wq_o.shape[0])
            ksize = [3, 3]
            pads = [0, 0, 1, 1] if stride == 2 else [1, 1, 1, 1]
        else:
            # TFLite Conv2D [O, kH, kW, I] -> ONNX [O, I, kH, kW]
            wq_o = np.transpose(wq, (0, 3, 1, 2))
            groups = 1
            kh, kw = int(wq_o.shape[2]), int(wq_o.shape[3])
            ksize = [kh, kw]
            if kh == 3 and stride == 2:
                pads = [0, 0, 1, 1]
            elif kh == 3:
                pads = [1, 1, 1, 1]
            else:
                pads = [0, 0, 0, 0]

        bf = (bq.astype(np.float64) * bs.astype(np.float64)).astype(np.float32)
        wname, bname = f"L{num}_w", f"L{num}_b"
        cname, rname = f"L{num}_conv", f"L{num}_relu6"

        if quant_mode == "fp32":
            wf = (
                wq_o.astype(np.float32) - wz.reshape(-1, 1, 1, 1).astype(np.float32)
            ) * ws.reshape(-1, 1, 1, 1)
            inits.append(make_tensor(wname, wf))
            inits.append(make_tensor(bname, bf))
            w_in = wname
        else:
            inits.append(make_tensor(wname + "_q", wq_o.astype(np.int8)))
            inits.append(make_tensor(wname + "_s", ws.astype(np.float32)))
            inits.append(make_tensor(wname + "_z", wz.astype(np.int8)))
            inits.append(make_tensor(bname, bf))
            nodes.append(
                make_node(
                    "DequantizeLinear",
                    [wname + "_q", wname + "_s", wname + "_z"],
                    [wname + "_dq"],
                    [make_attr_int("axis", 0)],
                )
            )
            w_in = wname + "_dq"

        attrs = [
            make_attr_ints("kernel_shape", ksize),
            make_attr_ints("strides", [stride, stride]),
            make_attr_ints("pads", pads),
            make_attr_int("group", groups),
        ]
        nodes.append(make_node("Conv", [cur, w_in, bname], [cname], attrs))
        nodes.append(make_node("Clip", [cname, "c0", "c6"], [rname]))

        if quant_mode == "qdq_int8":
            inits.append(make_tensor(f"L{num}_os", np.array(os_, dtype=np.float32)))
            inits.append(make_tensor(f"L{num}_oz", np.array(oz_, dtype=np.int8)))
            nodes.append(
                make_node("QuantizeLinear", [rname, f"L{num}_os", f"L{num}_oz"], [f"L{num}_q"])
            )
            nodes.append(
                make_node(
                    "DequantizeLinear", [f"L{num}_q", f"L{num}_os", f"L{num}_oz"], [f"L{num}_dq"]
                )
            )
            cur = f"L{num}_dq"
        else:
            cur = rname

    # GlobalAveragePool -> Reshape [1, 1024] -> Gemm (1024 -> 521) -> Sigmoid
    nodes.append(make_node("GlobalAveragePool", [cur], ["gap"]))
    nodes.append(make_node("Reshape", ["gap", "flat_shape"], ["flat"]))
    fc_in = "flat"
    if quant_mode == "qdq_int8":
        s_g = td[115]["quantization_parameters"]["scales"][0].astype(np.float32)
        z_g = td[115]["quantization_parameters"]["zero_points"][0].astype(np.int8)
        inits.append(make_tensor("gap_s", np.array(s_g, dtype=np.float32)))
        inits.append(make_tensor("gap_z", np.array(z_g, dtype=np.int8)))
        nodes.append(make_node("QuantizeLinear", ["flat", "gap_s", "gap_z"], ["flat_q"]))
        nodes.append(make_node("DequantizeLinear", ["flat_q", "gap_s", "gap_z"], ["flat_dq"]))
        fc_in = "flat_dq"

    fc_wq = interp.get_tensor(116)  # [521, 1024]
    fc_ws = td[116]["quantization_parameters"]["scales"][0].astype(np.float32)
    fc_wz = td[116]["quantization_parameters"]["zero_points"][0].astype(np.int8)
    fc_bq = interp.get_tensor(117)
    fc_bs = td[117]["quantization_parameters"]["scales"][0].astype(np.float32)
    fc_bf = (fc_bq.astype(np.float64) * float(fc_bs)).astype(np.float32)
    inits.append(make_tensor("fc_b", fc_bf))

    if quant_mode == "fp32":
        fc_wf = (fc_wq.astype(np.float32) - float(fc_wz)) * float(fc_ws)
        inits.append(make_tensor("fc_w", fc_wf))
        fc_w_in = "fc_w"
    else:
        inits.append(make_tensor("fc_w_q", fc_wq.astype(np.int8)))
        inits.append(make_tensor("fc_w_s", np.array(fc_ws, dtype=np.float32)))
        inits.append(make_tensor("fc_w_z", np.array(fc_wz, dtype=np.int8)))
        nodes.append(
            make_node("DequantizeLinear", ["fc_w_q", "fc_w_s", "fc_w_z"], ["fc_w_dq"])
        )
        fc_w_in = "fc_w_dq"

    nodes.append(
        make_node("Gemm", [fc_in, fc_w_in, "fc_b"], ["logits"], [make_attr_int("transB", 1)])
    )
    nodes.append(make_node("Sigmoid", ["logits"], ["scores"]))

    return make_model(
        nodes,
        inits,
        [make_value_info("log_mel", DT[np.float32], [1, 1, 96, 64])],
        [make_value_info("scores", DT[np.float32], [1, 521])],
    )


def compute_log_mel(
    waveform: np.ndarray, hann: np.ndarray, mel_w_t: np.ndarray, log_eps: float
) -> np.ndarray:
    """Zero-copy strided STFT + float32 scipy.fft.rfft log-Mel spectrogram."""
    from scipy.fft import rfft as sp_rfft

    w = np.ascontiguousarray(waveform, dtype=np.float32).reshape(-1)
    if w.shape[0] < 15600:
        w = np.pad(w, (0, 15600 - w.shape[0]))
    elif w.shape[0] > 15600:
        w = w[:15600]
    s = w.strides[0]
    frames = np.lib.stride_tricks.as_strided(w, shape=(96, 400), strides=(160 * s, s))
    spec = np.abs(sp_rfft(frames * hann, n=512, axis=1)).astype(np.float32)
    return np.log(spec @ mel_w_t + log_eps).astype(np.float32)[None, None, :, :]


def verify_models(
    tflite_path: str,
    onnx_path: str,
    mel_npz_path: str,
    threads: int = 1,
) -> None:
    import onnxruntime as ort

    interp = Interpreter(
        model_path=tflite_path,
        num_threads=2,
        experimental_preserve_all_tensors=True,
    )
    interp.allocate_tensors()

    mel_data = np.load(mel_npz_path)
    hann = np.ascontiguousarray(mel_data["hann"], dtype=np.float32)
    mel_w_t = np.ascontiguousarray(mel_data["mel_w"].T, dtype=np.float32)
    log_eps = float(mel_data["log_eps"])

    rng = np.random.default_rng(42)
    t = np.arange(15600, dtype=np.float32) / 16000.0
    wav = (
        0.3 * np.sin(2 * np.pi * (600 + 400 * np.sin(2 * np.pi * 2 * t)) * t)
        + 0.05 * rng.standard_normal(15600)
    ).astype(np.float32)

    # TFLite reference
    interp.set_tensor(0, wav)
    t0 = time.perf_counter()
    interp.invoke()
    tfl_ms = (time.perf_counter() - t0) * 1000.0
    ref_mel = interp.get_tensor(25).copy()
    ref_scores = interp.get_tensor(120)[0].copy()

    # Log-Mel timing & accuracy
    for _ in range(3):
        lm = compute_log_mel(wav, hann, mel_w_t, log_eps)
    t0 = time.perf_counter()
    for _ in range(10):
        lm = compute_log_mel(wav, hann, mel_w_t, log_eps)
    mel_ms = (time.perf_counter() - t0) / 10.0 * 1000.0
    mel_diff = float(np.max(np.abs(lm[0, 0] - ref_mel)))

    # ONNX Runtime benchmark
    so = ort.SessionOptions()
    so.intra_op_num_threads = threads
    so.inter_op_num_threads = 1
    sess = ort.InferenceSession(onnx_path, sess_options=so, providers=["CPUExecutionProvider"])
    in_name = sess.get_inputs()[0].name
    for _ in range(3):
        scores = sess.run(None, {in_name: lm})[0][0]
    t0 = time.perf_counter()
    for _ in range(10):
        scores = sess.run(None, {in_name: lm})[0][0]
    ort_ms = (time.perf_counter() - t0) / 10.0 * 1000.0

    cos = float(
        np.dot(ref_scores, scores)
        / (np.linalg.norm(ref_scores) * np.linalg.norm(scores) + 1e-12)
    )
    max_diff = float(np.max(np.abs(ref_scores - scores)))

    print(f"TFLite reference (2 threads) : {tfl_ms:.1f} ms")
    print(f"Log-Mel (scipy float32 rfft) : {mel_ms:.2f} ms (max abs diff vs TFLite: {mel_diff:.3e})")
    print(
        f"ORT INT8 ({threads} thread)       : {ort_ms:.1f} ms | Total: {mel_ms + ort_ms:.1f} ms"
    )
    print(f"Numerical equivalence        : cos={cos:.5f}, max_diff={max_diff:.5f}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Convert Frigate YAMNet TFLite to QDQ INT8 ONNX")
    parser.add_argument(
        "--tflite",
        default="/cpu_audio_model.tflite",
        help="Path to Frigate's quantized YAMNet TFLite model (default: /cpu_audio_model.tflite)",
    )
    parser.add_argument(
        "--out-dir",
        default=".",
        help="Output directory for yamnet_qdq_int8.onnx and yamnet_mel.npz",
    )
    parser.add_argument(
        "--fp32",
        action="store_true",
        help="Also emit dequantized yamnet_fp32.onnx for reference",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Verify numerical accuracy and benchmark against TFLite via ONNX Runtime",
    )
    parser.add_argument(
        "--threads",
        type=int,
        default=1,
        help="ORT intra_op_num_threads for --verify (default: 1)",
    )
    args = parser.parse_args()

    os.makedirs(args.out_dir, exist_ok=True)
    interp = Interpreter(model_path=args.tflite, num_threads=2)
    interp.allocate_tensors()

    hann = interp.get_tensor(11).astype(np.float32)  # (400,)
    mel_w = interp.get_tensor(22).astype(np.float32)  # (64, 257)
    log_eps = float(interp.get_tensor(23)[0])  # 0.001

    mel_path = os.path.join(args.out_dir, "yamnet_mel.npz")
    np.savez(mel_path, hann=hann, mel_w=mel_w, log_eps=np.float32(log_eps))
    print(f"Wrote {mel_path} ({os.path.getsize(mel_path)} bytes)")

    modes = ["qdq_int8", "fp32"] if args.fp32 else ["qdq_int8"]
    for mode in modes:
        model_bytes = build_yamnet_onnx(interp, quant_mode=mode)
        out_path = os.path.join(args.out_dir, f"yamnet_{mode}.onnx")
        with open(out_path, "wb") as f:
            f.write(model_bytes)
        print(f"Wrote {out_path} ({len(model_bytes) / (1024 * 1024):.2f} MiB)")

    if args.verify:
        verify_models(
            args.tflite,
            os.path.join(args.out_dir, "yamnet_qdq_int8.onnx"),
            mel_path,
            threads=args.threads,
        )


if __name__ == "__main__":
    main()
