import shutil
import uuid
from pathlib import Path


class TempDir:
    def __init__(self, base: Path):
        self.path = base / uuid.uuid4().hex
        self.path.mkdir(parents=True, exist_ok=True)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        shutil.rmtree(self.path, ignore_errors=True)


class TempFile:
    def __init__(self, path: Path):
        self.path = path

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.path.unlink(missing_ok=True)
