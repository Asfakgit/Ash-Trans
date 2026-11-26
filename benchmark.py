#!/usr/bin/env python3
"""
Benchmark Script for AshTrans PDF & Text Translation Engine
Measures throughput in Pages Per Minute (PPM) and seconds per page.
Usage:
    python benchmark.py [optional_path_to_pdf] [--pages 10] [--src English] [--tgt Malayalam] [--mode Fast]
"""

import time
import argparse
import tempfile
from pathlib import Path
import pymupdf

from src.translator import TranslationEngine
from src.pdf_processor import stream_translate_pdf

SAMPLE_TEXTS = [
    "Artificial intelligence is transforming document processing across the globe. Machine translation allows seamless communication across linguistic boundaries.",
    "The rapid growth of open-source neural networks has enabled high-speed, local translation without relying on proprietary external cloud services.",
    "Optical character recognition bridges the gap between physical paper archives and modern digital knowledge management systems.",
    "Efficient hardware acceleration using quantized integer arithmetic allows standard consumer hardware to run models that previously required enterprise clusters.",
    "Kerala has a rich literary tradition and Malayalam is one of the classical languages of India, spoken by over thirty-five million people worldwide.",
    "Arabic is a Central Semitic language spoken by more than four hundred million people across the Arab world and is written from right to left.",
    "Hindi is written in the Devanagari script and is one of the official languages of the Union of India, with hundreds of millions of native speakers.",
]

def create_synthetic_benchmark_pdf(path: Path, num_pages: int = 10) -> Path:
    """Create a multi-page test PDF with realistic layout if no test file is provided."""
    doc = pymupdf.open()
    for p in range(num_pages):
        page = doc.new_page(width=595, height=842)  # A4
        text_block = f"Document Page {p + 1}\n\n"
        for i in range(6):
            text_block += SAMPLE_TEXTS[(p + i) % len(SAMPLE_TEXTS)] + "\n\n"
        page.insert_text((50, 70), text_block, fontsize=11)
    doc.save(str(path))
    doc.close()
    return path

def run_benchmark(pdf_path: str, src_lang: str, tgt_lang: str, speed_mode: str, max_pages: int):
    print("=" * 65)
    print("          AshTrans High-Speed PDF Translation Benchmark          ")
    print("=" * 65)

    engine = TranslationEngine()
    engine.load_model()
    print(f"Device        : {engine.device.upper()} ({engine.compute_type})")
    print(f"Source Lang   : {src_lang}")
    print(f"Target Lang   : {tgt_lang}")
    print(f"Speed Mode    : {speed_mode}")
    print(f"Target PDF    : {pdf_path}")

    doc = pymupdf.open(pdf_path)
    total_in_doc = len(doc)
    doc.close()
    pages_to_test = min(total_in_doc, max_pages) if max_pages > 0 else total_in_doc
    print(f"Pages to test : {pages_to_test} pages\n")

    print("-" * 65)
    print(f"{'Page':<8}{'Elapsed (s)':<15}{'Cur PPM':<12}{'ETA (s)':<12}")
    print("-" * 65)

    start_time = time.time()
    last_full_text = ""
    pages_done = 0

    generator = stream_translate_pdf(
        pdf_path=pdf_path,
        src_lang=src_lang,
        tgt_lang=tgt_lang,
        translator=engine,
        speed_mode=speed_mode,
        chunk_size=10,
    )

    for update in generator:
        pages_done = update["page_num"]
        elapsed = update["elapsed_seconds"]
        ppm = update["pages_per_minute"]
        eta = update["eta_seconds"]
        last_full_text = update["full_text"]

        print(f"{pages_done:<8}{elapsed:<15.2f}{ppm:<12.1f}{eta:<12.1f}")
        if max_pages > 0 and pages_done >= max_pages:
            break

    total_time = time.time() - start_time
    avg_ppm = (pages_done / total_time) * 60.0 if total_time > 0 else 0.0
    sec_per_page = total_time / pages_done if pages_done > 0 else 0.0

    print("=" * 65)
    print("                       BENCHMARK RESULTS                         ")
    print("=" * 65)
    print(f"Total Pages Processed   : {pages_done}")
    print(f"Total Time Taken        : {total_time:.2f} seconds")
    print(f"Average Seconds / Page  : {sec_per_page:.2f} s/page")
    print(f"Throughput              : {avg_ppm:.1f} Pages Per Minute (PPM)")
    print(f"Estimated 100-page time : {(100 * sec_per_page) / 60:.1f} minutes")
    print("=" * 65)

    print("\nSample Output Snippet (Page 1):")
    snippet = last_full_text[:400] + ("..." if len(last_full_text) > 400 else "")
    print(snippet)

def main():
    parser = argparse.ArgumentParser(description="AshTrans Translation Benchmark")
    parser.add_argument("pdf", nargs="?", default=None, help="Path to PDF file to test")
    parser.add_argument("--pages", type=int, default=10, help="Number of pages to test (default: 10)")
    parser.add_argument("--src", default="English", help="Source language (default: English)")
    parser.add_argument("--tgt", default="Malayalam", help="Target language (default: Malayalam)")
    parser.add_argument("--mode", default="Fast", choices=["Fast", "Best quality"], help="Speed mode")
    args = parser.parse_args()

    pdf_file = args.pdf
    if not pdf_file or not Path(pdf_file).exists():
        temp_pdf = Path(tempfile.mkdtemp()) / "benchmark_sample.pdf"
        print(f"No PDF file specified or found. Generating synthetic {args.pages}-page test PDF...")
        create_synthetic_benchmark_pdf(temp_pdf, num_pages=args.pages)
        pdf_file = str(temp_pdf)

    run_benchmark(pdf_file, args.src, args.tgt, args.mode, args.pages)

if __name__ == "__main__":
    main()
