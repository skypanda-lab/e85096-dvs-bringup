"""Reproduce the E850-96 presentation tables from the saved NCNN detections.

python analyze.py stats.json [--raw clip.raw] [--csv sweep.csv]
Input: runs with size, run number, per-frame ms and boxes per frame.
Each box is [label, score, x1, y1, x2, y2] in 640x480 image coordinates.
Run this on the archived experiment stats.json, not the live console log.
The video and per-frame data are kept locally. The first run supplies boxes,
and FPS is the median of all runs including the initial black frame. Changing
the threshold filters existing boxes and does not remeasure inference speed.
multi_person counts frames with extra detections, not hand annotations.
The reference regions and first-frame exclusion are specific to this clip.
Only --raw needs NumPy and Pillow. No camera access or inference is performed.
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path
from statistics import median

CENTER = (165, 267, 521, 480)
CHAIR = (70, 350, 142, 475)


def matches(box, region):
    x, y, r, b = box
    x0, y0, r0, b0 = region
    overlap = max(0, min(r, r0) - max(x, x0)) * max(0, min(b, b0) - max(y, y0))
    union = (r-x)*(b-y) + (r0-x0)*(b0-y0) - overlap
    return overlap >= 0.5 * union


def count(frames, threshold):
    center = chair = multiple = only = 0
    for boxes in frames:
        people = [box for label, score, *box in boxes
                  if label == "person" and score >= threshold]
        hit = any(matches(box, CENTER) for box in people)
        center += hit
        chair += any(matches(box, CHAIR) for box in people)
        multiple += len(people) >= 2
        only += hit and len(people) == 1
    return dict(threshold=threshold, center_hit=center, chair_error=chair,
                multi_person=multiple, center_only=only)


def sweep(runs):
    for size in sorted({r["size"] for r in runs}):
        group = [r for r in runs if r["size"] == size]
        fps = median(1000 * len(r["ms"]) / sum(r["ms"]) for r in group)
        frames = next(r["boxes"] for r in group if r["run"] == 1)[1:]
        for i in range(25, 96):
            yield dict(size=size, valid_frames=len(frames), fps_at_025=round(fps, 2),
                       **count(frames, i / 100))


def check_raw(path, expected):
    import numpy as np
    from PIL import Image

    def raw_frames(path):
        return np.memmap(path, dtype='<u2', mode='r').reshape(-1, 480, 640)

    def demosaic(raw):
        # Bilinear BGGR: interpolate only missing samples, reflect at the border.
        bayer = raw & 1023
        p = np.pad(bayer, 1, mode='reflect')
        horizontal = p[1:-1, :-2] + p[1:-1, 2:]
        vertical = p[:-2, 1:-1] + p[2:, 1:-1]
        cross = (horizontal + vertical + 2) >> 2
        diagonal = (p[:-2, :-2] + p[2:, :-2] + p[:-2, 2:] + p[2:, 2:] + 2) >> 2
        horizontal = (horizontal + 1) >> 1
        vertical = (vertical + 1) >> 1
        rgb = np.empty((480, 640, 3), dtype=np.uint16)
        for row, col, channels in (
            (0, 0, (diagonal, cross, bayer)),
            (0, 1, (vertical, bayer, horizontal)),
            (1, 0, (horizontal, bayer, vertical)),
            (1, 1, (bayer, cross, diagonal)),
        ):
            for c, channel in enumerate(channels):
                rgb[row::2, col::2, c] = channel[row::2, col::2]
        return rgb

    def make_lut(reference):
        rgb = demosaic(reference)
        means = np.maximum(rgb.mean(axis=(0, 1)) - 16, 1)
        white = max(float(np.percentile(rgb[:, :, 1], 99.5)) - 16, 8)
        v = np.maximum(np.arange(1024) - 16, 0) / white
        return (np.clip(v[:, None] * means.mean() / means, 0, 1) ** (1/2.2) * 255).astype(np.uint8)

    def convert(raw, lut):
        rgb = demosaic(raw)
        return Image.fromarray(np.stack([lut[rgb[:, :, c], c] for c in range(3)], axis=2))

    raw = raw_frames(path)
    rgb = convert(raw[150], make_lut(raw[150]))
    if hashlib.sha256(rgb.tobytes()).hexdigest() != expected:
        raise ValueError("Reference frame 150 does not match the recorded RGB digest")
    print("Reference RGB frame verified")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stats", type=Path)
    parser.add_argument("--raw", type=Path)
    parser.add_argument("--csv", type=Path)
    args = parser.parse_args()
    data = json.loads(args.stats.read_bytes())
    if args.raw:
        check_raw(args.raw, data["reference_sha256"])
    rows = list(sweep(data["runs"]))
    print(*rows[0])
    for row in rows:
        if row["threshold"] in (0.25, 0.60):
            print(*row.values())
    if args.csv:
        with args.csv.open("x", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)


if __name__ == "__main__":
    main()
