import json
import os
from pathlib import Path
import sys
import time
import unittest
import subprocess
import tempfile

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
from core.diagnostics import ProcessMetrics, summarize


class MeasurementChecks(unittest.TestCase):
    def test_user_stop_is_an_error_and_never_a_completed_measurement(self):
        base=ROOT/'tools/_scratch';base.mkdir(exist_ok=True)
        from process_control import terminate_owned_tree
        with tempfile.TemporaryDirectory(dir=base,prefix='measurement-stop-') as folder:
            output=Path(folder)/'probe.jsonl';output.with_suffix('.stop').touch()
            proc=subprocess.Popen([sys.executable,str(ROOT/'tools/perf_scenario.py'),
                                   '--duration','1800','--scenario','hidden','--output',str(output)],
                                  cwd=ROOT,env=dict(os.environ,QT_QPA_PLATFORM='offscreen'),
                                  stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            try:
                proc.communicate(timeout=20)
            except subprocess.TimeoutExpired:
                terminate_owned_tree(proc)
                self.fail('Stopped measurement did not close its owned process')
            self.assertEqual(proc.returncode,1)
            rows=[json.loads(line) for line in output.read_text(encoding='utf-8').splitlines()]
            self.assertTrue(any(row.get('kind')=='error' for row in rows))
            self.assertFalse(any(row.get('kind')=='complete' for row in rows))
            with self.assertRaises(ValueError):summarize(rows,1800)
            self.assertFalse((output.parent/'probe-runtime').exists(),
                             'An already cancelled run must stop before initializing the pet')

    def rows(self):
        return [dict(kind='sample', phase='stable', pid=123, window_pid=123,
                     stable_seconds=i, working_mb=100+i/1000, private_mb=110+i/1000,
                     handles=30, threads=4, cpu_ms_per_s=80, cpu_total_ms=i*80,
                     monotonic=i+100) for i in range(0,1801,30)]

    def test_real_process_measurements_have_valid_memory_threads_and_pid(self):
        probe=ProcessMetrics()
        first=probe.sample()
        until=time.monotonic()+.1
        while time.monotonic()<until:
            pass
        last=probe.sample()
        self.assertEqual(last['pid'],os.getpid())
        self.assertGreater(last['threads'],0)
        self.assertGreater(last['private_mb'],1)
        self.assertGreater(last['working_mb'],1)
        self.assertGreater(last['cpu_ms_per_s'],100)
        self.assertGreater(last['handles'],0)

    def test_warmup_samples_are_excluded(self):
        rows=self.rows()
        rows.insert(0,dict(rows[0],phase='warmup',private_mb=10000))
        report=summarize(rows,1800)
        self.assertFalse(report['memory_alert'])
        self.assertEqual(report['samples'],61)
        self.assertEqual(report['cpu_ms_per_s_average'],80)

    def test_wrong_process_or_short_duration_is_rejected(self):
        rows=self.rows()
        rows[2]['window_pid']=999
        with self.assertRaisesRegex(ValueError,'ownership'):
            summarize(rows,1800)
        with self.assertRaisesRegex(ValueError,'duration'):
            summarize(self.rows()[:-1],1800)

    def test_missing_samples_and_nan_readings_are_rejected(self):
        with self.assertRaises(ValueError):
            summarize([])
        rows=self.rows();rows[4]['private_mb']=float('nan')
        with self.assertRaisesRegex(ValueError,'reading'):
            summarize(rows)

    def test_memory_growth_alert_remains_ten_mib(self):
        rows=self.rows()
        for r in rows:
            r['private_mb']+=30*r['stable_seconds']/1800
        self.assertTrue(summarize(rows,1800)['memory_alert'])

    def test_error_after_valid_samples_cannot_be_reported_as_success(self):
        rows=self.rows()+[dict(kind='error',error='child exited early')]
        with self.assertRaisesRegex(ValueError,'error'):
            summarize(rows,1800)

    def test_claimed_scenario_requires_actual_state_evidence(self):
        rows=[dict(r,scenario='hidden',visible=True) for r in self.rows()]
        with self.assertRaisesRegex(ValueError,'visible'):
            summarize(rows,1800)

    def test_resize_comparison_rejects_other_heights_or_missing_operations(self):
        rows=[dict(r,scenario='resize',actual_height=180,
                   resize_stage='before' if r['stable_seconds']<900 else 'after',
                   resize_operations=0 if r['stable_seconds']<900 else 20) for r in self.rows()]
        self.assertFalse(summarize(rows,1800)['memory_alert'])
        rows[-1]['actual_height']=260
        with self.assertRaisesRegex(ValueError,'same height'):
            summarize(rows,1800)
        rows[-1]['actual_height']=180;rows[-1]['resize_operations']=19
        with self.assertRaisesRegex(ValueError,'twenty operations'):
            summarize(rows,1800)


if __name__=='__main__':
    unittest.main(verbosity=2)
