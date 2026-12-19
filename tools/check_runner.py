"""Run registered checks with isolated temp files, process-tree timeouts and evidence."""
import argparse
import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid
from process_control import terminate_owned_tree

ROOT = Path(__file__).resolve().parent.parent
QUICK = ['runtime_regression_check', 'gate_teardown_check', 'typing_state_check',
         'drag_wiring_check', 'click_wiring_check', 'check_runner_selfcheck',
         'environment_check_selfcheck', 'perf_measurement_check', 'config_recovery_check',
         'window_geometry_check', 'sequence_catalog_check', 'sequence_loading_check', 'sequence_cache_check', 'visibility_lifecycle_check', 'display_layout_check', 'single_instance_check']
FULL = QUICK + ['state_probe', 'state_wiring_check', 'sched_context_check',
                'idle_clock_check', 'sleep_chain_check', 'yawn_wiring_check',
                'pkg_smoke_selfcheck', 'seq_order_check', 'idle_fast_check', 'seq_perf_check', 'build_contract_check',
                'animation_pipeline_check', 'animation_alpha_check', 'new_animation_check',
                'animation_continuity_check', 'focus_session_check', 'control_center_check',
                'task_focus_check', 'context_companion_check', 'animation_preview_check',
                'new_actions_20261120_check', 'action_cycle_selfcheck', 'idle_loop_check', 'continuous_play_check',
                'story_actions_check', 'drag_elastic_check', 'upgrade_baseline_check',
                'instance_recall_check', 'action_choice_check',
                'category_metadata_check', 'category_controls_check',
                'scene_queue_check', 'context_action_check', 'scene_wiring_check',
                'context_matrix_check', 'head_pat_check', 'sling_motion_check', 'slingshot_check',
                'impact_motion_check', 'impact_policy_check', 'impact_reaction_check',
                'motion_preferences_check', 'motion_trajectory_check', 'motion_controls_check',
                'roaming_route_check', 'roaming_controls_check', 'roaming_check',
                'task_deadline_check', 'notes_check', 'passthrough_check', 'story_asset_check',
                'story_player_check', 'story_branch_check', 'story_suite_check', 'story_release_check',
                'sleep_variants_check',
                'plant_story_check', 'companion_records_check', 'story_resources_check',
                'service_boundary_check', 'chat_flow_check', 'voice_flow_check', 'memory_controls_check',
                'public_tree_check', 'delivery_contract_check']


def run_checks(root, names, python, output, timeout=180):
    root, output = Path(root).resolve(), Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    # Some checks copy rig/ recursively: TEMP must never be inside that source tree.
    temp = root / 'tools' / '_scratch' / ('check-temp-' + uuid.uuid4().hex[:12])
    temp.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', PYTHONIOENCODING='utf-8',
               OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1', MKL_NUM_THREADS='1',
               TEMP=str(temp), TMP=str(temp))
    results = []
    for name in names:
        if not name.replace('_', '').isalnum():
            raise ValueError('Invalid check name: ' + name)
        script = root / 'tools' / (name + '.py')
        start = time.monotonic()
        status, code = 'complete', 1
        with (output / (name + '.log')).open('wb') as log:
            if not script.is_file():
                log.write(('Missing required check: ' + str(script)).encode())
                status = 'missing'
            else:
                check_env = dict(env, GUGUGAGA_RUNTIME_DIR=str(temp/name))
                proc = subprocess.Popen([python, '-u', str(script)], cwd=root,
                                        env=check_env, stdout=log, stderr=log)
                try:
                    code = proc.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    status, code = 'timeout', 124
                    terminate_owned_tree(proc)
                    log.write(b'\nCheck exceeded timeout; its owned process was stopped.\n')
        item = dict(check=name, status=status, exit_code=code,
                    seconds=round(time.monotonic()-start, 3), log=str(output/(name+'.log')))
        results.append(item)
        (output/'results.json').write_text(json.dumps(results, indent=2), encoding='utf-8')
        print(json.dumps(item), flush=True)
    if not any(temp.iterdir()):
        temp.rmdir()
    return int(any(r['exit_code'] != 0 for r in results))


def main(argv=None):
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument('--group', choices=['quick', 'full'], default='quick')
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--python', default=sys.executable)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--timeout', type=float, default=180)
    parser.add_argument('--names', nargs='+')
    args = parser.parse_args(argv)
    if args.timeout <= 0:
        parser.error('timeout must be positive')
    stamp = datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]
    output = args.output or args.root/'rig/_check/p1'/stamp
    return run_checks(args.root, args.names or (FULL if args.group=='full' else QUICK),
                      args.python, output, args.timeout)


if __name__ == '__main__':
    sys.exit(main())
