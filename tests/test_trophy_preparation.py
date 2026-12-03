"""One remaining shooting-range course, through the ordinary save-edit entry point."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import test_activities2_medals as medals
from test_trophy_awards import _rec

import activities2 as activities
import app
import challenges
import featurelib as fl
import money
import savedit
import synth


EASY = 'griffinhookrange/beginner'
HARD = 'rodgersalienrange/master'
PARTIAL = {'lines': ['shootingranges'], 'level': 'full', 'courses': [EASY, HARD]}


def played_save():
    data = medals.save(0, medals.NONE)
    data, _ = activities.apply(data, PARTIAL)
    sections = synth.sections(data)
    # Represent a game-written silver on an already unlocked range course.
    st = synth.stats_of(data)
    st.set('highestmedal', 'beginner', activities.SILVER, 'silver', 'griffinhookrange')
    recount = activities._medal_counts({
        (r, t): st.value('highestmedal', t, r) for _, r, t in activities._courses()
    })
    for (base, qual, owner), value in recount.items():
        st.set(base, qual, value, 'recount', owner)
    st.set('totalprogressmade', 'shootingrangegoldmedals', fl.pct32(1, 42), 'percent')
    sections[fl.STATS] = st.apply()[0]
    param = {'$type': 3423802967, '$0x7f35e4f5': 1,
             '$0x371c022c': {'$0xf489d8ba': {'$data': '0x%08x' % fl.h('shootingrangegoldmedals')},
                             '$0xf50c1b43': {'$data': '0x00000000'},
                             '$0x24d122e8': {'$data': '0x%08x' % fl.h('story000')}}}
    sets = [{fl.key('challengeSetId'): {'$data': '0x%08x' % sid},
             fl.key('savedChallenges'): [_rec(i, False, param)]}
            for i, sid in enumerate((challenges.AWARD_SET, challenges.CHEAT_SET))]
    sections[challenges.SEC] = synth.code_section(challenges.SEC, {fl.key('savedChallengeSets'): sets})
    return synth.container(list(sections.items()))


def line(data):
    return medals.line(data, 'shootingranges')


class TrophyPreparation(unittest.TestCase):
    def setUp(self):
        self.original = played_save()
        self.choice = {'course': EASY, 'current': 1}
        self.edits = {'completion': {'shootist': self.choice}}

    def test_progress_and_last_course(self):
        self.assertEqual(line(self.original)['preparation']['course'], EASY)
        output, log = savedit.apply(self.original, self.edits)
        result = line(output)
        self.assertEqual((result['counter'], result['done'], result['consistent']), (41, 41, True))
        self.assertTrue(result['percentConsistent'])
        self.assertEqual(result['preparation']['status'], 'prepared')
        self.assertEqual(result['preparation']['course'], EASY)
        self.assertEqual(result['preparation']['venue'], 'Griffin Shooting Range')
        before, after = synth.stats_of(self.original), synth.stats_of(output)
        for stat in ('highestmedal', 'unlocked', 'timescompleted', 'bestscore'):
            self.assertEqual(before.value(stat, 'beginner', 'griffinhookrange'),
                             after.value(stat, 'beginner', 'griffinhookrange'))
        self.assertEqual(after.value('shootingrangechallengesunlocked'), 42)
        self.assertTrue(any(entry.get('step') == 'shootist' for entry in log))

    def test_trackers_change_without_editing_profile_awards(self):
        output, _ = savedit.apply(self.original, self.edits)
        def challenge_sets(data):
            return json.loads(synth.sections(data)[challenges.SEC])[fl.CODE][fl.key(challenges.SEC)][fl.key('savedChallengeSets')]
        old_awards, _ = challenge_sets(self.original)
        awards, trackers = challenge_sets(output)
        self.assertEqual(awards, old_awards)
        tracker, = trackers[fl.key('savedChallenges')]
        self.assertFalse(tracker[fl.key('isComplete')])
        self.assertEqual(tracker[fl.key('pSaveParam')]['$0x7f35e4f5'], 41)

    def test_locked_inconsistent_already_complete_and_stale(self):
        blank = medals.save(0, medals.NONE)
        inconsistent, _ = activities.apply(blank, {'lines': ['shootingranges'], 'level': 'counter'})
        full, _ = activities.apply(blank, {'lines': ['shootingranges'], 'level': 'full'})
        for data, status in ((blank, 'locked'), (inconsistent, 'inconsistent'), (full, 'complete')):
            with self.subTest(status=status):
                self.assertEqual(line(data)['preparation']['status'], status)
                with self.assertRaisesRegex(fl.FeatureError, 'shootist_unavailable'):
                    savedit.apply(data, self.edits)
        output, _ = savedit.apply(self.original, self.edits)
        with self.assertRaisesRegex(fl.FeatureError, 'shootist_unavailable'):
            savedit.apply(output, self.edits)
        with self.assertRaisesRegex(fl.FeatureError, 'shootist_unavailable'):
            savedit.apply(self.original, {'completion': {'shootist': {'course': HARD, 'current': 1}}})

    def test_conflicting_draft_is_rejected(self):
        for other in ({'activities2': PARTIAL}, {'awards': {'awards': 'all'}}):
            with self.subTest(other=other), self.assertRaisesRegex(money.SaveError, 'shootist_conflict'):
                savedit.apply(self.original, {'completion': {'shootist': self.choice, **other}})

    def test_save_job_backs_up_prior_file_before_replacing_it(self):
        with tempfile.TemporaryDirectory() as folder:
            session = Path(folder)
            src = session / 'dec'
            src.mkdir()
            (src / 'SARC0001').write_bytes(self.original)
            edited = session / 'edited'
            edited.mkdir()
            prior = money.repad(self.original)
            (edited / 'SARC0001').write_bytes(prior)
            slot = {'file': 'slot', 'dir': str(src), 'inner': 'SARC0001'}
            with patch.dict(app.STATE, {'session': folder, 'slots': [slot], 'localEdit': True}), patch.object(app, 'stage'):
                app.job_patch('slot', app.patch_edits(self.edits))
            backup, = (session / 'trophy-preparation-backups').glob('*/SARC0001')
            self.assertEqual(backup.read_bytes(), prior)
            self.assertEqual(line((edited / 'SARC0001').read_bytes())['counter'], 41)
            self.assertEqual((src / 'SARC0001').read_bytes(), self.original)
