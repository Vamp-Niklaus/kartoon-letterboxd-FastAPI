from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app.db import COLLECTIONS, get_db
from app.kartoons import live_client
from app.main import app


def _seed():
    db = get_db()
    now = datetime.now(timezone.utc)
    db[COLLECTIONS["KARTOONS_SHOWS"]].insert_many(
        [
            {
                "slug": "doraemon",
                "kartoonsId": "show-1",
                "title": "Doraemon",
                "searchTitle": "doraemon",
                "category": "Anime",
                "rating": 8.2,
                "featured": False,
                "image": "https://img/dora.jpg",
                "startYear": 1979,
                "watchStatus": "watched",
                "userRating": 9,
                "detailSyncedAt": now,
                "status": "ongoing",
            },
            {
                "slug": "featured-show",
                "kartoonsId": "show-2",
                "title": "Featured Show",
                "searchTitle": "featured show",
                "category": "Cartoon",
                "rating": 7,
                "featured": True,
                "image": "https://img/feat.jpg",
                "startYear": 2020,
            },
            {
                "slug": "plain-show",
                "kartoonsId": "show-3",
                "title": "Plain Show",
                "searchTitle": "plain show",
                "category": "cartoon",
                "rating": 9,
                "featured": False,
                "image": "https://img/plain.jpg",
                "startYear": 2024,
            },
        ]
    )
    db[COLLECTIONS["KARTOONS_MOVIES"]].insert_many(
        [
            {
                "slug": "doraemon-movie",
                "kartoonsId": "movie-1",
                "title": "Doraemon Movie",
                "searchTitle": "doraemon movie",
                "category": "Cartoon",
                "rating": 6,
                "image": "https://img/m.jpg",
                "releaseYear": 2014,
            },
            {
                "slug": "other-movie",
                "kartoonsId": "movie-2",
                "title": "Other Movie",
                "searchTitle": "other movie",
                "category": "Cartoon",
                "rating": 5,
                "image": "https://img/o.jpg",
            },
        ]
    )
    db[COLLECTIONS["KARTOONS_EPISODES"]].insert_many(
        [
            {
                "showSlug": "doraemon",
                "seasonSlug": "s1",
                "seasonNumber": 1,
                "episodeNumber": 2,
                "kartoonsId": "ep-2",
                "title": "Two",
            },
            {
                "showSlug": "doraemon",
                "seasonSlug": "s1",
                "seasonNumber": 1,
                "episodeNumber": 1,
                "kartoonsId": "ep-1",
                "title": "One",
                "watchStatus": "watching",
            },
        ]
    )


@pytest.fixture()
def client():
    _seed()
    with TestClient(app) as test_client:
        yield test_client
    db = get_db()
    for key in ("KARTOONS_SHOWS", "KARTOONS_MOVIES", "KARTOONS_EPISODES"):
        db[COLLECTIONS[key]].delete_many({})


def test_list_order_category_and_privacy(client):
    res = client.get("/api/kartoons/shows?page=1&category=cartoon&limit=10")
    assert res.status_code == 200
    body = res.json()
    assert body["pagination"]["total"] == 2
    assert body["pagination"]["totalPages"] == 1
    assert [item["slug"] for item in body["data"]] == ["featured-show", "plain-show"]
    dumped = res.text
    assert "watchStatus" not in dumped
    assert "userRating" not in dumped
    anime = client.get("/api/kartoons/shows?category=Anime")
    assert anime.json()["data"][0]["_id"] == "show-1"


def test_episodes_sort_and_season_number(client):
    res = client.get("/api/kartoons/shows/doraemon/season/season-1/all-episodes")
    assert res.status_code == 200
    rows = res.json()["data"]
    assert [row["episodeNumber"] for row in rows] == [1, 2]
    assert rows[0]["_id"] == "ep-1"
    assert "watchStatus" not in res.text


def test_search_ranking_and_type(client):
    res = client.get("/api/kartoons/search?q=doraemon")
    slugs = [item["slug"] for item in res.json()["data"]]
    assert slugs[0] == "doraemon"
    assert "doraemon-movie" in slugs
    movies = client.get("/api/kartoons/search?q=doraemon&type=movie")
    assert [item["slug"] for item in movies.json()["data"]] == ["doraemon-movie"]


def test_parse_hop_keeps_playlists_and_takes_bare_urls():
    assert live_client.parse_hop(b"#EXTM3U\nhttps://cdn.example/a.m3u8\n") == ""
    assert live_client.parse_hop(b'{"streams":[]}') == ""
    assert live_client.parse_hop(b"https://cdn.example/real.m3u8\n") == "https://cdn.example/real.m3u8"
    assert live_client.parse_hop(b"") == ""


def test_resolve_stream_uses_stored_token(client, monkeypatch):
    def fake_resolve(kind, target_id):
        assert kind == "series"
        assert target_id == "episode-1"
        return [{"url": "https://cdn.example/play.m3u8", "label": "Hindi"}]

    monkeypatch.setattr("app.routes.kartoons_routes.resolve_streams", fake_resolve)
    res = client.get("/api/kartoons/resolve-stream?type=series&id=episode-1")
    assert res.status_code == 200
    body = res.json()
    assert body["success"] is True
    assert body["streams"][0]["url"] == "https://cdn.example/play.m3u8"
    assert "stored-token" not in res.text


def test_stream_entries_accept_nested_and_external_urls():
    nested = live_client._stream_entries({"data": {"sources": [{"externalUrl": "https://cdn.example/a"}]}})
    assert nested[0]["externalUrl"] == "https://cdn.example/a"
    assert live_client._stream_url({"externalUrl": "https://cdn.example/a"}) == "https://cdn.example/a"
    assert live_client._stream_entries({"streams": []}) == []


def test_unknown_slug_without_live(client, monkeypatch):
    def _missing(*_args, **_kwargs):
        raise live_client.KartoonsLiveError(404)

    monkeypatch.setattr(live_client, "fetch_live", _missing)
    res = client.get("/api/kartoons/shows/missing-show")
    assert res.status_code == 404


def test_live_miss_writes_through(client, monkeypatch):
    def fake_live(path, params=None):
        return {"success": True, "data": {"_id": "live-1", "slug": "new-show", "title": "New Show", "image": "https://img/n.jpg", "watchStatus": "seen"}, "related": []}

    monkeypatch.setattr(live_client, "fetch_live", fake_live)
    res = client.get("/api/kartoons/shows/new-show")
    assert res.status_code == 200
    assert res.json()["source"] == "live"
    assert "watchStatus" not in res.text
    stored = get_db()[COLLECTIONS["KARTOONS_SHOWS"]].find_one({"slug": "new-show"})
    assert stored["kartoonsId"] == "live-1"
    assert "watchStatus" not in stored
