"""Regenerate gRPC stubs from proto/recom_poc.proto.

`grpc_tools.protoc` emits a bare `import recom_poc_pb2 as ...` in the generated `_pb2_grpc.py`
file, which breaks once the generated files live inside a package (`serving/pb/`). This script
runs codegen and then patches that import to a relative one, so the fix isn't lost every time
stubs are regenerated after a .proto change.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PROTO_DIR = PROJECT_ROOT / "proto"
OUT_DIR = PROJECT_ROOT / "src" / "recom_poc" / "serving" / "pb"
GRPC_FILE = OUT_DIR / "recom_poc_pb2_grpc.py"


def main() -> None:
    subprocess.run(
        [
            sys.executable,
            "-m",
            "grpc_tools.protoc",
            f"-I{PROTO_DIR}",
            f"--python_out={OUT_DIR}",
            f"--grpc_python_out={OUT_DIR}",
            f"--pyi_out={OUT_DIR}",
            str(PROTO_DIR / "recom_poc.proto"),
        ],
        cwd=PROJECT_ROOT,
        check=True,
    )

    content = GRPC_FILE.read_text()
    target = "import recom_poc_pb2 as recom__poc__pb2"
    replacement = "from . import recom_poc_pb2 as recom__poc__pb2"
    if replacement in content:
        pass  # already patched (e.g. re-run without a .proto change)
    elif target not in content:
        raise RuntimeError(
            f"Expected import line {target!r} not found in {GRPC_FILE} -- grpc_tools.protoc's "
            "codegen output format may have changed; update this patch instead of silently "
            "leaving a broken absolute import in place."
        )
    else:
        GRPC_FILE.write_text(content.replace(target, replacement))
    print(f"Regenerated stubs in {OUT_DIR}, patched relative import in {GRPC_FILE.name}")


if __name__ == "__main__":
    main()
