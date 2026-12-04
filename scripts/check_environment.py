"""Inspect the selected runtime and verify matrix multiplication and autograd."""

import argparse
import json
import platform
import sys
import sysconfig
from importlib.metadata import PackageNotFoundError, version

from twquant.training import select_device, tensor_smoke, torch_runtime

def installed(name):
    try:
        return version(name)
    except PackageNotFoundError:
        return None


args = argparse.ArgumentParser()
args.add_argument("--device", choices=("auto", "cuda", "cpu"), default="cuda")
requested = args.parse_args().device
result = dict(python=sys.version.split()[0], platform=sysconfig.get_platform(), os=platform.platform(),
              requested_device=requested,
              packages={n: installed(n) for n in ("pytest", "pyarrow", "torch")})
try:
    torch = torch_runtime()
    result["pytorch_version"] = torch.__version__
    result["runtime_cuda"] = torch.version.cuda
    result["cuda_available"] = torch.cuda.is_available()
    if result["cuda_available"]:
        result["gpu_name"] = torch.cuda.get_device_name()
        result["compute_capability"] = torch.cuda.get_device_capability()
        result["wheel_architectures"] = torch.cuda.get_arch_list()
    chosen = str(select_device(requested, torch))
    if chosen == "cpu":
        tensor_smoke(torch, "cpu")
    result.update(device=chosen, matmul_backward="PASS", cuda_smoke=chosen == "cuda")
except (ValueError, RuntimeError, OSError) as error:
    result.update(matmul_backward="FAIL", cuda_smoke=False, error=str(error))
print(json.dumps(result, indent=2))
sys.exit(0 if result["matmul_backward"] == "PASS" else 2)
