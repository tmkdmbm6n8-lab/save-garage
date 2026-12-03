# Save Garage extension: put eligible story trophies one measurable step below their threshold.
# Based on Save Garage (GPL-3.0). Experimental; not PS5-tested.
"""Experimental trophy progress modifier. NEVER modifies PSN trophies.

Each supported trophy is set to target-1 if the existing progress is lower.
Already-complete/one-step-away trophies are not changed. Unsupported trophy
kinds are deliberately refused rather than inventing save locations.
"""
import activities2
import checklist
import featurelib as fl
import fog
import levels
import trophydata

SUPPORTED = frozenset(t.id for t in trophydata.TROPHIES if t.back is not None)


def _problem(message):
    raise fl.FeatureError(message)


def _line_count(b, trophy):
    """Raise a numeric checklist counter to trophy threshold minus 1.

    Individual in-game events are not reconstructed; the game might not award
    the trophy after one final action.
    """
    _, key, need, _ = trophy.back
    ln = checklist.BY_KEY.get(key)
    if not ln or not ln.get('counter'):
        _problem('trophy_near_not_supported')
    cap = need if need is not None else ln['of']
    if not isinstance(cap, int) or cap < 1:
        _problem('trophy_near_not_supported')
    target = cap - 1
    s = fl.Save(b)
    st = fl.Stats(s.text(fl.STATS))
    base, qual, owner = ln['counter']
    current = st.value(base, qual, owner)
    if current is None or isinstance(current, bool) or not isinstance(current, (int, float)):
        _problem('layout_changed')
    if current >= target:
        return b, []
    st.set(base, qual, target, 'Trophy %s: saved progress (one left)' % trophy.name, owner)
    st.set(checklist.TP, ln['qual'], checklist.percent_for(key, target),
           'Trophy progress percentage', checklist.ST)
    checklist.refresh_overall(st)
    raw, log = st.apply()
    s.set_text(fl.STATS, raw)
    return s.build(), [{'what': 'trophy_near', 'label': trophy.name, 'from': current,
                        'to': target, 'experimental': True}] + log


def _drones(b, trophy):
    """41/42 drone routes, including per-route flags and venue/global totals."""
    report = activities2.read(b)
    entry = next((l for l in report['lines'] if l['key'] == 'drones'), None)
    if not entry or not entry.get('consistent') or entry.get('counter') is None:
        _problem('trophy_near_inconsistent')
    target = 41
    if entry['counter'] >= target:
        return b, []
    missing = [(v, r) for v in activities2.DRONE_VENUES for r in activities2.DRONE_ROUTES
               if not next(x for x in entry['items'] if x['id'] == v)['routes'][
                   activities2.DRONE_ROUTES.index(r)]['state']]
    need = target - entry['counter']
    if len(missing) < need:
        _problem('trophy_near_inconsistent')
    chosen = set(missing[:need])
    s = fl.Save(b)
    st = fl.Stats(s.text(fl.STATS))
    ed = activities2.Edit(st)
    newly_found = 0
    for v in activities2.DRONE_VENUES:
        routes = [r for (vv, r) in chosen if vv == v]
        if not routes:
            continue
        if not ed.get('found', 0, v):
            ed.put('found', 0, v, True, 'Drone venue unlocked: ' + v)
            newly_found += 1
        for r in routes:
            ed.put('completionstate', r, v, 1, 'Drone route complete: %s %s' % (v, r))
            if ed.get('attempts', r, v) < 1:
                ed.put('attempts', r, v, 1, 'Drone attempts: %s %s' % (v, r))
        ed.add('routescompleted', 0, v, len(routes), 'Venue routes completed: ' + v)
    ed.add('droneracesfound', 0, activities2.ST, newly_found, 'Drone venues discovered')
    result = activities2._counter(ed, 'drones', len(chosen))
    if result != target:
        _problem('trophy_near_inconsistent')
    edited, log = activities2.finish(s, st, ed.moved, [])
    after = next(l for l in activities2.read(edited)['lines'] if l['key'] == 'drones')
    if after['counter'] != target or not after['consistent']:
        _problem('verify_failed')
    return edited, [{'what': 'trophy_near', 'label': trophy.name, 'from': entry['counter'],
                     'to': target, 'experimental': True}] + log


def _shooting_ranges(b, trophy):
    report = activities2.read(b)
    entry = next((l for l in report['lines'] if l['key'] == 'shootingranges'), None)
    if not entry or entry.get('counter') is None or not entry.get('consistent'):
        _problem('trophy_near_inconsistent')
    target = 41
    if entry['counter'] >= target:
        return b, []
    incomplete = [i['id'] for i in entry['items'] if (i.get('medal') or 0) < activities2.GOLD]
    missing = target - entry['counter']
    if len(incomplete) < missing:
        _problem('trophy_near_inconsistent')
    edited, log = activities2.apply(b, {'lines': ['shootingranges'],
                                        'level': {'shootingranges': 'full'},
                                        'courses': incomplete[:missing]})
    after = next(l for l in activities2.read(edited)['lines'] if l['key'] == 'shootingranges')
    if after['counter'] != target:
        _problem('verify_failed')
    return edited, [{'what': 'trophy_near', 'label': trophy.name,
                     'from': entry['counter'], 'to': target, 'experimental': True}] + log


def _map(b, trophy):
    before = fog.read(b)
    if before.get('problem') or before['mapTotal'] != len(fog.ORDER):
        _problem('trophy_near_inconsistent')
    target = before['mapTotal'] - 1
    if before['regions'] >= target:
        return b, []
    s = fl.Save(b)
    t = s.text(fog.SEC)
    (_, end), have = fog._regions(t)
    ids = {i for i, _ in have}
    add = [i for i in fog.ORDER if i not in ids][:target - len(have)]
    if len(add) + len(have) != target:
        _problem('trophy_near_inconsistent')
    extra = b','.join(b'{"%s":%d,"%s":%d}' %
                      (fog.K_ID.encode(), i, fog.K_TYPE.encode(), fog.KNOWN[i]) for i in add)
    new = t[:end - 1] + (b',' if have else b'') + extra + t[end - 1:]
    s.set_text(fog.SEC, new)
    result = s.build()
    if fog.read(result)['regions'] != target:
        _problem('verify_failed')
    return result, [{'what': 'trophy_near', 'label': trophy.name,
                     'from': before['regions'], 'to': target, 'experimental': True}]


def _strength(b, trophy):
    info = levels.read(b)
    if info.get('problem'):
        _problem('levels_layout')
    chars = {c['key']: c['levels']['muscle']['value'] for c in info['characters']}
    current = sum(min(n, 4) for n in chars.values())
    if current >= 7:
        return b, []
    desired = {'lucia': 4, 'jason': 3}
    if chars['jason'] >= 4:
        desired = {'lucia': 3, 'jason': 4}
    choice = {who: {'muscle': value} for who, value in desired.items() if chars[who] < value}
    if not choice:
        return b, []
    edited, log = levels.apply(b, choice)
    after = levels.read(edited)
    final = sum(min(c['levels']['muscle']['value'], 4) for c in after['characters'])
    if final != 7:
        _problem('verify_failed')
    return edited, [{'what': 'trophy_near', 'label': trophy.name,
                     'from': current, 'to': 7, 'experimental': True}] + log


def _stunts(b, trophy):
    target = 249
    ln = checklist.BY_KEY['stunts']
    s = fl.Save(b)
    st = fl.Stats(s.text(fl.STATS))
    base, qual, owner = ln['counter']
    cur = st.value(base, qual, owner)
    if cur is None:
        _problem('layout_changed')
    if cur >= target:
        return b, []
    st.set(base, qual, target, 'Stunts completed (trophy one left)', owner)
    st.set(checklist.TP, ln['qual'], checklist.percent_for('stunts', target),
           'Stunts percent', checklist.ST)
    checklist.refresh_overall(st)
    raw, log = st.apply()
    s.set_text(fl.STATS, raw)
    return s.build(), [{'what': 'trophy_near', 'label': trophy.name,
                        'from': cur, 'to': target, 'experimental': True}] + log


def apply(b, trophy_ids):
    if not isinstance(trophy_ids, list) or not trophy_ids or len(trophy_ids) > len(SUPPORTED) \
            or any(not isinstance(i, str) or i not in SUPPORTED for i in trophy_ids) \
            or len(set(trophy_ids)) != len(trophy_ids):
        _problem('bad_request')
    by_id = {t.id: t for t in trophydata.TROPHIES}
    log = []
    for key in trophy_ids:
        t = by_id[key]
        if t.back[0] == 'line' and t.back[1] == 'drones':
            b, part = _drones(b, t)
        elif t.back[0] == 'line' and t.back[1] == 'shootingranges':
            b, part = _shooting_ranges(b, t)
        elif t.back[0] == 'line':
            b, part = _line_count(b, t)
        elif t.back[0] == 'fog':
            b, part = _map(b, t)
        elif t.back[0] == 'levels':
            b, part = _strength(b, t)
        elif t.back[0] == 'stunts':
            b, part = _stunts(b, t)
        else:
            _problem('trophy_near_not_supported')
        log.extend(part)
    return b, log
