"""Content-addressed archive restricted to synthetic payloads in phase 5."""

from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile


class RawPayloadStore:
    def __init__(self, root: Path):
        self.root = root

    def save(self, provider: str, payload: bytes) -> str:
        if provider != "demo":
            raise ValueError("Raw archival not authorized for live providers")
        digest = sha256(payload).hexdigest()
        self.root.mkdir(parents=True, exist_ok=True)
        dest = self.root / f"demo-{digest}.json"
        if dest.exists():
            if dest.read_bytes() != payload:
                raise ValueError("Raw archive integrity mismatch")
            return digest
        with NamedTemporaryFile(dir=self.root, delete=False) as stream:
            temp = Path(stream.name)
            stream.write(payload)
        try:
            temp.replace(dest)
        finally:
            temp.unlink(missing_ok=True)
        return digest
