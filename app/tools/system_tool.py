import platform
import os
import subprocess


def get_system_info():
    information = [
        f"Operating System: {platform.system()}",
        f"OS Version: {platform.release()}",
        f"Architecture: {platform.machine()}",
        f"Processor: {platform.processor()}",
        f"Logical CPU Cores: {os.cpu_count()}",
        f"Python Version: {platform.python_version()}",
    ]

    try:
        gpu = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total,memory.used,utilization.gpu",
                "--format=csv,noheader",
            ],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )

        information.append(
            f"GPU Information: {gpu.stdout.strip()}"
        )

    except (FileNotFoundError, subprocess.SubprocessError):
        information.append(
            "GPU information unavailable."
        )

    return "\n".join(information)