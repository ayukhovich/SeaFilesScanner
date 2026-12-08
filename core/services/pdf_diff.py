"""On-demand visual PDF diff generation with disk/db caching."""
from __future__ import annotations

import logging
import shutil
import subprocess
import tempfile
from pathlib import Path

try:
    from PIL import Image, ImageChops
except Exception:  # pragma: no cover - optional runtime dependency
    Image = None
    ImageChops = None

from core import repo
from core.services.storage import existing_path
from settings import settings

logger = logging.getLogger(__name__)


class PdfDiffError(ValueError):
    """Raised when a visual PDF diff cannot be produced."""


def _render_pdf_pages(pdf_path: Path, out_dir: Path, dpi: int = 144) -> list[Path]:
    prefix = out_dir / "page"
    cmd = ["pdftoppm", "-png", "-r", str(dpi), str(pdf_path), str(prefix)]
    try:
        subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except FileNotFoundError as exc:
        raise PdfDiffError("pdftoppm is not available on server") from exc
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or b"").decode("utf-8", errors="replace").strip()
        raise PdfDiffError(f"failed to render PDF: {detail or exc}") from exc
    pages = sorted(out_dir.glob("page-*.png"), key=lambda p: _page_index(p.name))
    if not pages:
        raise PdfDiffError("PDF rendering produced no pages")
    return pages


def _page_index(name: str) -> int:
    # page-1.png, page-12.png
    try:
        return int(Path(name).stem.split("-")[-1])
    except Exception:
        return 0


def _require_pillow() -> None:
    if Image is None or ImageChops is None:
        raise PdfDiffError("Pillow is not installed on server")


def _load_rgb(path: Path | None, size: tuple[int, int] | None = None):
    _require_pillow()
    if path and path.exists():
        img = Image.open(path).convert("RGB")
        img.load()
        return img
    w, h = size or (1240, 1754)
    return Image.new("RGB", (w, h), "white")


def _diff_images(left, right):
    w = max(left.width, right.width)
    h = max(left.height, right.height)
    la = Image.new("RGB", (w, h), "white")
    la.paste(left, (0, 0))
    ra = Image.new("RGB", (w, h), "white")
    ra.paste(right, (0, 0))

    diff = ImageChops.difference(la, ra)
    mask_l = diff.convert("L").point(lambda p: 255 if p > 30 else 0)

    # highlight changed regions on right side (red overlay)
    base = ra.convert("RGBA")
    overlay = Image.new("RGBA", (w, h), (220, 30, 30, 0))
    alpha = mask_l.point(lambda p: 110 if p else 0)
    overlay.putalpha(alpha)
    out = Image.alpha_composite(base, overlay).convert("RGB")
    return out


def _compose_diff_pdf(left_pdf: Path, right_pdf: Path, out_path: Path) -> None:
    _require_pillow()
    with tempfile.TemporaryDirectory(prefix="pdfdiff-") as tmp:
        tmp_path = Path(tmp)
        left_dir = tmp_path / "left"
        right_dir = tmp_path / "right"
        left_dir.mkdir()
        right_dir.mkdir()
        left_pages = _render_pdf_pages(left_pdf, left_dir)
        right_pages = _render_pdf_pages(right_pdf, right_dir)
        count = max(len(left_pages), len(right_pages))
        images: list[Image.Image] = []
        for i in range(count):
            lp = left_pages[i] if i < len(left_pages) else None
            rp = right_pages[i] if i < len(right_pages) else None
            if lp and rp:
                li = _load_rgb(lp)
                ri = _load_rgb(rp)
            elif lp:
                li = _load_rgb(lp)
                ri = _load_rgb(None, li.size)
            else:
                ri = _load_rgb(rp)
                li = _load_rgb(None, ri.size)
            images.append(_diff_images(li, ri))

        out_path.parent.mkdir(parents=True, exist_ok=True)
        first, rest = images[0], images[1:]
        first.save(out_path, format="PDF", save_all=True, append_images=rest)


def _pdf_for_source(source_row: dict) -> tuple[dict | None, Path | None]:
    pdf = repo.get_processed_pdf_for_source(source_row)
    local = existing_path(pdf.get("local_path")) if pdf else None
    return pdf, local


def get_or_create_diff(left_source_id: int, right_source_id: int) -> dict:
    """Return diff info, generating and caching visual PDF diff on first request."""
    left_id = int(left_source_id)
    right_id = int(right_source_id)
    if left_id == right_id:
        raise PdfDiffError("select two different versions")

    left = repo.get_source_by_id(left_id)
    right = repo.get_source_by_id(right_id)
    if not left or not right:
        raise PdfDiffError("version not found")
    if left.get("path_in_seafile") != right.get("path_in_seafile"):
        raise PdfDiffError("versions belong to different files")

    # cache hit
    cached = repo.get_pdf_diff(left_id, right_id)
    if cached:
        local = existing_path(cached.get("local_path"))
        if local:
            cached["local_path_resolved"] = str(local)
            return cached
        # stale record/file missing: remove and regenerate
        try:
            repo.delete_pdf_diff(int(cached["id"]))
        except Exception:
            logger.warning("Could not delete stale pdf diff record %s", cached.get("id"))

    left_pdf, left_pdf_path = _pdf_for_source(left)
    right_pdf, right_pdf_path = _pdf_for_source(right)
    if not left_pdf_path or not right_pdf_path:
        raise PdfDiffError("PDF is not available for one of the selected versions")

    diff_dir = settings.download_dir / "diffs"
    diff_dir.mkdir(parents=True, exist_ok=True)
    out_path = diff_dir / f"diff_{left_id}_{right_id}.pdf"

    _compose_diff_pdf(left_pdf_path, right_pdf_path, out_path)

    diff_id = repo.save_pdf_diff(
        left_id,
        right_id,
        left_pdf.get("id") if left_pdf else None,
        right_pdf.get("id") if right_pdf else None,
        str(out_path),
    )
    row = repo.get_pdf_diff(left_id, right_id) or {
        "id": diff_id,
        "left_source_id": left_id,
        "right_source_id": right_id,
        "left_pdf_id": left_pdf.get("id") if left_pdf else None,
        "right_pdf_id": right_pdf.get("id") if right_pdf else None,
        "local_path": str(out_path),
    }
    row["local_path_resolved"] = str(out_path)
    return row
