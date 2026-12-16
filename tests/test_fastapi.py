import time
from fastapi.testclient import TestClient

from app.config import settings
from app.letterboxd.parser import (
    extract_list_identity,
    parse_letterboxd_film_page,
    parse_letterboxd_list_directory,
    parse_letterboxd_list_page,
)
from app.main import app


def test_parser_functions():
    ident = extract_list_identity("https://letterboxd.com/oscars/list/oscar-winning-films-best-picture/page/2/")
    assert ident["slug"] == "oscars--oscar-winning-films-best-picture"

    lst_html = """
    <html><body>
      <h1 class="title-1">Best Picture</h1>
      <ul class="poster-list">
        <li class="posteritem" data-owner-rating="10">
          <div data-target-link="/film/parasite-2019/" data-list-index="0"><img alt="Parasite" /></div>
        </li>
      </ul>
    </body></html>
    """
    parsed = parse_letterboxd_list_page(lst_html, ident["url"])
    assert parsed["title"] == "Best Picture"
    assert len(parsed["items"]) == 1
    assert parsed["items"][0]["filmSlug"] == "parasite-2019"
    assert parsed["items"][0]["ownerRating"] == 5.0

    film_html = """
    <html>
      <head><meta name="twitter:data1" content="Bong Joon Ho" /><meta name="twitter:data2" content="4.56 out of 5" /></head>
      <body>
        <h1 class="headline-1"><span class="name">Parasite</span></h1>
        <span class="releaseyear"><a>2019</a></span>
        <a href="https://www.themoviedb.org/movie/496243/">TMDB</a>
        <a href="https://www.imdb.com/title/tt6751668/">IMDb</a>
      </body>
    </html>
    """
    film = parse_letterboxd_film_page(film_html, "parasite-2019")
    assert film["tmdbId"] == 496243
    assert film["imdbId"] == "tt6751668"

    dir_html = (
        '<section class="list-set">'
        '<h2><a href="/official/list/2024-highest-rated-films/">2024 Top</a></h2>'
        '<ul class="poster-list">'
        '<li><img src="https://a.ltrbxd.com/p1.jpg" alt="F1" /></li>'
        '<li><img src="https://a.ltrbxd.com/p2.jpg" alt="F2" /></li>'
        '</ul>'
        '<span class="value">50 films</span>'
        '</section>'
    )
    d = parse_letterboxd_list_directory(dir_html)
    assert len(d["results"]) == 1
    assert d["results"][0]["movieCount"] == 50
    assert d["results"][0]["previewImages"] == ["https://a.ltrbxd.com/p1.jpg", "https://a.ltrbxd.com/p2.jpg"]


def test_endpoints_health_ui_and_admin_token_first_seen():
    with TestClient(app) as client:
        # Health JSON & HTML
        h_json = client.get("/health", headers={"Accept": "application/json"})
        assert h_json.status_code == 200
        assert h_json.json()["mongodb_connected"] is True

        h_html = client.get("/health", headers={"Accept": "text/html"})
        assert h_html.status_code == 200
        assert "LIVE & HEALTHY" in h_html.text

        # Pages
        assert client.get("/").status_code == 200
        assert client.get("/docs").status_code == 200
        assert client.get("/admin").status_code == 200

        # Letterboxd cloud DB data (lists-only collection)
        cats = client.get("/api/letterboxd/categories")
        assert cats.status_code == 200
        assert len(cats.json()["categories"]) >= 5

        lo = client.get("/api/letterboxd/lists-only?limit=5")
        assert lo.status_code == 200
        assert lo.json()["collection"] == "lists-only"
        assert lo.json()["total"] >= 100

        lst = client.get("/api/letterboxd/lists?limit=5&onlyRendered=true")
        assert lst.status_code == 200
        assert len(lst.json()["lists"]) == 5
        assert all(item.get("previewImages") for item in lst.json()["lists"])

        # Admin password-only auth
        assert client.get("/api/admin/kartoons-tokens").status_code == 401
        assert client.post("/api/admin/login", json={"password": "wrong-password"}).status_code == 401

        login = client.post("/api/admin/login", json={"password": settings.admin_password})
        assert login.status_code == 200
        assert login.json()["ok"] is True

        # Token first-seen timestamp preservation check
        r1 = client.put("/api/admin/kartoons-tokens", json={"access_token": "tok_test_alpha_111111"})
        assert r1.status_code == 200
        first_seen = r1.json()["access_added_at"]
        assert first_seen is not None

        time.sleep(0.05)
        r2 = client.put("/api/admin/kartoons-tokens", json={"access_token": "tok_test_alpha_111111"})
        assert r2.status_code == 200
        assert r2.json()["access_added_at"] == first_seen
