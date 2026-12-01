"""
Web Search Service untuk STARKA AI Event & Wisata Bot.

Pencarian real-time via DDGS (DuckDuckGo) mencakup:
- Web umum (situs tiket, berita event, blog wisata)
- Sosial media (Instagram, TikTok, Twitter/X, YouTube)

Strategi kueri dipisah per channel agar hasil lebih akurat dan tidak
terdistorsi oleh halaman tidak relevan (seperti definisi KBBI).
"""

import logging
import os
import re
from typing import Optional

logger = logging.getLogger("starka.search")

SEARCH_MAX_RESULTS = int(os.getenv("SEARCH_MAX_RESULTS", "5"))
SEARCH_TIMEOUT = int(os.getenv("SEARCH_TIMEOUT", "12"))

# ----------------------------------------------------------------
# Guardrail — pola on-topic & off-topic
# ----------------------------------------------------------------

_ON_TOPIC = re.compile(
    r"\b("
    r"event|konser|festival|pertunjukan|show|gigs|live|penampilan|pagelaran|"
    r"wisata|tour|destinasi|liburan|traveling|travel|trip|jalan.jalan|piknik|"
    r"tiket|harga tiket|beli tiket|pesan tiket|booking|reservasi|"
    r"promo|diskon|cashback|voucher|paket|penawaran|deal|"
    r"hotel|penginapan|villa|resort|hostel|airbnb|glamping|"
    r"jadwal|agenda|tanggal|kapan|dimana|lokasi|venue|"
    r"musik|band|artist|artis|penyanyi|dj|rapper|musisi|"
    r"rekomendasi|saran|bagus|terbaik|murah|populer|terkenal|wajib"
    r")\b",
    re.IGNORECASE,
)

_OFF_TOPIC = re.compile(
    r"\b("
    r"python|javascript|typescript|html|css|sql|php|java|laravel|flask|django|"
    r"coding|pemrograman|programmer|debug|debugging|bug|script|function|fungsi|"
    r"database|api|endpoint|github|git|docker|kubernetes|"
    r"matematika|fisika|kimia|biologi|rumus|integral|kalkulus|geometri|"
    r"machine learning|deep learning|neural network|skripsi|jurnal|metodologi|"
    r"curhat|galau|patah hati|relationship|pacaran|cinta|pernikahan|cerai|"
    r"politik|hukum|undang.undang|presiden|pemilu|pilkada|korupsi|"
    r"resep|masakan|diet|nutrisi|kalori|"
    r"saham|investasi|kripto|bitcoin|forex|trading"
    r")\b",
    re.IGNORECASE,
)


def classify_query(user_text: str) -> str:
    """
    Klasifikasikan pertanyaan pengguna.

    Returns: "on_topic" | "off_topic" | "greeting" | "ambiguous"
    """
    text = user_text.strip()

    # Sapaan pendek
    if len(text) < 25:
        greetings = {
            "halo", "hi", "hai", "hey", "hei", "hy", "hello",
            "terima kasih", "makasih", "thanks", "ok", "oke", "okay",
            "selamat pagi", "selamat siang", "selamat malam", "selamat sore",
        }
        if any(text.lower().startswith(g) or text.lower() == g for g in greetings):
            return "greeting"

    on_hits = len(_ON_TOPIC.findall(text))
    off_hits = len(_OFF_TOPIC.findall(text))

    if off_hits > 0 and on_hits == 0:
        return "off_topic"
    if on_hits > 0:
        return "on_topic"
    # Tidak ada sinyal jelas — beri keuntungan pada pengguna
    return "ambiguous"


# ----------------------------------------------------------------
# Query Transformation
# ----------------------------------------------------------------

# Kata-kata yang membuat DuckDuckGo salah interpretasi jika berdiri sendiri
_AMBIGUOUS_WORDS = re.compile(
    r"^(rekomendasi|info|cari|coba|kasih tahu|beritahu|mau tanya|"
    r"apa saja|ada apa|gimana|bagaimana)\b",
    re.IGNORECASE,
)


def _build_web_query(user_query: str) -> str:
    """
    Buat kueri web yang tajam dan spesifik untuk konteks event/wisata.

    Strategi:
    - Jika kueri sudah mengandung nama kota/tempat spesifik → tambah scope waktu saja
    - Jika kueri generik (tidak ada kota/tempat) → tambah "Indonesia" sebagai scope
    - Selalu tambah tahun agar hasil tidak kedaluwarsa
    - Hindari kueri yang bisa jatuh ke halaman kamus/definisi
    """
    q = user_query.strip()
    q_lower = q.lower()

    # Daftar kota/wilayah Indonesia yang sering disebut
    kota_list = [
        "jakarta", "bandung", "surabaya", "bali", "yogyakarta", "jogja",
        "malang", "semarang", "medan", "makassar", "lombok", "labuan bajo",
        "raja ampat", "manado", "palembang", "pekanbaru", "pontianak",
        "balikpapan", "solo", "kediri", "madiun", "blitar", "jember",
        "banyuwangi", "bogor", "depok", "tangerang", "bekasi", "batam",
        "aceh", "padang", "jambi", "bengkulu", "lampung", "kupang",
        "jayapura", "sorong", "jawa timur", "jawa barat", "jawa tengah",
        "sumatera", "kalimantan", "sulawesi", "nusa tenggara", "papua",
    ]
    has_location = any(k in q_lower for k in kota_list)

    # Scope waktu
    time_words = ["2024", "2025", "2026", "bulan ini", "minggu ini", "terbaru", "upcoming"]
    has_time = any(w in q_lower for w in time_words)

    additions = []
    if not has_time:
        additions.append("2026")
    if not has_location:
        additions.append("Indonesia")

    # Tambahkan kata kunci konteks agar tidak jatuh ke halaman kamus
    # Hanya jika kueri terasa terlalu pendek/generik (< 4 kata)
    word_count = len(q.split())
    if word_count <= 3:
        # Tambahkan "tempat" atau "jadwal" untuk membantu disambiguasi
        if any(w in q_lower for w in ["wisata", "destinasi", "tempat"]):
            additions.append("terbaik")
        elif any(w in q_lower for w in ["konser", "festival", "event", "pertunjukan"]):
            additions.append("jadwal tiket")

    return f"{q} {' '.join(additions)}".strip()


def _build_social_query(user_query: str) -> str:
    """
    Buat kueri khusus untuk menelusuri konten sosial media
    (Instagram, TikTok, Twitter/X, YouTube).
    """
    q = user_query.strip()
    q_lower = q.lower()

    # Tambahkan hashtag dan platform ke kueri
    social_suffix = "site:instagram.com OR site:tiktok.com OR site:twitter.com OR site:youtube.com"

    # Tambah tahun jika belum ada
    if not any(y in q_lower for y in ["2024", "2025", "2026"]):
        q = f"{q} 2026"

    return f"{q} {social_suffix}"


# ----------------------------------------------------------------
# Pencarian inti
# ----------------------------------------------------------------

def _run_ddgs_search(query: str, max_results: int, region: str = "id-id", timelimit: Optional[str] = "m") -> list[dict]:
    """Jalankan pencarian DDGS dan kembalikan hasil bersih.

    timelimit: "d"=hari ini, "w"=minggu ini, "m"=bulan ini, "y"=tahun ini, None=semua waktu
    """
    try:
        from ddgs import DDGS
    except ImportError:
        logger.error("Library 'ddgs' belum terpasang. Jalankan: pip install ddgs")
        return []

    # Domain tidak relevan yang sering muncul untuk kueri umum
    skip_domains = [
        "kbbi.web.id", "kbbi.co.id", "kamuskbbi.id", "kamuslengkap.id",
    ]

    # Backend yang terbukti bekerja; ddgs akan fallback ke "auto" jika gagal
    PREFERRED_BACKENDS = ["yahoo", "auto"]

    results = []
    for backend in PREFERRED_BACKENDS:
        try:
            ddgs = DDGS(timeout=SEARCH_TIMEOUT)
            raw = ddgs.text(
                query,
                region=region,
                safesearch="moderate",
                max_results=max_results,
                backend=backend,
                timelimit=timelimit,
            )
            for r in (raw or []):
                title   = (r.get("title") or "").strip()
                url     = (r.get("href") or r.get("url") or "").strip()
                snippet = (r.get("body") or "").strip()

                if not url:
                    continue
                if any(d in url for d in skip_domains):
                    continue
                if len(snippet) > 450:
                    snippet = snippet[:447] + "..."

                results.append({"title": title, "url": url, "snippet": snippet})

            if results:
                logger.info("Backend '%s' berhasil: %d hasil", backend, len(results))
                break  # berhasil, tidak perlu coba backend lain

        except Exception as exc:
            logger.warning("DDGS backend '%s' gagal [query=%r]: %s", backend, query[:50], exc)
            continue

    return results


def _deduplicate(results: list[dict]) -> list[dict]:
    """Hapus hasil dengan URL duplikat."""
    seen = set()
    out = []
    for r in results:
        url = r.get("url", "")
        if url and url not in seen:
            seen.add(url)
            out.append(r)
    return out


# ----------------------------------------------------------------
# Public API
# ----------------------------------------------------------------

def search_web(user_query: str, max_results: int = SEARCH_MAX_RESULTS, timelimit: Optional[str] = "m") -> list[dict]:
    """
    Cari informasi event/wisata dari dua channel sekaligus:
    1. Web umum  — situs tiket, berita, blog perjalanan
    2. Sosial media — Instagram, TikTok, Twitter/X, YouTube

    timelimit: "d"=hari ini, "w"=minggu ini, "m"=bulan ini (default), "y"=tahun ini, None=semua

    Returns list of dict: [{"title", "url", "snippet", "channel"}, ...]
    """
    web_query    = _build_web_query(user_query)
    social_query = _build_social_query(user_query)

    logger.info("Search WEB   : %r", web_query)
    logger.info("Search SOSMED: %r", social_query)

    # Alokasikan jatah hasil: 60% web, 40% sosmed
    web_n    = max(2, int(max_results * 0.6))
    social_n = max(2, max_results - web_n)

    web_results    = _run_ddgs_search(web_query, web_n, timelimit=timelimit)
    social_results = _run_ddgs_search(social_query, social_n, timelimit=timelimit)

    # Tandai channel
    for r in web_results:
        r["channel"] = "web"
    for r in social_results:
        r["channel"] = "sosmed"

    combined = _deduplicate(web_results + social_results)

    logger.info(
        "Hasil: %d web + %d sosmed = %d total",
        len(web_results), len(social_results), len(combined),
    )
    return combined


# ----------------------------------------------------------------
# Ekstraksi query dari hasil pembacaan gambar
# ----------------------------------------------------------------

# Kata kunci yang menandakan gambar relevan event/wisata
_IMAGE_ON_TOPIC = re.compile(
    r"\b("
    r"konser|concert|festival|event|pertunjukan|show|gigs|live|penampilan|"
    r"wisata|tour|destinasi|liburan|travel|trip|"
    r"tiket|ticket|harga|price|venue|lokasi|location|"
    r"hotel|resort|villa|penginapan|"
    r"musik|music|band|artist|artis|penyanyi|singer|dj|"
    r"poster|jadwal|schedule|agenda|tanggal|date"
    r")\b",
    re.IGNORECASE,
)

# Pola tanggal dalam poster
_DATE_PATTERNS = [
    re.compile(
        r"\d{1,2}\s+(?:januari|februari|maret|april|mei|juni|juli|agustus|"
        r"september|oktober|november|desember|jan|feb|mar|apr|jun|jul|agu|"
        r"sep|okt|nov|des)\s+\d{4}",
        re.IGNORECASE,
    ),
    re.compile(r"\d{1,2}[/-]\d{1,2}[/-]\d{4}"),
]


def is_image_on_topic(vision_text: str) -> bool:
    """Kembalikan True jika hasil pembacaan gambar relevan dengan topik event/wisata."""
    return bool(_IMAGE_ON_TOPIC.search(vision_text))


def build_image_search_query(vision_text: str, caption: str = "") -> str:
    """
    Buat kueri pencarian web dari hasil pembacaan gambar oleh vision model.

    Strategi:
    - Caption pengguna diprioritaskan (paling tahu konteks)
    - Ambil 2 baris pertama hasil vision (biasanya nama event/artis)
    - Cari tanggal yang disebutkan di gambar
    - Tambahkan "tiket info" agar hasil mengarah ke pembelian/jadwal
    """
    lines = [ln.strip() for ln in vision_text.strip().splitlines() if ln.strip()]
    query_parts: list[str] = []

    if caption:
        query_parts.append(caption)

    for line in lines[:2]:
        if len(line) > 5 and line not in query_parts:
            query_parts.append(line)

    for pat in _DATE_PATTERNS:
        m = pat.search(vision_text)
        if m and m.group() not in " ".join(query_parts):
            query_parts.append(m.group())
            break

    if not query_parts:
        return ""

    base = " ".join(query_parts[:3])
    if len(base) > 120:
        base = base[:120]
    return f"{base} tiket info"


# ----------------------------------------------------------------
# Format untuk Prompt LLM
# ----------------------------------------------------------------

_SOSMED_ICONS = {
    "instagram.com": "📸 Instagram",
    "tiktok.com":    "🎵 TikTok",
    "twitter.com":   "🐦 Twitter/X",
    "x.com":         "🐦 Twitter/X",
    "youtube.com":   "▶️ YouTube",
    "youtu.be":      "▶️ YouTube",
}


def _label_source(url: str, channel: str) -> str:
    """Beri label platform pada URL sosial media."""
    for domain, label in _SOSMED_ICONS.items():
        if domain in url:
            return label
    return "🌐 Web" if channel == "web" else "📱 Sosial Media"


def format_search_context(results: list[dict]) -> str:
    """
    Ubah hasil pencarian menjadi blok konteks siap injeksi ke system prompt.

    Format:
        [Sumber N — 🌐 Web / 📸 Instagram / ...]
        Judul  : ...
        URL    : ...
        Info   : ...
    """
    if not results:
        return ""

    lines = ["=== HASIL PENCARIAN REAL-TIME ===\n"]
    for i, r in enumerate(results, start=1):
        channel = r.get("channel", "web")
        label   = _label_source(r.get("url", ""), channel)
        lines.append(f"[Sumber {i} — {label}]")
        if r.get("title"):
            lines.append(f"Judul : {r['title']}")
        lines.append(f"URL   : {r['url']}")
        if r.get("snippet"):
            lines.append(f"Info  : {r['snippet']}")
        lines.append("")

    lines.append("=== AKHIR HASIL PENCARIAN ===")
    return "\n".join(lines)
