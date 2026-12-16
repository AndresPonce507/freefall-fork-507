"""The only file kinds a spoken `open "<path>"` may start (mirrored by OpenTarget.documentTypes in the Swift app)."""

from __future__ import annotations

DOCUMENT_TYPES = frozenset({
    "pdf", "rtf", "txt", "md", "csv", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "pages", "numbers", "key", "odt", "ods", "odp",
    "png", "jpg", "jpeg", "gif", "heic", "tif", "tiff", "bmp", "webp", "mp3", "m4a", "wav", "aac", "aiff", "flac", "mp4", "mov", "m4v",
})


def is_foreign_file(target: str) -> bool:
    """A path whose last part has an extension that is not a plain document: a script, program, link or macro file."""
    t = target.strip()
    if not t.startswith(("/", "~")):
        return False
    name = t.rstrip("/").rsplit("/", 1)[-1]
    stem, dot, ext = name.rpartition(".")
    return bool(dot and stem and ext.lower() not in DOCUMENT_TYPES)
