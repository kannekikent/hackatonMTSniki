"""Install the pinned C06 runtime archive into a new private evaluator directory."""

import argparse
from hashlib import sha256
from io import BytesIO
from pathlib import Path, PurePosixPath
import shutil
import tarfile

from benchmark.final_bundle import commitment, verify_bundle
from benchmark.final_catalog import ROOT

NAME = "C06-runtime-bundle"


def unpack(archive, destination):
    destination = destination.absolute()
    parent = destination.parent
    if (parent.resolve(strict=True) != parent or destination == ROOT or ROOT in destination.parents
            or destination in ROOT.parents or parent.stat().st_mode & 0o077):
        raise ValueError("use a private directory outside the platform checkout")
    expected = commitment()
    spec = expected["archives"][NAME + ".tar.gz"]
    with archive.open("rb") as stream:
        raw = stream.read(spec["size_bytes"] + 1)
    if len(raw) != spec["size_bytes"] or sha256(raw).hexdigest() != spec["sha256"]:
        raise ValueError("runtime archive commitment mismatch")
    destination.mkdir(mode=0o700)
    try:
        with tarfile.open(fileobj=BytesIO(raw), mode="r:gz") as archive_file:
            seen, total = set(), 0
            for member in archive_file:
                path = PurePosixPath(member.name)
                if (path.is_absolute() or not path.parts or path.parts[0] != NAME
                        or ".." in path.parts or path in seen or len(seen) >= 512
                        or not (member.isdir() or member.isreg())):
                    raise ValueError("invalid runtime archive member")
                seen.add(path)
                target = destination.joinpath(*path.parts[1:])
                if member.isdir():
                    target.mkdir(mode=0o700, parents=True, exist_ok=True)
                else:
                    total += member.size
                    if total > 128 * 1024 * 1024:
                        raise ValueError("runtime archive exceeds budget")
                    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                    with archive_file.extractfile(member) as source, target.open("xb") as output:
                        target.chmod(0o600)
                        shutil.copyfileobj(source, output)
        _, _, tree, _ = verify_bundle(destination)
        if tree["sha256"] != expected["tree_sha256"]:
            raise ValueError("expected the minimal runtime bundle")
    except BaseException:
        shutil.rmtree(destination)
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("destination", type=Path)
    unpack(**vars(parser.parse_args()))
    print("C06 runtime archive and tree commitment verified.")
