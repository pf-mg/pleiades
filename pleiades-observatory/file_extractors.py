from pathlib import Path
from pypdf import PdfReader
from docx import Document


def extract_text(path: str) -> str:
    p = Path(path)
    if p.suffix.lower() in {".txt", ".md", ".csv"}:
        return p.read_text(errors="ignore")
    if p.suffix.lower() == ".pdf":
        return "\n".join(page.extract_text() or "" for page in PdfReader(str(p)).pages)
    if p.suffix.lower() == ".docx":
        return "\n".join(par.text for par in Document(str(p)).paragraphs)
    raise ValueError("unsupported_file_type")
