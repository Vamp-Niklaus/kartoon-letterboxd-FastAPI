import re
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

LETTERBOXD_ORIGIN = "https://letterboxd.com"


def slugify(value: str = "") -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", (value or "").lower().strip())
    return cleaned.strip("-")


def normalize_list_url(raw_url: str) -> str:
    joined = urljoin(LETTERBOXD_ORIGIN, raw_url)
    parsed = urlparse(joined)
    path = re.sub(r"/page/\d+/?$", "", parsed.path, flags=re.IGNORECASE)
    if not path.endswith("/"):
        path += "/"
    return f"{LETTERBOXD_ORIGIN}{path}"


def extract_list_identity(raw_url: str) -> dict[str, str]:
    normalized = normalize_list_url(raw_url)
    parts = [p for p in urlparse(normalized).path.split("/") if p]
    if len(parts) >= 3 and parts[1] == "list":
        owner, list_slug = parts[0], parts[2]
        return {
            "url": normalized,
            "owner": owner,
            "listSlug": list_slug,
            "slug": f"{owner}--{list_slug}",
        }
    fallback = slugify("-".join(parts)) or "list"
    return {
        "url": normalized,
        "owner": parts[0] if parts else "letterboxd",
        "listSlug": fallback,
        "slug": fallback,
    }


def _parse_owner_rating(li_tag) -> float | None:
    raw = li_tag.get("data-owner-rating")
    if raw and str(raw).isdigit() and int(raw) > 0:
        return int(raw) / 2.0
    star_el = li_tag.select_one("span.rating")
    if not star_el:
        return None
    star_text = star_el.get_text(strip=True)
    if not star_text:
        return None
    full = star_text.count("★")
    half = 0.5 if "½" in star_text else 0.0
    total = full + half
    return total if total > 0 else None


def parse_letterboxd_list_page(html: str, page_url: str = "") -> dict:
    soup = BeautifulSoup(html, "html.parser")

    h1 = soup.select_one("h1.title-1")
    og_title = soup.select_one('meta[property="og:title"]')
    title_tag = soup.select_one("title")
    title = (
        (h1.get_text(strip=True) if h1 else "")
        or (og_title.get("content", "").strip() if og_title else "")
        or (re.sub(r"\s*•\s*Letterboxd.*$", "", title_tag.get_text(strip=True), flags=re.I) if title_tag else "")
    )

    desc_el = soup.select_one(".list-description .body-text") or soup.select_one(".body-text.-prose")
    meta_desc = soup.select_one('meta[name="description"]')
    description = (desc_el.get_text(" ", strip=True) if desc_el else "") or (
        meta_desc.get("content", "").strip() if meta_desc else ""
    )

    owner_el = soup.select_one("a.owner .displayname") or soup.select_one('span[itemprop="name"]')
    owner = owner_el.get_text(strip=True) if owner_el else (extract_list_identity(page_url)["owner"] if page_url else "letterboxd")

    items = []
    seen_slugs: set[str] = set()

    for li in soup.select("ul.poster-list > li, ul.film-list > li, div.poster-grid > ul > li"):
        poster = li.select_one("[data-target-link], [data-film-slug], .film-poster")
        link_el = li.select_one('a[href^="/film/"]')
        target_link = (poster.get("data-target-link") if poster else None) or (link_el.get("href") if link_el else "") or ""
        slug_match = re.search(r"/film/([^/]+)/?", target_link)
        film_slug = (poster.get("data-film-slug") if poster else None) or (slug_match.group(1) if slug_match else "")
        if not film_slug or film_slug in seen_slugs:
            continue
        seen_slugs.add(film_slug)

        img = li.select_one("img")
        img_alt = img.get("alt", "").strip() if img else ""
        item_name = (
            (poster.get("data-item-name") if poster else None)
            or (poster.get("data-film-name") if poster else None)
            or img_alt
            or film_slug.replace("-", " ")
        )
        year_attr = poster.get("data-film-release-year") if poster else None
        year_match = re.search(r"\((\d{4})\)\s*$", item_name)
        release_year = int(year_attr) if (year_attr and str(year_attr).isdigit()) else (int(year_match.group(1)) if year_match else None)
        clean_title = re.sub(r"\s*\(\d{4}\)\s*$", "", item_name).strip() if year_match else item_name

        idx_attr = poster.get("data-list-index") if poster else None
        position = int(idx_attr) + 1 if (idx_attr is not None and str(idx_attr).isdigit()) else None

        items.append(
            {
                "filmSlug": film_slug,
                "filmUrl": f"{LETTERBOXD_ORIGIN}/film/{film_slug}/",
                "title": clean_title,
                "releaseYear": release_year if (release_year and release_year > 0) else None,
                "ownerRating": _parse_owner_rating(li),
                "position": position,
            }
        )

    next_el = soup.select_one("a.next")
    next_href = next_el.get("href", "") if next_el else ""
    next_url = urljoin(LETTERBOXD_ORIGIN, next_href) if next_href else None

    total_pages = 1
    for p_el in soup.select(".paginate-pages a, .paginate-pages span"):
        txt = p_el.get_text(strip=True)
        if txt.isdigit() and int(txt) > total_pages:
            total_pages = int(txt)

    return {
        "title": title,
        "description": description,
        "owner": owner,
        "items": items,
        "nextUrl": next_url,
        "totalPages": total_pages,
    }


def parse_letterboxd_film_page(html: str, film_slug: str = "") -> dict:
    soup = BeautifulSoup(html, "html.parser")

    tmdb_el = soup.select_one('a[href*="themoviedb.org/movie/"], a[data-track-action="TMDB"]')
    tmdb_href = tmdb_el.get("href", "") if tmdb_el else ""
    tmdb_match = re.search(r"themoviedb\.org/movie/(\d+)", tmdb_href) or re.search(r"themoviedb\.org/movie/(\d+)", html)
    tmdb_id = int(tmdb_match.group(1)) if tmdb_match else None

    imdb_el = soup.select_one('a[href*="imdb.com/title/"]')
    imdb_href = imdb_el.get("href", "") if imdb_el else ""
    imdb_match = re.search(r"imdb\.com/title/(tt\d+)", imdb_href) or re.search(r"imdb\.com/title/(tt\d+)", html)
    imdb_id = imdb_match.group(1) if imdb_match else ""

    h1_name = soup.select_one("h1.headline-1 .name") or soup.select_one("h1.headline-1")
    og_title = soup.select_one('meta[property="og:title"]')
    og_title_str = og_title.get("content", "").strip() if og_title else ""
    title = (h1_name.get_text(strip=True) if h1_name else "") or re.sub(r"\s*\(\d{4}\)\s*$", "", og_title_str).strip()

    yr_el = soup.select_one(".releaseyear a")
    yr_match = re.search(r"\((\d{4})\)", og_title_str)
    year_text = (yr_el.get_text(strip=True) if yr_el else "") or (yr_match.group(1) if yr_match else "")
    release_year = int(year_text) if re.fullmatch(r"\d{4}", year_text) else None

    dir_el = soup.select_one('meta[name="twitter:data1"]')
    director = dir_el.get("content", "").strip() if dir_el else ""

    rat_el = soup.select_one('meta[name="twitter:data2"]')
    rat_raw = rat_el.get("content", "") if rat_el else ""
    rat_match = re.search(r"([\d.]+)\s+out of\s+5", rat_raw, re.IGNORECASE)
    lb_rating = float(rat_match.group(1)) if rat_match else None

    genres = []
    seen_genres: set[str] = set()
    for g in soup.select('a[href*="/films/genre/"]'):
        txt = g.get_text(strip=True)
        if txt and txt not in seen_genres:
            seen_genres.add(txt)
            genres.append(txt)

    footer_el = soup.select_one(".text-link.text-footer")
    runtime_match = re.search(r"(\d+)\s*mins?", footer_el.get_text(" ", strip=True) if footer_el else "", re.IGNORECASE)
    runtime = int(runtime_match.group(1)) if runtime_match else None

    ov_el = soup.select_one(".truncate p")
    meta_desc = soup.select_one('meta[name="description"]')
    overview = (ov_el.get_text(" ", strip=True) if ov_el else "") or (meta_desc.get("content", "").strip() if meta_desc else "")

    bd_el = soup.select_one("#backdrop")
    backdrop_url = (bd_el.get("data-backdrop") or bd_el.get("data-backdrop2x") or "") if bd_el else ""

    og_img = soup.select_one('meta[property="og:image"]')
    poster_url = og_img.get("content", "").strip() if og_img else ""

    return {
        "slug": film_slug,
        "filmUrl": f"{LETTERBOXD_ORIGIN}/film/{film_slug}/" if film_slug else "",
        "tmdbId": tmdb_id if (tmdb_id and tmdb_id > 0) else None,
        "imdbId": imdb_id,
        "title": title,
        "releaseYear": release_year,
        "director": director,
        "letterboxdRating": lb_rating,
        "genres": genres,
        "runtime": runtime,
        "overview": overview,
        "posterUrl": poster_url,
        "backdropUrl": backdrop_url,
    }


def parse_letterboxd_list_directory(html: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    results = []
    seen: set[str] = set()

    for el in soup.select("section.list-set, article.list-summary, li.list-summary, .results li"):
        link = el.select_one('h2 a[href*="/list/"], a.list-link[href*="/list/"], a[href*="/list/"]')
        href = link.get("href", "") if link else ""
        if not href or "/list/" not in href:
            continue
        identity = extract_list_identity(href)
        if identity["url"] in seen:
            continue
        seen.add(identity["url"])

        name = link.get_text(strip=True) or identity["listSlug"].replace("-", " ")
        owner_el = el.select_one(".attribution a.owner, .owner a")
        owner = owner_el.get_text(strip=True) if owner_el else identity["owner"]
        if not owner or owner == name or " " in owner:
            owner = identity["owner"]

        count_el = el.select_one(".value, .film-count")
        count_txt = (count_el.get_text(" ", strip=True) if count_el else "").replace(",", "")
        cm = re.search(r"(\d+)", count_txt)
        movie_count = int(cm.group(1)) if cm else 0

        desc_el = el.select_one(".body-text, .list-description")
        description = desc_el.get_text(" ", strip=True) if desc_el else ""

        preview_images: list[str] = []
        preview_posters: list[dict] = []
        for img in el.select(".poster-list img, .film-poster img, img"):
            src = (img.get("src") or img.get("data-src") or "").strip()
            if not src or "empty-poster" in src or "avatar" in src or "/static/" in src:
                continue
            if src in preview_images:
                continue
            poster_wrap = img.find_parent(attrs={"data-film-slug": True}) or img.find_parent(attrs={"data-target-link": True})
            film_slug = poster_wrap.get("data-film-slug", "") if poster_wrap else ""
            if not film_slug and poster_wrap:
                m_slug = re.search(r"/film/([^/]+)/?", poster_wrap.get("data-target-link", ""))
                film_slug = m_slug.group(1) if m_slug else ""
            preview_images.append(src)
            preview_posters.append(
                {
                    "title": img.get("alt", "").strip(),
                    "filmSlug": film_slug,
                    "posterUrl": src,
                }
            )
            if len(preview_images) >= 5:
                break

        results.append(
            {
                "name": name,
                "slug": identity["slug"],
                "listSlug": identity["listSlug"],
                "owner": owner,
                "url": identity["url"],
                "movieCount": movie_count,
                "description": description,
                "previewImages": preview_images,
                "previewPosters": preview_posters,
            }
        )

    next_el = soup.select_one("a.next")
    next_href = next_el.get("href", "") if next_el else ""
    next_url = urljoin(LETTERBOXD_ORIGIN, next_href) if next_href else None
    return {"results": results, "nextUrl": next_url}
