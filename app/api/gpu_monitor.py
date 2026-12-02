import csv
import io
import os
import math
import time
import shutil
import threading
import subprocess

from pathlib import Path
from datetime import datetime, timezone
from copy import deepcopy


CACHE_SECONDS = 5
QUERY_TIMEOUT = 5

_cache = None
_cache_time = 0.0
_lock = threading.Lock()


def utc_now():

    return datetime.now(timezone.utc).isoformat(
        timespec="seconds"
    )


def parse_number(value):

    try:

        number = float(value.strip())

        if not math.isfinite(number):
            return None

        if number < 0:
            return None

        return number

    except (ValueError, TypeError, AttributeError):

        return None


def parse_gpu_csv(output):

    devices = []

    reader = csv.reader(io.StringIO(output))

    for row in reader:

        if not row:
            continue

        if len(row) != 6:

            raise ValueError(
                "Unexpected NVIDIA GPU output."
            )

        (
            index,
            name,
            utilization,
            memory_used,
            memory_total,
            temperature,
        ) = [value.strip() for value in row]

        gpu_utilization = parse_number(utilization)

        if (
            gpu_utilization is not None
            and gpu_utilization > 100
        ):
            gpu_utilization = None

        used = parse_number(memory_used)
        total = parse_number(memory_total)

        memory_percent = None

        if (
            used is not None
            and total is not None
            and total > 0
            and used <= total
        ):

            memory_percent = round(
                used / total * 100,
                2,
            )

        devices.append({
            "index": index,
            "name": name,
            "utilization_percent": gpu_utilization,
            "memory_used_mib": used,
            "memory_total_mib": total,
            "memory_percent": memory_percent,
            "temperature_c": parse_number(
                temperature
            ),
        })

    return devices


def find_nvidia_smi():

    if os.name == "nt":

        candidates = [
            Path(
                os.environ.get(
                    "SystemRoot", r"C:\Windows"
                )
            )
            / "System32"
            / "nvidia-smi.exe",

            Path(
                os.environ.get(
                    "ProgramFiles",
                    r"C:\Program Files",
                )
            )
            / "NVIDIA Corporation"
            / "NVSMI"
            / "nvidia-smi.exe",
        ]

        for candidate in candidates:

            if candidate.is_file():

                return str(candidate.resolve())

    # Search the locally configured absolute PATH
    # directories, excluding the current directory.

    current = Path.cwd().resolve()

    safe_paths = []

    for entry in os.environ.get(
        "PATH", ""
    ).split(os.pathsep):

        if not entry:
            continue

        directory = Path(entry)

        if (
            directory.is_absolute()
            and directory.resolve() != current
        ):
            safe_paths.append(str(directory))

    # Search explicitly inside each directory.

    for directory in safe_paths:

        executable = (
            "nvidia-smi.exe"
            if os.name == "nt"
            else "nvidia-smi"
        )

        candidate = Path(directory) / executable

        if candidate.is_file():

            found = shutil.which(str(candidate))

            if found:
                return str(Path(found).resolve())

    return None


def unavailable(message):

    return {
        "available": False,
        "sampled_at": utc_now(),
        "devices": [],
        "message": message,
    }


def query_gpu():

    executable = find_nvidia_smi()

    if executable is None:

        return unavailable(
            "NVIDIA SMI is not available."
        )

    arguments = [
        executable,

        "--query-gpu=index,name,utilization.gpu,"
        "memory.used,memory.total,temperature.gpu",

        "--format=csv,noheader,nounits",
    ]

    options = {}

    if os.name == "nt":

        options["creationflags"] = (
            subprocess.CREATE_NO_WINDOW
        )

    try:

        result = subprocess.run(
            arguments,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=QUERY_TIMEOUT,
            shell=False,
            check=True,
            cwd=str(Path(executable).parent),
            **options,
        )

        devices = parse_gpu_csv(
            result.stdout
        )

        if not devices:

            return unavailable(
                "No NVIDIA GPU detected."
            )

        return {
            "available": True,
            "sampled_at": utc_now(),
            "devices": devices,
            "message": None,
        }

    except subprocess.TimeoutExpired:

        return unavailable(
            "NVIDIA GPU query timed out."
        )

    except (
        subprocess.CalledProcessError,
        OSError,
        ValueError,
    ):

        return unavailable(
            "NVIDIA GPU measurements unavailable."
        )


def get_gpu_snapshot():

    global _cache, _cache_time

    with _lock:

        now = time.monotonic()

        if (
            _cache is not None
            and now - _cache_time < CACHE_SECONDS
        ):

            return deepcopy(_cache)

        _cache = query_gpu()

        _cache_time = time.monotonic()

        return deepcopy(_cache)