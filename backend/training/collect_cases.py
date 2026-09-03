"""Build a 100-case criminal-judgment corpus from the CC BY 4.0 AWS dataset."""
from __future__ import annotations

import argparse
import csv
import hashlib
import html
import json
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Iterator

from pypdf import PdfReader

BUCKET = "https://indian-supreme-court-judgments.s3.amazonaws.com"
ATTRIBUTION = "Indian Supreme Court Judgments dataset by Dattam Labs contributors, CC BY 4.0"
LICENSE_URL = "https://creativecommons.org/licenses/by/4.0/"
DATASET_URL = "https://github.com/vanga/indian-supreme-court-judgments"
USER_AGENT = "TracePointCorpusBuilder/0.1 (offline research corpus; one request at a time)"


def get(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=90) as response:
        return response.read()


def iter_keys(prefix: str) -> Iterator[str]:
    token: str | None = None
    while True:
        query = {"list-type": "2", "prefix": prefix, "max-keys": "1000"}
        if token:
            query["continuation-token"] = token
        root = ET.fromstring(get(f"{BUCKET}/?{urllib.parse.urlencode(query)}"))
        namespace = {"s3": "http://s3.amazonaws.com/doc/2006-03-01/"}
        for node in root.findall("s3:Contents/s3:Key", namespace):
            if node.text:
                yield node.text
        truncated = root.findtext("s3:IsTruncated", "false", namespace) == "true"
        if not truncated:
            break
        token = root.findtext("s3:NextContinuationToken", None, namespace)
        if not token:
            break


def clean_html(value: str) -> str:
    value = re.sub(r"<br\s*/?>", "\n", value, flags=re.I)
    value = re.sub(r"<[^>]+>", " ", value)
    return re.sub(r"[ \t]+", " ", html.unescape(value)).strip()


def parse_metadata(raw: dict) -> dict:
    source = clean_html(raw.get("raw_html", ""))
    title_match = re.search(r"^(.+?)\s+(?:versus|vs\.?)\s+(.+?)(?:\s+-\s+\[|\n|$)", source, re.I)
    case_match = re.search(r"Case No\s*:\s*(.+?)\s*\|", source, re.I)
    date_match = re.search(r"Decision Date\s*:\s*(\d{2}-\d{2}-\d{4})", source, re.I)
    coram_match = re.search(r"Coram\s*:\s*(.+?)(?:\n|Issue for Consideration|Decision Date)", source, re.I)
    return {
        "title": f"{title_match.group(1).strip()} v. {title_match.group(2).strip()}" if title_match else raw.get("nc_display", raw["path"]),
        "petitioner": title_match.group(1).strip() if title_match else "",
        "respondent": title_match.group(2).strip() if title_match else "",
        "case_number": case_match.group(1).strip() if case_match else "",
        "decision_date": date_match.group(1) if date_match else "",
        "judges": [part.strip(" *,") for part in re.split(r",|\band\b", coram_match.group(1), flags=re.I) if part.strip(" *,")] if coram_match else [],
        "neutral_citation": raw.get("nc_display", ""),
        "path": raw["path"],
        "source_description": source,
    }


def likely_criminal(record: dict) -> bool:
    haystack = f"{record['case_number']} {record['source_description']}".upper()
    return any(term in haystack for term in ("CRIMINAL APPEAL", "SLP (CRL", "SLP(CRL", "CRL.A."))


def party_type(value: str) -> str:
    organization_terms = ("STATE OF", "UNION OF", "GOVERNMENT", " LTD", " LIMITED", " BANK", "CORPORATION", "AUTHORITY", "BOARD", "COMMISSION", "DEPARTMENT", "SOCIETY", "UNIVERSITY")
    return "organization" if any(term in value.upper() for term in organization_terms) else "person"


def weak_entities(record: dict) -> list[dict]:
    entities = []
    for role in ("petitioner", "respondent"):
        value = record[role]
        if value:
            entities.append({"type": party_type(value), "value": value.title(), "context": f"Case party ({role})", "confidence": .72})
    entities.extend({"type": "person", "value": judge.title(), "context": "Coram", "confidence": .85} for judge in record["judges"])
    return entities


def extract_text(pdf_path: Path) -> str:
    pages = []
    for page in PdfReader(pdf_path).pages:
        pages.append(page.extract_text() or "")
    return "\n\n".join(pages).strip()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def collect(limit: int, year: int, output: Path, delay: float) -> None:
    cases_dir, metadata_dir = output / "cases", output / "raw_metadata"
    cases_dir.mkdir(parents=True, exist_ok=True)
    metadata_dir.mkdir(parents=True, exist_ok=True)
    manifest_path, jsonl_path = output / "manifest.csv", output / "annotation_queue.jsonl"
    collected = 0
    with manifest_path.open("w", newline="", encoding="utf-8") as manifest, jsonl_path.open("w", encoding="utf-8") as queue:
        writer = csv.DictWriter(manifest, fieldnames=["id", "title", "case_number", "decision_date", "neutral_citation", "pdf_url", "metadata_url", "sha256", "characters", "license", "review_status"])
        writer.writeheader()
        for key in iter_keys(f"metadata/json/year={year}/"):
            raw_bytes = get(f"{BUCKET}/{key}")
            raw = json.loads(raw_bytes)
            record = parse_metadata(raw)
            if not likely_criminal(record):
                continue
            case_id = record["path"]
            pdf_key = f"data/pdf/year={year}/english/{case_id}_EN.pdf"
            pdf_url, metadata_url = f"{BUCKET}/{pdf_key}", f"{BUCKET}/{key}"
            pdf_path, text_path = cases_dir / f"{case_id}.pdf", cases_dir / f"{case_id}.txt"
            try:
                if not pdf_path.exists():
                    pdf_path.write_bytes(get(pdf_url))
                text = extract_text(pdf_path)
                if len(text) < 500:
                    print(f"skip {case_id}: insufficient extractable text")
                    continue
            except Exception as exc:
                print(f"skip {case_id}: {exc}")
                continue
            text_path.write_text(text, encoding="utf-8")
            (metadata_dir / f"{case_id}.json").write_bytes(raw_bytes)
            writer.writerow({"id": case_id, "title": record["title"], "case_number": record["case_number"], "decision_date": record["decision_date"], "neutral_citation": record["neutral_citation"], "pdf_url": pdf_url, "metadata_url": metadata_url, "sha256": sha256(pdf_path), "characters": len(text), "license": "CC BY 4.0", "review_status": "weak_labels_require_human_review"})
            queue.write(json.dumps({"id": case_id, "source_type": "court_judgment", "text": text, "entities": weak_entities(record), "labels_reviewed": False, "provenance": {"source": DATASET_URL, "pdf_url": pdf_url, "license": LICENSE_URL, "attribution": ATTRIBUTION}}, ensure_ascii=False) + "\n")
            collected += 1
            print(f"[{collected}/{limit}] {record['title']}")
            manifest.flush(); queue.flush()
            if collected >= limit:
                break
            time.sleep(delay)
    if collected < limit:
        raise RuntimeError(f"Only found {collected} qualifying readable judgments for {year}.")
    (output / "ATTRIBUTION.txt").write_text(f"{ATTRIBUTION}\nSource: {DATASET_URL}\nLicense: {LICENSE_URL}\n", encoding="utf-8")
    print(f"Corpus ready: {collected} cases in {output.resolve()}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--year", type=int, default=2025)
    parser.add_argument("--output", type=Path, default=Path("training_data"))
    parser.add_argument("--delay", type=float, default=.2)
    args = parser.parse_args()
    collect(args.limit, args.year, args.output, args.delay)

