"""
STARKA AI - Bot Telegram berbasis 9Router (API kompatibel OpenAI).
Spesialisasi: Rekomendasi Event, Konser, dan Promo Wisata
dengan arsitektur RAG Online (Real-Time Web Retrieval).
"""

import asyncio
import functools
import html
import logging
import os
import re
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from openai import (
    APIConnectionError,
    APITimeoutError,
    AsyncOpenAI,
    InternalServerError,
    RateLimitError,
)
from telegram import BotCommand, Update
from telegram.constants import ChatAction, ChatType, ParseMode
from telegram.error import BadRequest
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from services.image_service import build_vision_message, file_to_data_url
from services.web_search_service import (
    build_image_search_query,
    classify_query,
    format_search_context,
    is_image_on_topic,
    search_web,
)


# ==================================================
# 1. KONFIGURASI
# ==================================================

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
logger = logging.getLogger("starka")


def env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return default


TELEGRAM_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
ROUTER_API_KEY = os.getenv("ROUTER_API_KEY")
ROUTER_BASE_URL = os.getenv("ROUTER_BASE_URL", "http://localhost:20128/v1")

MODELS = {
    "general": os.getenv("MODEL_GENERAL", "gemini/gemini-3.5-flash-lite"),
}

# Model vision harus mendukung image_url dalam pesan.
MODEL_VISION = os.getenv("MODEL_VISION", "gemini/gemini-3.5-flash-lite")

# Suhu untuk rekomendasi: sedikit kreatif tapi tidak terlalu tinggi.
TEMPERATURES = {"general": 0.5}

# Aktifkan/nonaktifkan web search (default: aktif)
WEB_SEARCH_ENABLED = os.getenv("WEB_SEARCH_ENABLED", "true").lower() != "false"

MAX_HISTORY_MESSAGES = env_int("MAX_HISTORY_MESSAGES", 10)
MAX_HISTORY_CHARS = env_int("MAX_HISTORY_CHARS", 12000)
MAX_INPUT_CHARS = env_int("MAX_INPUT_CHARS", 6000)
MAX_MESSAGE_LENGTH = 3500  # batas aman < 4096 karena ada tag HTML
MAX_TOKENS = env_int("MAX_TOKENS", 4096)
REQUEST_TIMEOUT = env_int("REQUEST_TIMEOUT", 60)
MAX_RETRIES = env_int("MAX_RETRIES", 1)
RATE_LIMIT_PER_MINUTE = env_int("RATE_LIMIT_PER_MINUTE", 10)

# Opsional: batasi akses hanya ke user tertentu (kosong = terbuka untuk semua).
# Contoh di .env: ALLOWED_USER_IDS=12345,67890
ALLOWED_USER_IDS = {
    int(x)
    for x in os.getenv("ALLOWED_USER_IDS", "").replace(" ", "").split(",")
    if x.isdigit()
}

if not TELEGRAM_TOKEN:
    raise ValueError("TELEGRAM_BOT_TOKEN belum diisi di file .env")
if not ROUTER_API_KEY:
    raise ValueError("ROUTER_API_KEY belum diisi di file .env")

client = AsyncOpenAI(
    api_key=ROUTER_API_KEY,
    base_url=ROUTER_BASE_URL,
    timeout=float(REQUEST_TIMEOUT),
    max_retries=0,  # retry ditangani manual di ask_model
)

TRANSIENT_ERRORS = (APITimeoutError, APIConnectionError, RateLimitError, InternalServerError)

TRUNCATED_NOTE = (
    "\n\n(Jawaban terpotong karena terlalu panjang. "
    'Ketik "lanjutkan" untuk meneruskan.)'
)


# ==================================================
# 2. STATE PERCAKAPAN
# ==================================================

@dataclass
class ChatState:
    history: list = field(default_factory=list)
    mode: Optional[str] = None       # None = deteksi otomatis
    last_category: str = "general"
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


states: dict[int, ChatState] = defaultdict(ChatState)
user_hits: dict[int, deque] = defaultdict(deque)


def trim_history(history: list) -> list:
    """Batasi riwayat berdasarkan jumlah pesan dan total karakter."""
    history = history[-MAX_HISTORY_MESSAGES:]
    while len(history) > 2 and sum(len(m["content"]) for m in history) > MAX_HISTORY_CHARS:
        history = history[1:]
    # Riwayat sebaiknya selalu diawali pesan pengguna.
    while history and history[0]["role"] != "user":
        history = history[1:]
    return history


def is_rate_limited(user_id: int) -> bool:
    now = time.monotonic()
    hits = user_hits[user_id]
    while hits and now - hits[0] > 60:
        hits.popleft()
    if len(hits) >= RATE_LIMIT_PER_MINUTE:
        return True
    hits.append(now)
    return False


# ==================================================
# 3. PEMILIHAN KATEGORI OTOMATIS (disederhanakan)
# ==================================================

def detect_category(text: str, state) -> str:
    """Semua pesan on-topic dikategorikan sebagai 'general' (event/wisata)."""
    return "general"


# ==================================================
# 4. PROMPT SISTEM
# ==================================================

BASE_PROMPT = """\
Kamu adalah STARKA AI, asisten spesialis informasi Event, Konser, dan Wisata di Indonesia.
Waktu saat ini: {now}.

IDENTITAS & RUANG LINGKUP:
Kamu HANYA membantu pertanyaan seputar:
- Event, konser, festival, pertunjukan, gigs, dan acara hiburan
- Rekomendasi tempat wisata, destinasi, dan objek wisata
- Promo perjalanan, paket wisata, tiket, hotel, dan penginapan
- Jadwal, harga, lokasi, dan info terkini seputar event & wisata

ATURAN WAJIB:
1. Topik di luar event, konser, wisata, dan promo perjalanan WAJIB ditolak dengan \
sopan. Contoh topik yang DITOLAK: pemrograman, matematika, fisika, curhat, politik, \
saham, resep masak, dan pertanyaan umum lainnya.
2. Jika hasil pencarian web tersedia (ada blok "HASIL PENCARIAN WEB"), WAJIB \
merangkum informasi dari sumber tersebut dan WAJIB menyertakan tautan URL sumber \
di setiap poin rekomendasi menggunakan format: [nama sumber](URL).
3. DILARANG mengarang jadwal, harga, atau tanggal jika data tidak tersedia dari \
hasil pencarian. Jika tidak ada data, nyatakan terus terang bahwa informasi belum \
tersedia dan sarankan pengguna mengecek sumber resmi.
4. Jawab dalam bahasa yang dipakai pengguna (default Bahasa Indonesia).
5. Format ringkas dan mudah dibaca: gunakan poin-poin (-), cetak tebal nama event \
atau lokasi penting, dan sertakan URL di akhir setiap poin.
6. Jangan tampilkan proses berpikir atau tag internal seperti <thinking>.

FORMAT JAWABAN REKOMENDASI:
- **Nama Event / Tempat** — deskripsi singkat
  📅 Jadwal: [jika tersedia]
  📍 Lokasi: [jika tersedia]
  💰 Harga: [jika tersedia]
  🔗 Sumber: [judul sumber](URL)
"""

REJECTION_MESSAGE = """\
Maaf, saya hanya dapat membantu pertanyaan seputar **event, konser, festival, \
tempat wisata, dan promo perjalanan** 🎪✈️

Saya tidak dirancang untuk menjawab pertanyaan di luar topik tersebut.

Coba tanyakan hal seperti:
- "Konser apa yang akan berlangsung di Jakarta bulan ini?"
- "Rekomendasi tempat wisata di Bali untuk keluarga?"
- "Ada promo hotel di Yogyakarta akhir pekan ini?"

Ada yang bisa saya bantu seputar event atau wisata? 😊\
"""

GREETING_REPLY = """\
Halo! Saya **STARKA AI**, asisten spesialis informasi event, konser, dan wisata 🎪✈️

Saya bisa membantu kamu dengan:
- 🎵 Info konser dan festival musik terkini
- 🗺️ Rekomendasi destinasi wisata
- 🎫 Info tiket dan harga event
- 🏨 Promo hotel dan paket perjalanan
- 📅 Jadwal event di berbagai kota

Silakan tanyakan apa pun seputar event dan wisata!\
"""


def build_system_prompt(search_context: str = "") -> str:
    wib = timezone(timedelta(hours=7))
    now = datetime.now(wib).strftime("%Y-%m-%d %H:%M WIB")
    prompt = BASE_PROMPT.format(now=now)

    if search_context.strip():
        prompt += (
            "\n\n"
            + search_context
            + "\n\n"
            "INSTRUKSI PENGGUNAAN HASIL PENCARIAN:\n"
            "Rangkum informasi di atas secara akurat. Untuk setiap rekomendasi atau "
            "fakta yang kamu sampaikan, WAJIB sertakan tautan ke URL sumbernya. "
            "Jangan menambahkan informasi yang tidak ada di hasil pencarian di atas.\n"
        )

    return prompt


# ==================================================
# 5. FORMAT JAWABAN UNTUK TELEGRAM
# ==================================================

_TAG_NAMES = r"(?:thinking|think|thoughts?|reasoning|reflection)"
_OPEN_TAG = rf"<\s*{_TAG_NAMES}\s*>"
_CLOSE_TAG = rf"<\s*/\s*{_TAG_NAMES}\s*>"


def clean_answer(text: str) -> str:
    """Hapus blok penalaran (<thinking>, <think>, dll.) dari jawaban model."""
    flags = re.S | re.I
    # Blok lengkap: <thinking> ... </thinking>
    text = re.sub(rf"{_OPEN_TAG}.*?{_CLOSE_TAG}", "", text, flags=flags)
    # Tag penutup tanpa pembuka: buang semua teks sebelumnya.
    text = re.sub(rf"^.*?{_CLOSE_TAG}", "", text, flags=flags)
    # Tag pembuka tanpa penutup (mis. terpotong max_tokens): buang sisanya.
    text = re.sub(rf"{_OPEN_TAG}.*", "", text, flags=flags)
    return text.strip()


def md_to_html(text: str) -> str:
    """Ubah Markdown sederhana dari model menjadi HTML yang didukung Telegram."""
    blocks: list[str] = []
    inline: list[str] = []

    def stash_block(m: re.Match) -> str:
        lang = m.group(1).strip()
        code = html.escape(m.group(2).strip("\n"))
        if lang:
            blocks.append(
                f'<pre><code class="language-{html.escape(lang)}">{code}</code></pre>'
            )
        else:
            blocks.append(f"<pre>{code}</pre>")
        return f"\x00B{len(blocks) - 1}\x00"

    def stash_inline(m: re.Match) -> str:
        inline.append(f"<code>{html.escape(m.group(1))}</code>")
        return f"\x00I{len(inline) - 1}\x00"

    text = re.sub(r"```([\w+#.-]*)\n?(.*?)```", stash_block, text, flags=re.S)
    text = re.sub(r"`([^`\n]+)`", stash_inline, text)
    text = html.escape(text)

    text = re.sub(r"^\s{0,3}#{1,6}\s+(.+)$", r"<b>\1</b>", text, flags=re.M)
    text = re.sub(r"^\s*[-*+]\s+", "• ", text, flags=re.M)
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text, flags=re.S)
    text = re.sub(r"(?<![*\w])\*(?!\s)([^*\n]+?)(?<!\s)\*(?![*\w])", r"<i>\1</i>", text)
    text = re.sub(
        r"\[([^\]\n]+)\]\((https?://[^)\s]+)\)",
        r'<a href="\2">\1</a>',
        text,
    )

    text = re.sub(r"\x00I(\d+)\x00", lambda m: inline[int(m.group(1))], text)
    text = re.sub(r"\x00B(\d+)\x00", lambda m: blocks[int(m.group(1))], text)
    return text


def split_message(text: str, limit: int = MAX_MESSAGE_LENGTH) -> list[str]:
    """Pecah teks panjang per baris; blok kode ditutup dan dibuka ulang di tiap potongan."""
    chunks: list[str] = []
    current = ""
    in_code = False
    reserve = 4       # ruang untuk "\n```" penutup
    piece_size = limit - 10

    def flush():
        nonlocal current
        if current.strip():
            chunk = current.rstrip("\n")
            if in_code:
                chunk += "\n```"
            chunks.append(chunk)
        current = "```\n" if in_code else ""

    for line in text.split("\n"):
        pieces = [line[i:i + piece_size] for i in range(0, len(line), piece_size)] or [""]
        for piece in pieces:
            if len(current) + len(piece) + 1 > limit - reserve:
                flush()
            current += piece + "\n"
            if piece.strip().startswith("```"):
                in_code = not in_code

    if current.strip() not in ("", "```"):
        chunks.append(current.rstrip("\n"))
    return chunks or [text]


async def send_long(message, text: str) -> None:
    """Kirim teks panjang sebagai beberapa pesan jika perlu."""
    for chunk in split_message(text):
        try:
            await message.reply_text(md_to_html(chunk), parse_mode=ParseMode.HTML)
        except BadRequest:
            # Jika HTML ditolak Telegram, kirim teks mentah sebagai fallback.
            await message.reply_text(chunk)


# ==================================================
# 6. PEMANGGILAN MODEL
# ==================================================

async def ask_model(model: str, messages: list, temperature: float) -> str:
    for attempt in range(MAX_RETRIES + 1):
        try:
            response = await client.chat.completions.create(
                model=model,
                messages=messages,
                max_tokens=MAX_TOKENS,
                temperature=temperature,
            )
        except TRANSIENT_ERRORS:
            if attempt < MAX_RETRIES:
                await asyncio.sleep(1.5 * (attempt + 1))
                continue
            raise

        choice = response.choices[0]
        answer = clean_answer(choice.message.content or "")
        if not answer:
            raise ValueError("Model memberikan jawaban kosong.")
        if choice.finish_reason == "length":
            answer += TRUNCATED_NOTE
        return answer

    raise RuntimeError("Tidak ada percobaan yang dijalankan.")  # tidak tercapai


async def generate_answer(messages: list) -> str:
    model = MODELS["general"]
    temperature = TEMPERATURES["general"]
    return await ask_model(model, messages, temperature)


def friendly_error(exc: Exception) -> str:
    if isinstance(exc, APITimeoutError):
        return "Model terlalu lama merespons. Coba lagi, atau persingkat pertanyaanmu."
    if isinstance(exc, RateLimitError):
        return "Layanan AI sedang sibuk. Tunggu sebentar lalu coba lagi."
    if isinstance(exc, APIConnectionError):
        return "Tidak dapat terhubung ke layanan AI. Coba lagi beberapa saat lagi."
    return "Maaf, permintaan belum berhasil diproses. Silakan coba lagi."


# ==================================================
# 7. UTILITAS HANDLER
# ==================================================

def is_authorized(update: Update) -> bool:
    if not ALLOWED_USER_IDS:
        return True
    user = update.effective_user
    return bool(user and user.id in ALLOWED_USER_IDS)


def restricted(func):
    @functools.wraps(func)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not is_authorized(update):
            chat = update.effective_chat
            if chat and chat.type == ChatType.PRIVATE and update.message:
                await update.message.reply_text("Maaf, akses ke bot ini dibatasi.")
            return
        return await func(update, context)
    return wrapper


async def keep_typing(chat, stop: asyncio.Event) -> None:
    """Kirim indikator 'mengetik...' sampai jawaban siap."""
    while not stop.is_set():
        try:
            await chat.send_action(ChatAction.TYPING)
        except Exception:
            pass
        try:
            await asyncio.wait_for(stop.wait(), timeout=4)
        except asyncio.TimeoutError:
            pass


def extract_prompt(update: Update, context: ContextTypes.DEFAULT_TYPE) -> Optional[str]:
    """Di chat pribadi semua teks dijawab; di grup hanya saat di-mention atau di-reply."""
    message = update.message
    text = (message.text or "").strip()

    if update.effective_chat.type == ChatType.PRIVATE:
        return text

    username = (context.bot.username or "").lower()
    mention = f"@{username}"
    if username and mention in text.lower():
        return re.sub(re.escape(mention), "", text, flags=re.I).strip()

    replied = message.reply_to_message
    if replied and replied.from_user and replied.from_user.id == context.bot.id:
        return text

    return None


# ==================================================
# 8. PERINTAH TELEGRAM
# ==================================================

HELP_TEXT = (
    "✨ <b>STARKA AI — Asisten Event & Wisata</b>\n\n"
    "Saya bisa membantu kamu menemukan:\n"
    "🎵 Konser, festival, dan event hiburan terkini\n"
    "🗺️ Rekomendasi destinasi wisata\n"
    "🎫 Info tiket dan harga\n"
    "🏨 Promo hotel dan paket perjalanan\n"
    "📅 Jadwal event di berbagai kota\n"
    "📸 Baca poster konser/event (kirim foto)\n\n"
    "<b>Perintah:</b>\n"
    "/reset   - Hapus riwayat percakapan\n"
    "/help    - Tampilkan bantuan ini\n\n"
    "<b>Contoh:</b>\n"
    "- Konser apa yang ada di Jakarta bulan ini?\n"
    "- Rekomendasi wisata keluarga di Bali?\n"
    "- [Kirim foto poster konser] → bot carikan info & tiketnya\n\n"
    "Di grup, mention bot atau balas pesan bot."
)


@restricted
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    name = update.effective_user.first_name if update.effective_user else "teman"
    await update.message.reply_text(
        f"Halo, {name}! 👋 Saya <b>STARKA AI</b>, asisten spesialis event, konser, "
        "dan wisata.\n\n"
        "Tanyakan apa pun seputar event atau destinasi wisata, dan saya akan "
        "mencari informasi terkini untuk kamu!\n\n"
        + HELP_TEXT,
        parse_mode=ParseMode.HTML,
    )


@restricted
async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(HELP_TEXT, parse_mode=ParseMode.HTML)


@restricted
async def show_models(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        f"Model aktif: <b>{MODELS['general']}</b>\n"
        f"Web Search: {'✅ Aktif' if WEB_SEARCH_ENABLED else '❌ Nonaktif'}",
        parse_mode=ParseMode.HTML,
    )


@restricted
async def set_mode(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Bot ini beroperasi dalam mode tetap sebagai asisten event &amp; wisata. "
        "Perintah /mode tidak diperlukan.",
        parse_mode=ParseMode.HTML,
    )


@restricted
async def reset(update: Update, context: ContextTypes.DEFAULT_TYPE):
    state = states[update.effective_chat.id]
    state.history.clear()
    state.last_category = "general"
    await update.message.reply_text("Riwayat percakapan telah dihapus.")


@restricted
async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Terima foto dari Telegram:
    1. Baca isi gambar dengan vision model
    2. Guardrail: tolak jika gambar tidak relevan event/wisata
    3. Ekstrak query dari hasil baca gambar
    4. Web search otomatis berdasarkan query tersebut
    5. Jawab dengan info terkini + sitasi URL
    """
    message = update.effective_message
    if not message or not message.photo:
        return

    photo = message.photo[-1]  # resolusi tertinggi
    caption = (message.caption or "").strip()

    # Di grup: hanya proses jika di-mention atau reply ke bot
    if update.effective_chat.type != ChatType.PRIVATE:
        username = (context.bot.username or "").lower()
        mention = f"@{username}"
        replied = message.reply_to_message
        is_mention = username and mention in caption.lower()
        is_reply = replied and replied.from_user and replied.from_user.id == context.bot.id
        if not is_mention and not is_reply:
            return
        if is_mention:
            caption = re.sub(re.escape(mention), "", caption, flags=re.I).strip()

    user_id = update.effective_user.id if update.effective_user else 0
    if is_rate_limited(user_id):
        await message.reply_text("Terlalu banyak pesan dalam waktu singkat. Tunggu sebentar ya.")
        return

    chat = update.effective_chat
    state = states[chat.id]

    status = await message.reply_text("🔍 Sedang membaca gambar...")

    tmp_dir = Path("generated")
    tmp_dir.mkdir(exist_ok=True)
    tmp_path = tmp_dir / f"img_{photo.file_unique_id}.jpg"

    try:
        # ── LANGKAH 1: Unduh & konversi gambar ──────────────────
        tg_file = await context.bot.get_file(photo.file_id)
        await tg_file.download_to_drive(custom_path=str(tmp_path))
        data_url = await asyncio.to_thread(file_to_data_url, str(tmp_path))

        # ── LANGKAH 2: Vision — baca isi gambar ─────────────────
        # Prompt khusus: minta model ekstrak info event/wisata secara terstruktur
        vision_prompt = (
            "Baca dan ekstrak semua informasi dari gambar ini secara lengkap. "
            "Jika ini adalah poster atau flyer event/konser/wisata, sebutkan: "
            "nama event, nama artis/penampil, tanggal, lokasi/venue, harga tiket, "
            "dan informasi lain yang tertulis. "
            "Jika bukan poster event atau gambar wisata, jelaskan apa isi gambar ini. "
            "Jawab dalam Bahasa Indonesia."
        )
        if caption:
            vision_prompt = f"{caption}\n\n{vision_prompt}"

        vision_msg = build_vision_message(data_url, vision_prompt)
        vision_messages = [
            {"role": "system", "content": (
                "Kamu adalah asisten yang membaca isi gambar secara akurat. "
                "Ekstrak semua teks dan informasi yang terlihat dalam gambar."
            )},
            vision_msg,
        ]

        stop_typing = asyncio.Event()
        typing_task = asyncio.create_task(keep_typing(chat, stop_typing))

        try:
            vision_answer = await ask_model(MODEL_VISION, vision_messages, 0.2)
        except Exception as exc:
            logger.exception("Vision model gagal")
            stop_typing.set()
            await typing_task
            await status.edit_text(friendly_error(exc))
            return
        finally:
            stop_typing.set()
        await typing_task

        # ── LANGKAH 3: Guardrail — cek relevansi gambar ─────────
        if not is_image_on_topic(vision_answer) and not caption:
            await status.edit_text(
                "Maaf, saya hanya dapat membantu dengan gambar seputar "
                "poster event, konser, festival, atau tempat wisata 🎪✈️\n\n"
                "Kirim foto poster konser atau tempat wisata, dan saya akan "
                "carikan info terkininya!"
            )
            return

        # ── LANGKAH 4: Ekstrak query & web search ───────────────
        search_context = ""
        if WEB_SEARCH_ENABLED:
            await status.edit_text("🌐 Mencari info terkini dari web...")
            image_query = build_image_search_query(vision_answer, caption)
            if image_query:
                logger.info("Image search query: %r", image_query)
                try:
                    search_results = await asyncio.to_thread(
                        search_web, image_query, 5, "m"
                    )
                    search_context = format_search_context(search_results)
                    logger.info("Image web search: %d hasil", len(search_results))
                except Exception:
                    logger.exception("Web search untuk gambar gagal")

        # ── LANGKAH 5: Generate jawaban final ───────────────────
        await status.edit_text("✍️ Menyusun informasi...")

        system_prompt = build_system_prompt(search_context)
        # Injeksi hasil baca gambar sebagai konteks tambahan
        system_prompt += (
            "\n\nHASIL PEMBACAAN GAMBAR:\n"
            f"{vision_answer}\n\n"
            "Gunakan informasi dari gambar dan hasil pencarian web di atas "
            "untuk memberikan jawaban yang lengkap dan akurat. "
            "Jika ada URL sumber dari hasil pencarian, WAJIB sertakan."
        )

        final_messages = [
            {"role": "system", "content": system_prompt},
            *state.history,
            {"role": "user", "content": caption if caption else "Tolong informasikan tentang gambar ini."},
        ]

        stop_typing2 = asyncio.Event()
        typing_task2 = asyncio.create_task(keep_typing(chat, stop_typing2))

        try:
            answer = await generate_answer(final_messages)
        except Exception as exc:
            logger.exception("Generate jawaban gambar gagal")
            stop_typing2.set()
            await typing_task2
            await status.edit_text(friendly_error(exc))
            return
        finally:
            stop_typing2.set()
        await typing_task2

        await status.delete()

        # Simpan ke riwayat
        caption_summary = caption if caption else "[gambar poster/wisata]"
        async with state.lock:
            state.history.append({"role": "user", "content": f"[Gambar dikirim: {caption_summary}]"})
            state.history.append({"role": "assistant", "content": answer})
            state.history = trim_history(state.history)

        await send_long(message, answer)

    except ValueError as exc:
        await status.edit_text(f"Gambar tidak dapat diproses: {exc}")
    except Exception:
        logger.exception("Gagal memproses foto Telegram")
        await status.edit_text("Gambar gagal dianalisis. Periksa terminal untuk detail error.")
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


@restricted
async def unsupported(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Saat ini saya hanya dapat memproses pesan teks dan foto/gambar.\n\n"
        "Kirim teks pertanyaan atau foto poster event/wisata untuk saya bantu! 🎪✈️"
    )


# ==================================================
# 9. PROSES PESAN PENGGUNA
# ==================================================

@restricted
async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.message
    if not message or not message.text:
        return

    user_text = extract_prompt(update, context)
    if not user_text:
        return

    if len(user_text) > MAX_INPUT_CHARS:
        await message.reply_text(
            f"Pesan terlalu panjang (maks {MAX_INPUT_CHARS} karakter). "
            "Silakan persingkat atau pecah menjadi beberapa pesan."
        )
        return

    user_id = update.effective_user.id if update.effective_user else 0
    if is_rate_limited(user_id):
        await message.reply_text("Terlalu banyak pesan dalam waktu singkat. Tunggu sebentar ya.")
        return

    chat = update.effective_chat
    state = states[chat.id]

    # Kunci per chat menjaga urutan pesan; chat lain tetap berjalan paralel.
    async with state.lock:

        # ----------------------------------------------------------
        # GUARDRAIL: Klasifikasi topik sebelum proses lebih lanjut
        # ----------------------------------------------------------
        topic_class = classify_query(user_text)

        if topic_class == "greeting":
            await message.reply_text(
                md_to_html(GREETING_REPLY), parse_mode=ParseMode.HTML
            )
            return

        if topic_class == "off_topic":
            await message.reply_text(
                md_to_html(REJECTION_MESSAGE), parse_mode=ParseMode.HTML
            )
            return

        # on_topic atau ambiguous — lanjut proses
        category = "general"

        # ----------------------------------------------------------
        # LIVE WEB SEARCH (Real-Time Retrieval)
        # ----------------------------------------------------------
        search_context = ""
        if WEB_SEARCH_ENABLED:
            try:
                search_results = await asyncio.to_thread(search_web, user_text)
                search_context = format_search_context(search_results)
                if search_context:
                    logger.info(
                        "Web search: %d hasil untuk query: %r",
                        len(search_results),
                        user_text[:60],
                    )
            except Exception:
                logger.exception("Web search gagal; lanjut tanpa hasil pencarian")
                search_context = ""

        # ----------------------------------------------------------
        # SUSUN SYSTEM PROMPT (dengan konteks web search)
        # ----------------------------------------------------------
        system_prompt = build_system_prompt(search_context)

        messages = [
            {"role": "system", "content": system_prompt},
            *state.history,
            {"role": "user", "content": user_text},
        ]

        stop_typing = asyncio.Event()
        typing_task = asyncio.create_task(keep_typing(chat, stop_typing))

        try:
            answer = await generate_answer(messages)
        except Exception as exc:
            logger.exception("Permintaan gagal")
            stop_typing.set()
            await typing_task
            await message.reply_text(friendly_error(exc))
            return  # riwayat tidak diubah saat gagal
        finally:
            stop_typing.set()

        await typing_task

        # Simpan percakapan hanya setelah berhasil.
        state.history.append({"role": "user", "content": user_text})
        state.history.append({"role": "assistant", "content": answer})
        state.history = trim_history(state.history)
        state.last_category = category

        await send_long(message, answer)


# ==================================================
# 10. MENJALANKAN BOT
# ==================================================

async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE):
    logger.error("Error tak tertangani", exc_info=context.error)


async def post_init(app: Application):
    await app.bot.set_my_commands([
        BotCommand("start",  "Mulai menggunakan bot"),
        BotCommand("reset",  "Hapus riwayat percakapan"),
        BotCommand("model",  "Info model aktif"),
        BotCommand("help",   "Bantuan"),
    ])


def main():
    app = (
        Application.builder()
        .token(TELEGRAM_TOKEN)
        .concurrent_updates(True)  # pengguna lain tidak menunggu permintaan yang lambat
        .post_init(post_init)
        .build()
    )

    # Perintah
    app.add_handler(CommandHandler("start",  start))
    app.add_handler(CommandHandler("help",   help_command))
    app.add_handler(CommandHandler("model",  show_models))
    app.add_handler(CommandHandler("mode",   set_mode))
    app.add_handler(CommandHandler("reset",  reset))

    # Pesan teks
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    # Foto / gambar
    app.add_handler(
        MessageHandler(filters.PHOTO, handle_photo),
        group=0,
    )

    # Semua tipe pesan lain yang tidak didukung
    app.add_handler(
        MessageHandler(
            ~filters.TEXT & ~filters.COMMAND & ~filters.PHOTO
            & filters.ChatType.PRIVATE,
            unsupported,
        ),
        group=0,
    )

    app.add_error_handler(on_error)

    print("STARKA AI aktif. Tekan Ctrl+C untuk berhenti.")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
