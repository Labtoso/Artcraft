import importlib.util
import tempfile
import unittest
from pathlib import Path

SPEC = importlib.util.spec_from_file_location('website', Path(__file__).parents[1] / 'tools' / 'site.py')
website = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(website)


class WebsiteCatalogTests(unittest.TestCase):
    def test_merge_prefers_published_metadata_and_rejects_nonapps(self):
        published = {'newcraft': {'name': 'NewCraft', 'repo': 'newcraft'},
                     'artcraft-launcher': {'name': 'Launcher', 'repo': 'craft-launcher'}}
        found = [{'id': 'newcraft', 'name': 'Old name', 'repo': 'newcraft'},
                 {'id': 'nextcraft', 'name': 'NextCraft', 'repo': 'nextcraft'},
                 {'id': '../../bad', 'name': 'Bad', 'repo': 'bad'}]
        catalog = website.website_catalog(published, found)
        self.assertEqual(list(catalog), ['newcraft', 'nextcraft'])
        self.assertEqual(catalog['newcraft']['name'], 'NewCraft')

    def test_generates_honest_local_page_and_preserves_original(self):
        with tempfile.TemporaryDirectory() as temp:
            builder = website.Builder(temp, temp, [{'id': 'nextcraft', 'name': '<NextCraft>', 'repo': 'nextcraft'}])
            builder.catalog = {key: builder.catalog[key] for key in ('nextcraft', 'cadcraft')}
            out = Path(builder.dst)
            out.mkdir(parents=True, exist_ok=True)
            (out / 'index.html').write_text('<html><head></head><body></body></html>')
            original = out / 'apps' / 'cadcraft' / 'index.html'
            original.parent.mkdir(parents=True)
            original.write_text('original')
            self.assertEqual(builder.write_app_fallbacks(), 1)
            self.assertEqual(original.read_text(), 'original')
            page = (out / 'apps' / 'nextcraft' / 'index.html').read_text()
            self.assertIn('&lt;NextCraft&gt;', page)
            self.assertIn('No desktop build', page)
            self.assertIn('https://labtoso.de/impressum', page)
            self.assertNotIn('/releases/tag/', page)
