"""Reproducible, synthetic observations of pigment carryover on known transitions."""
from itertools import permutations
from random import Random

from domain.grade_policy import Color


def samples():
    random = Random(31109)
    opacity = {"ivory": 0, "teal": 1, "oxide": 2, "graphite": 3}
    for index, (previous, target) in enumerate(permutations(Color, 2), start=1):
        for replicate in range(12):
            purge = random.randrange(30, 240)
            forward_contrast = max(opacity[previous] - opacity[target], 0)
            residue = round(max(1, random.gauss(36 + 9 * forward_contrast - 0.14 * purge, 10)), 2)
            spots = max(0, round(random.gauss(0.11 * residue + 0.6 * forward_contrast, 1.5)))
            delta = round(max(0.05, random.gauss(0.10 + 0.032 * residue, 0.24)), 2)
            # Label encodes the follow-up inspector's acceptance measurement.
            inspected_signal = 0.055 * residue + 0.40 * spots + 1.1 * delta + random.gauss(0, 0.5)
            # 同炉标样可能一起偏色：每种转换的同一复现轮次归入同一炉号（每炉 12 片）。
            furnace_code = f"FN-{replicate + 1:02d}"
            yield (f"LAB-{index:02}-{replicate + 1:02}", furnace_code, previous.value, target.value,
                   purge, spots, delta, residue, inspected_signal >= 4.5)
