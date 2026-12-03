# Save Garage - Copyright (C) 2026 NotHGM - GNU GPL v3 with the additional terms in NOTICE; see LICENSE.
"""Prepare the save-side progress for story trophies with one qualifying action left."""
import activities2
import challenges
import featurelib as fl
import garagedata
import money
import robberies
import savedit
import tasks
import vehicles_compendium as vehicles

THRESHOLDS = {'oneLastThing': 50, 'whipItGood': 100, 'maximumWithdrawal': 5, 'cunningStunts': 250}
VAULT_INTRO = 0x56fa677a  # That's Where The Money Is..., recorded by ScriptGameCompletion.
CHALLENGE_GOALS = {0x9cc2329b: 5, 0x624b005d: 3, 0x2621d002: 3}
TRAFFIC = ('primo', 'stanier', 'stanierg2', 'emperor', 'intruder', 'willard', 'bobcatxl', 'granger3600lx')


def _plan(key, current, consistent, targets, last, *, unavailable='unavailable'):
    total = THRESHOLDS[key]
    status = ('inconsistent' if not consistent or current is None or current < 0 else
              'complete' if current >= total else unavailable if last is None else
              'prepared' if current == total - 1 else 'ready')
    return {'status': status, 'current': current, 'total': total, 'last': last if status in ('ready', 'prepared') else None}, targets


def _challenges(b):
    c = challenges.read(b)
    cats = c['categories']
    items = [item for cat in cats for item in cat['challenges']]
    remaining = {item['id']: item for item in items if not item['done']}
    current = c['counter']['value']
    consistent = (len(items) == challenges.TOTAL and len({item['id'] for item in items}) == len(items)
                  and all(cat['of'] == 10 and cat['consistent'] for cat in cats)
                  and current == c['done'] and c['counter']['consistent'] and c['percent'] is not None
                  and abs(c['percent'] - fl.pct32(current, challenges.FOR_100)) <= 2e-6)
    def pending(item, goal):
        progress = item['progress']
        return progress is None or (progress['score'].isdigit() and int(progress['score']) < goal)

    last = next((remaining[fl.hexid(i)] for i, goal in CHALLENGE_GOALS.items()
                 if fl.hexid(i) in remaining and pending(remaining[fl.hexid(i)], goal)), None)
    if last:
        targets = [i for i in remaining if i != last['id']][:max(0, 49 - (current or 0))]
        action = {'id': last['id'], 'name': last['title'], 'detail': last['description']}
    else:
        targets, action = [], None
    return _plan('oneLastThing', current, consistent, targets, action)


def _vehicles(b):
    c = vehicles.read(b)
    current = c['studiedVehicles']
    base = c['checklist']['value']
    pages = {p['category']: p['value'] for p in c['pages']}
    consistent = (c['pagesConsistent'] and current is not None and base is not None
                  and sum(pages.values()) <= base <= current <= c['listed']
                  and c['percent'] is not None and abs(c['percent'] - fl.pct32(base, vehicles.FOR_100)) <= 2e-6)
    models = {p['model'] for page in c['pages'] for p in page['candidates'] if p['grade'] == 'confirmed'}
    names = {m[0]: m[3] for m in garagedata.MODELS}
    last = next((m for m in TRAFFIC if m in models and m in names and
                 (pages[vehicles.PAGE_OF[m][0]] or 0) < vehicles.CAPS[vehicles.PAGE_OF[m][1]]), None)
    targets = []
    need = max(0, 99 - (current or 0))
    if last and consistent:
        used = dict(pages)
        for model in vehicles.ORDER:
            if model == last or model not in models or len(targets) == need:
                continue
            page, q = vehicles.PAGE_OF[model]
            if used[page] + (page == vehicles.PAGE_OF[last][0]) < vehicles.CAPS[q]:
                used[page] += 1
                targets.append(model)
    action = {'id': last, 'name': names[last]} if last and len(targets) == need else None
    return _plan('whipItGood', current, consistent, targets, action)


def _vaults(b):
    r = robberies.read(b)
    row = next(line for line in r['lines'] if line['key'] == 'vaults')
    current = row['value']
    found = {bank['id']: bank for bank in r['locations'] if bank['id'] in r['vaultBanks']}
    consistent = bool(row['itemsAgree'] and row['percentConsistent'] and
                      current == sum(bank['vault'] for bank in found.values()))
    s = fl.Save(b)
    st = fl.Stats(s.text(fl.STATS))
    for qual in (0, *robberies._BANK_QUALS):
        repeats = st.value('robbedvaults', qual)
        unique = st.value('robbedvaultsunique', qual)
        consistent = consistent and repeats is not None and unique is not None and repeats >= unique
    intro_done = dict(tasks.records(s)).get(VAULT_INTRO) in (2, 3)
    available = [bank for bank in found.values() if not bank['vault']]
    # Reserve an unhit bank for the real robbery, with a named location.
    last = next((bank for bank in available if not bank['hit'] and bank['label'] == 'Fleeca - Downtown'), None)
    last = last or next((bank for bank in available if not bank['hit']), None)
    targets = [bank['id'] for bank in available if bank != last][:max(0, 4 - (current or 0))]
    action = {'id': last['id'], 'name': last['label']} if last and intro_done and current else None
    return _plan('maximumWithdrawal', current, consistent, targets, action,
                 unavailable='locked' if not intro_done else 'unavailable')


def _stunts(b):
    """Use only previously found stunt jumps and base jumps with verified subtype rows."""
    s = fl.Save(b)
    st = fl.Stats(s.text(fl.STATS))
    current = st.value('uniquestuntscompleted', 'totalstunts')
    pct = st.value('totalprogressmade', 'totalstunts')
    consistent = (current is not None and pct is not None and
                  abs(pct - fl.pct32(current, savedit.STUNTS_FOR_100)) <= 2e-6)
    candidates, done = [], 0
    for key, _, hashes, counters, _ in savedit.STUNT_GROUPS:
        completed = sum(bool(st.value('completionstate', h)) for h in hashes)
        done += completed
        counts = [st.value('uniquestuntscompleted', q) for q, _ in counters]
        consistent = consistent and all(st.row('completionstate', h) for h in hashes)
        consistent = consistent and None not in counts and sum(counts) == completed
        if key == 'bridges':
            continue
        q = counters[0][0]
        for h in hashes:
            if st.value('found', h) is True and st.value('completionstate', h) == 0 and st.value('numtimescompleted', h) == 0:
                candidates.append((h, q, 'Stunt jump' if key == 'jumps' else 'Base jump'))
        found = st.value('numfound', q)
        consistent = consistent and found == sum(st.value('found', h) is True for h in hashes)
        repeats = st.value('stuntscompleted', q)
        consistent = consistent and repeats is not None and repeats >= completed
    repeats = st.value('stuntscompleted', 'totalstunts')
    consistent = consistent and done == current and repeats is not None and repeats >= done
    need = max(0, 249 - (current or 0))
    last = candidates[0] if len(candidates) > need else None
    action = {'id': fl.hexid(last[0]), 'name': last[2]} if last else None
    return _plan('cunningStunts', current, consistent, candidates[1:need + 1], action)


PLANNERS = {'oneLastThing': _challenges, 'whipItGood': _vehicles,
            'maximumWithdrawal': _vaults, 'cunningStunts': _stunts}


def read(b):
    out = {}
    for key, planner in PLANNERS.items():
        try:
            out[key] = planner(b)[0]
        except (KeyError, ValueError, TypeError, IndexError, money.SaveError):
            out[key] = _plan(key, None, False, [], None)[0]
    return out


def _apply_stunts(b, targets, goal):
    s = fl.Save(b)
    st = fl.Stats(s.text(fl.STATS))
    ed = activities2.Edit(st)
    per_type = {}
    for h, qualifier, label in targets:
        ed.put('completionstate', h, 'story000', 1, label + ': completed')
        ed.put('numtimescompleted', h, 'story000', 1, label + ': times completed')
        per_type[qualifier] = per_type.get(qualifier, 0) + 1
    per_type['totalstunts'] = len(targets)
    for qualifier, n in per_type.items():
        for base in ('uniquestuntscompleted', 'stuntscompleted'):
            ed.add(base, qualifier, 'story000', n, base + ': ' + qualifier)
    ed.put('totalprogressmade', 'totalstunts', 'story000', fl.pct32(goal, savedit.STUNTS_FOR_100), 'Stunts, part of 100% completion')
    return activities2.finish(s, st, ed.moved, [], excluded_sets=(challenges.AWARD_SET,))


def _apply_vaults(b, targets):
    updated, log = robberies.apply(b, {'locations': [], 'vaults': targets})
    old, new = fl.Save(b), fl.Save(updated)
    before, after = fl.Stats(old.text(fl.STATS)), fl.Stats(new.text(fl.STATS))
    moved = {}
    for base in ('robbedvaults', 'robbedvaultsunique', robberies.FULLYHIT):
        for qual in (0, *robberies._BANK_QUALS):
            v0, v1 = before.value(base, qual), after.value(base, qual)
            if v0 != v1:
                moved[(fl.h(base), fl.h(qual) if qual else 0, fl.h('story000'))] = (v0, v1)
    ct = new.text(challenges.SEC)
    text, trackers = activities2.mirror_trackers(ct, moved, excluded_sets=(challenges.AWARD_SET,))
    if text != ct:
        new.set_text(challenges.SEC, text)
        updated = new.build()
    return updated, log + trackers


def apply(b, choices):
    if not isinstance(choices, dict) or choices.keys() - PLANNERS.keys():
        raise fl.FeatureError('bad_request')
    if fl.Stats(fl.Save(b).text(fl.STATS)).value('totalprogressmade') is None:
        raise fl.FeatureError('trophy_preparation_unavailable')
    # Keep challenges last so they are selected against the tracker changes from the other edits.
    log = []
    for key in ('whipItGood', 'maximumWithdrawal', 'cunningStunts', 'oneLastThing'):
        if key not in choices:
            continue
        planner = PLANNERS[key]
        plan, targets = planner(b)
        if plan['status'] != 'ready' or choices[key] != {'current': plan['current'], 'last': plan['last']['id']}:
            raise fl.FeatureError('trophy_preparation_unavailable')
        goal = plan['total'] - 1
        if len(targets) != goal - plan['current']:
            raise fl.FeatureError('trophy_preparation_unavailable')
        if key == 'oneLastThing':
            updated, changes = challenges.apply(b, {'challenges': targets}, preserve_awards=True)
        elif key == 'whipItGood':
            updated, changes = vehicles.apply(b, {'models': targets, 'count': len(targets)}, preserve_awards=True)
        elif key == 'maximumWithdrawal':
            updated, changes = _apply_vaults(b, targets)
        else:
            updated, changes = _apply_stunts(b, targets, goal)
        result, _ = planner(updated)
        if result['status'] != 'prepared' or result['current'] != goal or result['last'] != plan['last']:
            raise fl.FeatureError('trophy_preparation_unavailable')
        log += changes + [{'what': 'trophy_preparation', 'label': key, 'from': plan['current'], 'to': goal}]
        b = updated
    return b, log
