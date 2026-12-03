"""Supabase Storage (bucket privado). Imagens recomprimidas no servidor; nada gravado em disco."""
import io, os, uuid, datetime
import requests
from PIL import Image, ImageOps

MAX_SIDE = 1280
MAX_UPLOAD = 8 * 1024 * 1024
_session = requests.Session()


class StorageError(Exception):
    pass


def _cfg():
    url, key = os.getenv("SUPABASE_URL", "").rstrip("/"), os.getenv("SUPABASE_SERVICE_KEY", "")
    if not url or not key:
        raise StorageError("Storage não configurado (SUPABASE_URL / SUPABASE_SERVICE_KEY).")
    return url, key, os.getenv("SUPABASE_BUCKET", "pioh")


def compress(raw):
    if len(raw) > MAX_UPLOAD:
        raise StorageError("Imagem acima de 8 MB.")
    try:
        im = Image.open(io.BytesIO(raw))
        im.draft("RGB", (MAX_SIDE, MAX_SIDE))
        im = ImageOps.exif_transpose(im).convert("RGB")
    except Exception:
        raise StorageError("Arquivo não é uma imagem válida.")
    im.thumbnail((MAX_SIDE, MAX_SIDE))
    out = io.BytesIO()
    im.save(out, "JPEG", quality=72, optimize=True, progressive=True)
    im.close()
    return out.getvalue()


def upload_image(raw, folder):
    url, key, bucket = _cfg()
    data = compress(raw)
    path = f"{folder}/{datetime.date.today():%Y/%m}/{uuid.uuid4().hex}.jpg"
    r = _session.post(f"{url}/storage/v1/object/{bucket}/{path}", data=data, timeout=30,
                      headers={"Authorization": f"Bearer {key}", "apikey": key, "Content-Type": "image/jpeg",
                               "x-upsert": "false", "Cache-Control": "max-age=31536000"})
    if r.status_code >= 300:
        raise StorageError(f"Falha no upload ({r.status_code}).")
    return path


def signed_url(path, expires=3600):
    url, key, bucket = _cfg()
    r = _session.post(f"{url}/storage/v1/object/sign/{bucket}/{path}", json={"expiresIn": expires}, timeout=15,
                      headers={"Authorization": f"Bearer {key}", "apikey": key})
    if r.status_code >= 300:
        raise StorageError("Imagem indisponível.")
    return f"{url}/storage/v1{r.json()['signedURL']}"
