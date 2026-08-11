from http.server import BaseHTTPRequestHandler
from PIL import Image, ImageOps
from io import BytesIO
import json
import base64
import math
import os

ALLOWED_RATIOS = [
    (4, 3), (3, 4), (16, 9), (9, 16), (1, 1),
    (3, 2), (2, 3), (4, 5), (5, 4), (21, 9), (9, 21)
]
SHORT_SIDE = 1080
MIN_BYTES = 1024 * 1024
MAX_INPUT_BYTES = 15 * 1024 * 1024

def json_response(handler, status, payload):
    body = json.dumps(payload).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("Access-Control-Allow-Origin", "*")
    handler.send_header("Access-Control-Allow-Headers", "Content-Type")
    handler.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)

def ratio_distance(source_ratio, target_ratio):
    return abs(math.log(source_ratio / target_ratio))

def choose_ratio(width, height):
    source = width / height
    return min(ALLOWED_RATIOS, key=lambda r: ratio_distance(source, r[0] / r[1]))

def crop_to_ratio(image, target_ratio):
    width, height = image.size
    current_ratio = width / height
    if abs(current_ratio - target_ratio) < 1e-9:
        return image
    if current_ratio > target_ratio:
        new_width = min(int(round(height * target_ratio)), width)
        left = (width - new_width) // 2
        return image.crop((left, 0, left + new_width, height))
    new_height = min(int(round(width / target_ratio)), height)
    top = (height - new_height) // 2
    return image.crop((0, top, width, top + new_height))

def resize_short_side(image, short_side=SHORT_SIDE):
    width, height = image.size
    scale = short_side / min(width, height)
    return image.resize(
        (max(1, round(width * scale)), max(1, round(height * scale))),
        Image.Resampling.LANCZOS
    )

def to_rgb(image):
    if image.mode in ("RGBA", "LA") or (
        image.mode == "P" and "transparency" in image.info
    ):
        rgba = image.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.getchannel("A"))
        return bg
    return image.convert("RGB")

def jpeg_bytes(image):
    out = BytesIO()
    image.save(out, format="JPEG", quality=100, subsampling=0, optimize=False)
    return out.getvalue()

def make_at_least_one_mb(image):
    work = image
    for _ in range(10):
        data = jpeg_bytes(work)
        if len(data) >= MIN_BYTES:
            return work, data
        w, h = work.size
        work = work.resize(
            (round(w * 1.10), round(h * 1.10)),
            Image.Resampling.LANCZOS
        )
    return work, jpeg_bytes(work)

def final_valid(width, height, data, ratio):
    expected = ratio[0] / ratio[1]
    actual = width / height
    return (
        min(width, height) >= SHORT_SIDE and
        len(data) >= MIN_BYTES and
        abs(actual - expected) < 0.002
    )

class handler(BaseHTTPRequestHandler):
    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
        self.end_headers()

    def do_POST(self):
        if self.path != "/api/convert":
            return json_response(self, 404, {"ok": False, "error": "Endpoint not found."})
        try:
            content_length = int(self.headers.get("Content-Length", "0"))
            if content_length <= 0:
                return json_response(self, 400, {"ok": False, "error": "No image was received."})
            if content_length > MAX_INPUT_BYTES:
                return json_response(self, 413, {"ok": False, "error": "Image is too large. Maximum input is 15 MB."})

            body = self.rfile.read(content_length)
            if "application/json" not in self.headers.get("Content-Type", ""):
                return json_response(self, 415, {"ok": False, "error": "Invalid request format."})

            request = json.loads(body.decode("utf-8"))
            encoded = request.get("image")
            original_name = request.get("filename", "image")

            if not encoded:
                return json_response(self, 400, {"ok": False, "error": "No image data was supplied."})

            try:
                raw = base64.b64decode(encoded, validate=True)
            except Exception:
                return json_response(self, 400, {"ok": False, "error": "Invalid image encoding."})

            if len(raw) > MAX_INPUT_BYTES:
                return json_response(self, 413, {"ok": False, "error": "Image is too large. Maximum input is 15 MB."})

            try:
                source = Image.open(BytesIO(raw))
                source = ImageOps.exif_transpose(source)
                source.load()
            except Exception:
                return json_response(self, 400, {"ok": False, "error": "The uploaded file is not a valid supported image."})

            ow, oh = source.size
            if ow < 1 or oh < 1:
                return json_response(self, 400, {"ok": False, "error": "Invalid image dimensions."})

            selected = choose_ratio(ow, oh)
            target = selected[0] / selected[1]

            processed = crop_to_ratio(source, target)
            processed = to_rgb(processed)
            processed = resize_short_side(processed)
            final_image, output = make_at_least_one_mb(processed)

            if not final_valid(final_image.size[0], final_image.size[1], output, selected):
                return json_response(self, 500, {"ok": False, "error": "Final image validation failed."})

            stem = os.path.splitext(os.path.basename(original_name))[0]
            stem = "".join(c for c in stem if c.isalnum() or c in "-_")[:80] or "image"

            return json_response(self, 200, {
                "ok": True,
                "filename": f"{stem}_LABXNOVA.jpg",
                "image": base64.b64encode(output).decode("ascii"),
                "original": {"width": ow, "height": oh, "bytes": len(raw)},
                "output": {
                    "width": final_image.size[0],
                    "height": final_image.size[1],
                    "bytes": len(output),
                    "megabytes": round(len(output) / (1024 * 1024), 2),
                    "ratio": f"{selected[0]}:{selected[1]}",
                    "shorter_side": min(final_image.size)
                }
            })
        except json.JSONDecodeError:
            return json_response(self, 400, {"ok": False, "error": "Invalid request data."})
        except Exception as error:
            return json_response(self, 500, {"ok": False, "error": f"Image processing failed: {error}"})
