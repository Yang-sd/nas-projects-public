from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.docker_runtime import docker_binary, file_sha256


class DockerRuntimeTests(unittest.TestCase):
    def test_configured_binary_takes_precedence(self) -> None:
        with patch.dict("os.environ", {"PLATFORM_DOCKER_BIN": "/custom/docker"}):
            self.assertEqual(docker_binary(), "/custom/docker")

    def test_falls_back_to_path_command(self) -> None:
        with patch.dict("os.environ", {"PLATFORM_DOCKER_BIN": ""}):
            with patch("scripts.docker_runtime.Path.is_file", return_value=False):
                self.assertEqual(docker_binary(), "docker")

    def test_file_sha256_matches_standard_digest(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "artifact.bin"
            path.write_bytes(b"backup artifact")

            self.assertEqual(
                file_sha256(path),
                hashlib.sha256(b"backup artifact").hexdigest(),
            )


if __name__ == "__main__":
    unittest.main()
