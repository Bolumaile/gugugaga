"""Delayed head-pat recognition without opening a desktop window."""
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import gugugaga_skel as host


class HeadPatChecks(unittest.TestCase):
    def setUp(self):
        # Use the actual host handlers with manually driven timer and clock.
        self.now = 1000.
        self.timer = Mock()
        self.enterContext(patch.object(host, 'QTimer', return_value=self.timer))
        self.enterContext(patch.object(host, 'line_category', return_value='click_head'))
        self.pet = SimpleNamespace(
            _closing=False, context=SimpleNamespace(clock=lambda: self.now),
            click_times=[], rapid_cooldown=0., say=Mock(), _react_click=Mock(),
            state=SimpleNamespace(last_interaction=1000, mood_tier=2, add=Mock()),
            _valid_head_pat=Mock(return_value=False), _offer_context=Mock())
        for method in ('_handle_click', '_track_head_pats', '_settle_head_pats'):
            setattr(self.pet, method, getattr(host.GugugagaSkel, method).__get__(self.pet))

    def click(self, seconds, part='head'):
        self.now = 1000 + seconds
        self.pet._handle_click(part)

    def settle(self, seconds):
        self.now = 1000 + seconds
        self.pet._settle_head_pats()

    def count(self):
        return sum(call.args[0] for call in self.pet._valid_head_pat.call_args_list)

    def test_triple_in_ten_seconds_then_single_count_never_repeats(self):
        self.click(0)
        self.assertEqual(self.count(), 0)
        self.timer.timeout.connect.assert_called_once_with(self.pet._settle_head_pats)
        self.settle(1.09)
        self.assertEqual(self.count(), 0)
        self.click(5)
        self.click(10)
        self.assertEqual(self.count(), 2)
        self.pet._offer_context.assert_not_called()
        self.settle(11.1)
        self.settle(12)
        self.click(12)
        self.settle(14)
        self.assertEqual(self.count(), 4)
        self.assertEqual(self.pet._offer_context.call_count, 1)
        self.assertEqual(self.pet._offer_context.call_args.args[0], 'head_pat')

    def test_expired_then_sliding_window_and_independent_ids(self):
        for t in (0, 4, 10.001):
            self.click(t)
        self.settle(11.2)
        self.pet._offer_context.assert_not_called()
        for t in (12, 14, 16, 18):
            self.click(t)
        self.settle(20)
        self.assertEqual(self.count(), 7)
        events = self.pet._offer_context.call_args_list
        self.assertEqual(len(events), 2)
        self.assertNotEqual(events[0].args[1], events[1].args[1])

    def test_rapid_mixed_parts_suppress_all_pending_pats_even_on_cooldown(self):
        for i, part in enumerate(('head', 'head', 'cheek', 'body', 'head')):
            self.click(i * .2, part)
        self.settle(3)
        self.assertEqual(self.count(), 0)
        self.pet._offer_context.assert_not_called()
        self.assertEqual(self.pet._react_click.call_count, 5)
        self.assertEqual([c.args[1] if len(c.args) > 1 else c.kwargs['rapid']
                          for c in self.pet._react_click.call_args_list],
                         [False, False, True, True, True])

    def test_confirmation_is_per_click_and_a_rapid_burst_resets_the_streak(self):
        for t in (0, .8, 1.2, 1.4):
            self.click(t)
        self.settle(3)
        self.assertEqual(self.count(), 1)
        self.click(4)
        self.click(6)
        self.settle(8)
        self.assertEqual(self.count(), 3)
        self.pet._offer_context.assert_not_called()

    def test_cheek_body_and_closing_do_not_grant_pats(self):
        self.click(0, 'cheek')
        self.click(2, 'body')
        self.click(4)
        self.pet._closing = True
        self.settle(6)
        self.assertEqual(self.count(), 0)

    def test_soothing_interaction_has_priority(self):
        for t in (0, 2, 4):
            self.click(t)
        self.pet._valid_head_pat.return_value = True
        self.settle(7)
        self.assertEqual(self.count(), 3)
        self.pet._offer_context.assert_not_called()


if __name__ == '__main__':
    unittest.main(verbosity=2)
