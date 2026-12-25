"""The rules file that the Mac and Linux apps test against must match the code."""

import ast
import json
from pathlib import Path
import sys
import unittest

import port


class SharedRulesTests(unittest.TestCase):
    def test_the_file_is_current(self):
        self.assertEqual(json.loads(port.FILE.read_text(encoding="utf-8")), port.current(), "Run: python3 Windows/port.py --write")

    def test_shared_modules_stay_free_of_windows_and_packages(self):
        here = Path(port.__file__).parent
        waiting, seen = ["dictionary", "filenames", "languages", "prompts", "routing", "transcript", "bench", "port"], set()
        while waiting:
            module = waiting.pop()
            seen.add(module)
            for node in ast.walk(ast.parse((here / f"{module}.py").read_text(encoding="utf-8"))):
                names = [node.module] if isinstance(node, ast.ImportFrom) else [item.name for item in node.names] if isinstance(node, ast.Import) else []
                for name in names:
                    if (here / f"{name}.py").exists():
                        waiting += [name] if name not in seen else []
                    else:
                        self.assertIn(name.split(".")[0], sys.stdlib_module_names, module)
                        self.assertNotIn(name.split(".")[0], ("ctypes", "winreg", "winsound", "msvcrt"), module)


if __name__ == "__main__":
    unittest.main()
