#!/usr/bin/env python3
"""Merge the daily full Jasna-LTX catalogue snapshot into data/movies.json.

Source: https://github.com/liqman/ltx-catalogue (data/ltx_catalogue.csv)
The merge is idempotent: existing records keep their richer fields, only blank
fields are filled and codes missing locally are appended.
"""
import argparse
import csv
import json
import os
import re
from collections import Counter
from datetime import datetime, timezone
from urllib.parse import quote, urlparse

PROXY_HOSTS = {
    'c0.jdbstatic.com', 'c1.jdbstatic.com', 'c2.jdbstatic.com',
    'c3.jdbstatic.com', 'c4.jdbstatic.com', 'c5.jdbstatic.com',
    'cf.javfree.me', 'javfree.me',
}


def proxy_img(url, w=360, h=500):
    url = (url or '').strip()
    if not url:
        return ''
    try:
        host = (urlparse(url).hostname or '').lower()
    except Exception:
        return url
    if host in PROXY_HOSTS:
        q = f'/api/img?w={w}'
        if h:
            q += f'&h={h}'
        return q + '&u=' + quote(url, safe='')
    return url


def parse_links(value):
    value = (value or '').strip()
    if not value:
        return []
    parts = [p.strip() for p in re.split(r'\s+\|\s+', value) if p.strip()]
    return [p for p in parts if p.startswith(('ed2k://', 'magnet:'))]


def split_multi(value, pattern):
    value = (value or '').strip()
    return [x.strip() for x in re.split(pattern, value) if x.strip()] if value else []


def parse_added(value, fallback):
    value = (value or '').strip()
    if not value:
        return fallback
    for fmt, length in (('%Y-%m-%d', 10), ('%Y-%m-%dT%H:%M:%S', 19)):
        if len(value) >= length:
            try:
                dt = datetime.strptime(value[:length], fmt)
                return int(dt.replace(tzinfo=timezone.utc).timestamp() * 1000)
            except Exception:
                pass
    try:
        dt = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return int(dt.timestamp() * 1000)
    except Exception:
        return fallback


def parse_size(link):
    if not link:
        return 0
    if link.startswith('ed2k://'):
        parts = link.split('|')
        if len(parts) > 3 and parts[3].isdigit():
            return int(parts[3])
    if link.startswith('magnet:'):
        match = re.search(r'[?&]xl=(\d+)', link)
        if match:
            return int(match.group(1))
    return 0


def norm_code(value):
    return (value or '').strip().upper()


def fill_if_empty(item, key, value):
    if value in (None, '', [], 0, 0.0):
        return
    current = item.get(key)
    if current in (None, '', []):
        item[key] = value
    elif key in ('score', 'rawScore', 'votes') and (not isinstance(current, (int, float)) or current == 0):
        item[key] = value


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--csv', required=True)
    parser.add_argument('--data', required=True)
    parser.add_argument('--write', action='store_true')
    args = parser.parse_args()

    with open(args.data, encoding='utf-8') as handle:
        data = json.load(handle)
    items = data.get('items') or []
    original_by_code = {}
    for item in items:
        code = norm_code(item.get('code'))
        if code and code not in original_by_code:
            original_by_code[code] = item

    before = len(items)
    overlap = 0
    added = 0
    filled = 0
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)

    with open(args.csv, encoding='utf-8-sig', newline='') as handle:
        for row in csv.DictReader(handle):
            code = norm_code(row.get('code'))
            if not code:
                continue
            actors = split_multi(row.get('actors'), r'\s*\|\s*')
            links = parse_links(row.get('links'))
            first_link = links[0] if links else ''
            link_type = 'magnet' if first_link.startswith('magnet:') else ('ed2k' if first_link.startswith('ed2k://') else '')
            score = 0.0
            try:
                score = float((row.get('score') or '').strip()) if (row.get('score') or '').strip() else 0.0
            except Exception:
                pass
            votes = 0
            try:
                votes = int(float((row.get('votes') or '0').strip() or 0))
            except Exception:
                pass
            title = (row.get('title') or '').strip()
            title_zh = (row.get('title_zh') or '').strip() or title
            cover = proxy_img(row.get('cover'), 360, 500)
            shot = proxy_img(row.get('shot'), 900, 0)
            url = (row.get('url') or '').strip()
            date = (row.get('date') or '').strip()
            maker = (row.get('maker') or '').strip()
            director = (row.get('director') or '').strip()
            size = parse_size(first_link)
            added_at = parse_added(row.get('added_at'), now_ms)
            existing = original_by_code.get(code)
            if existing is not None:
                overlap += 1
                before_state = dict(existing)
                fill_if_empty(existing, 'title', title)
                fill_if_empty(existing, 'title_zh', title_zh)
                fill_if_empty(existing, 'actors', actors)
                fill_if_empty(existing, 'date', date)
                fill_if_empty(existing, 'maker', maker)
                fill_if_empty(existing, 'cover', cover)
                fill_if_empty(existing, 'url', url)
                fill_if_empty(existing, 'score', score)
                fill_if_empty(existing, 'rawScore', score)
                fill_if_empty(existing, 'votes', votes)
                fill_if_empty(existing, 'director', director)
                fill_if_empty(existing, 'shot', shot)
                if links and not existing.get('links'):
                    existing['links'] = links
                    existing['link'] = first_link
                    existing['linkType'] = link_type
                    existing['linkPending'] = False
                    existing['pending'] = False
                    if size and not existing.get('size'):
                        existing['size'] = size
                if existing != before_state:
                    filled += 1
                continue

            item = {
                'actors': actors, 'added_at': added_at, 'code': code,
                'comments': 0, 'cover': cover, 'date': date, 'director': director,
                'genres': [], 'likers': 0, 'link': first_link,
                'linkPending': not bool(links), 'linkType': link_type, 'links': links,
                'lists': 0, 'maker': maker, 'missing': False,
                'pending': not bool(links), 'pending_links': [], 'people': 0,
                'rawScore': score, 'score': score, 'series': '', 'shot': shot,
                'size': size, 'subtitle': '', 'title': title, 'title_zh': title_zh,
                'url': url, 'votes': votes, 'waiting': False,
            }
            items.append(item)
            original_by_code[code] = item
            added += 1

    changed = added > 0 or filled > 0
    print(f'csv rows={overlap + added} overlap={overlap} added={added} filled={filled} before={before} final={len(items)}')
    if not changed:
        print('no data changes')
        return
    if not args.write:
        print('dry-run: no file written')
        return

    actor_freq = Counter()
    genre_freq = Counter()
    for item in items:
        seen = set()
        for actor in item.get('actors') or []:
            actor = str(actor).strip()
            if actor and actor not in seen:
                actor_freq[actor] += 1
                seen.add(actor)
        seen = set()
        for genre in item.get('genres') or []:
            genre = str(genre).strip()
            if genre and genre not in seen:
                genre_freq[genre] += 1
                seen.add(genre)
    data['items'] = items
    data['actors'] = [name for name, _ in actor_freq.most_common()]
    data['genres'] = [name for name, _ in genre_freq.most_common()]
    data['actorTotals'] = dict(actor_freq) if isinstance(data.get('actorTotals'), dict) else data.get('actorTotals')
    data['genreTotals'] = dict(genre_freq) if isinstance(data.get('genreTotals'), dict) else data.get('genreTotals')
    data['updated_at'] = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.000Z')

    tmp = args.data + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as handle:
        json.dump(data, handle, ensure_ascii=False, separators=(',', ':'))
    os.replace(tmp, args.data)
    print(f'written items={len(items)} bytes={os.path.getsize(args.data)}')


if __name__ == '__main__':
    main()
