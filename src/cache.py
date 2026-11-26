import sqlite3
import hashlib
import logging
from pathlib import Path
from typing import Dict, List

logger = logging.getLogger(__name__)

CACHE_DIR = Path(__file__).resolve().parent.parent / "data"
CACHE_DB_PATH = CACHE_DIR / "translation_cache.db"

class TranslationCache:
    """
    High-performance on-disk SQLite cache for translated sentences.
    Uses WAL mode for high concurrency and thread-safe batch operations.
    """
    def __init__(self, db_path: Path = CACHE_DB_PATH):
        self.db_path = db_path
        self._init_db()

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA synchronous = NORMAL;")
        conn.execute("PRAGMA temp_store = MEMORY;")
        return conn

    def _init_db(self):
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._get_connection() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS sentence_cache (
                    src_lang TEXT NOT NULL,
                    tgt_lang TEXT NOT NULL,
                    sentence_hash TEXT NOT NULL,
                    source_text TEXT NOT NULL,
                    translated_text TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (src_lang, tgt_lang, sentence_hash)
                );
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_cache_lookup 
                ON sentence_cache (src_lang, tgt_lang, sentence_hash);
            """)

    @staticmethod
    def _hash(text: str) -> str:
        return hashlib.blake2b(text.encode("utf-8"), digest_size=16).hexdigest()

    def get_many(self, src_lang: str, tgt_lang: str, texts: List[str]) -> Dict[str, str]:
        """Batch lookup for a list of texts to minimize database roundtrips."""
        if not texts:
            return {}

        results: Dict[str, str] = {}
        hash_to_text = {self._hash(t): t for t in texts}
        hashes = list(hash_to_text.keys())

        with self._get_connection() as conn:
            # Chunk queries to respect SQLite variable limits (max 999)
            chunk_size = 500
            for i in range(0, len(hashes), chunk_size):
                chunk = hashes[i:i + chunk_size]
                placeholders = ",".join("?" * len(chunk))
                cur = conn.execute(
                    f"SELECT sentence_hash, translated_text FROM sentence_cache WHERE src_lang=? AND tgt_lang=? AND sentence_hash IN ({placeholders})",
                    [src_lang, tgt_lang] + chunk
                )
                for h, trans in cur.fetchall():
                    if h in hash_to_text:
                        results[hash_to_text[h]] = trans

        return results

    def set_many(self, src_lang: str, tgt_lang: str, pairs: Dict[str, str]):
        """Batch insert/update translated sentences into cache."""
        if not pairs:
            return

        records = [
            (src_lang, tgt_lang, self._hash(src), src, tgt)
            for src, tgt in pairs.items()
        ]

        try:
            with self._get_connection() as conn:
                conn.executemany(
                    """
                    INSERT OR REPLACE INTO sentence_cache 
                    (src_lang, tgt_lang, sentence_hash, source_text, translated_text)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    records
                )
        except Exception as e:
            logger.warning(f"Failed to write to cache: {e}")
