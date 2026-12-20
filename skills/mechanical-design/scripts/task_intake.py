"""Stage 12D: Multi-format real course-design task intake (JSON/MD/TXT/DOCX/PDF/Image+OCR) & missing-parameter triage."""
from __future__ import annotations

import html
import json
import math
import re
import shutil
import subprocess
import tempfile
import unicodedata
from pathlib import Path
from typing import Any

import pymupdf as fitz
from docx import Document

_MATERIAL_PATTERNS: list[tuple[str, str]] = [
    (r"(?<![a-z0-9])20CrMnTi[钢_ ()、经]*(?:渗碳(?:淬火)?|淬火)", "20CrMnTi_渗碳淬火"),
    (r"(?<![a-z0-9])40Cr[钢_ ()、经]*调质", "40Cr_调质"),
    (r"(?<![a-z0-9])45[#号钢_ ()、经]*调质", "45钢_调质"),
    (r"(?<![a-z0-9])45[#号钢_ ()、经]*正火", "45钢_正火"),
]


def _ocr_image_windows(image_path: Path) -> tuple[str, str]:
    text, status = _ocr_once(image_path)
    # WinRT occasionally drops a short final percentage. Retry at another scale
    # and take only the missing suffix so a second OCR pass cannot change F/v/D.
    tail = re.search(r"(?:转\s*速|带\s*速)\s*误\s*差[\s:：<≤=±]*$", text)
    if tail:
        from PIL import Image

        with tempfile.TemporaryDirectory(prefix="task_ocr_") as td, Image.open(image_path) as im:
            retry = Path(td) / "scaled.png"
            im.resize((max(1, im.width * 3 // 4), max(1, im.height * 3 // 4))).save(retry)
            second, _ = _ocr_once(retry)
        compact = re.sub(r"\s+", "", unicodedata.normalize("NFKC", second))
        suffix = re.search(r"(?:转速|带速)误差([:<≤=±]*\d+(?:\.\d+)?%)$", compact)
        if suffix:
            text = text[:tail.start()] + suffix[0]
    return text, status


def _ocr_once(image_path: Path) -> tuple[str, str]:
    """Run offline Windows WinRT OCR (Windows.Media.Ocr) via PowerShell 5.1."""
    img_abs = str(image_path.resolve()).replace("'", "''")
    ps_script = f"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.IRandomAccessStream, Windows.Storage.Streams, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Media.Ocr, ContentType=WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Globalization, ContentType=WindowsRuntime]

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{ $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' }})[0]
function Await($op, $resultType) {{
    $netTask = $asTaskGeneric.MakeGenericMethod($resultType).Invoke($null, @($op))
    $netTask.Wait()
    return $netTask.Result
}}

$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync('{img_abs}')) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])

$engine = $null
foreach ($langTag in @('zh-Hans-CN', 'zh-Hans', 'en-US')) {{
    $lang = New-Object Windows.Globalization.Language($langTag)
    if ([Windows.Media.Ocr.OcrEngine]::IsLanguageSupported($lang)) {{
        $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
        if ($engine) {{ break }}
    }}
}}
if (-not $engine) {{
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
}}
if (-not $engine) {{
    throw 'NO_OCR_ENGINE'
}}
$res = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Write-Output $res.Text
"""
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=45,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip(), "winrt_ocr_ok"
        return "", f"winrt_ocr_empty_or_err:{proc.stderr.strip()[:160]}"
    except Exception as exc:
        return "", f"winrt_ocr_exception:{exc}"


def _read_docx_text(path: Path) -> str:
    doc = Document(path)
    lines = [a.text for a in doc.paragraphs if a.text.strip()]
    for t in doc.tables:
        for r in t.rows:
            lines.append(" ".join(c.text.strip() for c in r.cells if c.text.strip()))
    return "\n".join(lines)


def _decode_rtf_text(raw: bytes) -> str:
    text = raw.decode("ascii", errors="ignore")
    def _hex_sub(m: re.Match[str]) -> str:
        bs = bytes(int(h, 16) for h in re.findall(r"\\'([0-9a-fA-F]{2})", m.group(0)))
        return bs.decode("gb18030", errors="ignore")
    text = re.sub(r"(?:\\'[0-9a-fA-F]{2})+", _hex_sub, text)
    text = re.sub(r"\\u(-?\d+)\??", lambda m: chr(int(m.group(1)) & 0xFFFF), text)
    text = re.sub(r"\\(?:par|line|row)\b\s?", "\n", text)
    text = re.sub(r"\\(?:tab|cell)\b\s?", "\t", text)
    text = re.sub(r"\\[a-zA-Z]+-?\d*\s?", "", text)
    text = text.replace("{", "").replace("}", "")
    return "\n".join(ln.strip() for ln in text.splitlines() if ln.strip())


def _convert_doc_via_com(src: Path, dst_docx: Path) -> bool:
    src_s = str(src.resolve()).replace("'", "''")
    dst_s = str(dst_docx.resolve()).replace("'", "''")
    ps_script = f"""
$ErrorActionPreference = 'Stop'
foreach ($prog in @('Word.Application', 'KWPS.Application', 'WPS.Application')) {{
    $app = $null
    $doc = $null
    try {{
        $app = New-Object -ComObject $prog
        $app.Visible = $false
        try {{ $app.DisplayAlerts = 0 }} catch {{}}
        $doc = $app.Documents.Open('{src_s}', $false, $true, $false)
        try {{
            $doc.SaveAs2('{dst_s}', 16)
        }} catch {{
            $doc.SaveAs('{dst_s}', 16)
        }}
        if (Test-Path '{dst_s}') {{ exit 0 }}
    }} catch {{
    }} finally {{
        if ($doc) {{ try {{ $doc.Close($false) }} catch {{}} }}
        if ($app) {{ try {{ $app.Quit() }} catch {{}} }}
    }}
}}
exit 1
"""
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
        )
        return proc.returncode == 0 and dst_docx.is_file() and dst_docx.stat().st_size > 0
    except Exception:
        return False


def _extract_legacy_doc(path: Path) -> tuple[str, str]:
    raw = path.read_bytes()
    head = raw[:512].lstrip()
    head_l = head.lower()
    if raw.startswith(b"PK\x03\x04"):
        return _read_docx_text(path), "doc_zip_docx"
    if head_l.startswith((b"<html", b"<!doctype", b"<?xml")) or b"<w:worddocument" in raw[:4096].lower():
        txt = raw.decode("utf-8", errors="ignore")
        if "\ufffd" in raw.decode("utf-8", errors="replace"):
            txt = raw.decode("gb18030", errors="ignore")
        txt = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", txt, flags=re.IGNORECASE | re.DOTALL)
        txt = re.sub(r"<(?:br|/p|/div|/tr|/li)[^>]*>", "\n", txt, flags=re.IGNORECASE)
        txt = re.sub(r"<[^>]+>", " ", txt)
        return html.unescape(txt).strip(), "doc_html_text"
    if head_l.startswith(b"{\\rtf"):
        return _decode_rtf_text(raw), "rtf_direct"
    with tempfile.TemporaryDirectory(prefix="doc_conv_") as td:
        out_docx = Path(td) / "converted.docx"
        if _convert_doc_via_com(path, out_docx):
            return _read_docx_text(out_docx), "doc_com_docx"
        soffice = shutil.which("soffice") or shutil.which("libreoffice")
        if soffice:
            try:
                proc = subprocess.run(
                    [soffice, "--headless", "--convert-to", "docx", "--outdir", td, str(path.resolve())],
                    capture_output=True, text=True, timeout=60,
                )
                conv = Path(td) / (path.stem + ".docx")
                if proc.returncode == 0 and conv.is_file():
                    return _read_docx_text(conv), "doc_soffice_docx"
            except Exception:
                pass
    # Last-resort printable UTF-16LE scan for OLE2 binary .doc
    if raw.startswith(b"\xd0\xcf\x11\xe0"):
        u16 = raw.decode("utf-16le", errors="ignore")
        chunks = re.findall(r"[\u4e00-\u9fffA-Za-z0-9\s.,:;()\-+*/=±°%·Φφμ×]{8,}", u16)
        cleaned = "\n".join(c.strip() for c in chunks if c.strip())
        if len(cleaned) >= 20:
            return cleaned, "doc_ole_text_fallback"
    raise ValueError("无法直接解析旧版二进制 .doc 文件（本机未检测到 Word/WPS/LibreOffice），请用 Word/WPS 另存为 .docx 或 .pdf 后重新拖入。")


def extract_text_from_file(source_path: Path, ocr_text_override: str | None = None) -> tuple[str, str]:
    """Extract raw text from .md/.txt/.doc/.docx/.wps/.rtf/.pdf/.png/.jpg."""
    p = Path(source_path)
    ext = p.suffix.lower()
    if ext in (".md", ".txt"):
        return p.read_text(encoding="utf-8-sig"), "text_direct"
    if ext == ".docx":
        return _read_docx_text(p), "docx_direct"
    if ext in (".doc", ".wps", ".rtf"):
        return _extract_legacy_doc(p)
    if ext == ".pdf":
        with fitz.open(p) as doc:
            text = "\n".join(page.get_text() for page in doc).strip()
            if len(text) >= 40:
                return text, "pdf_text_direct"
            if ocr_text_override is not None:
                return ocr_text_override, "pdf_ocr_override"
            ocr_pages: list[str] = []
            with tempfile.TemporaryDirectory(prefix="pdf_ocr_") as td:
                for idx, page in enumerate(doc):
                    pix = page.get_pixmap(dpi=200)
                    img_p = Path(td) / f"page_{idx}.png"
                    pix.save(str(img_p))
                    txt_p, _ = _ocr_image_windows(img_p)
                    if txt_p:
                        ocr_pages.append(txt_p)
            return "\n".join(ocr_pages), "pdf_winrt_ocr" if ocr_pages else "pdf_ocr_empty"
    if ext in (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"):
        if ocr_text_override is not None:
            return ocr_text_override, "image_ocr_override"
        txt, status = _ocr_image_windows(p)
        return txt, status
    raise ValueError(f"Unsupported task file extension: {ext}")


def _extract_first_num(text: str, patterns: list[tuple[str, float]]) -> float | None:
    for pat, mult in patterns:
        m = re.search(pat, text, flags=re.IGNORECASE)
        if m:
            return float(m.group(1)) * mult
    return None


_NUMBER = r"(?:\d+(?:\.\d+)?|\.\d+)"
_SEPARATOR = r"\s*(?:[:=≈]|为|是|约为|取)?\s*"
# A force in N must not consume a torque in N·m, or a speed in m/s an acceleration.
_UNIT_END = r"(?![a-z0-9_/·⋅*^]|[ \t]*[·⋅*/^]|[ \t]*\.[ \t]*m\b)"
_LENGTH_UNITS = {r"mm|毫米": 1, r"cm|厘米": 10, r"m|米": 1000}
_POWER_UNITS = {r"k\s*w|千瓦": 1, r"w|瓦": .001}
_QUANTITIES = {
    "belt_force_N": (
        r"拉力|牵引力|圆周力|有效张力|(?:belt\s+)?(?:pull|force|traction)", "F",
        {r"k\s*n|千牛顿?": 1000, r"n|牛顿?": 1}),
    "belt_speed_ms": (
        r"带速|速度|(?:conveyor\s+)?belt\s+(?:speed|velocity)", "v",
        {r"mm/s|毫米/秒": .001, r"m/min(?:ute)?|米/分(?:钟)?": 1/60, r"m/s(?:ec)?|米/秒": 1}),
    "drum_diameter_mm": (
        r"(?:卷筒|滚筒|鼓轮)直径|(?:drum|roller)\s+diameter", "D", _LENGTH_UNITS),
    "power_kw": (
        r"(?:工作机|工作轴|输出轴?|滚筒|卷筒)(?:所需|有效)?功率|(?:output|working|load)\s+power",
        r"P(?:_?(?:w|out|2))?", _POWER_UNITS),
    "torque_Nm": (
        r"(?:工作机|工作轴|输出轴?|滚筒|卷筒|负载)?(?:转矩|扭矩)|(?:output|working|load)\s+torque",
        r"T(?:_?(?:w|out|2))?",
        {r"kn[·⋅*.]?m|千牛[·.]?米": 1000, r"n[·⋅*.]?mm|牛[·.]?毫米": .001,
         r"n[·⋅*.]?m|牛[·.]?米": 1}),
    "output_speed_rpm": (
        r"(?:工作机|工作轴|输出轴?|滚筒|卷筒)转速|(?:output|drum)\s+speed",
        r"n(?:_?(?:w|out|2))?", {r"r/min|rpm|转/分(?:钟)?": 1}),
}


def _quantity(text: str, label: str, symbol: str, units: dict[str, float]) -> set[float]:
    """Read label [symbol] value unit or label [symbol] (unit) value."""
    unit = "|".join(units)
    name = rf"(?:(?:{label})\s*(?:{symbol})?|(?<![a-z0-9_])(?:{symbol})(?=\s*[:=(]))"
    pattern = (rf"{name}{_SEPARATOR}(?:({_NUMBER})\s*({unit}){_UNIT_END}"
               rf"|\(\s*({unit})\s*\){_SEPARATOR}({_NUMBER})(?![\d.]))")
    values = set()
    for match in re.finditer(pattern, text, re.I):
        if re.search(r"(?:电动?机|马达|输入轴?|motor|input)(?:额定|功率|转速|扭矩|转矩|\s|rated|power|speed|torque|[:=])*$",
                     text[max(0, match.start()-32):match.start()], re.I):
            continue
        number, suffix, header, cell = match.groups()
        scale = next(v for pat, v in units.items() if re.fullmatch(pat, suffix or header, re.I))
        values.add(round(float(number or cell) * scale, 9))
    return values


def _complete_load(x: dict[str, Any]) -> None:
    """Complete a conveyor load only when its dimension is determined by supplied data."""
    force, speed, diameter = (x.get(k) for k in ("belt_force_N", "belt_speed_ms", "drum_diameter_mm"))
    power, torque, rpm = (x.get(k) for k in ("power_kw", "torque_Nm", "output_speed_rpm"))
    if not any((power, torque, rpm)):
        return
    # A known diameter or speed can determine force, which can then determine the other.
    for _ in range(2):
        if rpm and diameter and not speed:
            speed = math.pi * diameter * rpm / 60000
        if rpm and speed and not diameter:
            diameter = 60000 * speed / (math.pi * rpm)
        if torque and diameter and not force:
            force = 2000 * torque / diameter
        if power and speed and not force:
            force = 1000 * power / speed
        if force and torque and not diameter:
            diameter = 2000 * torque / force
        if force and power and not speed:
            speed = 1000 * power / force
    for key, value in zip(("belt_force_N", "belt_speed_ms", "drum_diameter_mm"), (force, speed, diameter)):
        if value:
            x[key] = value


def _service_hours(text: str) -> float | None:
    hour = r"(?:小时|h(?:rs?|ours?)?(?![a-z]))"
    years = r"(?<![\d.])(\d{1,2}(?:\.\d+)?)\s*(?:年|years?\b)"
    label = r"(?:设计寿命|使用寿命|工作寿命|使用期限|寿命|service\s+life|design\s+life)"
    # Explicit hours, including a parenthesized total after years, outrank the shift estimate.
    direct = _extract_first_num(text, [
        (rf"(?:L_?h|service_life_h)\s*[:=]\s*({_NUMBER})\s*(?![\d.年])", 1),
        (rf"{label}{_SEPARATOR}({_NUMBER})\s*万\s*{hour}", 10000),
        (rf"{label}{_SEPARATOR}({_NUMBER})\s*{hour}", 1),
        (rf"(?:年|years?)\s*\(\s*(?:合计|共|按)?\s*({_NUMBER})\s*{hour}", 1),
    ])
    if direct is not None:
        return direct
    life = _extract_first_num(text, [(label + _SEPARATOR + years, 1), (years, 1)])
    if life is None:
        return None
    days = _extract_first_num(text, [
        (rf"(?:每?年(?:工作日?|运行)?){_SEPARATOR}({_NUMBER})\s*(?:天|日)", 1),
        (rf"({_NUMBER})\s*(?:天|日|days?\s*/\s*year)", 1),
    ])
    daily = _extract_first_num(text, [
        (rf"每(?:天|日)(?:工作|运行)?{_SEPARATOR}({_NUMBER})\s*{hour}", 1),
        (rf"({_NUMBER})\s*{hour}\s*/\s*(?:天|日|day)", 1),
    ])
    if daily is None:
        shift_hours = _extract_first_num(text, [
            (rf"每班(?:工作|运行)?{_SEPARATOR}({_NUMBER})\s*{hour}", 1),
            (rf"({_NUMBER})\s*{hour}\s*/\s*(?:班|shift)", 1),
        ])
        shift = re.search(r"(?<!\d)(单|一|双|两|二|三|[123])\s*(?:班|shifts?)", text, re.I)
        count = {"单": 1, "一": 1, "双": 2, "两": 2, "二": 2, "三": 3, "1": 1, "2": 2, "3": 3}
        daily = (count[shift[1]] if shift else 1) * (8 if shift_hours is None else shift_hours)
    return round(life * (300 if days is None else days) * daily, 1)


def _materials(text: str) -> dict[str, str]:
    result = {}
    for clause in re.split(r"[\n,;。]+", text):
        start = 0
        for match in re.finditer("|".join(f"({pattern})" for pattern, _ in _MATERIAL_PATTERNS), clause, re.I):
            components = clause[start:match.start()]
            start = match.end()
            material = _MATERIAL_PATTERNS[match.lastindex - 1][1]
            both = re.search(r"(?:小[、和与及/]?大|大[、和与及/]?小)齿轮", components)
            if both or "小齿轮" in components or re.search(r"\bpinion\b", components, re.I):
                result["pinion_material"] = material
            if both or "大齿轮" in components or re.search(r"\b(?:wheel|gear)\b", components, re.I):
                result["gear_material"] = material
            if re.search(r"(?<!联)轴(?!承|器)|\bshaft\b", components, re.I):
                result["shaft_material"] = material
            if "齿轮" in components and not re.search(r"[大小]齿轮", components):
                result.setdefault("pinion_material", material)
                result.setdefault("gear_material", material)
    return result


def _school_profile(text: str) -> dict[str, Any] | None:
    notes = [line.strip() for line in text.splitlines() if re.search(
        r"装配图|零件图|说明书|模板|国标|制图|校方|学校要求|学院要求|章节|GB\s*/?\s*T?\s*\d|ISO\s*\d|CAD|A[0-4](?!\d)",
        line, re.I)]
    if not notes:
        return None
    profile: dict[str, Any] = {"detected_notes": notes}
    standard = re.search(r"(?<![a-z])(GB(?:\s*/\s*T)?|ISO)\s*(\d+(?:\.\d+)?(?:[-:]\d{4})?)", text, re.I)
    if standard:
        profile["standard"] = re.sub(r"\s+", "", standard[1]).upper() + " " + standard[2]
    drawings = []
    for clause in re.split(r"[,;。、“”\n]+", text):
        size = re.search(r"A[0-4](?!\d)", clause, re.I)
        if size:
            for kind, label in (("assembly", "装配图"), ("shaft", "轴"), ("gear", "齿轮")):
                if label in clause:
                    drawings.append(f"{kind}_{size[0].upper()}")
                    break
    if drawings:
        profile["required_drawings"] = list(dict.fromkeys(drawings))
    chapters = re.search(r"(?:必需章节|必修章节|必备章节|要求章节|说明书(?:应|须|必须)?包括)\s*:?\s*([^\n;。]+)", text)
    if chapters:
        profile["required_chapters"] = [s.strip() for s in re.split("[、,]", chapters[1]) if s.strip()]
    return profile


def parse_task_text(text: str) -> dict[str, Any]:
    """Parse a Chinese or English course-design task, without applying design defaults."""
    norm = unicodedata.normalize("NFKC", text)
    norm = re.sub(r"\\(?:text|mathrm|operatorname)\{([^}]*)\}", r"\1", norm)
    norm = re.sub(r"_\{(\w+)\}", r"_\1", norm)
    for token, replacement in ((r"^\circ", "°"), (r"\beta", "β"), (r"\%", "%"), (r"\leq", "<="),
                               (r"\le", "<="), (r"\pm", "±"), (r"\,", " "), (r"\cdot", "·"),
                               ("$", ""), (chr(96), ""), ("**", "")):
        norm = norm.replace(token, replacement)
    # WinRT can split even a two-digit angle or the decimal part of a speed.
    # Limit this repair to spaced CJK OCR text, and never concatenate rows.
    if re.search(r"(?:[\u4e00-\u9fff][ \t]+){2}[\u4e00-\u9fff]", norm):
        norm = re.sub(r"(?<=\d)[ \t]+(?=\d)", "", norm)
    norm = re.sub(r"(?<=[\u4e00-\u9fff])[ \t]+(?=[\u4e00-\u9fff])", "", norm)
    norm = re.sub(r"<[ \t]+=", "<=", norm)
    norm = re.sub(r"(?<=\d)[ \t]*\.[ \t]*(?=\d)", ".", norm)
    norm = re.sub(r"(?<=\d)[ \t]+(?=\d{3}(?!\d))", "", norm)
    norm = re.sub(r"[ \t]*([/·⋅*])[ \t]*", r"\1", norm)
    norm = re.sub(r"(?<=\d)\s*m[ \t]+m(?![a-z])", " mm", norm, flags=re.I)
    norm = re.sub(r"(?<=n)[ \t]+(?=mm?(?![a-z]))", "", norm, flags=re.I)

    extracted: dict[str, Any] = {}
    conflicts = []
    for key, (label, symbol, units) in _QUANTITIES.items():
        values = _quantity(norm, label, symbol, units)
        if len(values) > 1:
            conflicts.append(key)
        elif values:
            value = values.pop()
            if value > 0 and math.isfinite(value):
                extracted[key] = value
    _complete_load(extracted)

    life = _service_hours(norm)
    if life is not None:
        extracted["service_life_h"] = life
    helical = bool(re.search(r"斜齿|\bhelical\b", norm, re.I))
    spur = bool(re.search(r"直齿|\bspur\b", norm, re.I))
    if helical != spur:
        extracted["gear_type"] = "helical" if helical else "spur"
    beta = _extract_first_num(norm, [(rf"(?:螺旋角|β|\bbeta\b|helix\s+angle){_SEPARATOR}({_NUMBER})", 1)])
    if beta is not None and not spur:
        extracted["helix_angle_deg"] = beta

    belt = r"V\s*[-‐‑]?\s*(?:带|belt)|三角带|(?<!输送)(?<!运输)带传动"
    drive_text = re.sub(rf"(?:不(?:采用|设|用)?|无|取消|without\s+)(?:前置)?\s*(?:{belt})(?:传动)?", "", norm, flags=re.I)
    if re.search(belt, drive_text, re.I):
        extracted["front_drive"] = "vbelt"
        ratio = _extract_first_num(norm, [
            (rf"(?<![a-z])i_?(?:v(?:belt)?|带){_SEPARATOR}({_NUMBER})", 1),
            (rf"(?:带传动比|(?:V\s*[- ]?\s*(?:带|belt)(?:传动|drive)?[, ]*)传动比|\bratio\b){_SEPARATOR}({_NUMBER})", 1),
        ])
        factor = _extract_first_num(norm, [
            (rf"(?<![a-z])K_?A{_SEPARATOR}({_NUMBER})", 1),
            (rf"(?:工况系数|工作情况系数|service\s+factor){_SEPARATOR}({_NUMBER})", 1),
        ])
        if ratio is not None:
            extracted["i_vbelt"] = ratio
        if factor is not None:
            extracted["vbelt_KA"] = factor
    elif re.search(r"直联|直连|direct\s+(?:drive|coupling)", norm, re.I):
        extracted["front_drive"] = "direct"
    extracted.update(_materials(norm))
    backlash = _extract_first_num(norm, [
        (rf"(?:齿侧间隙|侧隙|backlash_mm){_SEPARATOR}({_NUMBER})\s*(?:mm|毫米)", 1),
        (rf"backlash_mm\s*[:=]\s*({_NUMBER})", 1),
    ])
    if backlash is not None:
        extracted["backlash_mm"] = backlash

    limits: dict[str, float] = {}
    bound = r"\s*(?:[:=]|为)?\s*(?:<=|≤|不超过|小于等于|不大于|不得超过|最大为)?\s*"
    speed = _extract_first_num(norm, [
        (rf"(?:(?:转速|带速|速度)(?:的)?(?:允许|相对)?(?:误差|偏差)|(?<!尺寸)允许误差|speed\s+(?:error|tolerance)){bound}[±+-]?\s*({_NUMBER})\s*%", 1),
    ])
    if speed is not None:
        limits["speed_error_pct"] = speed
    elif re.search(r"(?:转速|带速|速度)(?:允许)?(?:误差|偏差)[\s:<=≤±]*$", norm):
        conflicts.append("speed_error_pct")
    for key, label, units in (
        ("center_sum_mm", r"(?:中心距之和|总中心距|中心距总和|(?:total|combined)\s+cent(?:er|re)\s+distance)", _LENGTH_UNITS),
        ("motor_kW", r"(?:电动?机(?:额定)?功率|motor\s+power)\s*(?=<=|≤|不超过|小于等于|不大于|不得超过|最大为)", _POWER_UNITS),
    ):
        value = _extract_first_num(norm, [
            (rf"{label}{bound}({_NUMBER})\s*(?:{unit}){_UNIT_END}", scale)
            for unit, scale in units.items()
        ])
        if value is not None:
            limits[key] = value

    return {
        "extracted_inputs": extracted,
        "limits": limits,
        "school_profile": _school_profile(norm),
        **({"conflicts": conflicts} if conflicts else {}),
    }


def intake_task(source_path: Path, *, case_id: str | None = None, ocr_text_override: str | None = None) -> dict[str, Any]:
    """Read raw task file (.json/.md/.txt/.docx/.pdf/.png/.jpg), classify missing params, and build job dict."""
    p = Path(source_path).resolve()
    cid = case_id or re.sub(r"[^\w-]+", "_", p.stem).strip("_") or "course_task"
    supplied: dict[str, Any] = {}
    if p.suffix.lower() == ".json":
        raw = json.loads(p.read_text(encoding="utf-8-sig"))
        if isinstance(raw, list):
            if not raw:
                raise ValueError("Empty JSON task list")
            raw = raw[0]
        if not isinstance(raw, dict):
            raise ValueError("Expected a JSON task object")
        supplied = dict(raw)
        method = "json_direct"
        text = supplied.get("source_text", "")
        parsed = {
            "extracted_inputs": dict(supplied.get("inputs") or {}),
            "limits": supplied.get("limits") or {},
            "school_profile": supplied.get("school_profile"),
        }
    else:
        text, method = extract_text_from_file(p, ocr_text_override=ocr_text_override)
        parsed = parse_task_text(text)
        profile_path = p.with_suffix(".profile.json")
        if profile_path.is_file():
            supplied = json.loads(profile_path.read_text(encoding="utf-8-sig"))
            for source, target in (("inputs", "extracted_inputs"), ("limits", "limits"),
                                   ("school_profile", "school_profile")):
                if not supplied.get(source):
                    continue
                values = parsed[target] or {}
                for key, value in supplied[source].items():
                    if key in values and values[key] != value:
                        parsed.setdefault("conflicts", []).append(key)
                    else:
                        values[key] = value
                parsed[target] = values

    ext = dict(parsed["extracted_inputs"])
    description = supplied.get("description", f"Intake from {p.name} ({method})")
    conflicts = set(parsed.get("conflicts", ()))
    for alias, canonical, factor in (
        ("belt_force_kN", "belt_force_N", 1000), ("belt_speed_mmin", "belt_speed_ms", 1 / 60),
        ("drum_diameter_m", "drum_diameter_mm", 1000), ("service_life_d", "service_life_h", 24),
    ):
        if alias in ext:
            if canonical in ext:
                conflicts.add(canonical)
            else:
                value = ext.pop(alias)
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    ext[canonical] = value * factor
                else:
                    conflicts.add(canonical)
    for key in _QUANTITIES:
        if key in ext:
            try:
                value = float(ext[key])
                if isinstance(ext[key], bool) or not math.isfinite(value) or value <= 0:
                    raise ValueError
                ext[key] = value
            except (TypeError, ValueError, OverflowError):
                conflicts.add(key)
                del ext[key]
    _complete_load(ext)

    if all(key in ext for key in ("belt_force_N", "belt_speed_ms", "drum_diameter_mm")):
        force, speed, diameter = ext["belt_force_N"], ext["belt_speed_ms"], ext["drum_diameter_mm"]
        for key, implied in (("power_kw", force * speed / 1000),
                             ("torque_Nm", force * diameter / 2000),
                             ("output_speed_rpm", 60000 * speed / (math.pi * diameter))):
            if key in ext and not math.isclose(ext[key], implied, rel_tol=1e-6):
                conflicts.add(key)
    if (ext.get("shaft_system", "integral") == "integral" and "shaft_material" in ext
            and "pinion_material" in ext and ext["pinion_material"] != ext["shaft_material"]):
        conflicts.add("shaft_material")
    if "i_vbelt" in ext:
        try:
            if not 1.5 <= float(ext["i_vbelt"]) <= 5:
                conflicts.add("i_vbelt")
        except (TypeError, ValueError):
            conflicts.add("i_vbelt")

    missing = {
        "belt_force_N": "运输带拉力 F (N 或 kN)",
        "belt_speed_ms": "运输带速度 v (m/s 或 m/min)",
        "drum_diameter_mm": "滚筒直径 D (mm 或 m)",
    }
    # P+n and T+n still need a physical drum dimension; D determines both F and v.
    if "output_speed_rpm" in ext and ("power_kw" in ext or "torque_Nm" in ext):
        missing = {"drum_diameter_mm": missing["drum_diameter_mm"]}
    must_confirm = [{"parameter": key, "description": label}
                    for key, label in missing.items() if key not in ext and key not in conflicts]
    if ext.get("gear_type") not in ("spur", "helical"):
        must_confirm.append({"parameter": "gear_type", "description": "齿轮类型 (直齿 spur / 斜齿 helical)"})
    for key in sorted(conflicts):
        must_confirm.append({"parameter": key, "description": "任务书中的数值无效或相互冲突，请确认数值和单位"})
    if must_confirm:
        return {
            **supplied,
            "status": "NEEDS_USER_CONFIRMATION",
            "extraction_method": method,
            "extracted_inputs": ext,
            "limits": dict(parsed["limits"]),
            "school_profile": parsed["school_profile"],
            "source_text": text,
            "description": description,
            "must_confirm_from_user": must_confirm,
            "standard_defaults_applied": {},
            "job": None,
            "raw_text_preview": text[:1000],
        }

    # The conveyor engine accepts only F/v/D. Preserve original load data in the report.
    load_data = {key: ext.pop(key) for key in ("power_kw", "torque_Nm", "output_speed_rpm") if key in ext}

    # Apply textbook/standard defaults ONLY for non-blocking engineering choices
    defaults_applied: dict[str, dict[str, Any]] = {}

    def _default(key: str, val: Any, source: str) -> None:
        if key not in ext:
            ext[key] = val
            defaults_applied[key] = {"value": val, "source": source}

    _default("service_life_h", 15000.0, "课程设计常规两班制 5 年×300 天×10 h ≈ 15000 h")
    if ext["gear_type"] == "helical":
        _default("helix_angle_deg", 12.0, "濮良贵《机械设计》第10版 斜齿轮初选 β = 8°~20°")
    if ext.get("shaft_system", "integral") == "integral" and "shaft_material" in ext:
        _default("pinion_material", ext["shaft_material"], "整体式齿轮轴与任务书指定的轴同材质")
    _default("pinion_material", "40Cr_调质", "濮良贵《机械设计》第10版 表10-1 小齿轮 40Cr 调质 265 HBW")
    _default("gear_material", "45钢_正火", "濮良贵《机械设计》第10版 表10-1 大齿轮 45钢 正火 195 HBW (ΔHBW=70>=30)")
    _default("shaft_material", ext["pinion_material"], "高速轴采用整体式齿轮轴，与小齿轮同材质")
    _default("shaft_system", "integral", "GB/T 3480 课程设计整体式齿轮轴结构")
    _default("backlash_mm", 0.1, "GB/T 10095.1-2008 7 级精度推荐法向侧隙 0.10 mm")
    _default("front_drive", "direct", "未指定前置带传动时默认联轴器直联")
    if ext["front_drive"] == "vbelt":
        _default("i_vbelt", 2.0, "濮良贵《机械设计》第10版 表8-4 V带常用传动比 i_v = 2~4")
        _default("vbelt_KA", 1.1, "濮良贵《机械设计》第10版 表8-7 两班制带式输送机工况系数 KA = 1.1")

    limits = dict(parsed["limits"])
    limits.setdefault("speed_error_pct", 5.0)
    job: dict[str, Any] = {
        **supplied,
        "id": supplied.get("id", cid),
        "description": description,
        "inputs": ext,
        "limits": limits,
        "source_text": text,
    }
    if method != "json_direct" and "i1_override" not in ext:
        job.setdefault("ratios", [3.2, 3.5, 3.8, 4.0, 4.2, 4.5])
    if parsed.get("school_profile"):
        job["school_profile"] = parsed["school_profile"]

    return {
        "status": "READY",
        "extraction_method": method,
        "must_confirm_from_user": [],
        "standard_defaults_applied": defaults_applied,
        **({"original_load": load_data} if load_data else {}),
        "job": job,
    }
