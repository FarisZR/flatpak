"""Download just the tested inputs for changed apps, before loading the signing key."""
import hashlib
import json
import os
from pathlib import Path
import subprocess

from publish import APPS


def verify(directory, files):
    # Releases may include checksums for other platforms. Never open paths
    # supplied by the checksum file, and require a match for both inputs.
    sums = (directory / 'SHA256SUMS').read_text().splitlines()
    for name in files:
        with (directory / name).open('rb') as stream:
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        if f'{digest}  {name}' not in sums:
            raise ValueError(f'Missing or incorrect checksum for {name}')


def download(site, bundles, force):
    state = site / 'release.json'
    current = json.loads(state.read_text()) if state.exists() else {}
    changed = {}
    for slug, app in APPS.items():
        repo = app['repo']
        latest = json.loads(subprocess.check_output([
            'gh', 'release', 'view', '--repo', repo, '--json', 'tagName,assets']))
        tag = latest['tagName']
        files = [f'{slug}-repository-inputs.tar', f'{slug}.flatpakref']
        names = {asset['name'] for asset in latest['assets']}
        if not {*files, 'SHA256SUMS'} <= names:
            print(f'{repo} has no complete Flatpak release yet.')
            continue
        if not force and current.get(slug) == tag:
            continue
        directory = bundles / slug
        directory.mkdir(parents=True, exist_ok=True)
        subprocess.run(['gh', 'release', 'download', '--repo', repo, '--dir', str(directory),
                        '--pattern', files[0], '--pattern', files[1],
                        '--pattern', 'SHA256SUMS', '--', tag], check=True)
        verify(directory, files)
        changed[slug] = tag
    return changed


if __name__ == '__main__':
    bundles = Path('bundles')
    changed = download(Path('site'), bundles, os.environ['GITHUB_EVENT_NAME'] == 'workflow_dispatch')
    if changed:
        (bundles / 'versions.json').write_text(json.dumps(changed))
    with open(os.environ['GITHUB_OUTPUT'], 'a') as output:
        print('needed=' + ('true' if changed else 'false'), file=output)
