"""Target stock-driver ABI selection shared by the bridge conformance checks.

`--target-stock-abi` / `NV_RS_TARGET_STOCK_ABI` accepts a release major (`580`, `620`) or a
full release (`620.73.04`).  580.178.04 stays the parity reference (`version.mk`); 620 is
supported alongside it.  Setting a target makes the exact stock symbol/CRC gate mandatory
(it is never skipped for a release mismatch) and refuses a stock tree of another release.
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys

ENV = "NV_RS_TARGET_STOCK_ABI"
# nvUvmInterface* symbols stock nvidia-uvm.ko imports from nvidia.ko, per release major.
UVM_SYMBOL_COUNT = {"580": 76, "620": 79}


def stock_module_candidates(module: str) -> list[str]:
    """Return canonical + distro-renamed module names to try with modinfo -n (#2044).

    Debian's nvidia-kernel-dkms installs nvidia-current{,-uvm,-modeset,-drm}.ko.* rather
    than nvidia{,-uvm,-modeset,-drm}.ko.*.
    """
    candidates = [module]
    normalized = module.replace("_", "-")
    if normalized == "nvidia":
        fallback = "nvidia-current"
    elif normalized.startswith("nvidia-") and not normalized.startswith("nvidia-current"):
        fallback = "nvidia-current-" + normalized[len("nvidia-"):]
    else:
        fallback = ""
    if fallback and fallback not in candidates:
        candidates.append(fallback)
    return candidates


def _find_kmod_tool(name: str) -> str | None:
    return shutil.which(name) or shutil.which(name, path="/usr/sbin:/sbin")


def resolve_stock_module(
    explicit: str | None,
    env: str,
    module: str,
    *,
    modinfo_bin: str | None = None,
    modprobe_bin: str | None = None,
) -> Path:
    """Locate a stock module via explicit path, env var, modinfo -n, or Debian/alias fallbacks."""
    if explicit:
        return Path(explicit)
    from_env = os.environ.get(env)
    if from_env:
        return Path(from_env)

    modinfo = modinfo_bin or _find_kmod_tool("modinfo")
    if not modinfo:
        raise FileNotFoundError("required tool not found in PATH or /usr/sbin:/sbin: modinfo")

    tried: list[str] = []
    last_proc: subprocess.CompletedProcess[str] | None = None

    def try_modinfo(name: str) -> Path | None:
        nonlocal last_proc
        if name in tried:
            return None
        tried.append(name)
        proc = subprocess.run(
            [modinfo, "-n", name],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0:
            path_str = proc.stdout.strip()
            if path_str and path_str != "(builtin)":
                return Path(path_str)
        last_proc = proc
        return None

    for candidate in stock_module_candidates(module):
        found = try_modinfo(candidate)
        if found is not None:
            return found

    modprobe = modprobe_bin if modprobe_bin is not None else _find_kmod_tool("modprobe")
    if modprobe:
        alias_proc = subprocess.run(
            [modprobe, "--resolve-alias", module],
            capture_output=True,
            text=True,
            check=False,
        )
        if alias_proc.returncode == 0:
            for line in alias_proc.stdout.splitlines():
                resolved = line.strip()
                if not resolved:
                    continue
                found = try_modinfo(resolved)
                if found is not None:
                    return found

    if last_proc is not None and last_proc.stderr:
        sys.stderr.write(last_proc.stderr)
    raise subprocess.CalledProcessError(
        last_proc.returncode if last_proc is not None else 1,
        [modinfo, "-n", module],
        output=last_proc.stdout if last_proc is not None else "",
        stderr=last_proc.stderr if last_proc is not None else f"tried {', '.join(tried)}",
    )


def target_abi(arg: str | None) -> str | None:
    """The requested target ('580', '620', '620.73.04', ...), argument first, then environment."""
    value = (arg or os.environ.get(ENV) or "").strip()
    if not value:
        return None
    parts = value.split(".")
    major = parts[0]
    if (
        major not in UVM_SYMBOL_COUNT
        or len(parts) not in (1, 3)
        or not all(p.isdigit() for p in parts)
    ):
        raise SystemExit(
            f"ERROR: unsupported target stock ABI {value!r}; expected one of "
            f"{', '.join(sorted(UVM_SYMBOL_COUNT))} or a full release such as 620.73.04"
        )
    return value


def matches(target: str, stock_version: str) -> bool:
    """True when the stock release is the target release or inside the target major."""
    return stock_version == target or stock_version.startswith(target + ".")


def require_stock_release(target: str | None, stock_version: str) -> None:
    if target is not None and not matches(target, stock_version):
        raise SystemExit(
            f"ERROR: target stock ABI is {target} but the stock nvidia.ko is "
            f"{stock_version or 'of unknown version'}"
        )


def uvm_symbol_count(target: str | None) -> int:
    return UVM_SYMBOL_COUNT[(target or "580").split(".")[0]]
