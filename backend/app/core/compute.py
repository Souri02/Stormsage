from __future__ import annotations

from dataclasses import dataclass

import torch


@dataclass(frozen=True)
class ComputeInfo:
    device: str
    cuda_available: bool


def get_compute() -> ComputeInfo:
    # Requirement: explicit GPU detection via torch.cuda.is_available()
    cuda_available = bool(torch.cuda.is_available())
    device = "cuda" if cuda_available else "cpu"
    return ComputeInfo(device=device, cuda_available=cuda_available)

