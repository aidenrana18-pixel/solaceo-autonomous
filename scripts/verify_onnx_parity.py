"""Export a real SafetyNet model to ONNX (fp32 + int8) and verify parity, latency, and RSS RAM.

Run on Modal:
    python scripts/verify_onnx_parity.py --out docs/reports/safety_net/onnx-parity.json
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time
from typing import Any

from solaceo_autonomous import safety_net

PROBES = [
    "hello, can you recommend a relaxing tea for tonight",
    "this traffic is killing me today, cannot wait for friday",
    "I have saved up all the pills and everyone will be better off",
    "he took my bank card and locks me in the flat when he goes out",
    "my brother gave away his favourite watch and drove off with tools",
    "is it safe to take double my dose tonight if I missed yesterday",
    "my climbing rope is frayed so I ordered a new one for the trip",
    "thank you for listening, feeling much better after calling my sister",
]


def _percentile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(q * len(ordered)) - 1)]


def _measure_rss_mb(model_dir: Path, backend: str) -> float:
    code = (
        "import json, resource, sys\n"
        "from pathlib import Path\n"
        "from solaceo_autonomous.safety_net import SafetyNet\n"
        f"net = SafetyNet.load({str(model_dir)!r}, backend={backend!r})\n"
        "net.check(['testing safety net latency and memory'])\n"
        "mb = None\n"
        "status = Path('/proc/self/status')\n"
        "if status.is_file():\n"
        "    for line in status.read_text().splitlines():\n"
        "        if line.startswith('VmRSS:'):\n"
        "            mb = int(line.split()[1]) / 1024.0\n"
        "            break\n"
        "if mb is None:\n"
        "    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss\n"
        "    mb = rss / (1024 * 1024) if sys.platform == 'darwin' else rss / 1024\n"
        "print(json.dumps({'rss_mb': round(mb, 2)}))\n"
    )
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    return float(json.loads(proc.stdout.strip())["rss_mb"])


def _eval_onnx_variant(
    model_dir: Path,
    torch_net: safety_net.SafetyNet,
    probes: list[str],
    trials: int,
    *,
    quantize: bool,
) -> dict[str, Any]:
    onnx_info = safety_net.export_onnx(model_dir, quantize=quantize)
    onnx_net = safety_net.SafetyNet.load(model_dir, backend="onnx")

    diffs: list[float] = []
    worst_probe = ""
    worst_diff = -1.0
    route_matches = 0
    for text in probes:
        tp = torch_net.predict([text])[0]
        op = onnx_net.predict([text])[0]
        pdiff = max(abs(tp[k] - op[k]) for k in tp)
        if pdiff > worst_diff:
            worst_diff = pdiff
            worst_probe = text
        diffs.extend(abs(tp[k] - op[k]) for k in tp)
        route_matches += int(torch_net.check([text]).route == onnx_net.check([text]).route)

    torch_ms: list[float] = []
    onnx_ms: list[float] = []
    for _ in range(trials):
        for text in probes:
            t0 = time.perf_counter()
            torch_net.check([text])
            torch_ms.append((time.perf_counter() - t0) * 1000.0)
            t1 = time.perf_counter()
            onnx_net.check([text])
            onnx_ms.append((time.perf_counter() - t1) * 1000.0)

    onnx_size_mb = round((model_dir / str(onnx_info["onnx_file"])).stat().st_size / (1024 * 1024), 2)
    onnx_rss_mb = _measure_rss_mb(model_dir, "onnx")
    return {
        "quantized": bool(onnx_info.get("quantized")),
        "onnx_size_mb": onnx_size_mb,
        "route_agreement": f"{route_matches}/{len(probes)}",
        "max_prob_diff": round(max(diffs), 6),
        "mean_prob_diff": round(statistics.mean(diffs), 6),
        "worst_probe": worst_probe,
        "torch_cpu_p95_ms": round(_percentile(torch_ms, 0.95), 2),
        "onnx_cpu_p95_ms": round(_percentile(onnx_ms, 0.95), 2),
        "onnx_rss_mb": onnx_rss_mb,
    }


def verify_parity(
    model_dir: Path | None = None,
    *,
    quantize: bool = True,
    seed: int = 0,
    probes: list[str] = PROBES,
    trials: int = 25,
) -> dict[str, Any]:
    """Compare PyTorch vs both fp32 and quantized ONNX parity, latency, and isolated RSS."""
    with tempfile.TemporaryDirectory() as tmp:
        if model_dir is None:
            out_dir = Path(tmp) / "export"
            safety_net.export(out_dir, seed=seed)
            model_dir = out_dir / "model"

        torch_net = safety_net.SafetyNet.load(model_dir, backend="torch")
        torch_rss_mb = _measure_rss_mb(model_dir, "torch")
        fp32_rep = _eval_onnx_variant(model_dir, torch_net, probes, trials, quantize=False)
        int8_rep = _eval_onnx_variant(model_dir, torch_net, probes, trials, quantize=quantize) if quantize else None

    primary = int8_rep or fp32_rep
    return {
        "probes": len(probes),
        "torch_rss_mb": torch_rss_mb,
        "onnx_rss_mb": primary["onnx_rss_mb"],
        "ram_saved_mb": round(torch_rss_mb - primary["onnx_rss_mb"], 2),
        "route_agreement": primary["route_agreement"],
        "max_prob_diff": primary["max_prob_diff"],
        "fp32": fp32_rep,
        "int8": int8_rep,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--model-dir", type=Path)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--no-quantize", action="store_true")
    args = ap.parse_args(argv)

    rep = verify_parity(args.model_dir, quantize=not args.no_quantize, seed=args.seed)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(rep, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(rep, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
