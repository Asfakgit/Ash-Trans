import os
from pathlib import Path

import gradio as gr

from src.config import LANGUAGES, MAX_INPUT_CHARS, MAX_PDF_PAGES
from src.exporter import create_translated_txt
from src.pdf_processor import extract_text_from_pdf
from src.translator import TranslationEngine

BASE_DIR = Path(__file__).resolve().parent
ASSETS_DIR = BASE_DIR / "assets"
ICONS_DIR = ASSETS_DIR / "icons"
UI_DIR = BASE_DIR / "ui"

# Files under assets/ are served at /gradio_api/file=assets/...
# (paths resolve against the working directory, which __main__ pins to BASE_DIR).
gr.set_static_paths([str(ASSETS_DIR)])

APP_NAME = "AshTrans"
APP_TAGLINE = "Text & PDF Translator"
APP_DESCRIPTION = (
    "Translate text and PDF documents between English, Malayalam, Arabic and Hindi "
    "with neural machine translation and OCR for scanned pages."
)

# Display name in the language's own script + ISO 639-1 code (for the lang attribute)
NATIVE_NAMES = {
    "English": ("English", "en"),
    "Malayalam": ("മലയാളം", "ml"),
    "Arabic": ("العربية", "ar"),
    "Hindi": ("हिन्दी", "hi"),
}

# Core translation engine (model loads lazily on first translation)
engine = TranslationEngine()


def icon_url(name: str) -> str:
    return f"gradio_api/file=assets/icons/{name}"


# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------
def switch_mode(selected_mode):
    """Toggle visibility between Text and PDF modes."""
    is_text = selected_mode == "Text"
    return gr.update(visible=is_text), gr.update(visible=not is_text)


def is_rtl(lang_name):
    return LANGUAGES.get(lang_name, {}).get("direction", "ltr") == "rtl"


def update_directions(src_lang, tgt_lang):
    """Right-to-left layout for Arabic input/output boxes."""
    return (
        gr.update(rtl=is_rtl(src_lang)),
        gr.update(rtl=is_rtl(tgt_lang)),
        gr.update(rtl=is_rtl(tgt_lang)),
    )


def swap_languages(src, tgt, source_text, translated_text):
    """Swap languages; if a translation exists, flip the texts too."""
    if translated_text and translated_text.strip():
        return tgt, src, translated_text, source_text
    return tgt, src, source_text, translated_text


def handle_text_translation(text, src_lang, tgt_lang, progress=gr.Progress()):
    """Translate raw text input."""
    if not text or not text.strip():
        gr.Warning("Type or paste some text to translate.")
        return ""

    if src_lang == tgt_lang:
        return text

    def on_progress(p, msg):
        progress(p, desc=msg)

    return engine.translate(
        text=text,
        src_lang=src_lang,
        tgt_lang=tgt_lang,
        progress_callback=on_progress,
    )


def handle_pdf_translation(file_obj, src_lang, tgt_lang, progress=gr.Progress()):
    """Translate uploaded PDF and prepare downloadable txt."""
    hidden = gr.update(visible=False)
    if file_obj is None:
        gr.Warning("Upload a PDF file first.")
        return "", hidden

    file_path = file_obj if isinstance(file_obj, str) else getattr(file_obj, "name", "")
    if not file_path or not file_path.lower().endswith(".pdf"):
        gr.Warning("Only PDF files are supported.")
        return "", hidden

    def on_progress(p, msg):
        progress(p, desc=msg)

    try:
        raw_text = extract_text_from_pdf(
            pdf_path=file_path,
            src_lang=src_lang,
            progress_callback=on_progress,
        )

        if not raw_text or not raw_text.strip():
            gr.Warning("No readable text found in this PDF.")
            return "", hidden

        translated = engine.translate(
            text=raw_text,
            src_lang=src_lang,
            tgt_lang=tgt_lang,
            progress_callback=on_progress,
        )

        txt_file = create_translated_txt(translated)
        return translated, gr.update(value=txt_file, visible=True)

    except Exception as e:
        raise gr.Error(f"Could not process this PDF: {e}")


def html_block(value, **kwargs):
    """gr.HTML without Gradio's prose styles (our stylesheet owns the look)."""
    return gr.HTML(value, apply_default_css=False, **kwargs)


def busy(label):
    return lambda: gr.update(value=label, interactive=False)


def ready(label):
    return lambda: gr.update(value=label, interactive=True)


# ---------------------------------------------------------------------------
# Static HTML fragments
# ---------------------------------------------------------------------------
SUN_ICON = (
    '<svg class="at-icon-sun" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="4.2"/>'
    '<path d="M12 2.5v2M12 19.5v2M4.6 4.6l1.4 1.4M18 18l1.4 1.4M2.5 12h2M19.5 12h2M4.6 19.4 6 18M18 6l1.4-1.4"/></svg>'
)
MOON_ICON = (
    '<svg class="at-icon-moon" viewBox="0 0 24 24" aria-hidden="true">'
    '<path d="M20.5 14.2A8.5 8.5 0 0 1 9.8 3.5a8.5 8.5 0 1 0 10.7 10.7Z"/></svg>'
)


def header_html():
    return f"""
<header class="at-header">
  <a class="at-brand" href="./" aria-label="{APP_NAME} home">
    <img class="at-brand-logo" src="{icon_url('logo-128.png')}" alt="" width="40" height="40" />
    <span class="at-brand-text">
      <span class="at-brand-name">{APP_NAME}</span>
      <span class="at-brand-tag">{APP_TAGLINE}</span>
    </span>
  </a>
  <button id="at-theme-toggle" class="at-icon-btn" type="button" aria-label="Toggle dark mode" title="Toggle theme">
    {SUN_ICON}{MOON_ICON}
  </button>
</header>
"""


def hero_html():
    pills = []
    for name in LANGUAGES:
        native, code = NATIVE_NAMES.get(name, (name, ""))
        english = f"<small>{name}</small>" if native != name else ""
        pills.append(
            f'<span class="at-lang-pill"><b lang="{code}" dir="auto">{native}</b>{english}</span>'
        )
    pills = "".join(pills)
    return f"""
<section class="at-hero">
  <div class="at-hero-art" aria-hidden="true">
    <span class="at-hero-glow"></span>
    <img src="{icon_url('logo-256.png')}" alt="" width="128" height="128" />
  </div>
  <div class="at-hero-copy">
    <span class="at-eyebrow"><span class="at-dot"></span>Neural translation · NLLB-200</span>
    <h1>Translate text &amp; PDFs <span class="at-grad">across languages</span></h1>
    <p>Accurate translation between English, Malayalam, Arabic and Hindi, with OCR for scanned documents.</p>
    <div class="at-lang-pills">{pills}</div>
  </div>
</section>
"""


def pane_title(label, kind):
    return f'<div class="at-pane-title"><span class="at-pane-dot at-pane-dot-{kind}"></span>{label}</div>'


def empty_state_html(title, hint):
    return f"""
<div class="at-empty-inner">
  <img src="{icon_url('logo-128.png')}" alt="" width="64" height="64" />
  <strong>{title}</strong>
  <span>{hint}</span>
</div>
"""


def input_footer_html():
    return f"""
<div class="at-pane-foot">
  <span id="at-char-count" aria-live="polite">0 / {MAX_INPUT_CHARS:,}</span>
  <span class="at-kbd-hint"><kbd>Ctrl</kbd><span>+</span><kbd>Enter</kbd></span>
</div>
"""


def upload_hint_html():
    return f"""
<div class="at-upload-hint">
  <span><i></i>PDF only</span>
  <span><i></i>Up to {MAX_PDF_PAGES} pages</span>
  <span><i></i>Scanned pages via OCR</span>
</div>
"""


def features_footer_html():
    return f"""
<section class="at-features" aria-label="Highlights">
  <article class="at-feature">
    <span class="at-feature-icon at-fi-lang" aria-hidden="true"></span>
    <h3>4 languages, 12 directions</h3>
    <p>English, Malayalam, Arabic and Hindi in any direction, with right-to-left layout for Arabic.</p>
  </article>
  <article class="at-feature">
    <span class="at-feature-icon at-fi-ocr" aria-hidden="true"></span>
    <h3>Smart PDF reading</h3>
    <p>Digital text is extracted directly; scanned pages fall back to Tesseract OCR.</p>
  </article>
  <article class="at-feature">
    <span class="at-feature-icon at-fi-open" aria-hidden="true"></span>
    <h3>Open models, no external APIs</h3>
    <p>Runs Meta's open NLLB-200 model on this server. Your text is not sent to third parties.</p>
  </article>
</section>
<footer class="at-footer">
  <img src="{icon_url('logo-128.png')}" alt="" width="24" height="24" />
  <span><b>{APP_NAME}</b> · Powered by NLLB-200 &amp; Tesseract OCR</span>
</footer>
"""


def head_html():
    font_css = (
        "https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800"
        "&family=Noto+Sans+Malayalam:wght@400;500;600;700"
        "&family=Noto+Sans+Arabic:wght@400;500;600;700"
        "&family=Noto+Sans+Devanagari:wght@400;500;600;700&display=swap"
    )
    script = (UI_DIR / "app.js").read_text(encoding="utf-8")
    title = f"{APP_NAME} · {APP_TAGLINE}"
    return f"""
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover" />
<meta name="description" content="{APP_DESCRIPTION}" />
<meta name="theme-color" content="#f4f7f5" />
<meta name="color-scheme" content="light dark" />
<meta name="mobile-web-app-capable" content="yes" />
<meta name="apple-mobile-web-app-capable" content="yes" />
<meta name="apple-mobile-web-app-title" content="{APP_NAME}" />
<meta name="apple-mobile-web-app-status-bar-style" content="default" />
<meta name="application-name" content="{APP_NAME}" />
<link rel="icon" type="image/png" sizes="32x32" href="{icon_url('favicon-32.png')}" />
<link rel="icon" type="image/png" sizes="16x16" href="{icon_url('favicon-16.png')}" />
<link rel="apple-touch-icon" sizes="180x180" href="{icon_url('apple-touch-icon.png')}" />
<meta property="og:title" content="{title}" />
<meta property="og:description" content="{APP_DESCRIPTION}" />
<meta property="og:image" content="{icon_url('og-image.png')}" />
<meta name="twitter:title" content="{title}" />
<meta name="twitter:description" content="{APP_DESCRIPTION}" />
<meta name="twitter:image" content="{icon_url('og-image.png')}" />
<link rel="preconnect" href="https://fonts.googleapis.com" />
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
<link rel="stylesheet" href="{font_css}" />
<script>{script}</script>
"""


def build_theme():
    return gr.themes.Base(
        primary_hue=gr.themes.colors.green,
        secondary_hue=gr.themes.colors.sky,
        neutral_hue=gr.themes.colors.gray,
        radius_size=gr.themes.sizes.radius_lg,
        font=["Inter", "Noto Sans Malayalam", "Noto Sans Arabic", "Noto Sans Devanagari",
              "system-ui", "sans-serif"],
    ).set(
        body_background_fill="#f4f7f5",
        body_background_fill_dark="#060a08",
        button_primary_background_fill="#15803d",
        button_primary_background_fill_dark="#15803d",
        button_primary_text_color="#ffffff",
        button_primary_text_color_dark="#ffffff",
    )


# ---------------------------------------------------------------------------
# Layout
# ---------------------------------------------------------------------------
def create_ui():
    lang_names = list(LANGUAGES.keys())

    with gr.Blocks(title=f"{APP_NAME} · {APP_TAGLINE}") as demo:
        html_block(header_html(), elem_classes=["at-header-wrap"])
        html_block(hero_html(), elem_classes=["at-hero-wrap"])

        with gr.Column(elem_classes=["at-workspace"]):
            mode_toggle = gr.Radio(
                choices=["Text", "PDF"],
                value="Text",
                show_label=False,
                container=False,
                elem_id="at-mode",
                elem_classes=["at-segmented"],
            )

            with gr.Row(elem_classes=["at-langbar"], equal_height=False):
                src_dropdown = gr.Dropdown(
                    choices=lang_names,
                    value="English",
                    label="From",
                    filterable=False,
                    scale=1,
                    min_width=0,
                    elem_id="at-src",
                    elem_classes=["at-lang-select"],
                )
                swap_btn = gr.Button(
                    "Swap languages",
                    scale=0,
                    min_width=0,
                    elem_id="at-swap",
                    elem_classes=["at-swap"],
                )
                tgt_dropdown = gr.Dropdown(
                    choices=lang_names,
                    value="Malayalam",
                    label="To",
                    filterable=False,
                    scale=1,
                    min_width=0,
                    elem_id="at-tgt",
                    elem_classes=["at-lang-select"],
                )

            # -------------------------------------------------------------
            # Text mode
            # -------------------------------------------------------------
            with gr.Column(visible=True, elem_classes=["at-mode-section"]) as text_section:
                with gr.Row(elem_classes=["at-panes"], equal_height=True):
                    with gr.Column(elem_classes=["at-pane", "at-pane-in"], min_width=0):
                        with gr.Row(elem_classes=["at-pane-head"]):
                            html_block(pane_title("Source text", "in"))
                            clear_btn = gr.Button(
                                "Clear",
                                size="sm",
                                scale=0,
                                min_width=0,
                                elem_id="at-clear",
                                elem_classes=["at-ghost-btn", "at-clear-btn"],
                            )
                        text_input = gr.Textbox(
                            lines=7,
                            max_lines=20,
                            max_length=MAX_INPUT_CHARS,
                            placeholder="Type or paste text…",
                            show_label=False,
                            container=False,
                            elem_id="at-text-input",
                        )
                        html_block(input_footer_html())

                    with gr.Column(elem_classes=["at-pane", "at-pane-out"], min_width=0):
                        with gr.Row(elem_classes=["at-pane-head"]):
                            html_block(pane_title("Translation", "out"))
                            gr.Button(
                                "Copy",
                                size="sm",
                                scale=0,
                                min_width=0,
                                elem_id="at-copy-text",
                                elem_classes=["at-ghost-btn", "at-copy-btn"],
                            )
                        text_output = gr.Textbox(
                            lines=7,
                            max_lines=20,
                            placeholder=" ",
                            show_label=False,
                            container=False,
                            interactive=False,
                            elem_id="at-text-output",
                        )
                        html_block(
                            empty_state_html("Your translation appears here",
                                             "Type something and press Translate"),
                            elem_classes=["at-empty"],
                        )

                with gr.Row(elem_classes=["at-cta-row"]):
                    text_translate_btn = gr.Button(
                        "Translate",
                        variant="primary",
                        size="lg",
                        elem_id="at-translate-btn",
                        elem_classes=["at-cta"],
                    )

            # -------------------------------------------------------------
            # PDF mode
            # -------------------------------------------------------------
            with gr.Column(visible=False, elem_classes=["at-mode-section"]) as pdf_section:
                with gr.Row(elem_classes=["at-panes"], equal_height=True):
                    with gr.Column(elem_classes=["at-pane", "at-pane-upload"], min_width=0):
                        with gr.Row(elem_classes=["at-pane-head"]):
                            html_block(pane_title("Document", "in"))
                        pdf_upload = gr.File(
                            file_types=[".pdf"],
                            file_count="single",
                            show_label=False,
                            container=False,
                            height=220,
                            elem_id="at-pdf-upload",
                        )
                        html_block(upload_hint_html())

                    with gr.Column(elem_classes=["at-pane", "at-pane-out"], min_width=0):
                        with gr.Row(elem_classes=["at-pane-head"]):
                            html_block(pane_title("Translation", "out"))
                            gr.Button(
                                "Copy",
                                size="sm",
                                scale=0,
                                min_width=0,
                                elem_id="at-copy-pdf",
                                elem_classes=["at-ghost-btn", "at-copy-btn"],
                            )
                        pdf_output = gr.Textbox(
                            lines=7,
                            max_lines=20,
                            placeholder=" ",
                            show_label=False,
                            container=False,
                            interactive=False,
                            elem_id="at-pdf-output",
                        )
                        html_block(
                            empty_state_html("Translated document appears here",
                                             "Upload a PDF and press Translate PDF"),
                            elem_classes=["at-empty"],
                        )
                        pdf_download_btn = gr.DownloadButton(
                            "Download .txt",
                            visible=False,
                            elem_id="at-download",
                            elem_classes=["at-download-btn"],
                        )

                with gr.Row(elem_classes=["at-cta-row"]):
                    pdf_translate_btn = gr.Button(
                        "Translate PDF",
                        variant="primary",
                        size="lg",
                        elem_id="at-translate-pdf-btn",
                        elem_classes=["at-cta"],
                    )

        html_block(features_footer_html(), elem_classes=["at-bottom-wrap"])

        # -----------------------------------------------------------------
        # Events
        # -----------------------------------------------------------------
        mode_toggle.change(
            fn=switch_mode,
            inputs=[mode_toggle],
            outputs=[text_section, pdf_section],
            queue=False,
        )

        swap_btn.click(
            fn=swap_languages,
            inputs=[src_dropdown, tgt_dropdown, text_input, text_output],
            outputs=[src_dropdown, tgt_dropdown, text_input, text_output],
            queue=False,
        )

        for dropdown in (src_dropdown, tgt_dropdown):
            dropdown.change(
                fn=update_directions,
                inputs=[src_dropdown, tgt_dropdown],
                outputs=[text_input, text_output, pdf_output],
                queue=False,
            )

        clear_btn.click(fn=lambda: ("", ""), outputs=[text_input, text_output], queue=False)

        text_translate_btn.click(
            fn=busy("Translating…"), outputs=[text_translate_btn], queue=False
        ).then(
            fn=handle_text_translation,
            inputs=[text_input, src_dropdown, tgt_dropdown],
            outputs=[text_output],
        ).then(
            fn=ready("Translate"), outputs=[text_translate_btn], queue=False
        )

        pdf_translate_btn.click(
            fn=busy("Translating PDF…"), outputs=[pdf_translate_btn], queue=False
        ).then(
            fn=handle_pdf_translation,
            inputs=[pdf_upload, src_dropdown, tgt_dropdown],
            outputs=[pdf_output, pdf_download_btn],
        ).then(
            fn=ready("Translate PDF"), outputs=[pdf_translate_btn], queue=False
        )

        pdf_upload.clear(
            fn=lambda: ("", gr.update(visible=False)),
            outputs=[pdf_output, pdf_download_btn],
            queue=False,
        )

    return demo


def launch_kwargs():
    return dict(
        theme=build_theme(),
        css=(UI_DIR / "styles.css").read_text(encoding="utf-8"),
        head=head_html(),
        favicon_path=str(ICONS_DIR / "icon-512.png"),
        pwa=True,
    )


if __name__ == "__main__":
    os.chdir(BASE_DIR)
    app = create_ui()
    app.launch(
        server_name="0.0.0.0",
        server_port=7860,
        share=False,
        **launch_kwargs(),
    )
