"""
Image service untuk STARKA AI.
Mengkonversi file gambar ke data URL base64 dan membangun pesan vision
yang kompatibel dengan OpenAI chat completions API.
"""

import base64
import mimetypes
from pathlib import Path

# Tipe gambar yang didukung dan ukuran maksimum
ALLOWED_MIME = {"image/jpeg", "image/png", "image/gif", "image/webp"}
MAX_IMAGE_BYTES = 10 * 1024 * 1024  # 10 MB


def file_to_data_url(file_path: str) -> str:
    """
    Baca file gambar dari disk dan kembalikan sebagai data URL base64.
    Format: data:<mime_type>;base64,<data>

    Raises:
        ValueError: jika tipe file tidak didukung atau ukuran melebihi batas.
        FileNotFoundError: jika file tidak ditemukan.
    """
    path = Path(file_path)

    if not path.exists():
        raise FileNotFoundError(f"File tidak ditemukan: {file_path}")

    # Deteksi MIME type dari ekstensi
    mime_type, _ = mimetypes.guess_type(str(path))
    if not mime_type:
        # Fallback: coba deteksi dari magic bytes
        with open(path, "rb") as f:
            header = f.read(12)
        if header[:3] == b"\xff\xd8\xff":
            mime_type = "image/jpeg"
        elif header[:8] == b"\x89PNG\r\n\x1a\n":
            mime_type = "image/png"
        elif header[:6] in (b"GIF87a", b"GIF89a"):
            mime_type = "image/gif"
        elif header[:4] == b"RIFF" and header[8:12] == b"WEBP":
            mime_type = "image/webp"
        else:
            mime_type = "image/jpeg"  # default fallback

    if mime_type not in ALLOWED_MIME:
        raise ValueError(
            f"Tipe gambar '{mime_type}' tidak didukung. "
            f"Gunakan: JPEG, PNG, GIF, atau WebP."
        )

    file_size = path.stat().st_size
    if file_size > MAX_IMAGE_BYTES:
        raise ValueError(
            f"Ukuran gambar ({file_size / 1024 / 1024:.1f} MB) "
            f"melebihi batas {MAX_IMAGE_BYTES // 1024 // 1024} MB."
        )

    with open(path, "rb") as f:
        encoded = base64.b64encode(f.read()).decode("utf-8")

    return f"data:{mime_type};base64,{encoded}"


def build_vision_message(data_url: str, caption: str = "") -> dict:
    """
    Bangun satu pesan user berisi gambar (dan opsional teks caption)
    dalam format OpenAI vision API.

    Format:
        {
            "role": "user",
            "content": [
                {"type": "image_url", "image_url": {"url": "<data_url>"}},
                {"type": "text", "text": "<prompt>"}   # jika ada caption
            ]
        }
    """
    content: list[dict] = [
        {
            "type": "image_url",
            "image_url": {"url": data_url},
        }
    ]

    # Teks prompt — gunakan caption user atau prompt default
    prompt = caption.strip() if caption.strip() else (
        "Tolong analisis gambar ini secara lengkap. "
        "Deskripsikan apa yang terlihat, baca teks yang ada (jika ada), "
        "dan jelaskan konteks atau informasi penting di dalamnya."
    )
    content.append({"type": "text", "text": prompt})

    return {"role": "user", "content": content}
