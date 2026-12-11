"""첨부파일에서 텍스트 추출.

지원: hwp, hwpx, pdf, docx, xlsx, txt, zip(안의 파일까지 재귀 처리)
스캔 PDF/이미지는 텍스트가 없으므로 빈 값 (OCR은 다음 단계).
"""
import io
import logging
import re
import subprocess
import tempfile
import zipfile
from pathlib import Path

log = logging.getLogger("extract")

TEXT_EXTS = {".hwp", ".hwpx", ".pdf", ".docx", ".xlsx", ".txt", ".csv"}
MAX_ZIP_MEMBERS = 30


def clean(text: str) -> str:
    text = text.replace("\x00", "")
    text = re.sub(r"[ \t　]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip()


def _hwpx(data: bytes) -> str:
    out = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = sorted(n for n in z.namelist() if re.match(r"Contents/section\d+\.xml", n))
        for n in names:
            xml = z.read(n).decode("utf-8", errors="ignore")
            # 문단 끝을 줄바꿈으로, 나머지 태그 제거
            xml = re.sub(r"</hp:p>", "\n", xml)
            xml = re.sub(r"<hp:tab[^>]*/>", "\t", xml)
            xml = re.sub(r"<[^>]+>", "", xml)
            out.append(xml)
    import html
    return html.unescape("\n".join(out))


def _hwp(data: bytes) -> str:
    with tempfile.NamedTemporaryFile(suffix=".hwp") as f:
        f.write(data)
        f.flush()
        try:
            r = subprocess.run(["hwp5txt", f.name], capture_output=True, timeout=180)
            text = r.stdout.decode("utf-8", errors="ignore")
            if text.strip():
                return text
            log.warning("hwp5txt 결과 없음: %s", r.stderr.decode(errors="ignore")[:200])
        except Exception as e:
            log.warning("hwp5txt 실패: %s", e)
    # 대안: 미리보기 텍스트(PrvText). 앞부분 일부만 들어 있음
    try:
        import olefile
        ole = olefile.OleFileIO(io.BytesIO(data))
        if ole.exists("PrvText"):
            return "[미리보기 텍스트만 추출됨]\n" + ole.openstream("PrvText").read().decode("utf-16-le", errors="ignore")
    except Exception as e:
        log.warning("PrvText 실패: %s", e)
    return ""


def _pdf(data: bytes) -> str:
    import pymupdf
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        return "\n".join(page.get_text() for page in doc)


def _docx(data: bytes) -> str:
    import docx
    d = docx.Document(io.BytesIO(data))
    parts = [p.text for p in d.paragraphs]
    for t in d.tables:
        for row in t.rows:
            parts.append(" | ".join(c.text.strip() for c in row.cells))
    return "\n".join(parts)


def _xlsx(data: bytes) -> str:
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    parts = []
    for ws in wb.worksheets:
        parts.append(f"[시트: {ws.title}]")
        for row in ws.iter_rows(values_only=True):
            vals = [str(v) for v in row if v not in (None, "")]
            if vals:
                parts.append(" | ".join(vals))
    return "\n".join(parts)


def _zip_name(info: zipfile.ZipInfo) -> str:
    if info.flag_bits & 0x800:   # UTF-8 플래그
        return info.filename
    try:
        return info.filename.encode("cp437").decode("cp949")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return info.filename


def ext_of(name: str) -> str:
    return Path(name or "").suffix.lower()


def extract(name: str, data: bytes):
    """(파일명, 텍스트) 목록을 돌려줍니다. zip이면 여러 개."""
    ext = ext_of(name)
    # 확장자가 없거나 틀린 경우 내용으로 판별
    if data[:4] == b"%PDF":
        ext = ".pdf"
    elif data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" and ext not in (".hwp",):
        ext = ".hwp" if ext in ("", ".bin") else ext
    elif data[:2] == b"PK" and ext not in (".hwpx", ".docx", ".xlsx", ".zip"):
        ext = ".zip"

    try:
        if ext == ".zip":
            out = []
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                infos = [i for i in z.infolist() if not i.is_dir()][:MAX_ZIP_MEMBERS]
                for i in infos:
                    member = _zip_name(i)
                    if ext_of(member) in TEXT_EXTS | {".zip"}:
                        for n, t in extract(member, z.read(i)):
                            out.append((f"{name}/{n}", t))
            return out
        fn = {".hwpx": _hwpx, ".hwp": _hwp, ".pdf": _pdf, ".docx": _docx, ".xlsx": _xlsx}.get(ext)
        if fn:
            return [(name, clean(fn(data)))]
        if ext in (".txt", ".csv"):
            for enc in ("utf-8", "cp949"):
                try:
                    return [(name, clean(data.decode(enc)))]
                except UnicodeDecodeError:
                    continue
        return [(name, "")]
    except Exception as e:
        log.warning("추출 실패 %s: %s", name, e)
        return [(name, "")]
