import tempfile
import unittest
from pathlib import Path

from build_chatbot_submission import portable_command


class PortableCommandTests(unittest.TestCase):
    def test_command_hides_absolute_paths_outside_package(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            root = base / "project"
            data = Path("outputs") / "financial_data_2023_2025.csv"
            command = [
                str(base / "python-home" / "python"),
                "-I",
                "-S",
                "-B",
                str(root / "chatbot.py"),
                "--data",
                str(root / data),
            ]
            result = portable_command(command, root)

        self.assertNotIn(str(base), result)
        self.assertNotIn("python-home", result)
        self.assertIn("chatbot.py", result)
        self.assertIn(str(data), result)

    def test_commands_remain_relative_to_the_package_working_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            package = base / "outputs" / "chatbot"
            command = [
                str(base / "python-home" / "python"),
                "-m",
                "unittest",
                "discover",
                "-s",
                str(package),
                "-p",
                "test_chatbot.py",
            ]
            result = portable_command(command, package)

        self.assertNotIn(str(base), result)
        self.assertIn("-s .", result)
        self.assertIn("test_chatbot.py", result)


if __name__ == "__main__":
    unittest.main()
