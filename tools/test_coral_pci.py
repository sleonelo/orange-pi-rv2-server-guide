#!/usr/bin/env python3
"""Quick latency smoke test for Google Coral M.2 (PCIe) on Orange Pi RV2 (riscv64).

Usage:
    python3 test_coral_pci.py /path/to/yolov9-s-relu6-best_320_int8_edgetpu.tflite
"""

import os
import sys
import time

import numpy as np
import tflite_runtime.interpreter as tflite


def main() -> None:
    models = sys.argv[1:] or [
        "/media/models/yolov9-s-relu6-best_320_int8_edgetpu.tflite",
    ]
    delegate = tflite.load_delegate("libedgetpu.so.1.0", {"device": "pci"})

    for mpath in models:
        if not os.path.exists(mpath):
            print(f"Skipping missing model: {mpath}")
            continue
        interp = tflite.Interpreter(model_path=mpath, experimental_delegates=[delegate])
        interp.allocate_tensors()
        inp = interp.get_input_details()[0]
        interp.set_tensor(inp["index"], np.zeros(inp["shape"], dtype=inp["dtype"]))
        interp.invoke()  # warmup
        ts = []
        for _ in range(10):
            t0 = time.perf_counter()
            interp.invoke()
            ts.append((time.perf_counter() - t0) * 1000.0)
        print(
            f"{os.path.basename(mpath)}: min={min(ts):.2f}ms "
            f"avg={sum(ts)/len(ts):.2f}ms max={max(ts):.2f}ms"
        )


if __name__ == "__main__":
    main()
