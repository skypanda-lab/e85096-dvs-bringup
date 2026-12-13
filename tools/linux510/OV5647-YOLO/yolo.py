"""YOLO11n inference for RGB frames from the E850 OV5647 capture utility."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import monotonic

import ncnn
import numpy as np
from PIL import Image, ImageDraw


ROOT = Path(__file__).resolve().parent
CLASSES = (
    "person,bicycle,car,motorcycle,airplane,bus,train,truck,boat,traffic light,fire hydrant,"
    "stop sign,parking meter,bench,bird,cat,dog,horse,sheep,cow,elephant,bear,zebra,giraffe,"
    "backpack,umbrella,handbag,tie,suitcase,frisbee,skis,snowboard,sports ball,kite,"
    "baseball bat,baseball glove,skateboard,surfboard,tennis racket,bottle,wine glass,cup,"
    "fork,knife,spoon,bowl,banana,apple,sandwich,orange,broccoli,carrot,hot dog,pizza,donut,"
    "cake,chair,couch,potted plant,bed,dining table,toilet,tv,laptop,mouse,remote,keyboard,"
    "cell phone,microwave,oven,toaster,sink,refrigerator,book,clock,vase,scissors,teddy bear,"
    "hair drier,toothbrush"
).split(",")
SIZE = 320
STRIDES = (8, 16, 32)


def decode(prediction, confidence, iou_threshold=0.45):
    # This NCNN export produces one row per grid point: 4 x 16 DFL bins and 80 logits.
    expected_rows = sum((SIZE // stride) ** 2 for stride in STRIDES)
    if prediction.shape != (expected_rows, 64 + len(CLASSES)):
        raise ValueError(f"Unexpected YOLO11n output shape {prediction.shape}")
    labels = prediction[:, 64:].argmax(axis=1)
    logits = prediction[np.arange(expected_rows), 64 + labels]
    indices = np.flatnonzero(logits >= np.log(confidence / (1 - confidence)))
    if not indices.size:
        return []
    labels = labels[indices]
    scores = 1 / (1 + np.exp(-np.clip(logits[indices], -80, 80)))
    bins = prediction[indices, :64].reshape(-1, 4, 16)
    weights = np.exp(bins - bins.max(axis=2, keepdims=True))
    offsets = (weights @ np.arange(16, dtype=np.float32)) / weights.sum(axis=2)
    boxes = np.empty_like(offsets)
    start = 0
    for stride in STRIDES:
        width = SIZE // stride
        end = start + width ** 2
        mask = (indices >= start) & (indices < end)
        cell = indices[mask] - start
        centre = np.column_stack((cell % width + 0.5, cell // width + 0.5))
        boxes[mask, :2] = (centre - offsets[mask, :2]) * stride
        boxes[mask, 2:] = (centre + offsets[mask, 2:]) * stride
        start = end

    order = np.argsort(-scores, kind="stable")
    area = np.prod(boxes[:, 2:] - boxes[:, :2], axis=1)
    detections = []
    while order.size:
        i, rest = order[0], order[1:]
        detections.append((CLASSES[labels[i]], float(scores[i]), boxes[i]))
        overlap = np.minimum(boxes[i, 2:], boxes[rest, 2:]) - np.maximum(boxes[i, :2], boxes[rest, :2])
        intersection = np.prod(np.maximum(overlap, 0), axis=1)
        iou = intersection / np.maximum(area[i] + area[rest] - intersection, 1e-8)
        order = rest[(labels[rest] != labels[i]) | (iou <= iou_threshold)]
    return detections


class Detector:
    def __init__(self, confidence=0.25, rotate=0, person_only=False):
        if not 0 < confidence < 1:
            raise ValueError("Confidence must be between 0 and 1")
        self.confidence = confidence
        self.rotate = rotate
        self.person_only = person_only
        self.frames = self.person_frames = self.max_people = 0
        self.peak_person_score = 0.0
        self.net = ncnn.Net()
        self.net.opt.num_threads = 4
        self.net.opt.use_vulkan_compute = False
        if self.net.load_param(str(ROOT / "yolo11n.ncnn.param")) or self.net.load_model(str(ROOT / "yolo11n.ncnn.bin")):
            raise RuntimeError("Could not load the YOLO11n NCNN model")

    def annotate(self, image):
        if self.rotate == 180:
            image = image.transpose(Image.Transpose.ROTATE_180)
        width, height = image.size
        scale = SIZE / max(width, height)
        w, h = max(1, round(width * scale)), max(1, round(height * scale))
        left, top = (SIZE - w) // 2, (SIZE - h) // 2
        padded = Image.new("RGB", (SIZE, SIZE), (114, 114, 114))
        padded.paste(image.resize((w, h), Image.Resampling.BILINEAR), (left, top))
        tensor = ncnn.Mat.from_pixels(np.asarray(padded), ncnn.Mat.PixelType.PIXEL_RGB, SIZE, SIZE)
        tensor.substract_mean_normalize([], [1 / 255] * 3)
        extractor = self.net.create_extractor()
        if extractor.input("in0", tensor):
            raise RuntimeError("NCNN rejected the input frame")
        status, output = extractor.extract("out0")
        if status:
            raise RuntimeError(f"NCNN inference failed ({status})")
        draw = ImageDraw.Draw(image)
        labels = []
        people = 0
        for name, score, box in decode(np.asarray(output), self.confidence):
            if self.person_only and name != "person":
                continue
            x1, x2 = np.clip((box[[0, 2]] - left) * (width / w), 0, width - 1).round().astype(int)
            y1, y2 = np.clip((box[[1, 3]] - top) * (height / h), 0, height - 1).round().astype(int)
            if x2 <= x1 or y2 <= y1:
                continue
            if name == "person":
                people += 1
                self.peak_person_score = max(self.peak_person_score, score)
            label = f"{name} {score:.2f}"
            labels.append(label)
            draw.rectangle((x1, y1, x2, y2), outline="#00ff66", width=2)
            x = max(0, min(x1, width - int(draw.textlength(label)) - 4))
            y = max(0, y1 - 15)
            draw.rectangle((x, y, x + draw.textlength(label) + 4, y + 14), fill="#00351b")
            draw.text((x + 2, y), label, fill="white")
        self.frames += 1
        self.person_frames += int(people > 0)
        self.max_people = max(self.max_people, people)
        return image, labels


class LiveOverlay:
    """Keep at most one owned camera frame in flight. Draw results on their source frame."""
    def __init__(self, detector):
        self.detector = detector
        self.worker = ThreadPoolExecutor(max_workers=1)
        self.pending = None
        self.count = 0
        self.since = monotonic()

    def draw_result(self, window):
        job, self.pending = self.pending, None
        image, labels = job.result()
        rgb = np.asarray(image, dtype=np.uint32)
        pixels = 0xff000000 | (rgb[:, :, 0] << 16) | (rgb[:, :, 1] << 8) | rgb[:, :, 2]
        window[:] = pixels[:, None, :, None]
        self.count += 1
        elapsed = monotonic() - self.since
        if elapsed >= 3:
            print(f"YOLO: {self.count / elapsed:.1f} annotated frames/s, {', '.join(labels) or '0 objects'}", flush=True)
            self.count, self.since = 0, monotonic()

    def submit(self, pixels, window):
        if self.pending is not None:
            if not self.pending.done():
                return
            self.draw_result(window)
        # pixels is an owned, contiguous XRGB array from the existing camera colour pipeline.
        bgrx = pixels.astype("<u4", copy=False).view(np.uint8).reshape(*pixels.shape, 4)
        image = Image.fromarray(np.ascontiguousarray(bgrx[:, :, 2::-1]))
        self.pending = self.worker.submit(self.detector.annotate, image)

    def close(self, window):
        try:
            if self.pending is not None:
                self.draw_result(window)
        finally:
            self.worker.shutdown()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Detect COCO objects in an OV5647 RGB image")
    parser.add_argument("image", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--confidence", type=float, default=0.25)
    parser.add_argument("--rotate", type=int, choices=(0, 180), default=0)
    args = parser.parse_args()
    with Image.open(args.image) as source:
        result, labels = Detector(args.confidence, args.rotate).annotate(source.convert("RGB"))
    result.save(args.output)
    print(", ".join(labels) or "0 objects")
