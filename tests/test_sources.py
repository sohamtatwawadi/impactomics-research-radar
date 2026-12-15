from datetime import date

import httpx
import pytest
import respx

from radar.sources import others, pubmed
from radar.sources.http import Http, SourceError

START, END = date(2026, 12, 1), date(2026, 12, 16)

PUBMED_XML = """<?xml version="1.0"?><PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>41000001</PMID>
<Article><Journal><Title>Genome Medicine</Title><JournalIssue><PubDate><Year>2026</Year><Month>Dec</Month></PubDate></JournalIssue></Journal>
<ArticleTitle>Phenotype-driven <i>variant prioritization</i></ArticleTitle>
<Abstract><AbstractText Label="BACKGROUND">Rare disease.</AbstractText><AbstractText Label="RESULTS">Top-1 accuracy rose.</AbstractText></Abstract>
<AuthorList><Author><LastName>Smith</LastName><Initials>A</Initials></Author></AuthorList>
<ArticleDate><Year>2026</Year><Month>12</Month><Day>09</Day></ArticleDate></Article></MedlineCitation>
<PubmedData><ArticleIdList><ArticleId IdType="doi">10.1186/s13073-026-1</ArticleId></ArticleIdList></PubmedData></PubmedArticle></PubmedArticleSet>"""


def fast_http():
    return Http(retries=2, backoff=0.0)


@respx.mock
def test_pubmed_search_parses_abstract_and_dates():
    respx.get(url__startswith=f"{pubmed.BASE}/esearch.fcgi").mock(
        return_value=httpx.Response(200, json={"esearchresult": {"idlist": ["41000001"]}}))
    respx.get(url__startswith=f"{pubmed.BASE}/efetch.fcgi").mock(return_value=httpx.Response(200, text=PUBMED_XML))
    [p] = pubmed.search(fast_http(), "x", START, END)
    assert p["title"] == "Phenotype-driven variant prioritization"
    assert p["abstract"].startswith("BACKGROUND: Rare disease.")
    assert p["published"] == "2026-12-09" and p["doi"] == "10.1186/s13073-026-1" and p["pmid"] == "41000001"


@respx.mock
def test_europepmc_marks_preprints():
    respx.get(url__startswith=others.EPMC).mock(return_value=httpx.Response(200, json={"resultList": {"result": [
        {"id": "PPR1", "source": "PPR", "title": "CNV <b>calling</b>", "authorString": "A B, C D.", "firstPublicationDate": "2026-12-05",
         "abstractText": "<p>abc</p>", "doi": "10.1101/x"}]}}))
    [p] = others.europepmc(fast_http(), "cnv", START, END)
    assert p["is_preprint"] and p["title"] == "CNV calling" and p["authors"] == ["A B", "C D"]


@respx.mock
def test_openalex_rebuilds_inverted_abstract():
    respx.get(url__startswith=others.OPENALEX).mock(return_value=httpx.Response(200, json={"results": [
        {"id": "W1", "doi": "https://doi.org/10.1/x", "title": "T", "publication_date": "2026-12-02",
         "abstract_inverted_index": {"world": [1], "hello": [0]}, "authorships": [], "ids": {"pmid": "https://pubmed.ncbi.nlm.nih.gov/123"},
         "primary_location": {"source": {"display_name": "J", "type": "journal"}}}]}))
    [p] = others.openalex(fast_http(), '"a" OR b', START, END)
    assert p["abstract"] == "hello world" and p["pmid"] == "123"


@respx.mock
def test_rxiv_paginates_and_filters_categories():
    def page(request):
        cursor = int(str(request.url).rstrip("/json").rsplit("/", 1)[-1])
        coll = [{"doi": f"10.1101/{cursor + i}", "title": f"t{cursor + i}", "category": "genomics" if i % 2 == 0 else "ecology",
                 "date": "2026-12-03", "version": "1", "authors": "A; B", "abstract": "x"} for i in range(100 if cursor < 100 else 20)]
        return httpx.Response(200, json={"messages": [{"total": 120}], "collection": coll})
    respx.get(url__startswith="https://api.biorxiv.org/details/biorxiv/").mock(side_effect=page)
    rows = others.rxiv(fast_http(), "biorxiv", START, END)
    assert len(rows) == 60 and all(r["is_preprint"] for r in rows)


@respx.mock
def test_http_retries_then_fails():
    route = respx.get("https://api.crossref.org/works").mock(return_value=httpx.Response(503))
    h = fast_http()
    with pytest.raises(SourceError):
        h.get("https://api.crossref.org/works")
    assert route.call_count == 3 and h.failed_requests == 1


@respx.mock
def test_http_recovers_after_transient_error():
    respx.get("https://api.openalex.org/works").mock(side_effect=[httpx.Response(429), httpx.Response(200, json={"results": []})])
    assert fast_http().json("https://api.openalex.org/works") == {"results": []}
