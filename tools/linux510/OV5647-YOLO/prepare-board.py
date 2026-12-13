"""Run python3 prepare-board.py on a PC to build OV5647-YOLO-e850.tar.gz.

Copy the archive to the E850-96 (Debian 12 ARM64 with Python 3.11 and NumPy).
On the board, run tar -xzf OV5647-YOLO-e850.tar.gz followed by
sh OV5647-YOLO/run-board.sh 0 180 --seconds 5 --person-only as root.
"""
import hashlib
import io
import json
from pathlib import Path
import tarfile
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
MODEL_URL = (
    "https://raw.githubusercontent.com/nihui/ncnn-android-yolo11/"
    "5f73d53c7210146382fd90aa3cc5ecc7e2e30a1d/app/src/main/assets/"
)
ASSETS = {
    "yolo11n.ncnn.param": "3e928cc8b0718835af46d04c01266705c8a430159d0e48739549a873e7294ec1",
    "yolo11n.ncnn.bin": "2e1b06fa4210739a71d0bf3132e2f6560e46281e8e071292f2857b3bda726285",
    "board-wheels/ncnn-1.0.20261020-cp311-cp311-manylinux_2_24_aarch64.manylinux_2_28_aarch64.whl":
        "0503da4f3960ee2e555feef55db13adffd6c62eb59a4bd22f8083b12d1757ad8",
    "board-wheels/pillow-12.2.0-cp311-cp311-manylinux2014_aarch64.manylinux_2_17_aarch64.whl":
        "f490f9368b6fc026f021db16d7ec2fbf7d89e2edb42e8ec09d2c60505f5729c7",
}


def download(url):
    with urlopen(url, timeout=60) as response:
        return response.read()


def asset(name, expected):
    local = HERE / name
    if local.is_file():
        data = local.read_bytes()
    elif name.endswith(".whl"):
        filename = local.name
        package, version = filename.split("-")[:2]
        release = json.loads(download(f"https://pypi.org/pypi/{package}/{version}/json"))
        urls = {item["filename"]: item["url"] for item in release["urls"]}
        data = download(urls[filename])
    else:
        data = download(MODEL_URL + name)
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"SHA-256 mismatch for {name}")
    return data


def main():
    output = Path("OV5647-YOLO-e850.tar.gz")
    if output.exists():
        raise FileExistsError(f"{output} already exists. Choose a different output directory.")
    files = {name: (HERE / name).read_bytes().replace(b"\r\n", b"\n")
             for name in ("ov5647-cap-yolo.py", "yolo.py", "run-board.sh")}
    for name, expected in ASSETS.items():
        files[name] = asset(name, expected)
    with tarfile.open(output, "x:gz") as archive:
        for name, data in files.items():
            info = tarfile.TarInfo(f"OV5647-YOLO/{name}")
            info.mode = 0o755 if name.endswith(".sh") else 0o644
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    print(output.resolve())


if __name__ == "__main__":
    main()
