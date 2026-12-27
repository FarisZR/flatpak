import tempfile
import unittest
from pathlib import Path
from publish import validate_site, MAX_ASSET, MAX_FILES

class RepositoryInputs(unittest.TestCase):
    def test_archive_rejects_links_and_unexpected_members(self):
        import io
        import tarfile
        from publish import unpack_bundles
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for linked in [False, True]:
                archive = root / 'inputs.tar'
                with tarfile.open(archive, 'w') as inputs:
                    for name in ['gseek-x86_64.flatpak', 'gseek-aarch64.flatpak', *([] if linked else ['../unexpected'])]:
                        member = tarfile.TarInfo(name)
                        if linked:
                            member.type = tarfile.SYMTYPE
                            member.linkname = '../outside'
                            inputs.addfile(member)
                        else:
                            member.size = 1
                            inputs.addfile(member, io.BytesIO(b'x'))
                with self.assertRaisesRegex(ValueError, 'exactly'):
                    unpack_bundles(archive, root, 'gseek')

class PagesLimits(unittest.TestCase):
    def test_checks_deployed_bytes_not_compressed_bundle_size(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'summary').write_bytes(b'metadata')
            self.assertEqual(validate_site(root)['files'], 1)
            with (root / 'object').open('wb') as stream:
                stream.truncate(MAX_ASSET + 1)
            with self.assertRaisesRegex(ValueError, 'limits exceeded'):
                validate_site(root)

    def test_exact_limit_is_accepted_and_symlinks_are_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with (root / 'object').open('wb') as stream:
                stream.truncate(MAX_ASSET)
            self.assertEqual(validate_site(root)['largest_asset_bytes'], MAX_ASSET)
            (root / 'link').symlink_to(root / 'object')
            with self.assertRaisesRegex(ValueError, 'symlinks'):
                validate_site(root)

class SignedRepository(unittest.TestCase):
    @unittest.skipUnless(__import__('shutil').which('flatpak'), 'Needs Flatpak and OSTree')
    def test_both_architectures_are_imported_signed_and_trusted_by_flatpak(self):
        import os
        import subprocess
        from unittest.mock import patch
        from publish import publish, APPS, ARCHES
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            keyring = root / 'gnupg'
            keyring.mkdir(mode=0o700)
            env = {**os.environ, 'GNUPGHOME': str(keyring), 'FLATPAK_USER_DIR': str(root / 'user')}
            def command(*args):
                result = subprocess.run(args, env=env, capture_output=True, text=True)
                if result.returncode: raise RuntimeError(f'{args[0]} failed: {result.stderr}')
                return result.stdout
            command('gpg', '--batch', '--pinentry-mode', 'loopback', '--passphrase', '', '--quick-generate-key', 'Repository CI <ci@example.invalid>', 'ed25519', 'sign', '0')
            key = next(line.split(':')[9] for line in command('gpg', '--with-colons', '--list-secret-keys').splitlines() if line.startswith('fpr:'))
            # Exercise the same importer used by Actions, including a clipboard-lost
            # blank line and CRLF endings, before signing with the imported key.
            armor = command('gpg', '--armor', '--export-secret-keys', key)
            imported_keyring = root / 'imported-gnupg'
            imported_keyring.mkdir(mode=0o700)
            env['GNUPGHOME'] = str(imported_keyring)
            imported = subprocess.run([__import__('sys').executable, str(Path(__file__).with_name('import-key.py'))],
                input=armor.replace('BLOCK-----\n\n', 'BLOCK-----\n').replace('\n', '\r\n'),
                env=env, capture_output=True, text=True)
            self.assertEqual(imported.returncode, 0, imported.stderr)
            bundles = root / 'bundles'
            import base64
            public = subprocess.check_output(['gpg', '--export', key], env=env)
            encoded = base64.b64encode(public).decode()
            for slug, app in APPS.items():
                app_id = app['id']
                dest = bundles / slug
                dest.mkdir(parents=True)
                (dest / f'{slug}.flatpakref').write_text(
                    f'[Flatpak Ref]\nName={app_id}\nBranch=stable\n'
                    f'Url=https://flatpak.fariszr.com/repo\nGPGKey={encoded}\n')
                for arch in ARCHES:
                    build = dest / arch
                    (build / 'files/bin').mkdir(parents=True)
                    (build / 'export').mkdir()
                    (build / 'metadata').write_text(f'[Application]\nname={app_id}\nruntime=org.gnome.Platform/{arch}/51\nsdk=org.gnome.Sdk/{arch}/51\ncommand={slug}\n')
                    program = build / f'files/bin/{slug}'
                    program.write_text('#!/bin/sh\nprintf "Repository CI fixture\\n"\n')
                    program.chmod(0o755)
                    incoming = dest / f'incoming-{arch}'
                    command('flatpak', 'build-export', f'--arch={arch}', str(incoming), str(build), 'stable')
                    command('flatpak', 'build-bundle', f'--arch={arch}', str(incoming), str(dest / f'{slug}-{arch}.flatpak'), app_id, 'stable')
                import tarfile
                with tarfile.open(dest / f'{slug}-repository-inputs.tar', 'w') as archive:
                    for bundle in sorted(dest.glob('*.flatpak')):
                        archive.add(bundle, arcname=bundle.name)
                        bundle.unlink()
            with patch.dict(os.environ, env):
                publish(root / 'site', bundles, key, {'gseek': 'v0.0.0-test'})
                self.assertNotIn('selo.flatpakref', (root / 'site/index.html').read_text())
                # A subsequent release starts from the exact git archive used
                # by Actions, which has dropped OSTree's empty directories.
                site = root / 'site'
                command('git', '-C', str(site), 'init', '-b', 'pages')
                command('git', '-C', str(site), 'add', '.')
                command('git', '-C', str(site), '-c', 'user.name=Repository CI',
                        '-c', 'user.email=ci@example.invalid', 'commit', '-m', 'Published repository')
                snapshot = subprocess.check_output(['git', '-C', str(site), 'archive', 'HEAD'], env=env)
                import io
                restored = root / 'restored'
                restored.mkdir()
                with tarfile.open(fileobj=io.BytesIO(snapshot)) as archive:
                    archive.extractall(restored, filter='data')
                self.assertFalse((restored / 'repo/refs/remotes').exists())
                installer = bundles / 'selo/selo.flatpakref'
                valid = installer.read_text()
                installer.write_text(valid.replace(APPS['selo']['id'], APPS['gseek']['id']))
                with self.assertRaisesRegex(ValueError, 'identity'):
                    publish(restored, bundles, key, {'selo': 'v0.0.1-test'})
                installer.write_text(valid)
                publish(restored, bundles, key, {'selo': 'v0.0.1-test'})
                import json
                versions = json.loads((restored / 'release.json').read_text())
                self.assertEqual(versions['gseek'], 'v0.0.0-test')
                self.assertEqual(versions['selo'], 'v0.0.1-test')
                __import__('shutil').rmtree(site)
                restored.rename(site)
            site = root / 'site'
            command('flatpak', 'remote-add', '--user', '--gpg-import=' + str(site / 'fariszr.gpg'), 'signed-ci', str(site / 'repo'))
            for slug, app in APPS.items():
                app_id = app['id']
                self.assertIn(f'{slug}.flatpakref', (site / 'index.html').read_text())
                for arch in ARCHES:
                    commit = command('flatpak', 'remote-info', '--user', f'--arch={arch}', '--show-commit', 'signed-ci', app_id).strip()
                    self.assertEqual(len(commit), 64)
                installer = root / f'{slug}.flatpakref'
                installer.write_text((site / f'{slug}.flatpakref').read_text().replace(
                    'Url=https://flatpak.fariszr.com/repo', 'Url=' + (site / 'repo').as_uri()))
                command('flatpak', 'install', '--user', '--noninteractive', '--no-deps', '--no-related', '-y', str(installer))
                origin = command('flatpak', 'info', '--user', '--show-origin', app_id).strip()
                self.assertEqual(command('flatpak', 'info', '--user', '--show-commit', app_id).strip(),
                    command('flatpak', 'remote-info', '--user', '--show-commit', origin, app_id).strip())
            self.assertEqual(validate_site(site)['files'] > 0, True)
            self.assertIn('GPGKey=', (site / 'gseek.flatpakref').read_text())
            self.assertFalse((site / 'repo/deltas').exists() and any((site / 'repo/deltas').iterdir()))


class Releases(unittest.TestCase):
    def test_mixed_release_requires_checksums_for_each_flatpak_asset(self):
        import hashlib
        from releases import verify
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            files = ['selo.flatpakref', 'selo-repository-inputs.tar']
            lines = ['0' * 64 + '  selo-android.apk']
            for name in files:
                (root / name).write_text(name)
                lines.append(hashlib.sha256(name.encode()).hexdigest() + '  ' + name)
            (root / 'SHA256SUMS').write_text('\n'.join(lines))
            verify(root, files)
            (root / files[1]).write_text('corrupt')
            with self.assertRaisesRegex(ValueError, 'checksum'):
                verify(root, files)

    def test_scheduled_update_skips_incomplete_and_unchanged_releases(self):
        from unittest.mock import patch
        from releases import download
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'release.json').write_text('{"gseek":"v1"}')
            with patch('subprocess.check_output', side_effect=[
                    '{"tagName":"v1","assets":[{"name":"gseek.flatpakref"},{"name":"gseek-repository-inputs.tar"},{"name":"SHA256SUMS"}]}',
                    '{"tagName":"v2","assets":[{"name":"SHA256SUMS"}]}']):
                self.assertEqual(download(root, root / 'bundles', False), {})


if __name__ == '__main__':
    unittest.main()
