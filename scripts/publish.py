#!/usr/bin/env python3
"""Import tested release bundles into the signed, bounded OSTree repository."""
import argparse
import base64
import configparser
import json
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile

APPS = {
    'gseek': {
        'id': 'com.fariszr.gseek', 'title': 'GSeek', 'repo': 'FarisZR/GSeek',
        'description': 'Find your files by what you remember, from GNOME Activities.',
    },
    'selo': {
        'id': 'io.github.fariszr.Selo', 'title': 'Selo', 'repo': 'FarisZR/selo',
        'description': 'Send files between your devices. Install the <a href="https://github.com/FarisZR/selo#install-on-linux">Selo background service</a> first.',
    },
}
URL = 'https://flatpak.fariszr.com'
ARCHES = ('x86_64', 'aarch64')
MAX_ASSET = 25 * 1024 * 1024
MAX_FILES = 20_000


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def validate_site(site):
    files = [p for p in Path(site).rglob('*') if p.is_file()]
    if any(p.is_symlink() for p in Path(site).rglob('*')):
        raise ValueError('Deployment must contain regular files, not symlinks')
    oversized = [str(p) for p in files if p.stat().st_size > MAX_ASSET]
    if oversized or len(files) > MAX_FILES:
        raise ValueError(f'Cloudflare Pages limits exceeded: {len(files)} files; oversized: {oversized}')
    return {'files': len(files), 'bytes': sum(p.stat().st_size for p in files),
            'largest_asset_bytes': max((p.stat().st_size for p in files), default=0)}


def import_app(repo, bundles, key, slug, encoded):
    app_id = APPS[slug]['id']
    archive = bundles / f'{slug}-repository-inputs.tar'
    unpack_bundles(archive, bundles, slug)
    installer = bundles / f'{slug}.flatpakref'
    reference = configparser.ConfigParser(interpolation=None)
    reference.read(installer)
    expected = {'Name': app_id, 'Branch': 'stable', 'Url': URL + '/repo', 'GPGKey': encoded}
    if any(reference.get('Flatpak Ref', field, fallback=None) != value for field, value in expected.items()):
        raise ValueError('Release installer does not match the signed repository identity and key')
    for arch in ARCHES:
        bundle = bundles / f'{slug}-{arch}.flatpak'
        # Importing through Flatpak validates bundle checksums and its app/ref.
        with tempfile.TemporaryDirectory(prefix='flatpak-import-') as temp:
            incoming = Path(temp) / 'repo'
            run('ostree', f'--repo={incoming}', 'init', '--mode=archive-z2')
            run('flatpak', 'build-import-bundle', str(incoming), str(bundle))
            ref = f'app/{app_id}/{arch}/stable'
            refs = subprocess.check_output(['ostree', f'--repo={incoming}', 'refs'], text=True).splitlines()
            if refs != [ref]:
                raise ValueError(f'Unexpected release refs: {refs}')
            run('ostree', f'--repo={repo}', 'pull-local', str(incoming), ref)
        run('flatpak', 'build-sign', f'--gpg-sign={key}', f'--arch={arch}', str(repo), app_id, 'stable')


def publish(site, bundles, key, versions):
    state = site / 'release.json'
    previous = json.loads(state.read_text()) if state.exists() else {}
    published = {slug: previous[slug] for slug in APPS if slug in previous}
    site.mkdir(parents=True, exist_ok=True)
    repo = site / 'repo'
    if not repo.exists():
        run('ostree', f'--repo={repo}', 'init', '--mode=archive-z2')
    # Git archives omit empty directories. OSTree expects its scaffold even
    # when these directories have never contained a ref or transaction.
    for directory in ('objects', 'tmp/cache', 'state', 'extensions',
                      'refs/heads', 'refs/remotes', 'refs/mirrors'):
        (repo / directory).mkdir(parents=True, exist_ok=True)
    public = subprocess.check_output(['gpg', '--export', key])
    if not public:
        raise ValueError('Signing key has no public key')
    (site / 'fariszr.gpg').write_bytes(public)
    encoded = base64.b64encode(public).decode('ascii')
    for slug, version in versions.items():
        import_app(repo, bundles / slug, key, slug, encoded)
        published[slug] = version
    run('flatpak', 'build-update-repo', '--title=FarisZR Apps',
        '--homepage=' + URL, '--default-branch=stable', '--prune', '--prune-depth=3',
        f'--gpg-sign={key}', str(repo))
    (site / 'fariszr.flatpakrepo').write_text(f'''[Flatpak Repo]
Title=FarisZR Apps
Url={URL}/repo
Homepage={URL}
Description=Native desktop applications by FarisZR
GPGKey={encoded}
''')
    listings = []
    for slug in published:
        app = APPS[slug]
        title = app['title']
        app_id = app['id']
        (site / f'{slug}.flatpakref').write_text(f'''[Flatpak Ref]
Name={app_id}
Branch=stable
Title={title}
Url={URL}/repo
SuggestRemoteName=fariszr
IsRuntime=false
RuntimeRepo=https://flathub.org/repo/flathub.flatpakrepo
GPGKey={encoded}
''')
        listings.append(f'''<h2>{title}</h2><p>{app["description"]}</p>
<p><a href="{slug}.flatpakref">Install {title}</a> · <a href="https://github.com/{app["repo"]}">About {title}</a></p>
<pre>flatpak install --user {URL}/{slug}.flatpakref</pre>''')
    (site / 'index.html').write_text('''<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>FarisZR Apps</title>
<style>body{font:18px system-ui;max-width:44rem;margin:12vh auto;padding:24px;line-height:1.6;color:#222;background:#fafafa}a{color:#1c71d8}pre{padding:16px;background:#eee;overflow:auto;border-radius:12px}h1{letter-spacing:-.04em}small{color:#555}</style>
<h1>FarisZR Apps</h1>
<p>Open an installer in GNOME Software or KDE Discover, or run the command below it.</p>
''' + '\n'.join(listings) + '''
<p>To add the repository, run</p><pre>flatpak remote-add --user --if-not-exists fariszr https://flatpak.fariszr.com/fariszr.flatpakrepo</pre>
<p>Signed packages for x86-64 and ARM64. Updates arrive through your software manager or <code>flatpak update</code>.</p>
<small>This is an independent repository. It is not affiliated with Flathub.</small></html>''')
    (site / '_headers').write_text('''/repo/objects/*
  Cache-Control: public, max-age=31536000, immutable
/repo/summary*
  Cache-Control: no-cache
/repo/config
  Cache-Control: no-cache
/*.flatpakref
  Content-Type: application/vnd.flatpak.ref
  Cache-Control: no-cache
/*.flatpakrepo
  Content-Type: application/vnd.flatpak.repo
  Cache-Control: no-cache
''')
    # Cloudflare Pages must not turn missing OSTree objects into HTML via SPA fallback.
    (site / '404.html').write_text('<!doctype html><title>Not found</title><h1>Not found</h1>')
    stats = validate_site(site)
    (site / 'release.json').write_text(json.dumps({**published, 'architectures': list(ARCHES), **stats}, indent=2) + '\n')
    print(json.dumps(validate_site(site), indent=2))


def unpack_bundles(archive, destination, slug):
    """Read only the two expected regular files, without extracting paths."""
    expected = {f'{slug}-{arch}.flatpak' for arch in ARCHES}
    with tarfile.open(archive, 'r:') as inputs:
        members = inputs.getmembers()
        if len(members) != 2 or {member.name for member in members} != expected or not all(member.isfile() for member in members):
            raise ValueError('Repository inputs must contain exactly the two architecture bundles')
        for member in members:
            target = destination / member.name
            if target.is_symlink():
                raise ValueError('Repository input destination must not be a symlink')
            with inputs.extractfile(member) as source, target.open('wb') as output:
                shutil.copyfileobj(source, output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--site', type=Path, required=True)
    parser.add_argument('--bundles', type=Path, required=True)
    parser.add_argument('--key', required=True)
    parser.add_argument('--versions', type=Path, required=True)
    args = parser.parse_args()
    publish(args.site, args.bundles, args.key, json.loads(args.versions.read_text()))
