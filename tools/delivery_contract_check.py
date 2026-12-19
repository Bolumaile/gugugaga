"""Version 1.8 release guard. Fixed inventory independent of the live runner."""
from pathlib import Path
import inspect
import sys
import unittest
import check_runner

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import build
from core.sequence_cache import DEFAULT_BUDGET
from core.sequence_catalog import runtime_sequence_files

ORIGINAL = """runtime_regression_check gate_teardown_check typing_state_check drag_wiring_check
click_wiring_check check_runner_selfcheck environment_check_selfcheck perf_measurement_check
config_recovery_check window_geometry_check sequence_catalog_check sequence_loading_check
sequence_cache_check visibility_lifecycle_check display_layout_check single_instance_check
state_probe state_wiring_check sched_context_check idle_clock_check sleep_chain_check
yawn_wiring_check pkg_smoke_selfcheck seq_order_check idle_fast_check seq_perf_check
build_contract_check animation_pipeline_check animation_alpha_check new_animation_check
animation_continuity_check focus_session_check control_center_check task_focus_check
context_companion_check animation_preview_check new_actions_20261120_check action_cycle_selfcheck
idle_loop_check continuous_play_check story_actions_check drag_elastic_check""".split()

ADDED = """upgrade_baseline instance_recall action_choice category_metadata category_controls
scene_queue context_action scene_wiring context_matrix head_pat sling_motion slingshot
impact_motion impact_policy impact_reaction motion_preferences motion_trajectory motion_controls
roaming_route roaming_controls roaming task_deadline notes passthrough story_asset story_player story_release
story_branch story_suite sleep_variants plant_story companion_records story_resources
service_boundary chat_flow voice_flow memory_controls public_tree delivery_contract""".split()


class Delivery(unittest.TestCase):
    def test_full_retains_base_and_all_new_suites(self):
        self.assertEqual(len(ORIGINAL),42)
        self.assertEqual(len(check_runner.FULL),len(set(check_runner.FULL)))
        expected = set(ORIGINAL)|{x+'_check' for x in ADDED}
        self.assertFalse(expected-set(check_runner.FULL))
        for name in check_runner.FULL:
            self.assertTrue((ROOT/'tools'/(name+'.py')).is_file(),name)
        self.assertEqual(inspect.signature(check_runner.run_checks).parameters['timeout'].default,180)
        self.assertEqual(DEFAULT_BUDGET,128*1024**2)

    def test_source_inputs_and_runtime_exclude_private_data(self):
        files = build.source_manifest([])['files']
        required = """action_choice chat_widgets companion_records companion_services context_schedule
        drag_motion flight_layout impact_reaction local_store memory_widgets motion_preferences
        note_widgets notes passthrough pat_gesture plant_story record_widgets roaming sequence_pack
        story_catalog story_player voice_widgets""".split()
        for name in required:
            self.assertIn('core/'+name+'.py',files)
        runtime = list(runtime_sequence_files(ROOT/'rig'))
        self.assertGreaterEqual(sum(p.suffix=='.png' for p in runtime),12256+2299)
        self.assertEqual(sum(p.name=='story.json' for p in runtime),8)
        for path in [*files,*runtime]:
            self.assertFalse(Path(path).name.startswith(('gugu-','skel_config','.env')))
            self.assertNotIn(Path(path).suffix,{'.log','.jsonl','.key','.mp4'})


if __name__=='__main__':
    unittest.main(verbosity=2)
