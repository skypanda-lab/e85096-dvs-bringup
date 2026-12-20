"""Regenerate the region chart from the public CSV or export it from local stats."""
import argparse
import csv
import json
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
SIZES = (320, 416, 640)
CSV = HERE / "region-comparison.csv"


def export(folder):
    from analyze import matches, CENTER, CHAIR

    times = json.loads((folder / "meta.json").read_bytes())["times"]
    runs = json.loads((folder / "stats.json").read_bytes())["runs"]
    boxes = {r["size"]: r["boxes"] for r in runs if r["run"] == 1}
    assert len(times) == 313 and all(len(boxes[k]) == 313 for k in SIZES)
    with CSV.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["프레임", "초", "입력 크기", "의자 영역 person 점수",
                    "오른쪽 아래 손·휴대전화 영역 person 점수", "기타 영역 추가 person 점수",
                    "추가 검출 여부(기준 0.25)"])
        for i in range(1, len(times)):
            for k in SIZES:
                groups = [[], [], []]
                for label, score, *xy in boxes[k][i]:
                    if label != "person" or score < .25 or matches(xy, CENTER):
                        continue
                    region = 0 if matches(xy, CHAIR) else 1 if xy[0] > 500 and xy[1] > 380 else 2
                    groups[region].append(score)
                w.writerow([i, round(times[i], 5), k, *[max(g, default="") for g in groups],
                            int(any(groups))])


def summarize():
    frames = {k: {} for k in SIZES}
    with CSV.open(encoding="utf-8-sig") as f:
        reader = csv.reader(f)
        next(reader)
        for i, _, k, chair, hand, other, extra in reader:
            assert bool(int(extra)) == bool(chair or hand or other)
            frames[int(k)][int(i)] = (float(chair or 0), float(hand or 0), int(extra))
    summary = {}
    for k, fs in frames.items():
        assert set(fs) == set(range(1, 313))
        c, h, e = zip(*fs.values())
        scores = [v for v in h if v]
        summary[k] = [sum(bool(v) for v in c), len(scores), sum(e), median(scores)]
        print(k, "chair, lower right, any extra, lower-right median:", *summary[k])
    pairs = [(frames[416][i][1], frames[640][i][1]) for i in frames[416]]
    both = [(x, y) for x, y in pairs if x and y]
    print("higher at 640 among common detections:", sum(y > x for x, y in both), "/", len(both))
    return summary


def render(summary):
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1156 320" width="1156" height="320" role="img" aria-label="입력 크기별 오검출 프레임 수와 점수 중앙값">',
             '<rect width="1156" height="320" fill="#08252c"/>',
             '<g font-family="Deck, Malgun Gothic, sans-serif" text-anchor="middle" fill="#f7f8f4">']

    def label(x, y, value, size=22, fill="#f7f8f4"):
        parts.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" font-weight="bold">{value}</text>')

    for j, (title, color, field) in enumerate([("의자 영역 오검출", "#60f1ae", 0),
                                               ("손·휴대전화 영역 오검출", "#ffac74", 1),
                                               ("손·휴대전화 영역 점수", "#ffcb90", 3)]):
        x = 184 + j * 394
        label(x, 31, title, 25, color)
        label(x, 62, "프레임 수 / 312장" if j < 2 else "검출된 상자의 신뢰도 중앙값", 17, "#bad5d2")
        if j:
            parts.append(f'<path d="M{x-197} 8v297" stroke="#39575c"/>')
        parts.append(f'<path d="M{x-170} 265h340" stroke="#7a999b"/>')
        pts = []
        for n, k in enumerate(SIZES):
            a = x + (n-1)*114
            val = summary[k][field]
            height = round(158 * val / (312 if j < 2 else .5))
            y = 265 - height
            if j < 2:
                parts.append(f'<rect x="{a-33}" y="{y}" width="66" height="{height}" fill="{color}"/>')
            else:
                pts.append(f"{a},{y}")
                parts.append(f'<circle cx="{a}" cy="{y}" r="7" fill="{color}"/>')
            label(a, y-14, f"{val}장" if j < 2 else f"{val:.3f}", 24)
            label(a, 298, k, 21, "#bad5d2")
        if pts:
            points = " ".join(pts)
            parts.append(f'<polyline points="{points}" fill="none" stroke="{color}" stroke-width="4"/>')
            parts.append(f'<path d="M{x-170} 186h340" stroke="#adc8c7" stroke-dasharray="6 6"/>')
            label(x, 216, "검출 기준 0.25", 17, "#bad5d2")
    parts.append("</g></svg>")
    (HERE / "region-trends.svg").write_text("\n".join(parts)+"\n", encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-stats", type=Path, help="Regenerate CSV using local stats.json and meta.json")
    args = parser.parse_args()
    if args.from_stats:
        export(args.from_stats)
    render(summarize())
