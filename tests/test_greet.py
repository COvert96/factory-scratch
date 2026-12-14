import sys, unittest
sys.path.insert(0, "src")
from greet import greet

class Greeting(unittest.TestCase):
    def test_greets_by_name(self):
        self.assertEqual(greet("x"), "hello x")
