"""Fetching web pages for the knowledge base - safely.

Two risks meet here:

SSRF   "add this URL to the knowledge base" must not become "read
       http://169.254.169.254/latest/meta-data/ or http://localhost:3000/admin
       for me". Every URL (and every redirect) is checked: http(s) only, no
       credentials in the URL, standard ports, every resolved address public
       (no loopback / private / link-local / metadata / multicast / reserved,
       IPv4-mapped IPv6 included), optional host allowlist; after connecting,
       the peer address is checked again (DNS rebinding). Size and time are
       capped while streaming.

Indirect prompt injection   web pages hide text from people but not from
       models: display:none, hidden, aria-hidden, font-size:0, white text,
       off-screen blocks, HTML comments. `html_to_text()` keeps only what a
       reader sees and returns the hidden text separately, so it can be
       scanned (hidden instructions are a strong sign of a poisoned page).
"""

from __future__ import annotations

import ipaddress
import re
import socket
from dataclasses import dataclass, field
from html import unescape
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

import httpx

from support_system.guardrails.config import GuardrailSettings, get_settings

ALLOWED_TYPES = {
    "text/html": ".html",
    "application/xhtml+xml": ".html",
    "text/plain": ".txt",
    "text/markdown": ".md",
    "application/pdf": ".pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
}
MAX_REDIRECTS = 3
USER_AGENT = "AcademyKnowledgeBot/1.0 (+knowledge-base indexer)"


class UrlError(ValueError):
    """The URL was refused (message is shown to the user)."""


@dataclass
class FetchedDocument:
    url: str
    final_url: str
    content_type: str
    suffix: str
    data: bytes
    redirects: list[str] = field(default_factory=list)
    peer: str | None = None


def _ip_is_public(ip: str) -> bool:
    addr = ipaddress.ip_address(ip)
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    return not (
        addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_multicast
        or addr.is_reserved or addr.is_unspecified or not addr.is_global
    )


def check_url(url: str, settings: GuardrailSettings | None = None, resolve: bool = True) -> list[str]:
    """Validate a URL; returns the resolved IP addresses. Raises UrlError."""
    s = settings or get_settings()
    if len(url) > 2048:
        raise UrlError("آدرس بیش از حد طولانی است.")
    try:
        p = urlparse(url.strip())
    except ValueError as e:
        raise UrlError("آدرس نامعتبر است.") from e
    if p.scheme not in ("http", "https"):
        raise UrlError("فقط آدرس‌های http و https پذیرفته می‌شوند.")
    if p.username or p.password:
        raise UrlError("آدرس نباید شامل نام کاربری یا رمز عبور باشد.")
    host = (p.hostname or "").lower().rstrip(".")
    if not host:
        raise UrlError("آدرس میزبان ندارد.")
    if s.url_allowlist and not any(host == d or host.endswith("." + d) for d in s.url_allowlist):
        raise UrlError(f"دامنه «{host}» در فهرست مجاز نیست (GUARDRAILS_URL_ALLOWLIST).")
    if p.port not in (None, 80, 443) and not s.url_allow_private:
        raise UrlError("فقط پورت‌های استاندارد ۸۰ و ۴۴۳ مجاز هستند.")
    if host in ("localhost",) or host.endswith((".localhost", ".local", ".internal")):
        if not s.url_allow_private:
            raise UrlError("دسترسی به آدرس‌های داخلی مجاز نیست.")
    if not resolve:
        return []
    try:
        infos = socket.getaddrinfo(host, p.port or (443 if p.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except socket.gaierror as e:
        raise UrlError(f"نام میزبان «{host}» پیدا نشد.") from e
    ips = sorted({info[4][0] for info in infos})
    if not s.url_allow_private:
        bad = [ip for ip in ips if not _ip_is_public(ip)]
        if bad:
            raise UrlError("دسترسی به شبکه داخلی یا آدرس‌های خاص مجاز نیست (SSRF).")
    return ips


def fetch_url(url: str, settings: GuardrailSettings | None = None) -> FetchedDocument:
    s = settings or get_settings()
    current, redirects = url.strip(), []
    with httpx.Client(follow_redirects=False, timeout=s.url_timeout, headers={"User-Agent": USER_AGENT}) as client:
        for _ in range(MAX_REDIRECTS + 1):
            check_url(current, s)
            with client.stream("GET", current) as response:
                peer = _peer_ip(response)
                if peer and not s.url_allow_private and not _ip_is_public(peer):
                    raise UrlError("سرور مقصد به یک آدرس داخلی متصل شد (DNS rebinding) و درخواست لغو شد.")
                if response.is_redirect:
                    location = response.headers.get("location", "")
                    redirects.append(current)
                    current = urljoin(current, location)
                    continue
                if response.status_code >= 400:
                    raise UrlError(f"سرور مقصد خطای {response.status_code} برگرداند.")
                ctype = response.headers.get("content-type", "").split(";")[0].strip().lower()
                if ctype not in ALLOWED_TYPES:
                    raise UrlError(f"نوع محتوای «{ctype or 'نامشخص'}» پشتیبانی نمی‌شود (HTML، متن، PDF یا Word).")
                declared = int(response.headers.get("content-length") or 0)
                if declared > s.url_max_bytes:
                    raise UrlError("حجم صفحه بیش از حد مجاز است.")
                chunks, size = [], 0
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > s.url_max_bytes:
                        raise UrlError("حجم صفحه بیش از حد مجاز است.")
                    chunks.append(chunk)
                return FetchedDocument(url, current, ctype, ALLOWED_TYPES[ctype], b"".join(chunks), redirects, peer)
    raise UrlError("تعداد تغییر مسیرها (redirect) بیش از حد مجاز است.")


def _peer_ip(response: httpx.Response) -> str | None:
    try:
        stream = response.extensions.get("network_stream")
        addr = stream.get_extra_info("server_addr") if stream is not None else None
        return addr[0] if addr else None
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------------------
# HTML -> visible text (Markdown-ish) + hidden text report
# ---------------------------------------------------------------------------
_SKIP_TAGS = {"script", "style", "noscript", "template", "svg", "math", "iframe", "object", "embed", "canvas", "head", "button", "select", "form"}
_BLOCK_TAGS = {"p", "div", "section", "article", "main", "header", "footer", "aside", "nav", "ul", "ol", "table", "tr", "blockquote", "pre", "figure", "dl", "dt", "dd", "br", "hr"}
_VOID = {"br", "hr", "img", "input", "meta", "link", "area", "base", "col", "embed", "source", "track", "wbr"}
_RE_HIDDEN_STYLE = re.compile(
    r"display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0(?:\.0+)?(?:px|pt|em|rem|%)?\s*(?:;|$)|opacity\s*:\s*0(?:\.0+)?\s*(?:;|$)"
    r"|(?<![-\w])color\s*:\s*(?:#fff(?:fff)?|white|transparent|rgba\([^)]*,\s*0\))|(?:left|top)\s*:\s*-\d{3,}px|clip\s*:\s*rect\(0|height\s*:\s*0(?:px)?\s*;.*overflow\s*:\s*hidden",
    re.I,
)


class _Extractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.hidden: list[str] = []
        self.title = ""
        self.comments: list[str] = []
        self.hidden_elements = 0
        self._stack: list[tuple[str, bool]] = []  # (tag, hidden?)
        self._in_title = False
        self._li_depth = 0

    @property
    def _hidden(self) -> bool:
        return any(h for _, h in self._stack)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "title":
            self._in_title = True
        hidden = (
            tag in _SKIP_TAGS
            or "hidden" in a
            or a.get("aria-hidden", "").lower() == "true"
            or a.get("type", "").lower() == "hidden"
            or bool(_RE_HIDDEN_STYLE.search(a.get("style", "")))
        )
        if hidden and tag not in _SKIP_TAGS:
            self.hidden_elements += 1
        if tag in _VOID:
            if tag == "br" and not self._hidden:
                self.out.append("\n")
            if tag == "img" and not self._hidden and a.get("alt"):
                self.out.append(f" [تصویر: {a['alt'][:80]}] ")
            return
        self._stack.append((tag, hidden))
        if self._hidden:
            return
        if re.fullmatch(r"h[1-6]", tag):
            self.out.append("\n\n" + "#" * int(tag[1]) + " ")
        elif tag == "li":
            self.out.append("\n- ")
        elif tag in ("td", "th"):
            self.out.append(" | ")
        elif tag in _BLOCK_TAGS:
            self.out.append("\n\n")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag == "title":
            self._in_title = False
        for i in range(len(self._stack) - 1, -1, -1):  # tolerate unclosed tags
            if self._stack[i][0] == tag:
                del self._stack[i:]
                break
        if not self._hidden and (tag in _BLOCK_TAGS or re.fullmatch(r"h[1-6]", tag)):
            self.out.append("\n")

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
            return
        if self._hidden:
            skip = self._stack and self._stack[-1][0] in ("script", "style", "svg", "math", "head")
            if data.strip() and not skip:
                self.hidden.append(data.strip())
            return
        self.out.append(data)

    def handle_comment(self, data: str) -> None:
        if data.strip():
            self.comments.append(data.strip())


@dataclass
class HtmlText:
    title: str
    text: str
    hidden_text: str
    comments: list[str]
    hidden_elements: int


def html_to_text(html: str) -> HtmlText:
    parser = _Extractor()
    parser.feed(html)
    parser.close()
    text = unescape("".join(parser.out))
    text = re.sub(r"[ \t ]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return HtmlText(
        title=re.sub(r"\s+", " ", parser.title).strip(),
        text=text,
        hidden_text="\n".join(parser.hidden + parser.comments)[:20000],
        comments=parser.comments,
        hidden_elements=parser.hidden_elements,
    )
