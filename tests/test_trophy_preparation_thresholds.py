"""One qualifying action before each corrected trophy threshold, using synthetic saves."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import synth
from test_robberies_checks import save as robbery_save
from test_vehicles_all_discovered import veh_save, listed

import app
import challenges as C
import featurelib as fl
import money
import prepare_trophies as P
import robberies as R
import savedit
import tasks
import vehicles_compendium as V


def tracker_section(base, qualifier, score, *, sets=()):
    def data(x):
        return {'$data': '0x%08x' % fl.h(x)}
    param = {'$type': 3423802967, C.K_SCORE: score,
             C.K_SRC: {C.K_BASE: data(base), C.K_ITEM: data(qualifier), C.K_SCOPE: data('story000')}}
    payload = [{C.K_SETID: data(sid), C.K_LIST: [dict(record, **{C.K_PARAM: param})]}
               for sid, record in ((C.AWARD_SET, challenge(0x70000001)), (C.CHEAT_SET, challenge(0x70000002)))]
    return synth.code_section(C.SEC, {C.K_SETS: [*sets, *payload]})


def challenge(id_, done=False):
    return {'$type': 1423554252, C.K_ID: {'$data': '0x%08x' % id_}, C.K_DONE: done,
            C.K_PARAM: {'$type': '0x209f39e2'}}


def challenges_save(current=3):
    rows = [('int32', 'challengescompleted', 0, 'story000', current),
            ('float', 'totalprogressmade', 'challengescompleted', 'story000', fl.pct32(current, C.FOR_100)),
            ('float', 'totalprogressmade', 0, 'story000', 0)]
    sets = []
    for i, (sid, cat, _) in enumerate(C.CATEGORIES):
        ids = [0x10000000 + i * 10 + j for j in range(10)]
        if cat == 'criminal':
            ids[0] = 0x9cc2329b
        done = max(0, min(10, current - i * 10))
        rows.append(('int32', 'challengescompleted', sid, 'story000', done))
        sets.append({C.K_SETID: {'$data': '0x%08x' % sid}, C.K_LIST: [challenge(h, j < done) for j, h in enumerate(ids)]})
    return synth.container([(fl.STATS, synth.stats_section(rows)),
                            (C.SEC, tracker_section('challengescompleted', 0, current, sets=sets))])


def vault_save(intro=True):
    bank = R.VAULT_BANKS[-1]
    b, _ = R.apply(robbery_save(), {'locations': [], 'vaults': [bank]})
    sections = synth.sections(b)
    entries = [{tasks.K_ID: P.VAULT_INTRO, tasks.K_TYPE: 2}] if intro else []
    sections[tasks.SEC_COMPLETION] = json.dumps({
        tasks.SCRIPT: {fl.key(tasks.SEC_COMPLETION): {tasks.SCRIPT_INNER: {tasks.K_RECORDS: entries}}}
    }, separators=(',', ':')).encode()
    sections[C.SEC] = tracker_section('robbedvaultsunique', 0, 1)
    return synth.container(list(sections.items()))


def stunt_save():
    rows = []
    counts = {'stuntjumps': 6, 'basejumps': 0, 'underthebridge': 202, 'knifeflights': 40, 'totalstunts': 248}
    for _, _, hashes, qualifiers, _ in savedit.STUNT_GROUPS:
        done = sum(counts[qual] for qual, _ in qualifiers)
        for i, h in enumerate(hashes):
            rows.extend([('u8', 'completionstate', h, 'story000', int(i < done)),
                         ('int32', 'numtimescompleted', h, 'story000', int(i < done)),
                         ('bool', 'found', h, 'story000', i < done + 3)])
        if len(qualifiers) == 1:
            rows.append(('int32', 'numfound', qualifiers[0][0], 'story000', min(len(hashes), done + 3)))
    for qual, done in counts.items():
        rows.extend([('int32', 'uniquestuntscompleted', qual, 'story000', done),
                     ('int32', 'stuntscompleted', qual, 'story000', done)])
    rows.extend([('float', 'totalprogressmade', 'totalstunts', 'story000', fl.pct32(248, 300)),
                 ('float', 'totalprogressmade', 0, 'story000', 0)])
    return synth.container([(fl.STATS, synth.stats_section(rows)), (C.SEC, tracker_section('uniquestuntscompleted', 'totalstunts', 248))])


class TrophyThresholds(unittest.TestCase):
    def prepare(self, data, key, goal):
        plan = P.read(data)[key]
        self.assertEqual(plan['status'], 'ready', plan)
        choice = {'current': plan['current'], 'last': plan['last']['id']}
        edits = {'completion': {'trophyPreparation': {key: choice}}}
        output, log = savedit.apply(data, edits)
        result = P.read(output)[key]
        self.assertEqual((result['status'], result['current'], result['last']), ('prepared', goal, plan['last']))
        self.assertTrue(any(x.get('step') == 'trophy_preparation' for x in log))
        with self.assertRaisesRegex(money.SaveError, 'trophy_preparation_unavailable'):
            savedit.apply(output, edits)
        before, after = [json.loads(synth.sections(b)[C.SEC])[fl.CODE][fl.key(C.SEC)][C.K_SETS] for b in (data, output)]
        self.assertEqual(before[-2], after[-2])
        tracker = after[-1][C.K_LIST][0]
        self.assertFalse(tracker[C.K_DONE])
        self.assertEqual(tracker[C.K_PARAM][C.K_SCORE], goal)
        return output, plan

    def test_challenges(self):
        data = challenges_save()
        output, plan = self.prepare(data, 'oneLastThing', 49)
        self.assertEqual(plan['last']['name'], 'Mugging')
        self.assertEqual(C.read(output)['done'], 49)
        self.assertTrue(all(c['consistent'] for c in C.read(output)['categories']))
        self.assertIn(plan['last']['id'], C.read(output)['possible'])

    def test_vehicle_records_counters_and_reserved_model(self):
        initial, _ = V.apply(veh_save(), {'count': 5})
        sections = synth.sections(initial)
        sections[C.SEC] = tracker_section('studied', 'vehicles', 5)
        output, plan = self.prepare(synth.container(list(sections.items())), 'whipItGood', 99)
        self.assertEqual(len(listed(output)), 99)
        self.assertNotIn(V.key_of(plan['last']['id']), listed(output))
        self.assertTrue(V.read(output)['pagesConsistent'])

    def test_vault_flags_and_intro_prerequisite(self):
        self.assertEqual(P.read(vault_save(intro=False))['maximumWithdrawal']['status'], 'locked')
        output, plan = self.prepare(vault_save(), 'maximumWithdrawal', 4)
        self.assertEqual(plan['last']['name'], 'Fleeca - Downtown')
        data = R.read(output)
        self.assertTrue(next(line for line in data['lines'] if line['key'] == 'vaults')['itemsAgree'])
        self.assertFalse(next(bank for bank in data['locations'] if bank['id'] == plan['last']['id'])['hit'])

    def test_stunts(self):
        data = stunt_save()
        output, plan = self.prepare(data, 'cunningStunts', 249)
        old, new = map(synth.stats_of, (data, output))
        last = fl.h('0x' + plan['last']['id'])
        self.assertTrue(new.value('found', last))
        self.assertEqual(new.value('completionstate', last), 0)
        self.assertEqual(new.value('numfound', 'stuntjumps'), old.value('numfound', 'stuntjumps'))

    def test_save_copies_previous_file(self):
        data = challenges_save()
        p = P.read(data)['oneLastThing']
        edits = {'completion': {'trophyPreparation': {'oneLastThing': {'current': p['current'], 'last': p['last']['id']}}}}
        with tempfile.TemporaryDirectory() as root:
            session = Path(root)
            dec = session / 'dec'
            dec.mkdir()
            (dec / 'SARC0001').write_bytes(data)
            slot = {'file': 'slot', 'dir': str(dec), 'inner': 'SARC0001'}
            with patch.dict(app.STATE, {'session': root, 'slots': [slot], 'localEdit': True}), patch.object(app, 'stage'):
                app.job_patch('slot', app.patch_edits(edits))
            backup, = (session / 'trophy-preparation-backups').glob('*/SARC0001')
            self.assertEqual(backup.read_bytes(), data)
            output = (session / 'edited' / 'SARC0001').read_bytes()
            self.assertEqual(P.read(output)['oneLastThing']['current'], 49)

    def test_inconsistent_completed_and_conflicting(self):
        self.assertEqual(P.read(challenges_save(51))['oneLastThing']['status'], 'complete')
        self.assertEqual(P.read(veh_save(base=5))['whipItGood']['status'], 'inconsistent')
        with self.assertRaisesRegex(money.SaveError, 'trophy_preparation_conflict'):
            savedit.apply(challenges_save(), {'completion': {'challenges': {'categories': 'all'},
                          'trophyPreparation': {'oneLastThing': {'current': 3, 'last': '9cc2329b'}}}})
