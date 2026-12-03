"""Inspect the selected runtime and run a minimal GPU operation if available."""

import importlib.util
import json
import platform
import sys
import sysconfig
from importlib.metadata import PackageNotFoundError, version


def installed(name):
    try:
        return version(name)
    except PackageNotFoundError:
        return None


result = dict(python=sys.version.split()[0], executable=sys.executable,
              platform=sysconfig.get_platform(), os=platform.platform(),
              packages={n: installed(n) for n in ("pytest", "pyarrow", "torch")})
if importlib.util.find_spec("torch"):
    try:
        import torch

        result["runtime_cuda"] = torch.version.cuda
        result["cuda_available"] = torch.cuda.is_available()
        if result["cuda_available"]:
            result["device"] = torch.cuda.get_device_name()
            result["compute_capability"] = torch.cuda.get_device_capability()
            result["wheel_architectures"] = torch.cuda.get_arch_list()
            result["cuda_smoke"] = (torch.tensor([1, 2], device="cuda") + 1).tolist() == [2, 3]
    except (RuntimeError, OSError, ImportError) as error:
        result["cuda_error"] = str(error)
print(json.dumps(result, indent=2))
