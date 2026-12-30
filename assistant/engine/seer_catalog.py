"""Offline fifth-skill index. Only the explicit refresh command contacts SeerAPI."""
import json
from pathlib import Path
import re


CACHE = 'seerapi-v2.json'
API = 'https://api.seerapi.com/v2/'
BATCH = 20


def _id(value):
    if type(value) is not int or value <= 0:
        raise ValueError('invalid public ID')
    return value


def _snapshot(meta):
    key = meta['snapshot_hash']
    if not isinstance(key, str) or not re.fullmatch('[0-9a-f]{64}', key):
        raise ValueError('invalid snapshot hash')
    return key


def _index(data):
    _snapshot(data)
    if data['format'] != 1 or not isinstance(data['skills'], list):
        raise ValueError('unknown cache format')
    result = {}
    for row in data['skills']:
        skill = _id(row['id'])
        if skill in result or not isinstance(row['fifth_for'], list):
            raise ValueError('invalid owner list')
        result[skill] = frozenset(map(_id, row['fifth_for']))
    return result


def load_fifths(folder):
    """Read once on pilot startup. An empty owner set explicitly rules out a fifth."""
    try:
        with (folder / CACHE).open(encoding='utf-8') as f:
            return _index(json.load(f))
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return {}


def _fetch(path):
    from urllib.request import urlopen
    with urlopen(API + path, timeout=10) as response:
        return json.load(response)


def _rows(fetch, resource, ids):
    # Construct all requests locally. References in the payload can have placeholder URLs.
    ids = sorted(ids)
    result = {}
    for offset in range(0, len(ids), BATCH):
        batch = ids[offset:offset+BATCH]
        params = '&'.join(f'ids={_id(i)}' for i in batch)
        page = fetch(f'{resource}?{params}&limit={len(batch)}')
        if page['total'] != len(batch) or len(page['items']) != len(batch):
            raise ValueError(f'incomplete {resource} batch')
        for row in page['items']:
            key = _id(row['id'])
            if key in result or key not in batch:
                raise ValueError(f'unexpected {resource} ID')
            result[key] = row
    return result


def build(ids, fetch):
    stamp = _snapshot(fetch('metadata'))
    skills = _rows(fetch, 'skill', ids)
    if not skills:
        raise ValueError('no skill data')
    learners = {}
    for skill, row in skills.items():
        if (type(row['max_pp']) is not int or row['max_pp'] < 0
                or not isinstance(row['learned_by_pets'], list)):
            raise ValueError('invalid skill')
        learners[skill] = {_id(p['id']) for p in row['learned_by_pets']} if row['max_pp'] == 0 else set()
    pets = _rows(fetch, 'pet', set().union(*learners.values()))
    fifths = {}
    for pet, row in pets.items():
        # Hosted v2 beta uses "skill", the v2 branch model uses "skills".
        moves = row.get('skills', row.get('skill'))
        if not isinstance(moves, list) or not moves:
            raise ValueError('invalid pet skills')
        fifths[pet] = {_id(s['skill']['id']) for s in moves if s['is_fifth'] is True}
    rows = [dict(id=skill, fifth_for=sorted(p for p in owners if skill in fifths[p]))
            for skill, owners in sorted(learners.items())]
    if _snapshot(fetch('metadata')) != stamp:
        raise ValueError('SeerAPI snapshot changed during refresh')
    return dict(format=1, snapshot_hash=stamp, skills=rows)


def refresh(root, ids, fetch=_fetch):
    import os
    from tempfile import NamedTemporaryFile
    data = build(ids, fetch)
    index = _index(data)
    folder = root / '.autobattle'
    folder.mkdir(exist_ok=True)
    with NamedTemporaryFile(dir=folder, delete=False) as temp:
        path = Path(temp.name)
    try:
        path.write_text(json.dumps(data, sort_keys=True), encoding='utf-8')
        os.replace(path, folder / CACHE)
    finally:
        path.unlink(missing_ok=True)
    return data['snapshot_hash'], sum(map(len, index.values()))


def candidates(root):
    import sqlite3
    from contextlib import closing
    active = (root / 'active').read_text(encoding='utf-8-sig').strip()
    db = root / active / 'engine/scripts/data/processed/seer_unity.sqlite'
    # Read only the shipped public move definitions, never a team or battle log.
    with closing(sqlite3.connect(db.resolve().as_uri() + '?mode=ro', uri=True)) as conn:
        ids = {_id(i) for i, in conn.execute('SELECT id FROM moves WHERE max_pp = 0')}
    # Also check known fifths when an older local move table lacks their entries.
    return ids | {37460, 38319, 38387}


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--refresh', action='store_true', required=True)
    parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    try:
        stamp, count = refresh(root, candidates(root))
    except Exception as exc:
        raise SystemExit(f'SeerAPI refresh failed ({type(exc).__name__}: {exc}). Previous cache kept.')
    print(f'SeerAPI v2 {stamp[:12]}: {count} verified zero-PP fifth skills. Run Reload-Actions.cmd or restart the assistant to apply.')
