"""Local OCR and Portal HTML/Text extraction utilities (100% offline)."""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

_RAPID_OCR_INSTANCE: Any = None
_RAPID_OCR_TRIED = False


def _get_rapidocr():
    """Lazily initialize RapidOCR once to keep startup fast and offline."""
    global _RAPID_OCR_INSTANCE, _RAPID_OCR_TRIED
    if _RAPID_OCR_TRIED:
        return _RAPID_OCR_INSTANCE
    _RAPID_OCR_TRIED = True
    try:
        from rapidocr_onnxruntime import RapidOCR

        _RAPID_OCR_INSTANCE = RapidOCR()
    except Exception as exc:
        logger.warning("RapidOCR unavailable (%s); will use Windows OCR fallback.", exc)
        _RAPID_OCR_INSTANCE = None
    return _RAPID_OCR_INSTANCE


def _windows_winrt_ocr(image_path: Path) -> str:
    """Fallback to Windows built-in WinRT OCR via PowerShell (offline, zero extra binary)."""
    ps_script = f"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Media.Ocr, ContentType=WindowsRuntime]

function Await($WinRtTask, $ResultType) {{
    $asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{
        $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.IsGenericMethod
    }})[0].MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}}

$path = '{str(image_path).replace("'", "''")}'
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($path)) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if (-not $engine) {{
    $lang = New-Object Windows.Globalization.Language('en-US')
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
}}
$result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Write-Output $result.Text
"""
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=15,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()
    except Exception as exc:
        logger.debug("Windows WinRT OCR fallback failed: %s", exc)
    return ""


def extract_text_from_image(image_path: Path) -> str:
    """Run local OCR on an image file (RapidOCR primary, Windows WinRT OCR fallback)."""
    path = Path(image_path)
    if not path.exists():
        return ""

    ocr = _get_rapidocr()
    if ocr is not None:
        try:
            result, _ = ocr(str(path))
            if result:
                lines = [str(item[1]).strip() for item in result if len(item) >= 2 and str(item[1]).strip()]
                if lines:
                    return "\n".join(lines)
        except Exception as exc:
            logger.warning("RapidOCR failed on %s: %s", path.name, exc)

    return _windows_winrt_ocr(path)


def extract_text_from_html(html_content: str) -> dict[str, Any]:
    """Parse student portal HTML (including multi-row schedule/exam tables) into structured text & rows."""
    soup = BeautifulSoup(html_content, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()

    table_rows: list[list[str]] = []
    structured_lines: list[str] = []

    for table in soup.find_all("table"):
        headers: list[str] = []
        for tr in table.find_all("tr"):
            ths = [th.get_text(" ", strip=True) for th in tr.find_all("th")]
            tds = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
            if ths and not tds:
                headers = ths
                continue
            cells = tds or ths
            if any(cells):
                table_rows.append(cells)
                if headers and len(headers) == len(cells):
                    paired = " | ".join(f"{h}: {c}" for h, c in zip(headers, cells) if c)
                    structured_lines.append(paired)
                else:
                    structured_lines.append(" | ".join(c for c in cells if c))

    # Also grab non-table headings/paragraphs so context outside tables is preserved
    heading_lines: list[str] = []
    for tag in soup.find_all(["title", "h1", "h2", "h3", "h4", "p"]):
        if tag.find_parent("table") is None:
            txt = tag.get_text(" ", strip=True)
            if txt and txt not in heading_lines:
                heading_lines.append(txt)

    plain_text = soup.get_text("\n", strip=True)
    combined_text = "\n".join(structured_lines) if structured_lines else plain_text
    if structured_lines and heading_lines:
        prefix = "\n".join(heading_lines[:5])
        if prefix:
            combined_text = f"{prefix}\n{combined_text}"

    return {
        "raw_text": combined_text.strip(),
        "table_rows": table_rows,
    }


def read_text_file_safe(file_path: Path) -> str:
    """Decode local text/HTML files safely across UTF-8 and Windows encodings."""
    raw_bytes = Path(file_path).read_bytes()
    for enc in ("utf-8-sig", "utf-8", "cp1258", "cp1252", "latin-1"):
        try:
            return raw_bytes.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode("utf-8", errors="replace")
