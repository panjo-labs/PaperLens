"""The citation manager: APA 7, Vancouver, BibTeX and RIS from saved papers."""

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.schemas.paper import Paper
from app.services.citations import apa, bibtex, bibtex_key, ris, split_name, vancouver


def paper(**kw):
    base = dict(id="pubmed:1", title="Yoga for chronic low back pain: a randomized trial", authors=["Jane Smith", "Raj K Patel"],
                journal="Spine", publication_date="2024-03-01", doi="10.1/abc", source="pubmed", source_id="1")
    return Paper(**{**base, **kw})


@pytest.mark.parametrize(("name", "family", "given"), [
    ("Lesley D Gillespie", "Gillespie", ["Lesley", "D"]), ("Ludwig van Beethoven", "van Beethoven", ["Ludwig"]),
    ("Anna de la Cruz", "de la Cruz", ["Anna"]), ("Plato", "Plato", []), ("Jean-Pierre Dupont", "Dupont", ["Jean-Pierre"]),
])
def test_names_are_split_into_family_and_given(name, family, given):
    assert split_name(name) == (family, given)


# --- APA 7 ------------------------------------------------------------------------------------------------------------------


def test_apa_two_authors():
    text, html = apa(paper())
    assert text == "Smith, J., & Patel, R. K. (2024). Yoga for chronic low back pain: a randomized trial. Spine. https://doi.org/10.1/abc"
    assert "<i>Spine</i>." in html


def test_apa_one_author_no_year_no_doi():
    text, _ = apa(paper(authors=["Jean-Pierre Dupont"], publication_date=None, doi=None, url="https://example.org/a"))
    assert text == "Dupont, J.-P. (n.d.). Yoga for chronic low back pain: a randomized trial. Spine. https://example.org/a"


def test_apa_without_authors_moves_the_title_first():
    text, _ = apa(paper(authors=[]))
    assert text.startswith("Yoga for chronic low back pain: a randomized trial. (2024). Spine.")


def test_apa_lists_19_authors_then_an_ellipsis_then_the_last():
    names = [f"X Author{i}" for i in range(1, 26)]
    text, _ = apa(paper(authors=names))
    assert "Author19, X., . . . Author25, X. (2024)" in text and "Author20" not in text


def test_apa_html_is_escaped():
    _, html = apa(paper(title="Effects of <b> & ampersands", journal="J & K"))
    assert "&lt;b&gt; &amp; ampersands" in html and "<i>J &amp; K</i>" in html


# --- Vancouver ----------------------------------------------------------------------------------------------------------------


def test_vancouver():
    text, _ = vancouver(paper())
    assert text == "Smith J, Patel RK. Yoga for chronic low back pain: a randomized trial. Spine. 2024. doi:10.1/abc"


def test_vancouver_et_al_after_six_named_authors():
    authors = ["Ann Alpha", "Bea Beta", "Cy Gamma", "Di Delta", "Ed Epsilon", "Flo Zeta", "Gus Eta", "Hal Theta"]
    text, _ = vancouver(paper(authors=authors))
    assert text.startswith("Alpha A, Beta B, Gamma C, Delta D, Epsilon E, Zeta F, et al. Yoga")


# --- BibTeX and RIS ------------------------------------------------------------------------------------------------------------


def test_bibtex_entry_escapes_latex_and_protects_title_case():
    out = bibtex([paper(title="50% better & faster_trials", journal="J #1")])
    assert out.startswith("@article{smith2024better,")
    assert "author = {Smith, Jane and Patel, Raj K}" in out
    assert r"title = {{50\% better \& faster\_trials}}" in out and r"journal = {J \#1}" in out
    assert "doi = {10.1/abc}" in out and "url = {https://doi.org/10.1/abc}" in out


def test_bibtex_keys_are_unique_within_one_export():
    out = bibtex([paper(), paper(id="pubmed:2")])
    assert "@article{smith2024yoga," in out and "@article{smith2024yogaa," in out


def test_bibtex_key_without_authors_or_year():
    assert bibtex_key(paper(authors=[], publication_date=None)) == "anon" + "nd" + "yoga"


def test_ris_records_use_standard_tags_and_crlf():
    out = ris([paper(abstract="Line one.\nLine two.")])
    lines = out.split("\r\n")
    assert lines[:4] == ["TY  - JOUR", "AU  - Smith, Jane", "AU  - Patel, Raj K", "TI  - Yoga for chronic low back pain: a randomized trial"]
    assert "T2  - Spine" in lines and "PY  - 2024" in lines and "DA  - 2024/03/01" in lines and "DO  - 10.1/abc" in lines
    assert "AB  - Line one. Line two." in lines and "ER  - " in lines


# --- the endpoints ------------------------------------------------------------------------------------------------------------


@pytest.fixture
def setup(settings):
    with TestClient(create_app(settings)) as c:
        token = c.post("/auth/register", json={"email": "a@example.edu", "password": "long enough password"}).json()["token"]
        who = {"Authorization": f"Bearer {token}"}
        pid = c.post("/projects", json={"name": "Review"}, headers=who).json()["id"]
        first = c.post(f"/projects/{pid}/papers", json={"paper": paper().model_dump(mode="json")}, headers=who).json()
        second = c.post(f"/projects/{pid}/papers", json={"paper": paper(id="pubmed:2", title="Pilates at work").model_dump(mode="json")}, headers=who).json()
        yield c, who, pid, first, second


def test_the_reference_list_in_both_styles(setup):
    c, who, pid, first, second = setup
    apa_list = c.get(f"/projects/{pid}/citations", headers=who).json()
    assert [x["entry_id"] for x in apa_list] == [first["id"], second["id"]] and apa_list[0]["style"] == "apa"
    assert apa_list[0]["text"].startswith("Smith, J., & Patel, R. K. (2024).")
    assert c.get(f"/projects/{pid}/citations?style=vancouver", headers=who).json()[0]["text"].startswith("Smith J, Patel RK.")
    assert c.get(f"/projects/{pid}/citations?style=harvard", headers=who).status_code == 422


def test_exports_download_as_files_and_can_be_limited_to_chosen_papers(setup):
    c, who, pid, first, second = setup
    response = c.get(f"/projects/{pid}/citations/export?format=bibtex", headers=who)
    assert response.status_code == 200 and response.headers["content-type"].startswith("application/x-bibtex")
    assert response.headers["content-disposition"] == f'attachment; filename="project-{pid}.bib"'
    assert response.text.count("@article{") == 2

    only_one = c.get(f"/projects/{pid}/citations/export?format=ris&entry_ids={second['id']}", headers=who)
    assert only_one.text.count("TY  - JOUR") == 1 and "Pilates at work" in only_one.text
    assert c.get(f"/projects/{pid}/citations/export?format=docx", headers=who).status_code == 422


def test_citations_need_a_signed_in_owner(setup, settings):
    c, who, pid, *_ = setup
    assert c.get(f"/projects/{pid}/citations").status_code == 401


# --- volume, issue and pages ----------------------------------------------------------------------------------------------------


def test_references_include_volume_issue_and_pages_when_known():
    full = paper(volume="70", issue="2", pages="203-213")
    assert apa(full)[0] == "Smith, J., & Patel, R. K. (2024). Yoga for chronic low back pain: a randomized trial. Spine, 70(2), 203\u2013213. https://doi.org/10.1/abc"
    assert "<i>Spine</i>, <i>70</i>(2), 203\u2013213." in apa(full)[1]
    assert vancouver(full)[0] == "Smith J, Patel RK. Yoga for chronic low back pain: a randomized trial. Spine. 2024;70(2):203-213. doi:10.1/abc"
    out = bibtex([full])
    assert "volume = {70}" in out and "number = {2}" in out and "pages = {203--213}" in out
    lines = ris([full]).split("\r\n")
    assert {"VL  - 70", "IS  - 2", "SP  - 203", "EP  - 213"} <= set(lines)


def test_a_volume_without_issue_or_pages_is_still_cited():
    assert apa(paper(volume="70"))[0].count("Spine, 70.") == 1
    assert "2024;70." in vancouver(paper(volume="70"))[0]


def test_parsers_read_volume_issue_and_pages(efetch_xml):
    from app.providers.crossref_parser import parse_crossref_response
    from app.providers.pubmed_parser import parse_pubmed_xml

    chiro = next(p for p in parse_pubmed_xml(efetch_xml) if p.id == "pubmed:42813137")
    assert (chiro.volume, chiro.issue, chiro.pages) == ("70", "2", "203-213")
    item = {"DOI": "10.1/x", "title": ["T"], "volume": "12", "issue": "3", "page": "100-110"}
    crossref = parse_crossref_response({"status": "ok", "message": {"items": [item]}})[0]
    assert (crossref.volume, crossref.issue, crossref.pages) == ("12", "3", "100-110")
    numbered = parse_crossref_response({"status": "ok", "message": {"items": [{**item, "page": None, "article-number": "e0123"}]}})[0]
    assert numbered.pages == "e0123"
