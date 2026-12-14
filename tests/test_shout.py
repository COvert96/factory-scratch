import sys, unittest
sys.path.insert(0, "src")
from shout import shout

class Shouting(unittest.TestCase):
    def test_shouts_the_name(self):
        self.assertEqual(shout("x"), "HELLO X")
