"""Check action filters and weights through the complete offscreen control center."""
import unittest
from unittest.mock import Mock

from sequence_loading_check import make_pet, close_pet
from PySide6.QtCore import Qt
from core import actions_skel as actions
from core import sequence_catalog as catalog
from core.control_center import ControlCenter


class CategoryControls(unittest.TestCase):
    def setUp(self):
        self.pet = pet = make_pet()
        self.addCleanup(close_pet,pet)
        pet.cfg.update(continuous_play=True, category_weights={}, disabled_auto_actions=[],
                       favorite_actions=[])
        pet.apply_preferences = Mock(side_effect=pet.cfg.update)
        pet.do_action = Mock()
        self.panel = ControlCenter(pet)
        self.addCleanup(self.panel.close)

    def rows(self):
        widget = self.panel.action_list
        return [widget.item(i).data(Qt.UserRole) for i in range(widget.count())]

    def test_filters_partition_the_complete_menu(self):
        combo = self.panel.category_filter
        unfiltered = self.rows()
        self.assertEqual(unfiltered, [factory().name for _, factory in actions.MENU_LIVE]+[
            'story_snack','story_fishing','story_reading','story_gaming',
            'story_drawing','story_music','story_study','story_sleep'])
        self.assertEqual(combo.count(), 1 + len(catalog.CATEGORIES))
        filtered = []
        for index, (key, label) in enumerate(catalog.CATEGORIES.items(), start=1):
            combo.setCurrentIndex(index)
            self.assertEqual((combo.currentData(), combo.currentText()), (key, label))
            filtered.extend(self.rows())
            for action in self.rows():
                if action in catalog.SPECS:
                    self.assertEqual(catalog.SPECS[action].category, key)
                else:
                    self.assertEqual(key, 'daily')
        self.assertCountEqual(filtered, unfiltered)
        combo.setCurrentIndex(0)
        self.assertEqual(self.rows(), unfiltered)
        self.pet.apply_preferences.assert_not_called()
        self.pet.do_action.assert_not_called()

    def test_favorite_search_and_auto_switch_remain_independent(self):
        panel = self.panel
        category = catalog.SPECS['drink_water'].category
        panel.category_filter.setCurrentIndex(panel.category_filter.findData(category))
        panel.search.setText('喝水')
        self.assertEqual(self.rows(), ['drink_water'])
        panel.favorite.click()
        panel.only_favorites.click()
        panel.auto_action.click()
        self.assertEqual(self.pet.cfg['disabled_auto_actions'], ['drink_water'])
        self.assertEqual(self.pet.cfg['favorite_actions'], ['drink_water'])
        panel.category_weight.setValue(3)
        self.assertEqual(panel._selected(), 'drink_water')
        self.assertFalse(panel.auto_action.isChecked())
        panel.favorite.click()
        self.assertEqual(self.rows(), [])
        self.assertFalse(panel.play_desktop.isEnabled())
        self.assertIsNone(self.pet._preview_sequence)
        self.assertFalse(panel.preview_timer.isActive())
        self.pet.do_action.assert_not_called()
        panel.only_favorites.click()
        panel.play_desktop.click()
        self.pet.do_action.assert_called_once_with(actions.drink_water_video)

    def test_changing_and_resetting_weight_only_affects_one_category(self):
        panel = self.panel
        combo = panel.category_filter
        spin = panel.category_weight
        self.assertFalse(spin.isEnabled())
        self.assertFalse(panel.reset_category.isEnabled())
        self.assertEqual((spin.minimum(), spin.maximum()), (.25, 4.))
        first, second = tuple(catalog.CATEGORIES)[:2]
        self.pet.cfg['category_weights'] = {first: 2., second: .5}
        combo.setCurrentIndex(combo.findData(first))
        self.assertEqual(spin.value(), 2.)
        self.pet.apply_preferences.assert_not_called()
        spin.setValue(.25)
        self.assertEqual(self.pet.cfg['category_weights'], {first: .25, second: .5})
        combo.setCurrentIndex(combo.findData(second))
        self.assertEqual(spin.value(), .5)
        panel.reset_category.click()
        self.assertEqual(self.pet.cfg['category_weights'], {first: .25})
        self.assertEqual(spin.value(), 1.)
        combo.setCurrentIndex(combo.findData(first))
        self.assertEqual(spin.value(), .25)
        spin.setValue(1.)
        self.assertEqual(self.pet.cfg['category_weights'], {})
        self.assertFalse(panel.reset_category.isEnabled())
        self.assertEqual(self.pet.apply_preferences.call_count, 3)


if __name__ == '__main__':
    unittest.main(verbosity=2)
