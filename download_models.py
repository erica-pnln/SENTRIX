"""Downloads the two free OpenCV Zoo models (YuNet + SFace). Runs automatically on first start."""
import os
import sys
import urllib.request

import config

MODELS = {
    config.DETECTOR_MODEL: "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx",
    config.RECOGNIZER_MODEL: "https://github.com/opencv/opencv_zoo/raw/main/models/face_recognition_sface/face_recognition_sface_2021dec.onnx",
}
MIN_BYTES = 100_000  # guards against saving an HTML error page / LFS pointer


def _ok(path):
    return os.path.exists(path) and os.path.getsize(path) > MIN_BYTES


def ensure_models():
    os.makedirs(config.MODELS_DIR, exist_ok=True)
    for path, url in MODELS.items():
        if _ok(path):
            continue
        print(f"[models] Downloading {os.path.basename(path)} ...")
        try:
            urllib.request.urlretrieve(url, path)
        except Exception as exc:
            raise RuntimeError(
                f"Could not download {os.path.basename(path)} ({exc}).\n"
                f"Download it manually from:\n  {url}\nand place it in the 'models' folder."
            ) from exc
        if not _ok(path):
            os.remove(path)
            raise RuntimeError(f"Downloaded file for {os.path.basename(path)} looks invalid. Download it manually from:\n  {url}")
    print("[models] Ready.")


if __name__ == "__main__":
    try:
        ensure_models()
    except RuntimeError as e:
        print(e)
        sys.exit(1)
