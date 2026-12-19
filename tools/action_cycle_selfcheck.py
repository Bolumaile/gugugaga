"""Evidence gates must reject incomplete or interrupted native action playback."""
import unittest
from action_cycle_check import EvidenceLog, validate_cycles


class CycleEvidenceChecks(unittest.TestCase):
    def test_fullscreen_interference_cannot_count_as_controlled_playback(self):
        rows=self.complete_rows()
        self.assertEqual(validate_cycles(rows+[dict(kind='sample',quiet=False)],['trial']),{'trial':10})
        for sample in (dict(kind='sample',quiet=True),dict(kind='sample')):
            with self.subTest(sample=sample), self.assertRaises(ValueError):
                validate_cycles(rows+[sample],['trial'])

    def test_persistent_samples_do_not_accumulate_in_the_measured_process(self):
        import gc
        from pathlib import Path
        import tempfile
        import weakref
        class Sample(dict):
            pass
        with tempfile.TemporaryDirectory() as folder:
            evidence = EvidenceLog(Path(folder) / 'samples.jsonl')
            self.addCleanup(evidence.close)
            refs = []
            for index in range(200):
                row = Sample(kind='sample', number=index)
                refs.append(weakref.ref(row))
                evidence.append(row)
            del row
            gc.collect()
            try:
                self.assertFalse(any(ref() is not None for ref in refs),
                                 'Recorded history must not inflate the measured process memory')
                rows = evidence.read_rows()
                self.assertEqual([r['number'] for r in rows], list(range(200)),
                                 'Streaming must still preserve every sample in order')
            finally:
                evidence.close()

    def complete_rows(self):
        return [dict(kind='cycle',name='trial',round=i,elapsed=6.4,expected=6.3,
                     frames_seen=80,pid=42,window_pid=42,load_seconds=.2)
                for i in range(10)]

    def test_ten_complete_real_time_plays_are_required_per_action(self):
        rows=[dict(kind='cycle',name='trial',round=i,elapsed=6.4,expected=6.3,
                   frames_seen=80,pid=42,window_pid=42,load_seconds=.2)
              for i in range(10)]
        self.assertEqual(validate_cycles(rows,['trial']),{'trial':10})
        with self.assertRaises(ValueError):
            validate_cycles(rows[:-1],['trial'])
        with self.assertRaises(ValueError):
            validate_cycles(rows,['trial','missing'])

    def test_false_playback_and_wrong_window_evidence_are_rejected(self):
        for change in ({'elapsed':1}, {'elapsed':60}, {'frames_seen':1}, {'window_pid':99},
                       {'load_seconds':5.1}, {'round':0}, {'elapsed':float('nan')}):
            with self.subTest(change=change):
                rows=self.complete_rows(); rows[-1].update(change)
                with self.assertRaises(ValueError):
                    validate_cycles(rows,['trial'])
        with self.assertRaises(ValueError):
            validate_cycles(self.complete_rows()+[dict(kind='error',error='stopped')],['trial'])


if __name__=='__main__':
    unittest.main(verbosity=2)
