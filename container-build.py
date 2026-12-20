#!/usr/bin/env python3
"""Run the build in locked Ubuntu userspace, mounting only sanitized state."""
import argparse
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess

ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--engine', choices=['docker', 'podman'], default=os.environ.get('CONTAINER_ENGINE', 'docker'))
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('args', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if not args.dry_run and platform.machine() != 'x86_64':
        raise ValueError('Use a native x86_64 Linux host; emulated/ARM builds are not covered')
    if os.getuid() == 0:
        raise ValueError('Run as your regular user with access to Docker or rootless Podman')
    spec = importlib.util.spec_from_file_location('repo', ROOT / 'repository.py')
    repo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(repo)
    files = repo.public_files(ROOT)
    repo.audit(files)
    lock = json.loads((ROOT / 'containers/builder.lock.json').read_text())
    for name, digest in lock['public_bootstrap_ca_sha256'].items():
        if hashlib.sha256((ROOT / 'containers' / name).read_bytes()).hexdigest() != digest:
            raise ValueError('Bootstrap public CA hash mismatch')
    # Explicit registry prevents Podman's short-name aliases/search registries
    # from redirecting a freshly built local image to an unrelated registry.
    image = 'localhost/jetson-firmware-builder:' + hashlib.sha256(json.dumps(lock, sort_keys=True).encode() +
            (ROOT / 'containers/Dockerfile').read_bytes() + str(os.getuid()).encode() + str(os.getgid()).encode()).hexdigest()[:16]
    build = [args.engine, 'build', '--platform', lock['platform'], '--build-arg', 'BASE_IMAGE=' + lock['image'],
             '--build-arg', 'SNAPSHOT=' + lock['ubuntu_snapshot'], '--build-arg', 'BUILDER_UID=' + str(os.getuid()),
             '--build-arg', 'BUILDER_GID=' + str(os.getgid()), '-t', image, '-f', str(ROOT / 'containers/Dockerfile'), str(ROOT / 'containers')]
    state = ROOT / '.container-workspace'
    command = [args.engine, 'run', '--rm', '--pull=never', '--platform', lock['platform']]
    if args.engine == 'podman':
        command += ['--userns=keep-id']
    command += ['--volume', str(state) + ':/workspace:Z', image] + (args.args or ['build'])
    if args.dry_run:
        print(json.dumps(dict(build=build, run=command), indent=2))
        return
    if args.engine == 'docker':
        security = subprocess.check_output(['docker', 'info', '--format', '{{json .SecurityOptions}}'], text=True)
        if 'rootless' in security:
            raise ValueError('Use rootless Podman --engine podman or a rootful Docker daemon for writable UID mapping')
    state.mkdir(exist_ok=True)
    with (state / '.runner.lock').open('a') as runner_lock:
        fcntl.flock(runner_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        # Do not mount the checkout/home: it may contain old credentials/private keys.
        previous_path = state / '.source-inventory.json'
        previous = json.loads(previous_path.read_text()) if previous_path.exists() else {}
        # A source split must also remove retired scripts from cached workspaces.
        active = {str(p.relative_to(ROOT)) for p in files}
        for rel in previous.keys() - active:
            path = Path(rel)
            if path.is_absolute() or '..' in path.parts:
                raise ValueError('Unsafe previous source path: ' + rel)
            target = state / path
            if target.exists() or target.is_symlink():
                if target.is_symlink() or hashlib.sha256(target.read_bytes()).hexdigest() != previous[rel]:
                    raise ValueError('Retired container source was edited; preserve/review it before resync: ' + rel)
                target.unlink()
        current = {}
        for p in files:
            rel = str(p.relative_to(ROOT))
            target = state / rel
            if target.exists() and rel in previous and hashlib.sha256(target.read_bytes()).hexdigest() != previous[rel] and target.read_bytes() != p.read_bytes():
                raise ValueError('Container source changed: review/copy it back before resync: ' + rel)
            current[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(p, target)
        previous_path.write_text(json.dumps(current, indent=2))
        provenance = state / 'build-artifacts'
        provenance.mkdir(exist_ok=True)
        commit = subprocess.run(['git', '-C', str(ROOT), 'rev-parse', 'HEAD'], text=True, capture_output=True)
        (provenance / 'source-identity.json').write_text(json.dumps(dict(
            git_commit=commit.stdout.strip() if commit.returncode == 0 else None,
            public_source_sha256=current, builder_image=image, builder_lock=lock), indent=2) + '\n')
        subprocess.run(build, check=True)
        image_id = subprocess.check_output([args.engine, 'image', 'inspect', image, '--format', '{{.Id}}'], text=True).strip()
        identity_file = provenance / 'source-identity.json'
        identity = json.loads(identity_file.read_text())
        identity['built_image_id'] = image_id
        identity_file.write_text(json.dumps(identity, indent=2) + '\n')
        # Run exactly the inspected build output, not even a mutable local tag.
        command[command.index(image)] = image_id
        result = subprocess.run(command)
        print('Artifacts/reports: ' + str(state))
        raise SystemExit(result.returncode)

if __name__ == '__main__':
    main()
