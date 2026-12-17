import pytest
from fastapi.testclient import TestClient

from app.db import COLLECTIONS, get_db
from app.letterboxd.completeness import compute_completeness
from app.main import app


def test_completeness_thresholds():
    movies = [{"tmdbId": 1}] * 9 + [{}]
    assert compute_completeness({"populated": True, "movieCount": 10, "expectedCount": 10, "movies": movies})["isComplete"] is True
    assert compute_completeness({"populated": True, "movieCount": 8, "expectedCount": 10, "movies": movies[:8]})["isComplete"] is False
    few = [{"tmdbId": 1}] * 8 + [{}, {}]
    assert compute_completeness({"populated": True, "movieCount": 10, "expectedCount": 10, "movies": few})["isComplete"] is False


@pytest.fixture()
def client():
    db = get_db()
    db[COLLECTIONS["LISTS_ONLY"]].delete_many({})
    db[COLLECTIONS["LETTERBOXD_FILMS"]].delete_many({})
    movies = [{"letterboxdSlug": f"film-{i}", "title": f"Film {i}", "tmdbId": i + 1, "poster_path": "/p.jpg", "media_type": "Movie"} for i in range(10)]
    db[COLLECTIONS["LISTS_ONLY"]].insert_many(
        [
            {
                "slug": "oscars--best",
                "listSlug": "best",
                "name": "Best",
                "owner": "oscars",
                "url": "https://letterboxd.com/oscars/list/best/",
                "expectedCount": 10,
                "movieCount": 10,
                "resolvedCount": 10,
                "isComplete": True,
                "populated": True,
                "previewImages": ["https://img/a.jpg"],
                "movies": movies,
            },
            {
                "slug": "user--partial",
                "listSlug": "partial",
                "name": "Partial",
                "owner": "user",
                "expectedCount": 10,
                "movieCount": 2,
                "isComplete": False,
                "populated": False,
                "banner": "https://img/b.jpg",
                "movies": [],
            },
        ]
    )
    with TestClient(app) as test_client:
        yield test_client


def test_cards_complete_and_films_do_not_scrape(client, monkeypatch):
    def _no_scrape(*_args, **_kwargs):
        raise AssertionError("scrape")

    monkeypatch.setattr("app.letterboxd.list_service.scrape_and_store_list", _no_scrape)
    cards = client.get("/api/letterboxd/cards?complete=true")
    assert cards.status_code == 200
    assert [c["slug"] for c in cards.json()["cards"]] == ["oscars--best"]
    films = client.get("/api/letterboxd/cards/best/films?limit=3&resolvedOnly=true")
    assert films.status_code == 200
    assert len(films.json()["films"]) == 3
    assert films.json()["films"][0]["tmdbId"] == 1
    assert films.json()["hasMore"] is True


def test_map_batch_does_not_overwrite_verified(client):
    films = get_db()[COLLECTIONS["LETTERBOXD_FILMS"]]
    films.insert_one({"slug": "parasite-2019", "tmdbId": 496243, "tmdbSource": "film-page"})
    res = client.post(
        "/api/letterboxd/films/map-batch",
        json={"items": [{"slug": "parasite-2019", "tmdbId": 1, "tmdbType": "movie", "source": "client-search"}]},
    )
    assert res.status_code == 200
    assert res.json()["skipped"] == 1
    assert films.find_one({"slug": "parasite-2019"})["tmdbId"] == 496243
    bad = client.post("/api/letterboxd/films/map-batch", json={"items": [{"slug": "Bad Slug", "tmdbId": 1, "tmdbType": "movie", "source": "client-search"}]})
    assert bad.status_code == 422
    lookup = client.post("/api/letterboxd/films/lookup", json={"slugs": ["parasite-2019"]})
    assert lookup.json()["films"]["parasite-2019"]["tmdbId"] == 496243
