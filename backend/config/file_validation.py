"""Validador centralizado de archivos subidos (tamaño, extensión y magic bytes)."""

from pathlib import Path

from rest_framework.exceptions import ValidationError

DEFAULT_MAX_UPLOAD_BYTES = 15 * 1024 * 1024  # 15 MB
MAX_EQUIPO_PHOTO_BYTES = 10 * 1024 * 1024  # 10 MB

COMPROBANTE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp", ".pdf")
SPREADSHEET_EXTENSIONS = (".xlsx", ".xlsm", ".csv")
INVOICE_AI_EXTENSIONS = (".jpg", ".jpeg", ".png", ".pdf")
IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp", ".gif")

_CSV_FORBIDDEN_PREFIXES = (
    b"MZ",
    b"\x7fELF",
    b"\xca\xfe\xba\xbe",
    b"\xcf\xfa\xed\xfe",
    b"PK\x03\x04",
    b"%PDF-",
    b"\x89PNG",
    b"\xff\xd8\xff",
)


def _matches_magic(ext: str, head: bytes) -> bool:
    """Verifica que los primeros bytes del archivo coincidan con la extensión declarada."""
    if not head:
        return False
    if ext in (".jpg", ".jpeg"):
        return head.startswith(b"\xff\xd8\xff")
    if ext == ".png":
        return head.startswith(b"\x89PNG\r\n\x1a\n")
    if ext == ".webp":
        return len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    if ext == ".gif":
        return head.startswith((b"GIF87a", b"GIF89a"))
    if ext == ".pdf":
        return head.lstrip(b"\xef\xbb\xbf \t\r\n").startswith(b"%PDF-")
    if ext in (".xlsx", ".xlsm"):
        return head.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"))
    if ext == ".csv":
        if b"\x00" in head:
            return False
        return not any(head.startswith(sig) for sig in _CSV_FORBIDDEN_PREFIXES)
    return False


def validate_uploaded_file(
    uploaded_file,
    *,
    allowed_extensions,
    max_bytes: int = DEFAULT_MAX_UPLOAD_BYTES,
    field_name: str | None = "archivo",
) -> str:
    """
    Valida tamaño (sin leer todo a memoria), extensión permitida y firma real (magic bytes).
    Preserva el puntero de lectura del archivo y devuelve la extensión normalizada.
    """

    def _raise(msg: str) -> None:
        if field_name:
            raise ValidationError({field_name: msg})
        raise ValidationError(msg)

    if uploaded_file is None:
        _raise("Debes adjuntar un archivo.")

    file_size = getattr(uploaded_file, "size", None)
    if file_size is not None:
        if file_size <= 0:
            _raise("El archivo subido está vacío.")
        if file_size > max_bytes:
            max_mb = max_bytes // (1024 * 1024)
            _raise(f"El archivo excede el tamaño máximo permitido de {max_mb} MB.")

    allowed = {
        ext.lower() if ext.startswith(".") else f".{ext.lower()}"
        for ext in allowed_extensions
    }
    ext = Path(getattr(uploaded_file, "name", "") or "").suffix.lower()
    if ext not in allowed:
        _raise(f"Formato de archivo no permitido ({ext or 'sin extensión'}).")

    pos = None
    try:
        if hasattr(uploaded_file, "tell"):
            pos = uploaded_file.tell()
        if hasattr(uploaded_file, "seek"):
            uploaded_file.seek(0)
        head = uploaded_file.read(512)
    finally:
        if pos is not None and hasattr(uploaded_file, "seek"):
            uploaded_file.seek(pos)

    if not head:
        _raise("El archivo subido está vacío.")
    if not _matches_magic(ext, head):
        label = ext.upper().lstrip(".")
        _raise(f"El archivo no corresponde a un formato {label} válido o está corrupto.")

    return ext
