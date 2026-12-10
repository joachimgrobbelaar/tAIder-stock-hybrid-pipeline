"""Hugging Face Bucket mirror helper for tAIder Stock Hybrid Pipeline."""

import os
import subprocess
from typing import Dict, Any

HF_BUCKET_URI = os.environ.get("TAIDER_HF_BUCKET", "hf://buckets/Marnu25/taider-stock-hybrid")


def sync_file_to_hf_bucket(local_path: str, remote_name: str) -> Dict[str, Any]:
    """Copy a local snapshot file into the private Hugging Face mirror bucket."""
    if not os.path.exists(local_path):
        return {"status": "error", "message": f"File not found: {local_path}"}
    dest = f"{HF_BUCKET_URI.rstrip('/')}/{remote_name.lstrip('/')}"
    try:
        proc = subprocess.run(
            ["hf", "buckets", "cp", local_path, dest],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        if proc.returncode == 0:
            return {"status": "success", "destination": dest}
        return {"status": "error", "message": proc.stderr.strip() or proc.stdout.strip()}
    except Exception as exc:
        return {"status": "error", "message": str(exc)}
