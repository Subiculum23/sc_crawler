#!/usr/bin/env python3
"""
analyze_tags.py
───────────────
Reads sc_liked_tracks.json and shows genre tag distribution with
alias normalisation, fuzzy clustering, blocklist filtering, and
min-track thresholds.

Must be in the same folder as genre_utils.py and sc_liked_tracks.json.

Usage:
    python analyze_tags.py
    python analyze_tags.py --min 5
    python analyze_tags.py --threshold 2 --show-clusters
    python analyze_tags.py --no-fuzzy
"""

from __future__ import annotations
import json, argparse
from pathlib import Path
from collections import Counter

from genre_utils import (
    extract_raw_genres, apply_alias, is_blocked,
    build_cluster_map, FUZZY_AVAILABLE,
)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Analyse genre tags from sc_liked_tracks.json"
    )
    parser.add_argument("--cache", default="sc_liked_tracks.json")
    parser.add_argument("--top", type=int, default=100,
                        help="Show top N tags (default 100)")
    parser.add_argument("--min", type=int, default=1, dest="min_tracks",
                        help="Only show tags with >= N tracks (default 1)")
    parser.add_argument("--threshold", type=int, default=2,
                        help="Edit-distance budget for fuzzy merging (default 2)")
    parser.add_argument("--show-clusters", action="store_true",
                        help="Print what variants were merged into each tag")
    parser.add_argument("--no-fuzzy", action="store_true",
                        help="Skip fuzzy clustering (aliases + blocklist still apply)")
    parser.add_argument("--max-genres", type=int, default=3,
                        help="Genre tags to read per track (default 3)")
    args = parser.parse_args()

    p = Path(args.cache)
    if not p.exists():
        print(f"Cache '{args.cache}' not found — run sc_genre_playlists.py first.")
        return

    with p.open(encoding="utf-8") as f:
        tracks = json.load(f)
    print(f"Loaded {len(tracks)} tracks.\n")

    if not FUZZY_AVAILABLE and not args.no_fuzzy:
        print("Warning: rapidfuzz not installed — fuzzy clustering disabled.")
        print("         pip install rapidfuzz\n")

    # ── Step 1: raw counts after alias + blocklist ────────────────────────────
    raw_counter: Counter = Counter()
    no_tags = 0
    for track in tracks:
        genres = extract_raw_genres(track, args.max_genres)
        if not genres:
            no_tags += 1
            continue
        added = False
        for g in genres:
            if is_blocked(g):
                continue
            canonical = apply_alias(g)
            if is_blocked(canonical):
                continue
            raw_counter[canonical] += 1
            added = True
        if not added:
            no_tags += 1

    print(f"After alias normalisation + blocklist: {len(raw_counter)} unique tags  "
          f"({no_tags} tracks had no usable tags)\n")

    # ── Step 2: fuzzy clustering ──────────────────────────────────────────────
    threshold = 0 if args.no_fuzzy else args.threshold
    if threshold > 0 and FUZZY_AVAILABLE:
        print(f"Running fuzzy clustering (length-aware, max edit-distance {threshold}) …")

    cluster_map = build_cluster_map(raw_counter, threshold)

    from collections import defaultdict
    final_counter: Counter = Counter()
    cluster_members: dict[str, list[str]] = defaultdict(list)
    for tag, canonical in cluster_map.items():
        final_counter[canonical] += raw_counter[tag]
        cluster_members[canonical].append(tag)

    if threshold > 0 and FUZZY_AVAILABLE:
        merged = sum(1 for m in cluster_members.values() if len(m) > 1)
        print(f"  {len(raw_counter)} tags → {len(final_counter)} clusters  "
              f"({merged} clusters contain 2+ variants)\n")

    # ── Step 3: distribution ──────────────────────────────────────────────────
    print("── Frequency distribution ──────────────────────────────")
    for (lo, hi), label in [
        ((1, 1), "1"), ((2, 2), "2"), ((3, 5), "3–5"),
        ((6, 10), "6–10"), ((11, 20), "11–20"),
        ((21, 50), "21–50"), ((51, 9999), "51+"),
    ]:
        n = sum(1 for v in final_counter.values() if lo <= v <= hi)
        bar = "█" * min(n, 50)
        print(f"  {label:>6}x  {n:>4} tags  {bar}")
    print()

    # ── Step 4: cluster detail ────────────────────────────────────────────────
    if args.show_clusters:
        print("── Merged clusters ─────────────────────────────────────")
        for canonical, members in sorted(
            cluster_members.items(), key=lambda x: -final_counter[x[0]]
        ):
            if len(members) < 2:
                continue
            variants = ", ".join(m for m in members if m != canonical)
            print(f"  {canonical:<35} ← {variants}")
        print()

    # ── Step 5: ranked table ──────────────────────────────────────────────────
    shown = [
        (t, c) for t, c in final_counter.most_common()
        if c >= args.min_tracks
    ][:args.top]

    print(f"── Top tags (min {args.min_tracks} track(s), "
          f"{'no fuzzy' if args.no_fuzzy else f'edit-distance ≤ {args.threshold}'}) ───")
    print(f"  {'Tag':<40}  {'Tracks':>6}  Note")
    print(f"  {'-'*40}  {'-'*6}  {'-'*36}")

    for tag, count in shown:
        members = cluster_members.get(tag, [tag])
        if len(members) > 1:
            variants = [m for m in members if m != tag]
            note = "← merged: " + ", ".join(variants[:3])
            if len(variants) > 3:
                note += f" +{len(variants)-3} more"
        else:
            note = ""
        print(f"  {tag:<40}  {count:>6}  {note}")

    print()
    print("── Playlist count at each --min-tracks threshold ───────")
    for thr in [2, 3, 5, 10, 15, 20]:
        kept = sum(1 for v in final_counter.values() if v >= thr)
        print(f"  --min-tracks {thr:>2}  →  {kept:>4} playlists")


if __name__ == "__main__":
    main()
