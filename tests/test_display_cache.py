import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from backend.v5 import display_cache as cache

class CacheTest(unittest.TestCase):
    def test_independent(self):
        self.assertEqual(cache.directory('/data/coinbase-v5').parent,Path('/tmp'))
        with tempfile.TemporaryDirectory() as d,patch.object(cache,'directory',return_value=Path(d)):
            root=Path(d)/'volume'
            cache.publish(root,{'updated':5})
            with self.assertRaises(ValueError):
                cache.publish(root,{'score':float('nan')})
            self.assertEqual(cache.read(root),{'updated':5})
            self.assertFalse(root.exists())

    def test_limit(self):
        for n in (79,80,99):
            with patch.object(cache.shutil,'disk_usage',return_value=(100,n,100-n)):
                self.assertEqual(cache.usage('/data')['alert'],n>=80)
