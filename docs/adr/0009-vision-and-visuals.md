# ADR-0009: Vision & visuals (local vision model, Mermaid diagrams, optional image generation)

- **Status:** Accepted (M8; implements M0 §7.2 and §7.6)

## What was built
| Capability | How | Model / dependency |
|---|---|---|
| Ask the mentor about an image (diagram, screenshot, whiteboard) | Upload → sanitise → attach to the next message → purpose `vision` | `qwen2.5vl:7b` via Ollama (Apache-2.0) |
| Diagrams in mentor answers | Mentor writes ```` ```mermaid ```` blocks; rendered client-side | `mermaid` 12.3.0 (MIT) |
| Scanned / image-only PDF resumes | pdfium renders ≤3 pages → vision model transcribes each page | `pypdfium2` (already present via pdfplumber) |
| Topic illustrations (optional) | Job → ComfyUI HTTP API → SDXL base | ComfyUI + SDXL, **not installed, off by default** |

## Decisions
1. **`vision` is a local-only purpose** (`ai_prefs.LOCAL_ONLY`), like resume analysis. Images
   (screenshots, scanned resumes) can contain PII that text redaction can't remove, so they
   never go to a cloud provider, even with consent. Tests put a fake cloud provider in the
   `vision` chain to prove that policy, not config, keeps it local.
2. **Every image is re-encoded** (`app/ai/images.sanitize`): magic-byte sniffing (PNG/JPEG/WebP
   only; SVG/PDF/GIF rejected), Pillow `verify()` + decompression-bomb cap (40 MP), EXIF
   orientation applied then **all metadata dropped** (GPS, camera), downscaled to 1600 px.
   Applied to user uploads, OCR page renders and generated images alike.
3. **Attachments are owner-only and single-use**: upload returns an id bound to user and
   conversation; it can be sent with exactly one message; files are served `private, no-store`,
   `nosniff`; deleted with the conversation or the account. Limit: 30 uploads/hour, 8 MB.
4. **Mixed conversations:** a message with an image is answered by the vision model; the next
   text-only message goes back to `mentor_chat` (fast text model, cloud if the user opted in).
   Only the current message carries image bytes; history stays text.
5. **Diagrams = Mermaid, not image generation.** Accurate, editable, instant and free.
   Rendered with `securityLevel: "strict"` (DOMPurify-sanitised SVG, no click/JS), lazily loaded
   (Mermaid is large), debounced while streaming, and falls back to the source on invalid code.
6. **OCR is a fallback**, triggered only by the existing "too little text" condition for PDFs
   (`LowTextError`). One call per page keeps the vision context small; the text then flows
   through the normal pipeline (normalise, cap, prompt-injection check). The analysis carries a
   warning to double-check names/dates/numbers, and `resumes.text_ocr` records the source.
   `RESUME_OCR_ENABLED=false` restores the old "please upload a text PDF" behaviour.
7. **Image generation is built but disabled** (`IMAGE_PROVIDER=none`). ComfyUI is GPL-3, so it
   is only ever driven as a separate process over HTTP. The prompt is **built server-side** from
   the topic and skill names (no free-form prompt box), with a negative prompt against text,
   faces and unsafe content. Before generating, local Ollama models are unloaded (`keep_alive: 0`)
   because the LLM and SDXL don't fit in 16 GB together (M0 risk R3). 20/day per user.

## Measured on the dev machine (qwen2.5vl:7b, 6 GB)
- Mentor image question (architecture diagram): correct components, ~10–20 s per answer.
- OCR of a skewed, scanned one-page resume: **8/8 lines word-perfect**, ~31 s including model load.
- Real-stack Playwright test: image → vision answer → Mermaid diagram rendered as SVG.

## Not done / needs approval
- Installing ComfyUI and SDXL (~7 GB weights, CreativeML OpenRAIL++-M use restrictions).
  To enable later: run ComfyUI on :8188 with `sd_xl_base_1.0.safetensors`, then set
  `IMAGE_PROVIDER=comfyui`. Measured quality and speed TBD.
- Vision answers don't stream token-by-token as quickly as text (the image is encoded first).
- OCR reads at most 3 pages (configurable); handwriting quality is untested.
