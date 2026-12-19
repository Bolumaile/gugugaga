from pathlib import Path
import sys
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class ScenePolicy(unittest.TestCase):
    def test_replace_expire_and_no_backlog(self):
        from core.context_companion import SceneQueue
        now = [0.]
        q = SceneQueue(lambda: now[0])
        self.assertTrue(q.offer('return', 'a', 3, 30))
        self.assertTrue(q.offer('focus_complete', 'b', 4, 30))
        self.assertFalse(q.offer('task_complete', 'c', 4, 30))
        self.assertFalse(q.offer('return', 'a', 3, 30))
        self.assertEqual(q.current(), 'focus_complete')
        now[0] += 30
        self.assertIsNone(q.current())
        self.assertFalse(q.offer('focus_complete', 'b', 4, 30))
        self.assertTrue(q.offer('return', 'd', 3, 30))
        q.clear()
        self.assertIsNone(q.current())

if __name__ == '__main__':
    unittest.main(verbosity=2)
