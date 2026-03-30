#!/usr/bin/env python3
"""
generate_map.py
───────────────
Generates sc_map.html — a standalone interactive force-directed genre map.
Loads sc_map.json from the same folder automatically.

Run:
    python generate_map.py          # uses existing sc_map.json
    python generate_map.py --regen  # rebuilds sc_map.json from cache first
"""

import json
import sys
import argparse
from pathlib import Path
from collections import defaultdict


def export_map_json(
    likes_path="sc_liked_tracks.json",
    follows_path="sc_followed_tracks.json",
    out_path="sc_map.json",
):
    from genre_utils import extract_raw_genres, apply_alias, is_blocked, build_genre_map

    tracks = []
    try:
        with open(likes_path, encoding="utf-8") as f:
            liked = json.load(f)
        tracks.extend([(t, "liked") for t in liked])
        print(f"  Loaded {len(liked)} liked tracks.")
    except FileNotFoundError:
        print(f"  {likes_path} not found.")

    try:
        with open(follows_path, encoding="utf-8") as f:
            followed = json.load(f)
        if followed:
            tracks.extend([(t, "followed") for t in followed])
            print(f"  Loaded {len(followed)} followed tracks.")
    except FileNotFoundError:
        pass

    if not tracks:
        print("No tracks found. Run sc_genre_playlists.py first.")
        sys.exit(1)

    all_tracks = [t for t, _ in tracks]
    track_source = {t["id"]: src for t, src in tracks}

    genre_tracks, cluster_map, _ = build_genre_map(all_tracks, 3, 3, 2)

    artist_genres = defaultdict(set)
    artist_tracks = defaultdict(int)
    artist_source = {}

    for track, src in tracks:
        user = track.get("user", {})
        name = user.get("username") or user.get("permalink", "Unknown")
        artist_tracks[name] += 1
        if src == "liked" or name not in artist_source:
            artist_source[name] = src
        for g in extract_raw_genres(track, 3):
            if is_blocked(g): continue
            aliased = apply_alias(g)
            if is_blocked(aliased): continue
            canonical = cluster_map.get(aliased, aliased)
            if canonical in genre_tracks:
                artist_genres[name].add(canonical)

    result = [
        {
            "artist": a,
            "genres": list(g)[:3],
            "track_count": artist_tracks[a],
            "type": artist_source.get(a, "liked"),
        }
        for a, g in artist_genres.items() if g
    ]

    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False)
    print(f"  Exported {len(result)} artists → {out_path}")
    return result


HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>SC Genre Map</title>
<style>
* { box-sizing: border-box; margin: 0; padding: 0; }
body { background: #0d0d0f; color: #e0e0e8; font-family: 'IBM Plex Mono', monospace; overflow: hidden; height: 100vh; }
#header { display: flex; align-items: center; gap: 16px; padding: 10px 18px; border-bottom: 1px solid rgba(255,255,255,0.07); position: fixed; top: 0; width: 100%; z-index: 20; background: rgba(13,13,15,0.92); backdrop-filter: blur(8px); }
#header h1 { font-size: 12px; letter-spacing: 0.18em; text-transform: uppercase; color: #7f77dd; font-weight: 400; }
.stats { display: flex; gap: 18px; }
.stat-n { font-size: 15px; font-weight: 500; }
.stat-l { font-size: 9px; letter-spacing: 0.12em; text-transform: uppercase; color: #666; }
#search { background: rgba(255,255,255,0.05); border: 1px solid rgba(255,255,255,0.1); color: #e0e0e8; font-family: inherit; font-size: 11px; padding: 5px 10px; border-radius: 3px; width: 180px; outline: none; margin-left: auto; }
#search:focus { border-color: #7f77dd; }
#chips { display: flex; gap: 5px; flex-wrap: wrap; max-width: 500px; }
.chip { font-size: 9px; letter-spacing: 0.06em; padding: 2px 8px; border-radius: 2px; cursor: pointer; border: 1px solid transparent; background: rgba(255,255,255,0.06); color: #888; transition: all .15s; font-family: inherit; }
.chip.on { color: #fff; }
#svg-wrap { position: fixed; top: 45px; left: 0; right: 0; bottom: 0; }
svg { width: 100%; height: 100%; }
.link { stroke-opacity: 0.15; stroke-width: 0.8; }
.genre-node circle { stroke-width: 1; fill-opacity: 0.12; }
.genre-node text { font-size: 10px; font-family: 'IBM Plex Mono', monospace; text-anchor: middle; dominant-baseline: middle; pointer-events: none; fill-opacity: 0.85; }
.artist-node circle { stroke-width: 0; fill-opacity: 0.65; }
.artist-node:hover circle { fill-opacity: 1; }
.artist-node text { font-size: 8px; font-family: 'IBM Plex Mono', monospace; text-anchor: middle; fill-opacity: 0; pointer-events: none; }
.artist-node:hover text { fill-opacity: 0.9; }
#panel { position: fixed; right: 0; top: 45px; bottom: 0; width: 260px; background: rgba(18,18,22,0.97); border-left: 1px solid rgba(255,255,255,0.07); transform: translateX(100%); transition: transform .2s; z-index: 15; display: flex; flex-direction: column; overflow: hidden; }
#panel.open { transform: translateX(0); }
#ph { padding: 14px 16px; border-bottom: 1px solid rgba(255,255,255,0.07); display: flex; justify-content: space-between; align-items: center; flex-shrink: 0; }
#ph span { font-size: 13px; font-weight: 500; }
#ph button { background: none; border: none; color: #666; cursor: pointer; font-size: 16px; }
#pb { padding: 12px 16px; overflow-y: auto; flex: 1; }
#pb p { font-size: 10px; color: #666; margin-bottom: 8px; letter-spacing: 0.08em; text-transform: uppercase; }
.ptag { display: inline-block; font-size: 10px; padding: 2px 7px; border-radius: 2px; border: 1px solid rgba(255,255,255,0.1); color: #888; margin: 2px; cursor: pointer; font-family: inherit; transition: all .12s; }
.ptag:hover { color: #e0e0e8; border-color: rgba(255,255,255,0.3); }
#legend { position: fixed; bottom: 14px; left: 16px; font-size: 9px; color: #555; letter-spacing: 0.1em; text-transform: uppercase; line-height: 2.2; pointer-events: none; }
</style>
<link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500&display=swap" rel="stylesheet">
<script src="https://cdnjs.cloudflare.com/ajax/libs/d3/7.8.5/d3.min.js"></script>
</head>
<body>
<div id="header">
  <h1>SC Genre Map</h1>
  <div class="stats">
    <div><div class="stat-n" id="sa">—</div><div class="stat-l">Artists</div></div>
    <div><div class="stat-n" id="sg">—</div><div class="stat-l">Genres</div></div>
    <div><div class="stat-n" id="st">—</div><div class="stat-l">Tracks</div></div>
  </div>
  <div id="chips"></div>
  <input id="search" placeholder="Search…" oninput="applySearch(this.value)">
</div>
<div id="svg-wrap"><svg id="graph"></svg></div>
<div id="panel">
  <div id="ph"><span id="ptitle"></span><button onclick="closePanel()">✕</button></div>
  <div id="pb"></div>
</div>
<div id="legend">
  ● liked artist &nbsp;&nbsp; ▲ followed artist
</div>
<script>
const PAL = ['#7f77dd','#1d9e75','#d85a30','#378add','#d4537e','#ba7517','#639922','#e24b4a','#534ab7','#0f6e56','#9e631d','#2d9eb0'];
let gColors = {}, allData = [], activeG = new Set();

fetch('sc_map.json')
  .then(r => { if (!r.ok) throw new Error(r.status); return r.json(); })
  .then(data => { allData = data; init(data); })
  .catch(e => { document.getElementById('sa').textContent = 'ERR'; alert('Could not load sc_map.json: ' + e); });

function init(data) {
  const gCount = {};
  data.forEach(a => (a.genres||[]).forEach(g => { gCount[g] = (gCount[g]||0) + (a.track_count||1); }));
  const allG = Object.keys(gCount).sort((a,b) => gCount[b]-gCount[a]);
  allG.forEach((g,i) => { gColors[g] = PAL[i % PAL.length]; activeG.add(g); });

  document.getElementById('sa').textContent = data.length;
  document.getElementById('sg').textContent = allG.length;
  document.getElementById('st').textContent = data.reduce((s,a)=>s+(a.track_count||0),0).toLocaleString();

  // chips
  const cc = document.getElementById('chips');
  allG.slice(0, 16).forEach(g => {
    const el = document.createElement('span');
    el.className = 'chip on';
    el.style.background = gColors[g] + '28';
    el.style.borderColor = gColors[g] + '55';
    el.style.color = gColors[g];
    el.textContent = g;
    el.onclick = () => {
      if (activeG.has(g)) { activeG.delete(g); el.classList.remove('on'); el.style.background=''; el.style.borderColor=''; el.style.color='#555'; }
      else { activeG.add(g); el.classList.add('on'); el.style.background=gColors[g]+'28'; el.style.borderColor=gColors[g]+'55'; el.style.color=gColors[g]; }
      redraw();
    };
    cc.appendChild(el);
  });

  buildGraph(data, allG, gCount);
}

let simulation, svg, linkSel, genreSel, artistSel;

function buildGraph(data, allG, gCount) {
  const W = window.innerWidth, H = window.innerHeight - 45;
  svg = d3.select('#graph').attr('viewBox', `0 0 ${W} ${H}`);
  const g = svg.append('g').attr('id', 'root');

  svg.call(d3.zoom().scaleExtent([0.1, 8]).on('zoom', e => g.attr('transform', e.transform)));

  // nodes
  const genreNodes = allG.map(name => ({ id: 'g:'+name, type: 'genre', name, weight: gCount[name] }));
  const artistNodes = data.map(a => ({ id: 'a:'+a.artist, type: 'artist', name: a.artist, src: a.type||'liked', genres: (a.genres||[]).slice(0,3), track_count: a.track_count||0 }));
  const nodes = [...genreNodes, ...artistNodes];

  const links = [];
  data.forEach(a => {
    (a.genres||[]).slice(0,3).forEach(g => {
      links.push({ source: 'a:'+a.artist, target: 'g:'+g, genre: g });
    });
  });

  const nodeById = {};
  nodes.forEach(n => nodeById[n.id] = n);

  simulation = d3.forceSimulation(nodes)
    .force('link', d3.forceLink(links).id(d => d.id).distance(d => 60).strength(0.4))
    .force('charge', d3.forceManyBody().strength(d => d.type==='genre' ? -400 : -30))
    .force('center', d3.forceCenter(W/2, H/2))
    .force('collision', d3.forceCollide().radius(d => d.type==='genre' ? 28 : 7))
    .alphaDecay(0.02);

  linkSel = g.append('g').selectAll('line').data(links).join('line')
    .attr('class', 'link')
    .attr('stroke', d => gColors[d.genre] || '#555');

  genreSel = g.append('g').selectAll('.genre-node').data(genreNodes).join('g')
    .attr('class', 'genre-node')
    .style('cursor', 'pointer')
    .on('click', (e, d) => selectNode(d, data));

  genreSel.append('circle')
    .attr('r', d => 14 + Math.sqrt(d.weight) * 0.4)
    .attr('fill', d => gColors[d.name] || '#555')
    .attr('stroke', d => gColors[d.name] || '#555');

  genreSel.append('text')
    .text(d => d.name)
    .attr('fill', d => gColors[d.name] || '#aaa');

  artistSel = g.append('g').selectAll('.artist-node').data(artistNodes).join('g')
    .attr('class', 'artist-node')
    .style('cursor', 'pointer')
    .call(d3.drag()
      .on('start', (e,d) => { if (!e.active) simulation.alphaTarget(0.2).restart(); d.fx=d.x; d.fy=d.y; })
      .on('drag', (e,d) => { d.fx=e.x; d.fy=e.y; })
      .on('end', (e,d) => { if (!e.active) simulation.alphaTarget(0); d.fx=null; d.fy=null; }))
    .on('click', (e, d) => selectNode(d, data));

  artistSel.append('circle')
    .attr('r', d => 3.5 + Math.min(Math.sqrt(d.track_count||1)*0.6, 7))
    .attr('fill', d => gColors[(d.genres||[])[0]] || '#888');

  // triangle for followed
  artistSel.filter(d => d.src === 'followed')
    .append('path')
    .attr('d', d => { const r = 3.5 + Math.min(Math.sqrt(d.track_count||1)*0.6, 7); return `M0,${-r} L${r*0.87},${r*0.5} L${-r*0.87},${r*0.5}Z`; })
    .attr('fill', d => gColors[(d.genres||[])[0]] || '#888')
    .attr('fill-opacity', 0.7);

  artistSel.append('text')
    .text(d => d.name)
    .attr('dy', d => 5 + 3.5 + Math.min(Math.sqrt(d.track_count||1)*0.6, 7))
    .attr('fill', d => gColors[(d.genres||[])[0]] || '#aaa');

  simulation.on('tick', () => {
    linkSel
      .attr('x1', d => d.source.x).attr('y1', d => d.source.y)
      .attr('x2', d => d.target.x).attr('y2', d => d.target.y);
    genreSel.attr('transform', d => `translate(${d.x},${d.y})`);
    artistSel.attr('transform', d => `translate(${d.x},${d.y})`);
  });
}

function redraw() {
  if (!linkSel) return;
  linkSel.style('opacity', d => activeG.has(d.genre) ? 1 : 0);
  genreSel.style('opacity', d => activeG.has(d.name) ? 1 : 0.05);
  artistSel.style('opacity', d => (d.genres||[]).some(g => activeG.has(g)) ? 1 : 0.04);
}

function applySearch(q) {
  if (!artistSel) return;
  const ql = q.toLowerCase();
  artistSel.style('opacity', d => {
    if (!q) return (d.genres||[]).some(g => activeG.has(g)) ? 1 : 0.04;
    const match = d.name.toLowerCase().includes(ql) || (d.genres||[]).some(g => g.toLowerCase().includes(ql));
    return match ? 1 : 0.04;
  });
  genreSel.style('opacity', d => {
    if (!q) return activeG.has(d.name) ? 1 : 0.05;
    return d.name.toLowerCase().includes(ql) ? 1 : 0.05;
  });
}

function selectNode(d, data) {
  document.getElementById('panel').classList.add('open');
  document.getElementById('ptitle').textContent = d.name;
  const pb = document.getElementById('pb');
  pb.innerHTML = '';
  if (d.type === 'genre') {
    const arts = data.filter(a => (a.genres||[]).includes(d.name)).sort((a,b)=>b.track_count-a.track_count);
    pb.innerHTML = `<p>${arts.length} artists</p>`;
    arts.forEach(a => {
      const el = document.createElement('span'); el.className = 'ptag';
      el.textContent = (a.type==='followed'?'▲':'●') + ' ' + a.artist + ' (' + a.track_count + ')';
      el.onclick = () => selectNode(allData.find(x=>x.artist===a.artist)||a, data);
      pb.appendChild(el);
    });
  } else {
    pb.innerHTML = `<p>${d.src==='followed'?'Followed':'Liked'} · ${d.track_count} tracks</p>`;
    (d.genres||[]).forEach(g => {
      const el = document.createElement('span'); el.className = 'ptag';
      el.style.borderColor = (gColors[g]||'#555') + '88';
      el.style.color = gColors[g] || '#aaa';
      el.textContent = g;
      pb.appendChild(el);
    });
  }
}

function closePanel() { document.getElementById('panel').classList.remove('open'); }
</script>
</body>
</html>
"""

def generate_html(out_path="sc_map.html"):
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(HTML)
    print(f"  Generated {out_path}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--regen", action="store_true")
    parser.add_argument("--likes",   default="sc_liked_tracks.json")
    parser.add_argument("--follows", default="sc_followed_tracks.json")
    parser.add_argument("--map",     default="sc_map.json")
    parser.add_argument("--out",     default="sc_map.html")
    args = parser.parse_args()

    if args.regen or not Path(args.map).exists():
        print("Regenerating sc_map.json…")
        export_map_json(args.likes, args.follows, args.map)

    print("Generating HTML…")
    generate_html(args.out)
    print(f"\nDone! Serve with:  python -m http.server 8000")
    print(f"Then open:         http://localhost:8000/{args.out}")


if __name__ == "__main__":
    main()
