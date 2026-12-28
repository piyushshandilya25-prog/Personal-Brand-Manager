"""Turn uploaded files into plain text. v1 supports docs, text, images (video/links deferred, D6)."""
import base64
from pathlib import Path

DOC_EXT = {".pdf", ".docx", ".pptx", ".txt", ".md"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".webm", ".ogg", ".mp4a"}
BLOCKED_EXT = {".mp4", ".mov", ".avi", ".mkv"}  # video is deferred


class UnsupportedFile(ValueError):
    pass


def classify(filename: str) -> str:
    ext = Path(filename).suffix.lower()
    if ext in BLOCKED_EXT:
        raise UnsupportedFile("Video upload is not supported yet.")
    if ext in DOC_EXT:
        return "doc"
    if ext in IMAGE_EXT:
        return "image"
    if ext in AUDIO_EXT:
        return "voice"
    raise UnsupportedFile(f"Unsupported file type: {ext or 'unknown'}")


def extract_text(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in (".txt", ".md"):
        return path.read_text(encoding="utf-8", errors="replace")
    if ext == ".pdf":
        from pypdf import PdfReader
        return "\n".join((p.extract_text() or "") for p in PdfReader(str(path)).pages)
    if ext == ".docx":
        import docx
        d = docx.Document(str(path))
        parts = [p.text for p in d.paragraphs]
        for t in d.tables:
            for row in t.rows:
                parts.append(" | ".join(c.text for c in row.cells))
        return "\n".join(parts)
    if ext == ".pptx":
        from pptx import Presentation
        out = []
        for i, slide in enumerate(Presentation(str(path)).slides, 1):
            out.append(f"[Slide {i}]")
            for shape in slide.shapes:
                if shape.has_text_frame:
                    out.append(shape.text_frame.text)
        return "\n".join(out)
    raise UnsupportedFile(f"Cannot extract text from {ext}")


def image_b64(path: Path) -> tuple[str, str]:
    mime = {".png": "image/png", ".webp": "image/webp", ".gif": "image/gif"}.get(
        path.suffix.lower(), "image/jpeg")
    return base64.b64encode(path.read_bytes()).decode(), mime


def chunk(text: str, size: int) -> list[str]:
    """Split on paragraph boundaries into chunks of at most ~size chars."""
    text = text.strip()
    if len(text) <= size:
        return [text] if text else []
    chunks, cur = [], ""
    for para in text.split("\n"):
        while len(para) > size:  # a single very long line
            if cur:
                chunks.append(cur)
                cur = ""
            chunks.append(para[:size])
            para = para[size:]
        if len(cur) + len(para) + 1 > size and cur:
            chunks.append(cur)
            cur = ""
        cur += para + "\n"
    if cur.strip():
        chunks.append(cur)
    return chunks
