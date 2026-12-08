"""Reading sources (files, links, text) and fitting them into the model's limit."""
import io
import ipaddress
import math
import re
import socket
from collections import Counter
from urllib.parse import parse_qs, urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from docx import Document
from pypdf import PdfReader

MAX_DOWNLOAD = 5 * 1024 * 1024


def from_file(name, data):
    lower = name.lower()
    if lower.endswith(".pdf"):
        reader = PdfReader(io.BytesIO(data))
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    elif lower.endswith(".docx"):
        doc = Document(io.BytesIO(data))
        parts = [p.text for p in doc.paragraphs]
        for table in doc.tables:
            parts += [" | ".join(c.text for c in row.cells) for row in table.rows]
        text = "\n".join(parts)
    else:
        text = data.decode("utf-8", errors="replace")
    return clean(text)


def clean(text):
    text = re.sub(r"[ \t]+", " ", text.replace("\x00", ""))
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


def check_public_url(url):
    """Block links that point at the server itself or a private network (SSRF)."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Only http:// and https:// links are allowed.")
    for info in socket.getaddrinfo(parsed.hostname, None):
        if not ipaddress.ip_address(info[4][0]).is_global:
            raise ValueError("This link points to a private or local address.")


def youtube_id(url):
    parsed = urlparse(url)
    host = (parsed.hostname or "").removeprefix("www.").removeprefix("m.")
    if host == "youtu.be":
        return parsed.path.strip("/").split("/")[0] or None
    if host == "youtube.com":
        if parsed.path == "/watch":
            return parse_qs(parsed.query).get("v", [None])[0]
        match = re.match(r"/(?:shorts|embed|live)/([\w-]+)", parsed.path)
        return match.group(1) if match else None
    return None


def from_url(url):
    video = youtube_id(url)
    if video:
        from youtube_transcript_api import YouTubeTranscriptApi
        transcript = YouTubeTranscriptApi().fetch(video, languages=["en", "ur", "hi"])
        return clean(" ".join(s.text for s in transcript))

    for _ in range(5):  # follow redirects by hand so every hop is checked
        check_public_url(url)
        response = requests.get(url, timeout=20, stream=True, allow_redirects=False,
                                headers={"User-Agent": "Mozilla/5.0 StudyNotebook"})
        if response.is_redirect:
            url = urljoin(url, response.headers["Location"])
            continue
        response.raise_for_status()
        data = b""
        for block in response.iter_content(65536):
            data += block
            if len(data) > MAX_DOWNLOAD:
                raise ValueError("Page is larger than 5 MB.")
        kind = response.headers.get("Content-Type", "")
        if "pdf" in kind:
            return from_file("page.pdf", data)
        soup = BeautifulSoup(data, "html.parser")
        for tag in soup(["script", "style", "nav", "footer", "header", "aside"]):
            tag.decompose()
        return clean(soup.get_text("\n"))
    raise ValueError("Too many redirects.")


def estimate_tokens(text):
    """Rough count. Non-English scripts (e.g. Urdu) cost more tokens per letter."""
    ascii_chars = sum(1 for c in text if c < "\x80")
    return math.ceil(ascii_chars / 3.6 + (len(text) - ascii_chars) / 1.5)


def chunk(sources, size=1200):
    """Split every source into labelled pieces."""
    pieces = []
    for number, source in enumerate(sources, 1):
        text, start = source["text"], 0
        while start < len(text):
            end = min(start + size, len(text))
            if end < len(text):
                cut = max(text.rfind("\n", start, end), text.rfind(". ", start, end))
                if cut > start + size // 2:
                    end = cut + 1
            pieces.append({"source": number, "name": source["name"], "text": text[start:end].strip()})
            start = end
    return pieces


def words(text):
    return [w for w in re.findall(r"\w+", text.lower()) if len(w) > 2]


def spread(items):
    """Reorder so that any first few items are spaced across the whole list."""
    def position(k):  # 0, 1/2, 1/4, 3/4, 1/8 ...
        value, step = 0.0, 0.5
        while k:
            value += step * (k & 1)
            k, step = k >> 1, step / 2
        return value
    count = 2 ** len(items).bit_length()
    return list(dict.fromkeys(items[int(position(k) * len(items))] for k in range(count)))


def build_context(sources, budget, query=None):
    """Return (context, share_of_text_used).

    With a query: pick the most relevant pieces. Without: sample evenly across
    all sources, so long documents are covered from start to end.
    """
    pieces = chunk(sources)
    if not pieces:
        return "", 0.0
    costs = [estimate_tokens(p["text"]) + 12 for p in pieces]
    total = sum(costs)
    if total <= budget:
        chosen = list(range(len(pieces)))
    elif query:
        counts = [Counter(words(p["text"])) for p in pieces]
        terms = set(words(query))
        df = {t: sum(1 for c in counts if t in c) for t in terms}
        scores = [sum(math.log(1 + len(pieces) / df[t]) * c[t] / (c[t] + 1.5)
                      for t in terms if df[t]) for c in counts]
        order = sorted(range(len(pieces)), key=lambda i: (-scores[i], i))
        chosen, used = [], 0
        for i in order:
            if used + costs[i] <= budget:
                chosen.append(i)
                used += costs[i]
    else:
        # take turns between sources, so a short source is never crowded out
        queues = [spread([i for i, p in enumerate(pieces) if p["source"] == n])
                  for n in range(1, len(sources) + 1)]
        chosen, used = [], 0
        while any(queues):
            for queue in queues:
                if queue:
                    i = queue.pop(0)
                    if used + costs[i] <= budget:
                        chosen.append(i)
                        used += costs[i]
    chosen.sort()
    context = "\n\n".join(
        f"[Source {pieces[i]['source']}: {pieces[i]['name']}]\n{pieces[i]['text']}" for i in chosen)
    share = sum(len(pieces[i]["text"]) for i in chosen) / sum(len(p["text"]) for p in pieces)
    return context, min(share, 1.0)
