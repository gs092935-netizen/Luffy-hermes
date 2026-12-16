import tempfile
import unittest

from lumis_core import LumisStateStore, ModelProfile, ProviderRegistry


class LumisCoreTests(unittest.TestCase):
    def test_state_store_round_trip(self):
        with tempfile.NamedTemporaryFile(suffix='.db') as f:
            store = LumisStateStore(f.name)
            store.set_setting('theme', 'obsidian')
            self.assertEqual(store.get_setting('theme'), 'obsidian')
            store.upsert_workspace('research', 'Research', 'Web research')
            self.assertEqual({x['id'] for x in store.list_workspaces()}, {'personal', 'research'})
            store.upsert_agent({'id': 'scout', 'name': 'Scout', 'pinned': True, 'workspace_id': 'research'})
            self.assertEqual(store.list_agents('research')[0]['name'], 'Scout')

    def test_capability_aware_fallback(self):
        registry = ProviderRegistry()
        registry.register(ModelProfile('slow', 'custom', 'slow-model', {'text'}, priority=1))
        registry.register(ModelProfile('vision', 'nvidia', 'vision-model', {'text', 'vision'}, priority=2))
        self.assertEqual(registry.choose('slow', {'vision'}).id, 'vision')
        self.assertIsNone(registry.choose('slow', {'computer-use'}))


if __name__ == '__main__':
    unittest.main()
