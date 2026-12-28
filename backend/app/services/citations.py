"""Reference formatting for the citation manager: APA 7, Vancouver, BibTeX and RIS, from the metadata we have.

Honest limits:
* Providers give authors as "Given Family" ("Lesley D Gillespie"). The surname is taken as the last word, plus a lowercase
  particle before it ("van der Berg"); a surname written first, or a two-word surname without a particle, will be split wrong.
* Volume, issue and pages come from PubMed or Crossref when they give them; papers saved before that was added (or whose
  provider gives none) are cited with journal, year and DOI only.
* Titles are kept as the provider wrote them (APA's sentence case is not applied automatically).
"""

import html
import re
import unicodedata

from app.schemas.paper import Paper

_PARTICLES = {"van", "von", "de", "der", "den", "da", "di", "du", "dos", "das", "del", "della", "la", "le", "ter", "ten", "bin", "al"}


def split_name(name: str) -> tuple[str, list[str]]:
    """(family name, given names) from "Given Middle Family"."""
    words = name.split()
    if len(words) <= 1:
        return name.strip(), []
    family_start = len(words) - 1
    while family_start > 1 and words[family_start - 1].lower() in _PARTICLES:
        family_start -= 1
    return " ".join(words[family_start:]), words[:family_start]


def _initials(given: list[str], *, dotted: bool) -> str:
    parts = []
    for word in given:
        pieces = [p for p in word.split("-") if p]
        if dotted:
            parts.append("-".join(f"{p[0].upper()}." for p in pieces))
        else:
            parts.append("".join(p[0].upper() for p in pieces))
    return (" " if dotted else "").join(parts)


def _year(paper: Paper) -> str | None:
    return paper.publication_date[:4] if paper.publication_date else None


def _sentence(text: str) -> str:
    text = text.strip()
    return text if text.endswith((".", "?", "!")) else f"{text}."


def _link(paper: Paper) -> str | None:
    return f"https://doi.org/{paper.doi}" if paper.doi else paper.url


# --- APA 7 ---------------------------------------------------------------------------------------------------------------


def _apa_author(name: str) -> str:
    family, given = split_name(name)
    initials = _initials(given, dotted=True)
    return f"{family}, {initials}" if initials else family


def apa(paper: Paper) -> tuple[str, str]:
    """(plain text, HTML with the journal in italics)."""
    names = [_apa_author(a) for a in paper.authors]
    if len(names) > 20:  # APA 7: the first 19, an ellipsis, then the last author
        authors = ", ".join(names[:19]) + ", . . . " + names[-1]
    elif len(names) > 1:
        authors = ", ".join(names[:-1]) + ", & " + names[-1]
    else:
        authors = names[0] if names else ""
    year = f"({_year(paper) or 'n.d.'})."
    title = _sentence(paper.title)
    head = f"{authors} {year} {title}" if authors else f"{title} {year}"  # no author: the title takes the author's place
    source, source_html = _apa_source(paper)
    link = _link(paper)
    text = " ".join(x for x in (head, source, link) if x)
    return text, " ".join(x for x in (html.escape(head), source_html, html.escape(link) if link else None) if x)


def _apa_source(paper: Paper) -> tuple[str | None, str | None]:
    """"Journal, 12(3), 100–110." with the journal and volume in italics (APA 7); only the parts we have."""
    if not paper.journal:
        return None, None
    pages = paper.pages.replace("-", "\u2013") if paper.pages else None  # APA uses an en dash in page ranges
    text, markup = paper.journal, f"<i>{html.escape(paper.journal)}</i>"
    if paper.volume:
        issue = f"({paper.issue})" if paper.issue else ""
        text += f", {paper.volume}{issue}"
        markup += f", <i>{html.escape(paper.volume)}</i>{html.escape(issue)}"
    if pages:
        text += f", {pages}"
        markup += f", {html.escape(pages)}"
    return f"{text}.", f"{markup}."


# --- Vancouver (ICMJE / NLM) -----------------------------------------------------------------------------------------------


def vancouver(paper: Paper) -> tuple[str, str]:
    names = []
    for name in paper.authors[:6]:
        family, given = split_name(name)
        initials = _initials(given, dotted=False)
        names.append(f"{family} {initials}".strip())
    authors = ", ".join(names) + (", et al." if len(paper.authors) > 6 else ".") if names else ""
    parts = [authors, _sentence(paper.title)]
    if paper.journal:
        parts.append(_sentence(paper.journal))
    if _year(paper) and paper.volume:  # "2024;12(3):100-110."
        issue = f"({paper.issue})" if paper.issue else ""
        parts.append(f"{_year(paper)};{paper.volume}{issue}" + (f":{paper.pages}." if paper.pages else "."))
    elif _year(paper):
        parts.append(f"{_year(paper)}.")
    if paper.doi:
        parts.append(f"doi:{paper.doi}")
    elif paper.url:
        parts.append(f"Available from: {paper.url}")
    text = " ".join(p for p in parts if p)
    return text, html.escape(text)


# --- BibTeX ------------------------------------------------------------------------------------------------------------------

_LATEX_SPECIAL = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_", "{": r"\{", "}": r"\}",
                  "~": r"\textasciitilde{}", "^": r"\textasciicircum{}"}


def _latex(text: str) -> str:
    return "".join(_LATEX_SPECIAL.get(c, c) for c in text)


def _ascii_word(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9]", "", plain).lower()


def bibtex_key(paper: Paper) -> str:
    family = _ascii_word(split_name(paper.authors[0])[0]) if paper.authors else "anon"
    first_word = next((_ascii_word(w) for w in paper.title.split() if len(_ascii_word(w)) > 3), "paper")
    return f"{family or 'anon'}{_year(paper) or 'nd'}{first_word}"


def bibtex(papers: list[Paper]) -> str:
    entries, used = [], set()
    for paper in papers:
        key = base = bibtex_key(paper)
        suffix = ord("a")
        while key in used:  # two papers with the same key get "a", "b", ...
            key, suffix = f"{base}{chr(suffix)}", suffix + 1
        used.add(key)
        authors = " and ".join(f"{_latex(f)}, {_latex(' '.join(g))}" if g else _latex(f) for f, g in map(split_name, paper.authors))
        fields = [("author", authors), ("title", "{" + _latex(paper.title) + "}"), ("journal", _latex(paper.journal or "")),
                  ("year", _year(paper) or ""), ("volume", _latex(paper.volume or "")), ("number", _latex(paper.issue or "")),
                  ("pages", _latex(paper.pages.replace("-", "--")) if paper.pages else ""), ("doi", paper.doi or ""), ("url", _link(paper) or "")]
        body = ",\n".join(f"  {name} = {{{value}}}" for name, value in fields if value)
        entries.append(f"@article{{{key},\n{body}\n}}")
    return "\n\n".join(entries) + "\n"


# --- RIS (Zotero, Mendeley, EndNote) -------------------------------------------------------------------------------------------


def ris(papers: list[Paper]) -> str:
    records = []
    for paper in papers:
        lines = ["TY  - JOUR"]
        for name in paper.authors:
            family, given = split_name(name)
            lines.append(f"AU  - {family}, {' '.join(given)}" if given else f"AU  - {family}")
        lines.append(f"TI  - {paper.title}")
        start, _, end = (paper.pages or "").partition("-")
        for tag, value in (("T2", paper.journal), ("PY", _year(paper)), ("DA", (paper.publication_date or "").replace("-", "/") or None),
                           ("VL", paper.volume), ("IS", paper.issue), ("SP", start or None), ("EP", end or None),
                           ("DO", paper.doi), ("UR", _link(paper)), ("AB", " ".join((paper.abstract or "").split()) or None)):
            if value:
                lines.append(f"{tag}  - {value}")
        lines.append("ER  - ")
        records.append("\r\n".join(lines))
    return "\r\n\r\n".join(records) + "\r\n"


STYLES = {"apa": apa, "vancouver": vancouver}
EXPORTS = {"bibtex": (bibtex, "application/x-bibtex", "bib"), "ris": (ris, "application/x-research-info-systems", "ris")}
