"""Проверяет команду установки Whisper без сети, моделей и CUDA."""

import runpy
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]


class WhisperSetupTest(unittest.TestCase):
    def test_pip_install_excludes_pyav_19(self):
        for skill in ("transcribe", "transcribe-audio-local"):
            with self.subTest(skill=skill):
                setup = runpy.run_path(str(ROOT / "skills" / skill / "scripts" / "setup.py"))
                install = setup["install_whisper"]
                env_python = Path("venv-whisper") / "python"
                options = {"skip_gemini": True, "with_pyannote": False} if skill == "transcribe" else {}
                with patch.dict(install.__globals__, {"create_venv": lambda _: env_python}), \
                        patch("subprocess.run") as run:
                    run.return_value.returncode = 0
                    install(skip=False, install_static_ffmpeg=False, **options)

                run.assert_called_once()
                command = run.call_args.args[0]
                self.assertEqual(command[:4], [str(env_python), "-m", "pip", "install"])
                self.assertIn("av>=11,<19", command[4:])


if __name__ == "__main__":
    unittest.main()
