#!/usr/bin/env python3
"""
sc_genre_playlists.py
─────────────────────
Organises your SoundCloud liked tracks (and optionally followed artists'
tracks) into playlists by genre tag.

Requires genre_utils.py in the same folder.

Features
────────
  • Alias normalisation   — via genre_utils.ALIASES
  • Blocklist filtering   — via genre_utils.BLOCKLIST
  • Fuzzy clustering      — length-aware edit-distance merging
  • Min-tracks filter     — skip genres with too few tracks
  • Dual cache            — liked + followed tracks cached separately
  • Checkpoint/resume     — followed-artist fetch saves every 50 artists
  • Deduplication         — tracks in both sources counted once
  • Free Downloads        — auto-playlist for downloadable tracks
  • DataDome detection    — pauses and notifies on block, waits for fix
  • Windows notifications — toast popup on block and completion

Authentication  —  unofficial API-v2
─────────────────────────────────────
  1. Go to soundcloud.com (logged in) in Edge/Chrome
  2. DevTools → Network tab → reload
  3. Create a test playlist, click the POST request:
       URL query param   client_id=...
       Request header    Authorization: OAuth ...
       URL query param   app_version=...
       Request header    x-datadome-clientid=...
  4. Set values in the CONFIGURATION block below.
  Tokens expire ~90 days; DataDome token expires per session.
"""

from __future__ import annotations

import json
import logging
import os
import random
import subprocess
import sys
import time
import argparse
from pathlib import Path
from typing import Iterator

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from genre_utils import (
    build_genre_map, extract_raw_genres,
    FUZZY_AVAILABLE,
)

# ─────────────────────────────────────────────────────────────
#  CONFIGURATION  — fill in your values here
# ─────────────────────────────────────────────────────────────
CLIENT_ID    = ""
OAUTH_TOKEN  = ""
APP_VERSION  = ""
DEFAULT_USER = ""
DATADOME_ID  = ""

MAX_GENRES      = 3
MIN_TRACKS      = 5
FUZZY_THRESHOLD = 2
MAX_PER_ARTIST  = 0    # 0 = fetch ALL tracks per followed artist

READ_DELAY  = 1.5
WRITE_DELAY = 3.0

RETRY_STATUSES = {500, 502, 503, 504}   # NOT 429/403 — handle those manually
MAX_RETRIES    = 3
BACKOFF_FACTOR = 5
PAGE_SIZE      = 200

LIKES_CACHE        = os.environ.get("SC_CACHE",              "sc_liked_tracks.json")
FOLLOWS_CACHE      = os.environ.get("SC_FOLLOWS_CACHE",      "sc_followed_tracks.json")
FOLLOWS_CHECKPOINT = os.environ.get("SC_FOLLOWS_CHECKPOINT", "sc_followed_checkpoint.json")

BASE_URL = "https://api-v2.soundcloud.com"

# ─────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)


# ══════════════════════════════════════════════════════════════
#  CUSTOM EXCEPTIONS
# ══════════════════════════════════════════════════════════════

class AuthError(Exception):
    """401 — token or client_id expired."""
    pass


class DataDomeBlock(Exception):
    """403 — DataDome blocked the request."""
    pass


# ══════════════════════════════════════════════════════════════
#  HTTP CLIENT
# ══════════════════════════════════════════════════════════════

def _make_session(oauth_token: str) -> requests.Session:
    session = requests.Session()
    session.headers.update({
        "Authorization":        oauth_token,
        "Accept":               "application/json, text/javascript, */*; q=0.01",
        "Content-Type":         "application/json",
        "Origin":               "https://soundcloud.com",
        "Referer":              "https://soundcloud.com/",
        "x-datadome-clientid": DATADOME_ID,
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/146.0.0.0 Safari/537.36 Edg/146.0.0.0"
        ),
        "sec-ch-ua":          '"Chromium";v="146", "Not-A.Brand";v="24", "Microsoft Edge";v="146"',
        "sec-ch-ua-mobile":   "?0",
        "sec-ch-ua-platform": '"Windows"',
        "sec-fetch-dest":     "empty",
        "sec-fetch-mode":     "cors",
        "sec-fetch-site":     "same-site",
    })
    retry = Retry(
        total=MAX_RETRIES,
        backoff_factor=BACKOFF_FACTOR,
        status_forcelist=RETRY_STATUSES,
        allowed_methods={"GET", "POST", "PUT"},
        raise_on_status=False,
    )
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


class SoundCloudClient:
    def __init__(self, client_id: str, oauth_token: str, app_version: str):
        self.client_id   = client_id
        self.app_version = app_version
        self.session     = _make_session(oauth_token)

    def _p(self, **extra) -> dict:
        return {
            "client_id":   self.client_id,
            "app_version": self.app_version,
            "app_locale":  "de",
            **extra,
        }

    def _get(self, endpoint_url: str, **params) -> dict:
        r = self.session.get(endpoint_url, params=self._p(**params))
        self._check(r)
        return r.json()

    def _post(self, path: str, body: dict) -> dict:
        r = self.session.post(f"{BASE_URL}{path}", json=body, params=self._p())
        if not r.ok:
            log.debug("  POST response: %s", r.text[:300])
        self._check(r)
        return r.json()

    def _put(self, path: str, body: dict) -> dict:
        r = self.session.put(f"{BASE_URL}{path}", json=body, params=self._p())
        if not r.ok:
            log.debug("  PUT response: %s", r.text[:300])
        self._check(r)
        return r.json()

    @staticmethod
    def _check(r: requests.Response) -> None:
        if r.status_code == 401:
            raise AuthError(
                "401 Unauthorized — token or client_id has expired.\n"
                "  Re-grab from DevTools on soundcloud.com and update the script."
            )
        if r.status_code == 403:
            raise DataDomeBlock(
                "403 Forbidden — DataDome block detected.\n"
                "  Switch VPN server or wait, then grab a fresh x-datadome-clientid."
            )
        r.raise_for_status()

    def _paginate(self, start_url: str, label: str,
                  max_items: int = 0) -> Iterator[dict]:
        url    = start_url
        params = self._p(limit=PAGE_SIZE, linked_partitioning=1)
        total  = 0
        page   = 0
        while url:
            r = self.session.get(url, params=params)
            self._check(r)
            data  = r.json()
            items = data.get("collection", [])
            for item in items:
                yield item
                total += 1
                if max_items and total >= max_items:
                    if label:
                        print(f"\r  {label}: {total} items (limit reached).        ")
                    return
            page += 1
            if label:
                print(f"\r  {label}: page {page}, {total} items …",
                      end="", flush=True)
            url    = data.get("next_href")
            params = {}
            if url:
                time.sleep(READ_DELAY + random.uniform(0, 0.5))
        if label:
            print(f"\r  {label}: {total} items fetched.        ")

    def resolve_user(self, username: str) -> dict:
        log.info("Resolving user '%s' …", username)
        return self._get(f"{BASE_URL}/resolve",
                         **{"url": f"https://soundcloud.com/{username}"})

    def get_liked_tracks(self, user_id: int) -> list[dict]:
        log.info("Fetching liked tracks …")
        items = list(self._paginate(
            f"{BASE_URL}/users/{user_id}/likes", "liked items"))
        tracks = []
        for item in items:
            t = item.get("track") or (item if item.get("kind") == "track" else None)
            if t:
                tracks.append(t)
        log.info("  Liked tracks: %d (from %d liked items)", len(tracks), len(items))
        return tracks

    def get_followed_users(self, user_id: int) -> list[dict]:
        log.info("Fetching followed users …")
        return list(self._paginate(
            f"{BASE_URL}/users/{user_id}/followings", "followings"))

    def get_user_tracks(self, user_id: int,
                        max_tracks: int = 0) -> list[dict]:
        return list(self._paginate(
            f"{BASE_URL}/users/{user_id}/tracks",
            label="",
            max_items=max_tracks,
        ))

    def get_my_playlists(self, user_id: int) -> list[dict]:
        log.info("Fetching your playlists …")
        playlists = []
        for item in self._paginate(
                f"{BASE_URL}/users/{user_id}/playlists", "playlists"):
            pl = item.get("playlist") or item
            if pl.get("is_album") is False and pl.get("user"):
                playlists.append(pl)
        return playlists

    def get_playlist_track_ids(self, playlist_id: int) -> list[int]:
        try:
            data = self._get(
                f"{BASE_URL}/playlists/{playlist_id}/tracks",
                limit=PAGE_SIZE, linked_partitioning=1,
            )
            if isinstance(data, dict) and "collection" in data:
                ids = [t["id"] for t in data["collection"]]
                next_url = data.get("next_href")
                while next_url:
                    r = self.session.get(next_url)
                    self._check(r)
                    page = r.json()
                    ids.extend(t["id"] for t in page.get("collection", []))
                    next_url = page.get("next_href")
                    time.sleep(READ_DELAY)
                return ids
        except (DataDomeBlock, AuthError):
            raise
        except Exception:
            pass
        data2 = self._get(f"{BASE_URL}/playlists/{playlist_id}")
        return [t["id"] for t in data2.get("tracks", [])]

    def create_playlist(self, title: str, track_ids: list[int]) -> dict:
        log.info("  ✚  Creating  '%s'  (%d tracks) …", title, len(track_ids))
        result = self._post("/playlists", {
            "playlist": {
                "title":          title,
                "sharing":        "private",
                "tracks":         track_ids,
                "_resource_type": "playlist",
            }
        })
        time.sleep(WRITE_DELAY)
        return result

    def update_playlist_tracks(self, playlist_id: int,
                               track_ids: list[int]) -> dict:
        result = self._put(f"/playlists/{playlist_id}", {
            "playlist": {
                "tracks":         track_ids,
                "_resource_type": "playlist",
            }
        })
        time.sleep(WRITE_DELAY)
        return result


# ══════════════════════════════════════════════════════════════
#  NOTIFICATIONS & BLOCK HANDLING
# ══════════════════════════════════════════════════════════════

def windows_notify(title: str, message: str) -> None:
    """Send a Windows toast notification via PowerShell."""
    try:
        title   = title.replace("'", "`'")
        message = message.replace("'", "`'")
        ps_cmd = (
            f"[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, "
            f"ContentType = WindowsRuntime] | Out-Null;"
            f"$template = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent("
            f"[Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
            f"$template.SelectSingleNode('//text[@id=1]').InnerText = '{title}';"
            f"$template.SelectSingleNode('//text[@id=2]').InnerText = '{message}';"
            f"$toast = [Windows.UI.Notifications.ToastNotification]::new($template);"
            f"[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("
            f"'SoundCloud Script').Show($toast);"
        )
        subprocess.Popen(
            ["powershell", "-WindowStyle", "Hidden", "-Command", ps_cmd],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        pass


def wait_for_unblock(client: SoundCloudClient) -> None:
    """Pause and wait until the DataDome block is resolved."""
    windows_notify(
        "SoundCloud Script — Blocked",
        "DataDome block detected. Switch VPN / grab new token, then press Enter in terminal.",
    )
    print("\n\n⚠  DataDome block detected!")
    print("   Options:")
    print("   1. Switch VPN server")
    print("   2. Wait 15–30 minutes for the ban to lift")
    print("   3. Connect to mobile hotspot")
    print()
    print("   Also grab a fresh x-datadome-clientid from Edge DevTools")
    print("   and update DATADOME_ID in the script before continuing.")
    print()
    while True:
        input("   Press Enter when ready to retry …")
        print("   Testing connection …")
        try:
            r = client.session.get(
                f"{BASE_URL}/me",
                params=client._p(),
            )
            if r.status_code == 200:
                windows_notify(
                    "SoundCloud Script — Resumed",
                    "Connection restored, continuing.",
                )
                print("   Connection OK — resuming.\n")
                return
            elif r.status_code == 403:
                print("   Still blocked. Try a different VPN server or wait longer.")
            else:
                print(f"   Got status {r.status_code} — try again.")
        except Exception as e:
            print(f"   Connection error: {e}")


# ══════════════════════════════════════════════════════════════
#  CACHE & CHECKPOINT HELPERS
# ══════════════════════════════════════════════════════════════

def load_cache(path: str) -> list[dict] | None:
    p = Path(path)
    if not p.exists():
        return None
    try:
        with p.open(encoding="utf-8") as f:
            data = json.load(f)
        log.info("  Cache '%s': %d tracks loaded.", path, len(data))
        return data
    except Exception as e:
        log.warning("Could not read cache '%s': %s — will re-fetch.", path, e)
        return None


def save_cache(path: str, tracks: list[dict]) -> None:
    try:
        with Path(path).open("w", encoding="utf-8") as f:
            json.dump(tracks, f)
        log.info("  Cached %d tracks → '%s'", len(tracks), path)
    except Exception as e:
        log.warning("Could not write cache '%s': %s", path, e)


def load_checkpoint(path: str) -> tuple[list[dict], set[int]]:
    """Load partial followed-tracks progress. Returns (tracks, processed_user_ids)."""
    p = Path(path)
    if not p.exists():
        return [], set()
    try:
        with p.open(encoding="utf-8") as f:
            data = json.load(f)
        tracks = data.get("tracks", [])
        done   = set(data.get("processed_ids", []))
        log.info("  Checkpoint: %d tracks, %d artists already processed.",
                 len(tracks), len(done))
        return tracks, done
    except Exception as e:
        log.warning("Could not read checkpoint '%s': %s", path, e)
        return [], set()


def save_checkpoint(path: str, tracks: list[dict],
                    processed_ids: set[int]) -> None:
    try:
        with Path(path).open("w", encoding="utf-8") as f:
            json.dump({"tracks": tracks,
                       "processed_ids": list(processed_ids)}, f)
    except Exception as e:
        log.warning("Could not write checkpoint: %s", e)


# ══════════════════════════════════════════════════════════════
#  FREE DOWNLOAD DETECTION
# ══════════════════════════════════════════════════════════════

def is_free_download(track: dict) -> bool:
    """Return True if a track appears to offer a free download."""
    if track.get("downloadable") and track.get("has_downloads_left"):
        return True
    purchase_url   = (track.get("purchase_url")   or "").lower()
    purchase_title = (track.get("purchase_title") or "").lower()
    if any(kw in purchase_url or kw in purchase_title
           for kw in ["free", "freedownload", "download"]):
        return True
    tag_list = (track.get("tag_list") or "").lower()
    if any(kw in tag_list for kw in [
        "free download", "freedownload", "free dl", "freedl",
        "free zip", "free ep", "free track",
    ]):
        return True
    title = (track.get("title") or "").lower()
    if any(kw in title for kw in [
        "[free]", "(free)", "[free download]", "(free download)",
        "[freedownload]", "free dl", "free download",
    ]):
        return True
    description = (track.get("description") or "").lower()
    if any(kw in description for kw in [
        "free download", "freedownload", "download for free",
        "free dl", "bandcamp.com", "dropbox.com",
    ]):
        return True
    return False


# ══════════════════════════════════════════════════════════════
#  MAIN LOGIC
# ══════════════════════════════════════════════════════════════

def run(
    username: str,
    dry_run: bool         = False,
    include_follows: bool = False,
    max_per_artist: int   = 0,
    follows_limit: int    = 0,   # 0 = process all remaining, N = process N artists this run
    no_cache: bool        = False,
    min_tracks: int       = MIN_TRACKS,
    fuzzy_threshold: int  = FUZZY_THRESHOLD,
    max_genres: int       = MAX_GENRES,
) -> None:

    client = SoundCloudClient(CLIENT_ID, OAUTH_TOKEN, APP_VERSION)

    # ── 1. Resolve user ──────────────────────────────────────────────────────
    try:
        user = client.resolve_user(username)
    except AuthError as e:
        log.error("%s", e)
        sys.exit(1)
    except DataDomeBlock:
        wait_for_unblock(client)
        user = client.resolve_user(username)

    if user.get("kind") != "user":
        log.error("'%s' did not resolve to a user.", username)
        sys.exit(1)
    user_id = user["id"]
    log.info("User: %s  (id=%d)", user["username"], user_id)

    # ── 2a. Liked tracks ─────────────────────────────────────────────────────
    likes_path = "" if no_cache else LIKES_CACHE
    liked = load_cache(likes_path) if likes_path else None
    if liked is None:
        liked = client.get_liked_tracks(user_id)
        if likes_path:
            save_cache(likes_path, liked)

    # ── 2b. Followed artists' tracks ─────────────────────────────────────────
    followed_tracks: list[dict] = []
    follows_complete = True   # becomes False if we hit the batch limit

    if include_follows:
        follows_path = "" if no_cache else FOLLOWS_CACHE
        followed_tracks = load_cache(follows_path) if follows_path else None

        if followed_tracks is None:
            followed_users = client.get_followed_users(user_id)
            log.info("Fetching tracks from %d followed artists …",
                     len(followed_users))

            followed_tracks, processed_ids = load_checkpoint(FOLLOWS_CHECKPOINT)
            processed_this_run = 0

            for i, fu in enumerate(followed_users, 1):
                fid   = fu["id"]
                fname = fu.get("username", str(fid))

                if fid in processed_ids:
                    continue

                # Batch limit — stop after N artists and save checkpoint
                if follows_limit and processed_this_run >= follows_limit:
                    follows_complete = False
                    log.info(
                        "  Batch limit reached (%d artists this run). "
                        "Run again to continue from artist %d/%d.",
                        follows_limit, i, len(followed_users),
                    )
                    save_checkpoint(FOLLOWS_CHECKPOINT,
                                    followed_tracks, processed_ids)
                    windows_notify(
                        "SoundCloud Script — Batch done",
                        f"Processed {processed_this_run} artists. "
                        f"{len(followed_users) - i + 1} remaining. Run again to continue.",
                    )
                    break

                print(
                    f"\r  [{i}/{len(followed_users)}]  {fname[:45]:<45}  "
                    f"({len(followed_tracks)} tracks so far)",
                    end="", flush=True,
                )
                try:
                    tracks = client.get_user_tracks(
                        fid, max_tracks=max_per_artist)
                    for t in tracks:
                        t["_source_artist"] = fname
                    followed_tracks.extend(tracks)
                    processed_ids.add(fid)
                    processed_this_run += 1
                except AuthError:
                    save_checkpoint(FOLLOWS_CHECKPOINT,
                                    followed_tracks, processed_ids)
                    raise
                except DataDomeBlock:
                    save_checkpoint(FOLLOWS_CHECKPOINT,
                                    followed_tracks, processed_ids)
                    log.warning("  Checkpoint saved at %d artists.",
                                len(processed_ids))
                    wait_for_unblock(client)
                except Exception as e:
                    log.debug("  Could not fetch tracks for %s: %s", fname, e)

                if len(processed_ids) % 50 == 0:
                    save_checkpoint(FOLLOWS_CHECKPOINT,
                                    followed_tracks, processed_ids)

                time.sleep(READ_DELAY + random.uniform(0, 0.5))

            print(
                f"\r  Fetched {len(followed_tracks)} tracks from "
                f"{len(processed_ids)} followed artists.        "
            )

            if follows_complete:
                # All artists processed — save final cache and clear checkpoint
                if follows_path:
                    save_cache(follows_path, followed_tracks)
                Path(FOLLOWS_CHECKPOINT).unlink(missing_ok=True)
                log.info("  All followed artists processed. Checkpoint cleared.")
            else:
                # Partial run — don't save final cache yet, keep checkpoint
                log.info(
                    "  Partial run complete. Checkpoint preserved for next run.\n"
                    "  Run the script again with --include-follows to continue."
                )

    # ── 3. Merge and deduplicate ──────────────────────────────────────────────
    seen_ids: set[int] = set()
    all_tracks: list[dict] = []
    for t in liked:
        if t["id"] not in seen_ids:
            all_tracks.append(t)
            seen_ids.add(t["id"])
    dupes = 0
    for t in followed_tracks:
        if t["id"] not in seen_ids:
            all_tracks.append(t)
            seen_ids.add(t["id"])
        else:
            dupes += 1

    log.info(
        "Total unique tracks: %d  (liked: %d, followed: %d, dupes skipped: %d)",
        len(all_tracks), len(liked), len(followed_tracks), dupes,
    )

    # ── 4. Build genre map ────────────────────────────────────────────────────
    genre_tracks, _, _ = build_genre_map(
        all_tracks, max_genres, min_tracks, fuzzy_threshold)

    no_tags = sum(
        1 for t in all_tracks if not extract_raw_genres(t, max_genres))
    log.info(
        "Playlists to create/update: %d  |  tracks without usable tags: %d",
        len(genre_tracks), no_tags,
    )

    # ── 4b. Free downloads special playlist ───────────────────────────────────
    free_dl_ids = [t["id"] for t in all_tracks if is_free_download(t)]
    log.info("Free download tracks found: %d", len(free_dl_ids))
    if free_dl_ids:
        genre_tracks["Free Downloads"] = free_dl_ids

    # ── 5. Load existing playlists ───────────────────────────────────────────
    existing     = client.get_my_playlists(user_id)
    playlist_map = {pl["title"].lower(): pl for pl in existing}
    log.info("Existing playlists: %d", len(playlist_map))

    # ── 6. Dry-run report ────────────────────────────────────────────────────
    if dry_run:
        MAX_PL_SIZE = 500
        print("\n── DRY RUN ── no changes will be written ──────────────────")
        rows  = sorted(genre_tracks.items(), key=lambda x: -len(x[1]))
        max_w = max((len(g) + 4 for g in genre_tracks), default=0)
        total_pls = 0
        for genre, tids in rows:
            n_parts = max(1, -(-len(tids) // MAX_PL_SIZE))  # ceiling division
            for part in range(1, n_parts + 1):
                title = genre if n_parts == 1 else f"{genre} {part}"
                status = "UPDATE" if title.lower() in playlist_map else "CREATE"
                start = (part - 1) * MAX_PL_SIZE
                chunk_size = len(tids[start:start + MAX_PL_SIZE])
                print(f"  [{status}]  {title:<{max_w}}  →  {chunk_size:>5} track(s)")
                total_pls += 1
        print(f"\n  Total playlists: {total_pls}")
        return

    # ── 7. Create / update playlists ─────────────────────────────────────────
    MAX_PL_SIZE = 500   # SoundCloud hard limit per playlist

    def chunk_title(genre: str, part: int, total: int) -> str:
        """Return playlist title, adding part number only when needed."""
        if total == 1:
            return genre
        return f"{genre} {part}"

    def split_into_chunks(ids: list[int]) -> list[list[int]]:
        """Split a track list into MAX_PL_SIZE chunks."""
        return [ids[i:i + MAX_PL_SIZE] for i in range(0, len(ids), MAX_PL_SIZE)]

    def _create(title: str, ids: list[int]) -> dict | None:
        try:
            pl = client.create_playlist(title, ids)
            return pl
        except DataDomeBlock:
            wait_for_unblock(client)
            try:
                return client.create_playlist(title, ids)
            except Exception as e:
                log.error("  Still failed after unblock: %s", e)
                return None
        except Exception as e:
            log.error("  Failed to create '%s': %s", title, e)
            return None

    def _update(title: str, pl_id: int, ids: list[int]) -> bool:
        try:
            client.update_playlist_tracks(pl_id, ids)
            return True
        except DataDomeBlock:
            wait_for_unblock(client)
            try:
                client.update_playlist_tracks(pl_id, ids)
                return True
            except Exception as e:
                log.error("  Still failed after unblock: %s", e)
                return False
        except Exception as e:
            log.error("  Failed to update '%s': %s", title, e)
            return False

    created = updated = skipped_pl = 0
    total_pl = len(genre_tracks)

    for idx, (genre, new_ids) in enumerate(sorted(genre_tracks.items()), 1):
        prefix = f"[{idx}/{total_pl}]"

        # Gather all existing part-playlists for this genre
        # Matches: "genre", "genre 2", "genre 3", ...
        existing_parts: dict[int, dict] = {}   # part_num → playlist
        for title, pl in playlist_map.items():
            base = genre.lower()
            if title == base:
                existing_parts[1] = pl
            elif title.startswith(base + " ") and title[len(base) + 1:].isdigit():
                existing_parts[int(title[len(base) + 1:])] = pl

        # Collect all track IDs already in existing parts
        existing_all: list[int] = []
        for part_num in sorted(existing_parts):
            pl_id = existing_parts[part_num]["id"]
            try:
                existing_all.extend(client.get_playlist_track_ids(pl_id))
            except DataDomeBlock:
                wait_for_unblock(client)
                try:
                    existing_all.extend(client.get_playlist_track_ids(pl_id))
                except Exception as e:
                    log.warning("  Could not fetch part %d of '%s': %s",
                                part_num, genre, e)
            except Exception as e:
                log.warning("  Could not fetch part %d of '%s': %s",
                            part_num, genre, e)

        # Merge: existing + new (deduped, order preserved)
        existing_set = set(existing_all)
        added = [tid for tid in new_ids if tid not in existing_set]
        merged = existing_all + added

        if not added and existing_parts:
            log.info("%s  '%s' — already up to date (%d tracks).",
                     prefix, genre, len(merged))
            skipped_pl += len(existing_parts) or 1
            continue

        log.info("%s  '%s': %d tracks total (%d new), splitting into chunks of %d …",
                 prefix, genre, len(merged), len(added), MAX_PL_SIZE)

        chunks = split_into_chunks(merged)
        n_chunks = len(chunks)

        for part_num, chunk in enumerate(chunks, 1):
            title = chunk_title(genre, part_num, n_chunks)

            if part_num in existing_parts:
                pl_id = existing_parts[part_num]["id"]
                log.info("  → Updating part %d/%d '%s' (%d tracks) …",
                         part_num, n_chunks, title, len(chunk))
                if _update(title, pl_id, chunk):
                    updated += 1
                else:
                    skipped_pl += 1
            else:
                log.info("  → Creating part %d/%d '%s' (%d tracks) …",
                         part_num, n_chunks, title, len(chunk))
                pl = _create(title, chunk)
                if pl:
                    playlist_map[title.lower()] = pl
                    created += 1
                else:
                    skipped_pl += 1

    log.info(
        "Done.  Created: %d  |  Updated: %d  |  Unchanged/failed: %d",
        created, updated, skipped_pl,
    )
    windows_notify(
        "SoundCloud Script — Done",
        f"Created: {created}  Updated: {updated}  Failed: {skipped_pl}",
    )


# ══════════════════════════════════════════════════════════════
#  CLI
# ══════════════════════════════════════════════════════════════

def main() -> None:
    global CLIENT_ID, OAUTH_TOKEN, APP_VERSION, DATADOME_ID
    global MAX_GENRES, MIN_TRACKS, FUZZY_THRESHOLD, READ_DELAY, WRITE_DELAY

    parser = argparse.ArgumentParser(
        description="Organise SoundCloud tracks into genre playlists.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Environment variables:
  SC_CLIENT_ID      client_id from DevTools
  SC_OAUTH_TOKEN    Authorization header value, e.g. "OAuth 2-..."
  SC_APP_VERSION    app_version from DevTools
  SC_DATADOME       x-datadome-clientid from DevTools (refresh each session)
  SC_USER           SoundCloud username (URL slug)
  SC_CACHE          liked-tracks cache  (default: sc_liked_tracks.json)
  SC_FOLLOWS_CACHE  followed-tracks cache (default: sc_followed_tracks.json)

Edit ALIASES and BLOCKLIST in genre_utils.py to tune tag normalisation.
        """,
    )
    parser.add_argument("--user", "-u", default=DEFAULT_USER)
    parser.add_argument("--dry-run", "-n", action="store_true",
                        help="Preview without writing anything.")
    parser.add_argument("--include-follows", action="store_true",
                        help="Include tracks from followed artists.")
    parser.add_argument("--max-per-artist", type=int, default=0, metavar="N",
                        help="Max tracks per followed artist (0=all).")
    parser.add_argument("--follows-limit", type=int, default=0, metavar="N",
                        help="Max followed artists to process per run (0=all). "
                             "Uses checkpoint to resume next run.")
    parser.add_argument("--min-tracks", type=int, default=MIN_TRACKS, metavar="N",
                        help=f"Min tracks for a genre playlist (default {MIN_TRACKS}).")
    parser.add_argument("--fuzzy-threshold", type=int, default=FUZZY_THRESHOLD,
                        metavar="N",
                        help=f"Max edit-distance for tag merging (default {FUZZY_THRESHOLD}).")
    parser.add_argument("--no-fuzzy", action="store_true",
                        help="Disable fuzzy clustering.")
    parser.add_argument("--max-genres", type=int, default=MAX_GENRES, metavar="N",
                        help=f"Genre tags to read per track (default {MAX_GENRES}).")
    parser.add_argument("--no-cache", action="store_true",
                        help="Ignore and overwrite existing caches.")
    parser.add_argument("--client-id",    default=CLIENT_ID)
    parser.add_argument("--token",        default=OAUTH_TOKEN)
    parser.add_argument("--app-version",  default=APP_VERSION)
    parser.add_argument("--datadome",     default=DATADOME_ID)
    parser.add_argument("--read-delay",   type=float, default=READ_DELAY)
    parser.add_argument("--write-delay",  type=float, default=WRITE_DELAY)
    args = parser.parse_args()

    if not args.user:
        parser.error("Provide --user or set SC_USER.")

    CLIENT_ID       = args.client_id
    OAUTH_TOKEN     = args.token
    APP_VERSION     = args.app_version
    DATADOME_ID     = args.datadome
    MAX_GENRES      = args.max_genres
    MIN_TRACKS      = args.min_tracks
    FUZZY_THRESHOLD = 0 if args.no_fuzzy else args.fuzzy_threshold
    READ_DELAY      = args.read_delay
    WRITE_DELAY     = args.write_delay

    if "YOUR_CLIENT_ID_HERE" in CLIENT_ID or "YOUR_TOKEN_HERE" in OAUTH_TOKEN:
        parser.error(
            "Credentials not set.\n\n"
            "  1. Open soundcloud.com (logged in) in Edge\n"
            "  2. DevTools → Network tab → reload\n"
            "  3. Create a test playlist, click the POST request:\n"
            "       URL param   client_id=...\n"
            "       Header      Authorization: OAuth ...\n"
            "       URL param   app_version=...\n"
            "       Header      x-datadome-clientid=...\n"
            "  4. Update CLIENT_ID, OAUTH_TOKEN, APP_VERSION, DATADOME_ID\n"
            "     in the script.\n\n"
            "  OAuth token expires ~90 days.\n"
            "  DataDome token expires per browser session — refresh each run."
        )

    if not FUZZY_AVAILABLE and FUZZY_THRESHOLD > 0:
        log.warning("rapidfuzz not installed — fuzzy clustering disabled. "
                    "pip install rapidfuzz")

    run(
        username        = args.user,
        dry_run         = args.dry_run,
        include_follows = args.include_follows,
        max_per_artist  = args.max_per_artist,
        follows_limit   = args.follows_limit,
        no_cache        = args.no_cache,
        min_tracks      = args.min_tracks,
        fuzzy_threshold = FUZZY_THRESHOLD,
        max_genres      = args.max_genres,
    )


if __name__ == "__main__":
    main()
