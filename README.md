<div align="center">
  <img src="./starka_banner.png?raw=true" alt="STARKA AI Banner" width="100%">

  <h1>STARKA AI</h1>
  <p><strong>Telegram Chatbot · 9Router-powered · Online RAG · Event & Wisata Specialist</strong></p>
  <p>Chatbot AI berbasis Telegram yang berspesialisasi sebagai asisten informasi event, konser, festival, dan wisata di Indonesia, dengan arsitektur RAG Online (Real-Time Web Retrieval) dan kemampuan membaca poster/gambar.</p>
</div>

---

## Tentang Proyek

**STARKA AI** adalah chatbot Telegram yang dirancang khusus sebagai asisten informasi event dan wisata. Bot ini menggunakan arsitektur **Online RAG** — setiap pertanyaan pengguna secara otomatis memicu pencarian web real-time sebelum dikirim ke model AI, sehingga jawaban yang diberikan selalu berbasis informasi terkini dari internet, bukan pengetahuan statis model.

Bot ini menggunakan **9Router** sebagai gateway yang menghubungkan ke model AI, dan **DDGS (DuckDuckGo Search)** sebagai retriever real-time yang mencakup hasil dari situs web maupun platform sosial media (Instagram, TikTok, Twitter/X, YouTube).

---

## Daftar Isi

- [Overview](#overview)
- [Fitur Utama](#fitur-utama)
- [Arsitektur Sistem](#arsitektur-sistem)
- [Cara Kerja Sistem](#cara-kerja-sistem)
- [Teknologi yang Digunakan](#teknologi-yang-digunakan)
- [Online RAG Pipeline](#online-rag-pipeline)
- [Integrasi 9Router](#integrasi-9router)
- [Web Search Service](#web-search-service)
- [Vision & Poster Reading](#vision--poster-reading)
- [Guardrail & Domain Focus](#guardrail--domain-focus)
- [Integrasi Telegram Bot](#integrasi-telegram-bot)
- [Pencatatan dan Analitik Token](#pencatatan-dan-analitik-token)
- [Struktur Proyek](#struktur-proyek)
- [Menjalankan Aplikasi](#menjalankan-aplikasi)
- [Konfigurasi Environment](#konfigurasi-environment)
- [Keamanan](#keamanan)
- [Status Proyek](#status-proyek)

---

## Overview

STARKA AI dibangun dengan satu tujuan tunggal: menjadi asisten terpercaya untuk menemukan informasi **event, konser, festival, tempat wisata, dan promo perjalanan** di Indonesia secara real-time.

Berbeda dari chatbot umum yang mengandalkan pengetahuan bawaan model AI (yang bisa kedaluwarsa), STARKA AI selalu mencari informasi terkini dari internet setiap kali pengguna bertanya. Hasil pencarian tersebut diinjeksi ke dalam konteks prompt sebelum dikirim ke model AI, dan model diwajibkan menyertakan tautan sumber di setiap jawaban.

Selain menerima teks, bot juga dapat membaca **foto poster konser atau tempat wisata** yang dikirim pengguna — mengekstrak informasi dari gambar, lalu otomatis mencari detail lebih lanjut (harga tiket, jadwal, lokasi) dari web.

---

## Fitur Utama

### 1. Online RAG (Real-Time Web Retrieval)
Setiap pertanyaan memicu pencarian web otomatis sebelum dikirim ke AI. Hasil pencarian digunakan sebagai konteks langsung, bukan sebagai dokumen statis.

- Pencarian mencakup **web umum** (situs tiket, berita, blog wisata) dan **sosial media** (Instagram, TikTok, Twitter/X, YouTube)
- Hasil dibatasi 1 bulan terakhir secara default agar selalu terkini
- Setiap jawaban AI wajib menyertakan URL sumber

### 2. Vision + Web Search untuk Poster/Gambar
Bot dapat menerima foto dan memprosesnya dalam pipeline terintegrasi:

- Vision model membaca isi gambar (nama event, artis, tanggal, venue, harga)
- Guardrail menolak gambar yang tidak relevan (selfie, makanan, dll.)
- Query diekstrak otomatis dari hasil pembacaan gambar
- Web search dijalankan berdasarkan query tersebut
- Jawaban final menggabungkan info dari gambar + hasil pencarian web + sitasi URL

### 3. Guardrail & Domain Focus
Bot secara ketat hanya melayani topik event dan wisata.

- Pertanyaan di luar topik (coding, matematika, curhat, politik, dll.) ditolak dengan sopan
- Guardrail bekerja di level teks maupun gambar
- Sapaan dan pertanyaan ambigu ditangani dengan pesan ramah

### 4. Query Transformation
Kueri pengguna ditransformasi sebelum dikirim ke search engine:

- Tambah scope waktu ("2026") jika tidak disebutkan
- Tambah scope geografis ("Indonesia") jika tidak ada nama kota/wilayah
- Tambah kata disambiguasi untuk kueri terlalu pendek
- Kueri sosmed diberi filter `site:` spesifik per platform

### 5. Anti-Halusinasi
Model AI secara eksplisit diinstruksikan:

- Hanya merangkum informasi dari hasil pencarian yang tersedia
- Dilarang mengarang jadwal, harga, atau tanggal
- Jika informasi tidak ditemukan, nyatakan terus terang dan arahkan ke sumber resmi

### 6. Conversation History
Bot mempertahankan konteks percakapan per pengguna:

- Menyimpan hingga 10 pesan terakhir
- Maksimal 12.000 karakter total riwayat
- Riwayat dapat dihapus dengan `/reset`

### 7. Rate Limiting
Perlindungan terhadap spam dan penggunaan berlebihan:

- Maksimal 10 pesan per menit per pengguna
- Whitelist opsional via `ALLOWED_USER_IDS`

---

## Arsitektur Sistem

```
┌─────────────────────────────────────────────────────────────┐
│                       PENGGUNA                              │
│               (Telegram Mobile / Desktop)                   │
└───────────────────────┬─────────────────────────────────────┘
                        │ Teks / Foto
                        ▼
┌─────────────────────────────────────────────────────────────┐
│                  TELEGRAM BOT API                           │
│            (python-telegram-bot v21)                        │
└───────────────────────┬─────────────────────────────────────┘
                        │
                        ▼
┌─────────────────────────────────────────────────────────────┐
│                      bot.py                                 │
│                                                             │
│  ┌─────────────────────────────────────────────────────┐   │
│  │  GUARDRAIL LAYER                                    │   │
│  │  classify_query() / is_image_on_topic()             │   │
│  │  on_topic → lanjut | off_topic → tolak              │   │
│  └────────────────────┬────────────────────────────────┘   │
│                       │                                     │
│  ┌────────────────────▼────────────────────────────────┐   │
│  │  RETRIEVAL LAYER (Online RAG)                       │   │
│  │                                                     │   │
│  │  Teks: search_web()                                 │   │
│  │  ├── Web Query  → Yahoo backend                    │   │
│  │  │   (tiket, berita, blog wisata)                  │   │
│  │  └── Social Query → site: filter                   │   │
│  │      (Instagram, TikTok, Twitter/X, YouTube)       │   │
│  │                                                     │   │
│  │  Foto: Vision Model → build_image_search_query()   │   │
│  │        → search_web() berdasarkan isi gambar       │   │
│  └────────────────────┬────────────────────────────────┘   │
│                       │                                     │
│  ┌────────────────────▼────────────────────────────────┐   │
│  │  AUGMENTATION LAYER                                 │   │
│  │  build_system_prompt(search_context)                │   │
│  │  System Prompt + Hasil Web + Riwayat Percakapan    │   │
│  └────────────────────┬────────────────────────────────┘   │
│                       │                                     │
└───────────────────────┼─────────────────────────────────────┘
                        │
                        ▼
┌─────────────────────────────────────────────────────────────┐
│                    9ROUTER                                  │
│          Gateway AI (localhost:20128/v1)                    │
│    Routing ke provider: Gemini / Claude / Qwen / dll.      │
└───────────────────────┬─────────────────────────────────────┘
                        │ Jawaban + Sitasi URL
                        ▼
                    PENGGUNA
```

---

## Cara Kerja Sistem

### Alur Pesan Teks

1. **Pengguna mengirim pertanyaan** melalui Telegram, misalnya: *"Konser apa yang ada di Surabaya bulan ini?"*
2. **Guardrail mengklasifikasi** apakah pertanyaan relevan dengan topik event/wisata. Jika tidak relevan, bot menolak dengan sopan tanpa memanggil AI.
3. **Query Transformation** menyesuaikan kueri pencarian: *"Konser apa yang ada di Surabaya bulan ini? 2026"*
4. **Web search dijalankan** secara paralel ke dua channel:
   - Web umum: situs tiket.com, loket.com, berita event lokal
   - Sosial media: Instagram, TikTok, YouTube dengan filter `site:`
5. **Hasil pencarian diformat** dan diinjeksi ke System Prompt sebagai konteks.
6. **Prompt dikirim ke 9Router** beserta riwayat percakapan dan instruksi wajib sitasi URL.
7. **Model AI menghasilkan jawaban** yang merangkum informasi dari hasil pencarian, dilengkapi tautan sumber di setiap poin.
8. **Jawaban dikirim ke pengguna** melalui Telegram dengan format HTML (bold, link, bullet points).

### Alur Pesan Foto/Gambar

1. **Pengguna mengirim foto** poster konser, flyer festival, atau foto tempat wisata.
2. **Vision model membaca gambar** dan mengekstrak informasi: nama event, artis, tanggal, venue, harga tiket.
3. **Guardrail gambar** memeriksa apakah konten relevan. Foto selfie, makanan, atau konten acak ditolak.
4. **Query diekstrak** dari hasil pembacaan gambar menggunakan `build_image_search_query()`.
5. **Web search dijalankan** berdasarkan query tersebut untuk mencari info terkini (harga tiket, jadwal resmi, dll.).
6. **Jawaban final** menggabungkan info dari gambar + hasil web + sitasi URL.

---

## Teknologi yang Digunakan

| Komponen | Teknologi | Peran |
|---|---|---|
| **Interface** | Telegram Bot API | Menerima dan mengirim pesan pengguna |
| **Bot Framework** | python-telegram-bot 21 | Handler perintah, polling, pesan |
| **AI Gateway** | 9Router (localhost:20128) | Proxy ke provider model AI |
| **LLM** | Gemini 3.5 Flash Lite (default) | Generate jawaban & rangkum hasil search |
| **Vision Model** | Gemini 3.5 Flash Lite | Membaca isi gambar/poster |
| **Web Search** | DDGS (DuckDuckGo Search) | Pencarian real-time tanpa API key |
| **Sosial Media Search** | DDGS + `site:` filter | Konten Instagram, TikTok, YouTube, Twitter/X |
| **HTTP Client AI** | openai (AsyncOpenAI) | Komunikasi dengan 9Router via OpenAI-compatible API |
| **Config** | python-dotenv | Membaca variabel dari file `.env` |
| **Image Processing** | Base64 + mimetypes | Konversi gambar ke data URL untuk vision API |

---

## Online RAG Pipeline

STARKA AI mengimplementasikan **Online RAG** (Web-Augmented Generation), di mana retriever adalah search engine live, bukan vector database statis.

```
Query Pengguna
      │
      ▼
[Query Transformation]
  _build_web_query()    → tambah tahun, lokasi, disambiguasi
  _build_social_query() → tambah filter site: sosmed
      │
      ▼
[Dual-Channel Retrieval]
  Web (60%)    → Yahoo backend, timelimit 1 bulan
  Sosmed (40%) → Yahoo backend + site:instagram/tiktok/twitter/youtube
      │
      ▼
[Deduplication]
  _deduplicate() → hapus URL duplikat antar channel
      │
      ▼
[Format Context]
  format_search_context() → label tiap sumber (🌐 Web / 📸 Instagram / dll.)
      │
      ▼
[Augmented Prompt]
  build_system_prompt(search_context)
  → System Prompt + Hasil Search + Riwayat
      │
      ▼
[Generation via 9Router]
  LLM merangkum + wajib sitasi URL
```

**Perbandingan dengan RAG Klasik:**

| Aspek | RAG Klasik | STARKA AI (Online RAG) |
|---|---|---|
| Sumber data | Vector DB (dokumen statis) | Internet (real-time) |
| Retrieval | Semantic search (embedding) | Keyword + site filter (web search) |
| Update data | Manual re-index | Otomatis setiap query |
| Timelimit | Tidak ada | Default 1 bulan terakhir |
| Multi-channel | Tidak | Web + Sosial Media |

---

## Integrasi 9Router

9Router berfungsi sebagai lapisan routing yang menghubungkan bot dengan model AI yang dikonfigurasi. Bot menggunakan `AsyncOpenAI` client yang mengarah ke endpoint lokal 9Router, sehingga seluruh komunikasi ke model AI melewati gateway ini.

```
bot.py (AsyncOpenAI client)
    base_url = http://localhost:20128/v1
    api_key  = ROUTER_API_KEY
         │
         ▼
    9Router Gateway
    localhost:20128
         │
         ▼
    Provider AI
    (Gemini / Claude / Qwen / dll.)
```

### Peran 9Router

- Menyediakan jalur akses ke berbagai model AI yang tersedia tanpa perlu mengganti kode
- Memisahkan logika bot dari konfigurasi provider dan model AI
- Memungkinkan pemilihan dan pergantian model cukup melalui variabel `MODEL_GENERAL` di `.env`
- Menyediakan informasi penggunaan dan request melalui antarmuka Usage & Analytics 9Router
- Menangani routing, rate limiting, dan failover di sisinya sendiri

### Pemilihan Model

Model aktif dikonfigurasi melalui variabel environment. Konfigurasi yang digunakan mengikuti pengaturan di 9Router — model yang dipilih dan provider yang digunakan bergantung pada konfigurasi routing yang aktif.

```env
MODEL_GENERAL=gemini/gemini-3.5-flash-lite   # untuk teks
MODEL_VISION=gemini/gemini-3.5-flash-lite    # untuk gambar/vision
```

Untuk mengganti model, cukup ubah nilai variabel tersebut dan restart bot. Tidak perlu mengubah kode sama sekali.

### Monitoring Penggunaan

Antarmuka Usage & Analytics pada 9Router menampilkan informasi request dan penggunaan token. Data ini dapat digunakan untuk:

- Membandingkan penggunaan antar model
- Mengamati pola input dan output token
- Mengevaluasi efisiensi prompt dan konteks yang dikirim

Data yang tercatat di log bot dan data di 9Router tidak harus identik, karena keduanya dapat menggunakan mekanisme penghitungan dan definisi token yang berbeda.

---

## Web Search Service

`services/web_search_service.py` adalah modul inti retrieval yang mengelola seluruh logika pencarian.

**Fungsi utama:**

| Fungsi | Deskripsi |
|---|---|
| `classify_query()` | Klasifikasi on-topic / off-topic / greeting / ambiguous |
| `search_web()` | Pencarian dual-channel: web + sosmed |
| `_build_web_query()` | Transformasi kueri untuk web umum |
| `_build_social_query()` | Transformasi kueri untuk sosial media |
| `_run_ddgs_search()` | Eksekusi pencarian via DDGS dengan fallback backend |
| `format_search_context()` | Format hasil untuk diinjeksi ke prompt |
| `is_image_on_topic()` | Guardrail relevansi gambar |
| `build_image_search_query()` | Ekstrak kueri pencarian dari hasil pembacaan gambar |

**Backend search yang digunakan:** Yahoo (terbukti stabil), dengan fallback ke `auto` jika gagal.

---

## Vision & Poster Reading

Alur pemrosesan gambar dirancang khusus untuk poster event dan foto wisata:

```python
# Pipeline handle_photo()
1. Unduh foto dari Telegram
2. Konversi ke base64 data URL
3. Vision model baca gambar dengan prompt terstruktur
   → ekstrak: nama event, artis, tanggal, venue, harga
4. Guardrail: is_image_on_topic() → tolak jika tidak relevan
5. build_image_search_query() → buat kueri dari hasil baca
6. search_web() → cari info terkini berdasarkan kueri
7. Generate jawaban: info gambar + hasil web + URL sitasi
```

**Format yang didukung:** JPEG, PNG, GIF, WebP (maks. 10 MB)

---

## Guardrail & Domain Focus

Bot secara ketat dibatasi hanya untuk topik event dan wisata.

**Topik yang dilayani:**
- Event, konser, festival, pertunjukan, gigs
- Destinasi wisata, tempat wisata, objek wisata
- Promo perjalanan, paket wisata, tiket, hotel, penginapan
- Jadwal, harga, lokasi, info terkini seputar event & wisata

**Topik yang ditolak (contoh):**
- Pemrograman, coding, teknologi
- Matematika, fisika, kimia
- Curhat, relationship, politik
- Saham, investasi, kripto
- Resep masak, diet, nutrisi

Guardrail bekerja di dua level:
1. **Teks**: `classify_query()` menggunakan regex pattern matching
2. **Gambar**: `is_image_on_topic()` memeriksa hasil pembacaan vision model

---

## Integrasi Telegram Bot

Telegram menjadi satu-satunya kanal interaksi pengguna dengan STARKA AI. Bot berjalan menggunakan mekanisme **long polling** — bot secara aktif menghubungi Telegram API untuk mengambil pesan baru, tanpa membutuhkan server publik atau webhook.

### Komponen Integrasi

| Komponen | Implementasi | Fungsi |
|---|---|---|
| **Polling** | `app.run_polling()` | Mengambil update dari Telegram secara terus-menerus |
| **Command Handler** | `CommandHandler` | Memproses perintah `/start`, `/reset`, `/model`, `/help` |
| **Text Handler** | `MessageHandler(filters.TEXT)` | Memproses pesan teks biasa |
| **Photo Handler** | `MessageHandler(filters.PHOTO)` | Memproses foto/gambar yang dikirim |
| **Concurrent Updates** | `concurrent_updates=True` | Chat berbeda diproses paralel tanpa menunggu satu sama lain |
| **Per-chat Lock** | `asyncio.Lock` per chat ID | Pesan dalam satu chat diproses berurutan |

### Perintah Bot

| Perintah | Fungsi |
|---|---|
| `/start` | Pesan sambutan dan penjelasan kemampuan bot |
| `/reset` | Hapus riwayat percakapan sesi saat ini |
| `/model` | Tampilkan model AI aktif dan status web search |
| `/help` | Tampilkan daftar perintah dan contoh pertanyaan |

### Pengelolaan Konteks Percakapan

Setiap chat ID memiliki `ChatState` tersendiri yang menyimpan riwayat percakapan secara terpisah. Bot mempertahankan konteks hingga 10 pesan terakhir (maksimal 12.000 karakter) agar percakapan lanjutan tetap koheren. Riwayat disimpan di memori selama bot berjalan dan dihapus saat bot di-restart atau pengguna menjalankan `/reset`.

### Grup vs. Private

- **Private chat**: semua pesan teks dan foto langsung diproses
- **Grup**: bot hanya merespons jika di-mention (`@nama_bot`) atau jika pengguna membalas (reply) pesan bot

### Keamanan Akses

Token bot Telegram disimpan di file `.env` dan tidak boleh dipublikasikan. Akses opsional dapat dibatasi hanya ke pengguna tertentu melalui variabel `ALLOWED_USER_IDS`.

---

## Pencatatan dan Analitik Token

STARKA AI tidak menyimpan data token ke database — pencatatan dilakukan melalui **logging** di terminal selama bot berjalan. Informasi ini berguna untuk memantau efisiensi prompt dan penggunaan model.

### Yang Tercatat di Log

Setiap permintaan ke 9Router menghasilkan respons yang mengandung informasi token dari provider. Log bot mencatat aktivitas berikut:

| Aktivitas | Informasi yang Dicatat |
|---|---|
| Web search | Jumlah hasil, kueri yang digunakan, backend yang berhasil |
| Permintaan ke LLM | Model yang digunakan, finish reason |
| Pemrosesan gambar | Query yang diekstrak, jumlah hasil web search |
| Error | Jenis error, pesan, traceback |

### Monitoring via 9Router

Informasi token yang lebih lengkap (input token, output token, total token per request) tersedia melalui antarmuka Usage & Analytics di dashboard 9Router (`localhost:20128`). Data ini mencakup:

- **Input tokens**: token dari system prompt + riwayat percakapan + hasil web search + pertanyaan pengguna
- **Output tokens**: token dari jawaban yang dihasilkan model
- **Total tokens**: jumlah keduanya

### Faktor yang Mempengaruhi Jumlah Token

Jumlah input token per request dipengaruhi oleh beberapa faktor:

- Panjang system prompt (termasuk instruksi guardrail dan format)
- Jumlah hasil web search yang diinjeksi (default 5 hasil × ~450 karakter)
- Panjang riwayat percakapan (hingga 10 pesan × panjang variabel)
- Panjang pertanyaan pengguna
- Panjang teks hasil pembacaan gambar (untuk pesan foto)

Prompt yang lebih panjang menghasilkan lebih banyak input token. Untuk mengoptimalkan, nilai `SEARCH_MAX_RESULTS` dan `MAX_HISTORY_MESSAGES` di `.env` dapat disesuaikan.

---

```
starka-bot/
├── bot.py                          # Entry point, handler Telegram
├── services/
│   ├── web_search_service.py       # Online RAG: search, guardrail, query transform
│   └── image_service.py            # Konversi gambar ke base64 data URL
├── generated/                      # Folder sementara foto (auto-cleanup)
├── requirements.txt                # Dependensi Python
├── .env                            # Konfigurasi (tidak di-commit)
├── .gitignore
└── README.md
```

---

## Menjalankan Aplikasi

### Prasyarat

- Python 3.11+
- 9Router sudah berjalan di `localhost:20128`
- Token bot Telegram dari [@BotFather](https://t.me/BotFather)
- Koneksi internet (untuk web search)

### Instalasi

```bash
# 1. Clone repository
git clone <url-repository>
cd starka-bot

# 2. Buat virtual environment
python -m venv .venv

# Windows
.venv\Scripts\activate

# 3. Install dependensi
pip install -r requirements.txt

# 4. Salin dan isi konfigurasi
copy .env.example .env
# Edit .env sesuai konfigurasi kamu
```

### Menjalankan Bot

```bash
# Pastikan 9Router sudah aktif, lalu:
python bot.py
```

Bot akan aktif dan mulai menerima pesan dari Telegram.

---

## Konfigurasi Environment

Buat file `.env` di direktori utama dengan variabel berikut:

```env
# === Telegram ===
TELEGRAM_BOT_TOKEN=isi_token_dari_botfather

# === 9Router ===
ROUTER_API_KEY=isi_api_key_9router
ROUTER_BASE_URL=http://localhost:20128/v1

# === Model AI ===
MODEL_GENERAL=gemini/gemini-3.5-flash-lite
MODEL_VISION=gemini/gemini-3.5-flash-lite

# === Web Search ===
WEB_SEARCH_ENABLED=true
SEARCH_MAX_RESULTS=5        # jumlah hasil per pencarian
SEARCH_TIMEOUT=12           # timeout request pencarian (detik)

# === Percakapan ===
MAX_HISTORY_MESSAGES=10     # maksimal pesan tersimpan per chat
MAX_HISTORY_CHARS=12000     # maksimal karakter total riwayat
MAX_TOKENS=4096             # maksimal token output model
REQUEST_TIMEOUT=60          # timeout request ke 9Router (detik)

# === Akses (opsional) ===
# ALLOWED_USER_IDS=123456,789012   # batasi akses ke user tertentu
```

---

## Keamanan

- Jangan commit file `.env` ke repository — sudah tercatat di `.gitignore`
- Jangan tulis token Telegram atau API key langsung di kode
- `ALLOWED_USER_IDS` dapat digunakan untuk membatasi akses bot ke pengguna tertentu
- Endpoint 9Router (`localhost:20128`) bersifat lokal — jangan ekspos ke jaringan publik tanpa pengamanan
- Input pengguna tidak dieksekusi sebagai kode — hanya dikirim sebagai teks ke model AI
- File gambar sementara di folder `generated/` dihapus otomatis setelah diproses

---

## Penjelasan Teknis Sistem RAG

### Jenis Arsitektur RAG yang Digunakan

**Online RAG (Web-Augmented RAG) — Modular RAG**

Sistem ini menggunakan arsitektur Online RAG di mana retriever adalah search engine eksternal (internet) bukan vector database lokal. Disebut Modular RAG karena pipeline-nya terdiri dari modul-modul independen: guardrail, query transformer, retriever, context assembler, dan generator.

```python
# bot.py — bukti: setiap pesan langsung trigger web search, tidak ada vector DB
search_results = await asyncio.to_thread(search_web, user_text)
search_context = format_search_context(search_results)
system_prompt = build_system_prompt(search_context)
```

---

### Document Extractor & Chunking

Tidak menggunakan document extractor dan chunking berbasis file statis. Sebagai gantinya, sistem menggunakan **snippet extraction otomatis** dari hasil pencarian web (DDGS/Yahoo Search) yang mengembalikan ringkasan teks ±450 karakter per URL. Snippet ini berfungsi sebagai pengganti chunk dokumen yang sudah ringkas dan relevan tanpa perlu dipotong secara manual.

```python
# services/web_search_service.py — bukti: snippet dari search engine, bukan dari file
snippet = (r.get("body") or "").strip()
if len(snippet) > 450:
    snippet = snippet[:447] + "..."
results.append({"title": title, "url": url, "snippet": snippet})
```

Tidak ada `PdfReader`, `Document`, atau `split_text()` di proyek ini.

---

### Model Embedding

Tidak menggunakan model embedding. Relevansi dokumen ditentukan oleh algoritma ranking Yahoo Search, bukan cosine similarity antar vektor. Pendekatan ini sesuai dengan arsitektur Online RAG yang mengandalkan search engine eksternal sebagai retriever, bukan vector database lokal.

```python
# requirements.txt — bukti: tidak ada sentence-transformers, chromadb, atau library embedding
python-telegram-bot==21.10
openai>=1.30.0
python-dotenv>=1.0.0
ddgs>=9.0.0        # ← search engine sebagai retriever, bukan embedding model
```

---

### Metode dan Teknologi Vector Database

Tidak menggunakan vector database. Arsitektur Online RAG pada sistem ini tidak memerlukan penyimpanan vektor karena retrieval dilakukan secara real-time ke internet setiap kali ada query. Penyimpanan satu-satunya adalah RAM (in-memory) untuk conversation history sementara per sesi pengguna.

```python
# bot.py — bukti: storage hanya di-memory, bukan database
states: dict[int, ChatState] = defaultdict(ChatState)

@dataclass
class ChatState:
    history: list = field(default_factory=list)   # disimpan di RAM
    last_category: str = "general"
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
```

---

### Query Encoder

Query encoder menggunakan **rule-based transformation** melalui fungsi `_build_web_query()` dan `_build_social_query()`. Proses transformasi meliputi: penambahan scope waktu (tahun 2026) jika tidak disebutkan, penambahan scope geografis (Indonesia) jika tidak ada nama kota, penambahan kata disambiguasi untuk query terlalu pendek, dan penambahan filter `site:` spesifik untuk sosial media. Untuk input gambar, `build_image_search_query()` mengekstrak nama event dan tanggal dari hasil pembacaan vision model.

```python
# services/web_search_service.py — bukti: query transformation rule-based
def _build_web_query(user_query: str) -> str:
    if not has_time:
        additions.append("2026")          # tambah scope waktu
    if not has_location:
        additions.append("Indonesia")     # tambah scope geografis
    if word_count <= 3:
        if any(w in q_lower for w in ["wisata", "destinasi"]):
            additions.append("terbaik")   # disambiguasi wisata
        elif any(w in q_lower for w in ["konser", "festival"]):
            additions.append("jadwal tiket")  # disambiguasi event
    return f"{q} {' '.join(additions)}".strip()

def _build_social_query(user_query: str) -> str:
    social_suffix = "site:instagram.com OR site:tiktok.com OR site:twitter.com OR site:youtube.com"
    return f"{q} {social_suffix}"
```

---

### Similarity Search Engine

Menggunakan **Yahoo Search** melalui library DDGS (`ddgs>=9.0.0`) dengan konfigurasi: region `id-id` untuk prioritas konten Indonesia, timelimit 1 bulan terakhir agar hasil selalu terkini, dan alokasi 60% hasil dari web umum serta 40% dari sosial media. Deduplication dilakukan setelah hasil dari kedua channel digabungkan untuk menghapus URL duplikat.

```python
# services/web_search_service.py — bukti: Yahoo Search sebagai similarity/relevance engine
PREFERRED_BACKENDS = ["yahoo", "auto"]

ddgs = DDGS(timeout=SEARCH_TIMEOUT)
raw = ddgs.text(
    query,
    region="id-id",         # prioritas konten Indonesia
    safesearch="moderate",
    max_results=max_results,
    backend=backend,         # yahoo
    timelimit=timelimit,     # "m" = 1 bulan terakhir
)

# Alokasi dual-channel
web_n    = max(2, int(max_results * 0.6))   # 60% web umum
social_n = max(2, max_results - web_n)       # 40% sosial media

combined = _deduplicate(web_results + social_results)  # hapus duplikat
```

---

### Context & Prompt Assembler

Context assembler terdiri dari dua fungsi: `format_search_context()` yang memformat hasil pencarian menjadi blok teks berlabel per sumber (🌐 Web, 📸 Instagram, ▶️ YouTube, dll.), dan `build_system_prompt()` yang menyusun prompt final berisi system prompt + hasil pencarian + instruksi wajib sitasi URL + conversation history (maksimal 10 pesan) + pesan pengguna. Untuk input gambar, ditambahkan blok hasil pembacaan vision model sebelum instruksi sitasi.

```python
# services/web_search_service.py — bukti: format_search_context() labeling per sumber
def format_search_context(results: list[dict]) -> str:
    for i, r in enumerate(results, start=1):
        label = _label_source(r.get("url", ""), channel)  # 🌐 Web / 📸 Instagram / dll.
        lines.append(f"[Sumber {i} — {label}]")
        lines.append(f"Judul : {r['title']}")
        lines.append(f"URL   : {r['url']}")
        lines.append(f"Info  : {r['snippet']}")

# bot.py — bukti: build_system_prompt() assembles full prompt
def build_system_prompt(search_context: str = "") -> str:
    prompt = BASE_PROMPT.format(now=now)
    if search_context.strip():
        prompt += search_context
        prompt += "INSTRUKSI: WAJIB sertakan tautan URL sumbernya."
    return prompt

# bot.py — bukti: prompt final = system + history + user message
messages = [
    {"role": "system", "content": system_prompt},  # prompt + search context
    *state.history,                                  # maks 10 pesan terakhir
    {"role": "user", "content": user_text},          # pesan pengguna
]
```

---

### Large Language Model (LLM)

Menggunakan **Gemini 3.5 Flash Lite** sebagai model default, diakses melalui **9Router** (gateway lokal di `localhost:20128`) dengan antarmuka kompatibel OpenAI API. Konfigurasi: temperature 0.5, max output tokens 4096, timeout 60 detik. Model yang sama digunakan untuk teks maupun vision (membaca gambar/poster). Model dapat diganti tanpa mengubah kode, cukup mengubah variabel `MODEL_GENERAL` di file `.env`.

```python
# bot.py — bukti: LLM via 9Router dengan AsyncOpenAI client
client = AsyncOpenAI(
    api_key=ROUTER_API_KEY,
    base_url=ROUTER_BASE_URL,   # http://localhost:20128/v1
    timeout=float(REQUEST_TIMEOUT),
)

MODELS = {
    "general": os.getenv("MODEL_GENERAL", "gemini/gemini-3.5-flash-lite"),
}
MODEL_VISION = os.getenv("MODEL_VISION", "gemini/gemini-3.5-flash-lite")
TEMPERATURES = {"general": 0.5}

# bot.py — bukti: konfigurasi request ke LLM
response = await client.chat.completions.create(
    model=model,            # gemini/gemini-3.5-flash-lite
    messages=messages,
    max_tokens=MAX_TOKENS,  # 4096
    temperature=temperature, # 0.5
)
```

---

## Status Proyek

STARKA AI adalah chatbot Telegram yang berfokus pada satu domain: informasi event, konser, festival, dan wisata di Indonesia. Proyek ini menggabungkan pencarian web real-time (Online RAG), kemampuan membaca gambar/poster (Vision), guardrail topik, dan integrasi model AI melalui 9Router dalam satu aplikasi Python yang ringan.

Fokus pengembangan saat ini adalah memastikan kualitas hasil pencarian, akurasi pembacaan gambar poster, dan relevansi jawaban yang dihasilkan model. Tidak ada dependensi database atau vector store — seluruh retrieval dilakukan secara real-time dari internet setiap kali ada pertanyaan.

**Catatan:** README ini mendokumentasikan arsitektur dan komponen berdasarkan kondisi kode aktual. Sesuaikan URL repository, token, dan konfigurasi lokal sebelum dipublikasikan.

---

<div align="center">
  <strong>STARKA AI</strong><br>
  Telegram Chatbot · Online RAG · Event & Wisata Specialist · Powered by 9Router
</div>
