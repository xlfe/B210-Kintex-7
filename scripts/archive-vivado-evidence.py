"""Bundle the reports, checkpoints and logs from an offline Vivado run."""

import argparse
from gzip import GzipFile
from hashlib import file_digest
import io
from pathlib import Path
import tarfile


def archive(build, output, audit=None):
    entries = []
    for root, prefix in ((build, "build"), (audit, "audit")):
        if root is None:
            continue
        for path in root.rglob("*"):
            if path.is_file() and path.suffix in (".rpt", ".dcp", ".log", ".txt"):
                relative = path.relative_to(root)
                if any(part in ("cache", ".Xil") or part.endswith(".cache") for part in relative.parts):
                    continue
                entries.append((path, f"{prefix}/{relative.as_posix()}"))

    if not any(name.endswith("_routed.dcp") for _, name in entries):
        raise ValueError("The build directory must contain a routed checkpoint")
    if not any(name.endswith("timing_summary_routed.rpt") for _, name in entries):
        raise ValueError("The build directory must contain a routed timing report")

    manifest = []
    with output.open("xb") as raw, GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as compressed:
        with tarfile.open(fileobj=compressed, mode="w|") as bundle:
            for source, name in sorted(entries, key=lambda pair: pair[1]):
                with source.open("rb") as original:
                    digest = file_digest(original, "sha256").hexdigest()
                    original.seek(0)
                    member = tarfile.TarInfo(name)
                    member.size = source.stat().st_size
                    bundle.addfile(member, original)
                manifest.append(f"{digest}  {name}\n")
            content = "".join(manifest).encode()
            member = tarfile.TarInfo("SHA256SUMS")
            member.size = len(content)
            bundle.addfile(member, io.BytesIO(content))
    with output.open("rb") as archive_file:
        print(f"{file_digest(archive_file, 'sha256').hexdigest()}  {output}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path, help="completed Vivado build directory")
    parser.add_argument("output", type=Path, help="new tar.gz archive")
    parser.add_argument("--audit", type=Path, help="separate checkpoint audit directory")
    args = parser.parse_args()
    if not args.build.is_dir() or (args.audit is not None and not args.audit.is_dir()):
        parser.error("Supply existing build and audit directories")
    archive(args.build, args.output, args.audit)


if __name__ == "__main__":
    main()
