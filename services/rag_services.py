"""
RAG (Retrieval-Augmented Generation) service untuk STARKA AI.

Perbaikan dari versi sebelumnya:
- Ekstraksi PDF per-halaman dengan metadata halaman
- Pembersihan noise (header/footer, referensi, biografi penulis)
- Chunking berbasis kalimat/paragraf agar konteks tetap koheren
- Metadata lebih kaya (halaman, posisi) untuk traceability
- Retrieval dengan distance threshold agar chunk tidak relevan dibuang
- Re-index otomatis mendeteksi dokumen baru
"""

import re
from pathlib import Path

import chromadb
from docx import Document
from pypdf import PdfReader


# ============================================================
# KONFIGURASI
# ============================================================

BASE_DIR = Path(__file__).resolve().parent.parent

KNOWLEDGE_DIR = BASE_DIR / "knowledge" / "dokumen-sumber"
CHROMA_DIR = BASE_DIR / "storage" / "chroma"

KNOWLEDGE_DIR.mkdir(parents=True, exist_ok=True)
CHROMA_DIR.mkdir(parents=True, exist_ok=True)

CHUNK_SIZE = 800       # karakter per chunk (lebih kecil = lebih presisi)
CHUNK_OVERLAP = 200    # overlap antar chunk agar konteks tidak putus
MIN_CHUNK_CHARS = 100  # buang chunk terlalu pendek (noise)

# Jarak cosine maksimum yang dianggap relevan (0=identik, 2=berlawanan).
# ChromaDB default pakai cosine distance. Nilai >1.5 biasanya tidak relevan.
DISTANCE_THRESHOLD = 1.4


# ============================================================
# CHROMADB
# ============================================================

_client = chromadb.PersistentClient(path=str(CHROMA_DIR))

collection = _client.get_or_create_collection(
    name="starka_knowledge",
    metadata={"hnsw:space": "cosine"},
)


# ============================================================
# PEMBERSIHAN TEKS
# ============================================================

# Pola noise yang sering muncul di jurnal PDF
_NOISE_PATTERNS = [
    # Baris berisi hanya angka halaman
    re.compile(r"^\s*\d+\s*$", re.M),
    # URL panjang
    re.compile(r"https?://\S+"),
    # DOI
    re.compile(r"\bdoi\s*:\s*\S+", re.I),
    # Email
    re.compile(r"\b[\w.+-]+@[\w-]+\.\w+\b"),
    # Baris header/footer jurnal (misal "Journal of ... 2024 11:23")
    re.compile(r"^.{0,60}(journal|vol\.|issue|pp\.|©|copyright).{0,60}$", re.I | re.M),
    # Spasi berlebih
    re.compile(r"[ \t]{2,}"),
]

# Bagian referensi — semua teks setelah heading ini dibuang
_REFERENCES_RE = re.compile(
    r"\n\s*(references|daftar\s+pustaka|bibliography)\s*\n",
    re.I,
)

# Bagian biografi penulis
_BIOGRAPHY_RE = re.compile(
    r"\n\s*(author\s+(bio|biograph|information|profile)|about\s+the\s+author)\s*\n",
    re.I,
)


def clean_text(text: str) -> str:
    """Bersihkan teks PDF dari noise umum jurnal ilmiah."""
    # Buang bagian referensi dan biografi (biasanya di akhir dokumen)
    for pattern in (_REFERENCES_RE, _BIOGRAPHY_RE):
        m = pattern.search(text)
        if m:
            text = text[: m.start()]

    # Terapkan pola noise satu per satu
    for pat in _NOISE_PATTERNS:
        if pat.pattern == r"[ \t]{2,}":
            text = pat.sub(" ", text)
        else:
            text = pat.sub(" ", text)

    # Normalisasi newline berlebih
    text = re.sub(r"\n{3,}", "\n\n", text)
    # Normalisasi spasi di dalam baris
    lines = [" ".join(line.split()) for line in text.splitlines()]
    text = "\n".join(lines)
    return text.strip()


# ============================================================
# EKSTRAKSI DOKUMEN
# ============================================================

def extract_pdf(file_path: str) -> list[tuple[str, int]]:
    """
    Ekstrak teks PDF per halaman.
    Return: list of (page_text, page_number) — 1-indexed.
    """
    reader = PdfReader(file_path)
    pages = []
    for i, page in enumerate(reader.pages, start=1):
        text = page.extract_text() or ""
        text = clean_text(text)
        # Buang halaman yang isinya hanya biografi atau noise
        # (biasanya berisi nama penulis berulang, "He/She received", dll)
        text_lower = text.lower()
        if (
            len(text) >= MIN_CHUNK_CHARS
            and not any(
                phrase in text_lower
                for phrase in (
                    "he received", "she received", "he has more than",
                    "she has more than", "he serves as", "she serves as",
                    "editorial board member", "he filed", "she filed",
                )
            )
        ):
            pages.append((text, i))
    return pages


def extract_docx(file_path: str) -> list[tuple[str, int]]:
    """Ekstrak teks DOCX per paragraf, kembalikan sebagai satu blok per halaman semu."""
    doc = Document(file_path)
    paragraphs = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    full_text = clean_text("\n".join(paragraphs))
    return [(full_text, 1)]


def extract_txt(file_path: str) -> list[tuple[str, int]]:
    text = Path(file_path).read_text(encoding="utf-8", errors="ignore").strip()
    text = clean_text(text)
    return [(text, 1)]


def extract_document(file_path: str) -> str:
    """Ekstrak seluruh teks dokumen sebagai string tunggal (untuk kompatibilitas)."""
    path = Path(file_path)
    ext = path.suffix.lower()
    if ext == ".pdf":
        pages = extract_pdf(str(path))
        return "\n\n".join(t for t, _ in pages)
    if ext == ".docx":
        pages = extract_docx(str(path))
        return "\n\n".join(t for t, _ in pages)
    if ext == ".txt":
        pages = extract_txt(str(path))
        return pages[0][0] if pages else ""
    raise ValueError(f"Format file belum didukung: {ext}")


# ============================================================
# CHUNKING BERBASIS KALIMAT
# ============================================================

def _sentence_split(text: str) -> list[str]:
    """Pecah teks menjadi kalimat menggunakan titik/newline sebagai batas."""
    # Pisahkan di akhir kalimat (. ! ?) diikuti spasi/newline/huruf kapital
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z\u00C0-\u024F\d])", text)
    # Juga pisahkan di newline ganda (ganti paragraf)
    sentences = []
    for part in parts:
        sentences.extend(re.split(r"\n{2,}", part))
    return [s.strip() for s in sentences if s.strip()]


def split_text(
    text: str,
    chunk_size: int = CHUNK_SIZE,
    overlap: int = CHUNK_OVERLAP,
) -> list[str]:
    """
    Chunking berbasis kalimat:
    - Kumpulkan kalimat sampai chunk_size terpenuhi
    - Overlap dilakukan dengan menyertakan kalimat terakhir chunk sebelumnya
    - Chunk < MIN_CHUNK_CHARS dibuang
    """
    sentences = _sentence_split(text)
    if not sentences:
        return []

    chunks: list[str] = []
    current_sentences: list[str] = []
    current_len = 0

    for sentence in sentences:
        s_len = len(sentence)

        # Kalimat sangat panjang: potong paksa dengan overlap karakter
        if s_len > chunk_size:
            # Simpan dulu yang sudah terkumpul
            if current_sentences:
                chunk = " ".join(current_sentences).strip()
                if len(chunk) >= MIN_CHUNK_CHARS:
                    chunks.append(chunk)
                current_sentences = []
                current_len = 0
            # Potong kalimat panjang
            for start in range(0, s_len, chunk_size - overlap):
                piece = sentence[start : start + chunk_size].strip()
                if len(piece) >= MIN_CHUNK_CHARS:
                    chunks.append(piece)
            continue

        if current_len + s_len > chunk_size and current_sentences:
            chunk = " ".join(current_sentences).strip()
            if len(chunk) >= MIN_CHUNK_CHARS:
                chunks.append(chunk)
            # Overlap: ambil kalimat terakhir sebagai awal chunk berikutnya
            overlap_sentences = []
            overlap_len = 0
            for s in reversed(current_sentences):
                if overlap_len + len(s) <= overlap:
                    overlap_sentences.insert(0, s)
                    overlap_len += len(s)
                else:
                    break
            current_sentences = overlap_sentences
            current_len = overlap_len

        current_sentences.append(sentence)
        current_len += s_len

    # Flush sisa
    if current_sentences:
        chunk = " ".join(current_sentences).strip()
        if len(chunk) >= MIN_CHUNK_CHARS:
            chunks.append(chunk)

    return chunks


# ============================================================
# INDEXING
# ============================================================

def index_document(file_path: str) -> int:
    """
    Indeks dokumen ke ChromaDB.
    - Ekstraksi per halaman (PDF) dengan metadata halaman
    - Chunking berbasis kalimat
    - Upsert agar re-index dokumen yang sama tidak duplikat
    Return: jumlah chunk yang diindeks.
    """
    path = Path(file_path)
    ext = path.suffix.lower()

    if ext == ".pdf":
        page_blocks = extract_pdf(str(path))
    elif ext == ".docx":
        page_blocks = extract_docx(str(path))
    elif ext == ".txt":
        page_blocks = extract_txt(str(path))
    else:
        raise ValueError(f"Format file belum didukung: {ext}")

    if not page_blocks:
        raise ValueError("Dokumen tidak mengandung teks yang dapat dibaca.")

    document_id = re.sub(r"[^A-Za-z0-9_-]", "_", path.stem)

    all_ids: list[str] = []
    all_docs: list[str] = []
    all_meta: list[dict] = []
    chunk_index = 0

    for page_text, page_num in page_blocks:
        chunks = split_text(page_text)
        for chunk in chunks:
            all_ids.append(f"{document_id}-{chunk_index}")
            all_docs.append(chunk)
            all_meta.append({
                "source": path.name,
                "page": page_num,
                "chunk": chunk_index,
            })
            chunk_index += 1

    if not all_ids:
        raise ValueError("Tidak ada teks yang dapat diindeks setelah pembersihan.")

    # Upsert dalam batch untuk dokumen besar
    batch_size = 50
    for i in range(0, len(all_ids), batch_size):
        collection.upsert(
            ids=all_ids[i : i + batch_size],
            documents=all_docs[i : i + batch_size],
            metadatas=all_meta[i : i + batch_size],
        )

    return chunk_index


def reindex_all() -> dict[str, int]:
    """Re-indeks semua dokumen di KNOWLEDGE_DIR. Return dict {nama_file: jumlah_chunk}."""
    results: dict[str, int] = {}
    for ext in ("*.pdf", "*.docx", "*.txt"):
        for file in KNOWLEDGE_DIR.glob(ext):
            try:
                count = index_document(str(file))
                results[file.name] = count
            except Exception as e:
                results[file.name] = -1
                import logging
                logging.getLogger("starka").warning("Gagal re-indeks %s: %s", file.name, e)
    return results


# ============================================================
# QUERY EXPANSION (Bahasa Indonesia → Inggris)
# ============================================================

# Kamus istilah teknis agar query BI tidak gagal match dokumen berbahasa Inggris
_ID_TO_EN: dict[str, str] = {
    "hasil": "result",
    "akurasi": "accuracy",
    "model": "model",
    "metode": "method",
    "penelitian": "research study",
    "klasifikasi": "classification",
    "abstrak": "abstract",
    "tujuan": "objective purpose",
    "kesimpulan": "conclusion",
    "fitur": "feature",
    "seleksi fitur": "feature selection",
    "pemilihan fitur": "feature selection",
    "dataset": "dataset",
    "pelatihan": "training",
    "pengujian": "testing",
    "evaluasi": "evaluation",
    "prediksi": "prediction",
    "data": "data",
    "algoritma": "algorithm",
    "jaringan": "network",
    "kinerja": "performance",
    "presisi": "precision",
    "recall": "recall",
    "f1": "f1-score",
    "confusion matrix": "confusion matrix",
    "analisis": "analysis",
    "bobot": "weight",
    "pembelajaran": "learning",
    "mesin": "machine",
    "kredit": "credit",
    "risiko": "risk",
    "pengoptimalan": "optimization",
    "hiperparameter": "hyperparameter",
    "tuning": "tuning",
    "pohon keputusan": "decision tree",
    "random forest": "random forest",
    "naive bayes": "naive bayes",
    "regresi": "regression",
    "logistik": "logistic",
    "akurasi model": "model accuracy",
    "isi dokumen": "document content overview",
    "seluruh isi": "full content summary",
    "ringkasan": "summary overview",
    "jelaskan": "explain describe",
    "apa itu": "what is",
}


def expand_query(query: str) -> str:
    """
    Perluas query Bahasa Indonesia dengan padanan Inggrisnya
    agar retrieval lebih akurat pada dokumen berbahasa Inggris.
    """
    expanded = query
    q_lower = query.lower()
    additions: list[str] = []

    # Periksa frasa lebih panjang dulu (greedy matching)
    sorted_keys = sorted(_ID_TO_EN.keys(), key=len, reverse=True)
    matched: set[str] = set()
    for key in sorted_keys:
        if key in q_lower and key not in matched:
            en = _ID_TO_EN[key]
            if en.lower() not in q_lower:
                additions.append(en)
            matched.add(key)

    if additions:
        expanded = query + " " + " ".join(additions)
    return expanded


# ============================================================
# RETRIEVAL
# ============================================================

def retrieve_context(
    question: str,
    top_k: int = 6,
    distance_threshold: float = DISTANCE_THRESHOLD,
) -> str:
    """
    Ambil chunk paling relevan untuk pertanyaan.
    - Query expansion BI→EN untuk dokumen berbahasa Inggris
    - top_k default 6
    - Chunk dengan distance > threshold dibuang (minimal 3 tetap diambil)
    - Hasil diurutkan berdasarkan source + halaman agar konteks berurutan
    """
    if not question.strip():
        return ""

    total = collection.count()
    if total == 0:
        return ""

    # Perluas query dengan padanan Inggris jika perlu
    expanded = expand_query(question)

    n = min(top_k, total)

    result = collection.query(
        query_texts=[expanded],
        n_results=n,
        include=["documents", "metadatas", "distances"],
    )

    documents = result.get("documents", [[]])[0]
    metadatas = result.get("metadatas", [[]])[0]
    distances = result.get("distances", [[]])[0]

    if not documents:
        return ""

    # Filter berdasarkan threshold relevansi
    relevant = [
        (doc, meta, dist)
        for doc, meta, dist in zip(documents, metadatas, distances)
        if dist <= distance_threshold
    ]

    # Jika semua di atas threshold, ambil 3 terbaik tetap
    if not relevant:
        relevant = sorted(
            zip(documents, metadatas, distances), key=lambda x: x[2]
        )[:3]

    # Urutkan berdasarkan source + halaman agar bacaan koheren
    relevant.sort(key=lambda x: (x[1].get("source", ""), x[1].get("page", 0), x[1].get("chunk", 0)))

    context_parts = []
    for i, (doc, meta, _dist) in enumerate(relevant, start=1):
        source = meta.get("source", "dokumen")
        page = meta.get("page", "?")
        context_parts.append(f"[Konteks {i} | {source} hal.{page}]\n{doc}")

    return "\n\n".join(context_parts)


# ============================================================
# UTILITAS
# ============================================================

def list_documents() -> list[str]:
    """Daftar file dokumen yang ada di KNOWLEDGE_DIR."""
    files = []
    for ext in ("*.pdf", "*.docx", "*.txt"):
        files.extend(KNOWLEDGE_DIR.glob(ext))
    return [f.name for f in sorted(files)]
