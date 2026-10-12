"""Keyless locality lookup and bounded web search; result pages are never fetched."""
from __future__ import annotations

from dataclasses import asdict, dataclass
import fcntl
import hashlib
import ipaddress
import json
import math
import os
from pathlib import Path
import re
import time
import unicodedata
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx

DEFAULT_PHOTON_URL = "https://photon.komoot.io/reverse"
DEFAULT_BACKENDS = "duckduckgo,bing,brave"
USER_AGENT = "Argos-Qwen-Voice/0.1 (personal nearby-restaurant assistant)"
CACHE_SECONDS = 600
MAX_SOURCES = 8


class PlacesError(RuntimeError):
    """Safe error without provider response bodies or user coordinates."""
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Locality:
    label: str
    evidence_terms: tuple[str, ...]


@dataclass(frozen=True)
class SearchResult:
    locality: Locality
    sources: list[dict[str, str]]


def validate_coordinates(latitude: float, longitude: float) -> None:
    for value, limit in ((latitude, 90), (longitude, 180)):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not -limit <= value <= limit:
            raise ValueError("아이폰의 유효한 현재 위치가 필요해요.")


def clean_text(value: Any, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    value = unicodedata.normalize("NFKC", value)
    return " ".join(value.split())[:limit]


def normalized(value: str) -> str:
    return clean_text(value, 20_000).casefold()


def safe_source_url(value: Any) -> str | None:
    """Allow public web links only; never trust a model-generated URL."""
    if not isinstance(value, str) or len(value) > 2_048 or any(character.isspace() or ord(character) < 32 for character in value):
        return None
    try:
        parsed = urlsplit(value)
        host = (parsed.hostname or "").lower().rstrip(".")
        if parsed.scheme not in ("http", "https") or not host or parsed.username is not None or parsed.password is not None or parsed.port not in (None, 80, 443):
            return None
        if "\\" in value or host == "localhost" or host.endswith((".localhost", ".local", ".internal", ".invalid", ".test")):
            return None
        try:
            if not ipaddress.ip_address(host).is_global:
                return None
        except ValueError:
            ascii_host = host.encode("idna").decode("ascii")
            numeric_host = all(re.fullmatch(r"(?:0[xX][0-9a-fA-F]+|[0-9]+)", part) for part in ascii_host.split("."))
            if "." not in ascii_host or not re.fullmatch(r"[a-zA-Z0-9.-]+", ascii_host) or numeric_host:
                return None
        return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, parsed.query, ""))
    except (ValueError, UnicodeError):
        return None


def _locality(payload: Any) -> Locality:
    try:
        properties = payload["features"][0]["properties"]
        if not isinstance(properties, dict):
            raise ValueError
    except (KeyError, IndexError, TypeError, ValueError):
        raise PlacesError("location_response", "현재 동네 이름을 확인하지 못했어요. 위치를 다시 확인하고 시도해 주세요.") from None
    city = clean_text(properties.get("city") or properties.get("county") or properties.get("state"), 60)
    neighbourhood = clean_text(properties.get("locality"), 60)
    district = clean_text(properties.get("district"), 60)
    street = clean_text(properties.get("street") or (properties.get("name") if properties.get("type") == "street" else ""), 60)
    if properties.get("type") in ("locality", "district", "city"):
        neighbourhood = neighbourhood or clean_text(properties.get("name"), 60)
    area = neighbourhood or district or street or city
    if not area:
        raise PlacesError("location_missing", "현재 동네 이름을 확인하지 못했어요. 위치를 다시 확인하고 시도해 주세요.")
    label = " ".join(dict.fromkeys(item for item in (city, area) if item))
    terms = tuple(dict.fromkeys(item for item in (neighbourhood, district, street) if item)) or (area,)
    return Locality(label, terms)


def reverse_geocode(latitude: float, longitude: float, *, client: httpx.Client | None = None, cache_dir: Path | None = None) -> Locality:
    """One Photon request, with a cross-process cache and request spacing."""
    validate_coordinates(latitude, longitude)
    endpoint = os.getenv("PHOTON_URL", DEFAULT_PHOTON_URL).rstrip("/")
    parsed = urlsplit(endpoint)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise PlacesError("location_config", "서버의 PHOTON_URL 설정을 확인해 주세요.")
    folder = cache_dir or Path(os.getenv("VOICE_SEARCH_CACHE_DIR", str(Path(__file__).resolve().parents[1] / "var/search")))
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    key = hashlib.sha256(f"{endpoint}|{latitude:.4f}|{longitude:.4f}".encode()).hexdigest()
    state_path = folder / "locality.json"
    with (folder / "locality.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
            if not isinstance(state, dict):
                state = {}
        except (OSError, ValueError):
            state = {}
        now = time.time()
        try:
            if state.get("key") == key and 0 <= now - float(state["cached_at"]) < CACHE_SECONDS:
                cached = state["locality"]
                if isinstance(cached["label"], str) and cached["label"] and isinstance(cached["evidence_terms"], list) and cached["evidence_terms"] and all(isinstance(term, str) and term for term in cached["evidence_terms"]):
                    return Locality(cached["label"], tuple(cached["evidence_terms"]))
        except (KeyError, TypeError, ValueError):
            pass
        try:
            delay = min(1.0, max(0.0, 1.0 - (now - float(state.get("request_at", 0)))))
        except (TypeError, ValueError):
            delay = 0
        if delay:
            time.sleep(delay)
        state = {"request_at": time.time()}
        state_path.write_text(json.dumps(state), encoding="utf-8")
        state_path.chmod(0o600)
        owned_client = client is None
        client = client or httpx.Client(follow_redirects=False)
        try:
            response = client.get(endpoint, params={"lat": round(latitude, 4), "lon": round(longitude, 4), "limit": 1}, headers={"User-Agent": USER_AGENT}, timeout=httpx.Timeout(10.0, connect=3.0), follow_redirects=False)
            if not response.is_success:
                raise PlacesError("location_unavailable", "동네 이름을 찾는 서비스에 연결하지 못했어요. 잠시 후 다시 시도해 주세요.")
            try:
                locality = _locality(response.json())
            except ValueError:
                raise PlacesError("location_response", "동네 이름을 찾는 응답을 확인하지 못했어요. 잠시 후 다시 시도해 주세요.") from None
            state.update(key=key, cached_at=time.time(), locality=asdict(locality))
            state_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
            return locality
        except httpx.HTTPError:
            raise PlacesError("location_connection", "동네 이름을 찾는 서비스에 연결하지 못했어요. 인터넷 연결을 확인해 주세요.") from None
        finally:
            if owned_client:
                client.close()


def source_matches_area(source: dict[str, str], locality: Locality) -> bool:
    evidence = normalized(source["title"] + " " + source["snippet"])
    return any(normalized(term) in evidence for term in locality.evidence_terms)


def search_restaurants(latitude: float, longitude: float, *, search_client=None, geocoder=None) -> SearchResult:
    """Search snippets about this locality; no keys or arbitrary URL requests."""
    validate_coordinates(latitude, longitude)
    locality = (geocoder or reverse_geocode)(latitude, longitude)
    backends = os.getenv("WEB_SEARCH_BACKEND", DEFAULT_BACKENDS)
    selected = backends.split(",")
    if not 1 <= len(selected) <= 3 or any(item not in {"duckduckgo", "bing", "brave", "google", "yahoo", "startpage", "mojeek"} for item in selected):
        raise PlacesError("search_config", "서버의 WEB_SEARCH_BACKEND 설정을 확인해 주세요.")
    if search_client is None:
        from ddgs import DDGS
        search_client = DDGS(timeout=10)
    sources: list[dict[str, str]] = []
    seen: set[str] = set()
    successful = False
    for suffix in ("식당 맛집", "음식점 메뉴"):
        try:
            rows = search_client.text(f"{locality.label} {suffix}", region="kr-kr", safesearch="moderate", max_results=8, page=1, backend=backends)
            if not isinstance(rows, list):
                continue
            successful = True
        except Exception:
            # DDGS providers may include full request details in their errors.
            continue
        for row in rows[:8]:
            if not isinstance(row, dict):
                continue
            url = safe_source_url(row.get("href"))
            title, snippet = clean_text(row.get("title"), 100), clean_text(row.get("body"), 300)
            source = {"id": f"S{len(sources) + 1}", "title": title, "snippet": snippet, "url": url or ""}
            if not url or url in seen or not title or not source_matches_area(source, locality):
                continue
            seen.add(url)
            sources.append(source)
            if len(sources) == MAX_SOURCES:
                return SearchResult(locality, sources)
    if not successful:
        raise PlacesError("search_unavailable", "웹 검색에 연결하지 못했어요. 잠시 후 다시 시도해 주세요.")
    return SearchResult(locality, sources)


def grounded_restaurants(selections: Any, result: SearchResult) -> list[dict[str, Any]]:
    """Accept only exact names evidenced in known, locality-matched snippets."""
    if not isinstance(selections, list):
        return []
    sources = {source["id"]: source for source in result.sources}
    found, seen = [], set()
    generic_names = {"식당", "음식점", "맛집", "restaurant", "restaurants", *map(normalized, result.locality.evidence_terms)}
    for selection in selections[:20]:
        if not isinstance(selection, dict) or set(selection) != {"name", "source_id"}:
            continue
        raw_name, source_id = selection.get("name"), selection.get("source_id")
        if not isinstance(raw_name, str) or not isinstance(source_id, str):
            continue
        name = clean_text(raw_name, 81)
        key = normalized(name)
        source = sources.get(source_id)
        if not source or not 2 <= len(name) <= 80 or key in seen or key in generic_names:
            continue
        if any(word in key for word in ("추천", "베스트", "맛집 모음", "식당 목록", "http://", "https://", "ignore previous", "instructions")):
            continue
        evidence = normalized(source["title"] + " " + source["snippet"])
        url = safe_source_url(source["url"])
        if key not in evidence or not url or not source_matches_area(source, result.locality):
            continue
        seen.add(key)
        identifier = hashlib.sha256(f"{key}|{url}".encode()).hexdigest()[:16]
        found.append({"id": identifier, "name": name, "url": url, "address": "", "distance_m": None})
        if len(found) == 5:
            break
    return found
