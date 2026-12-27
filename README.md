# FarisZR Flatpak repository

Signed native desktop apps at **https://flatpak.fariszr.com**. No Flathub publication.

```sh
flatpak install --user https://flatpak.fariszr.com/gseek.flatpakref
```

Or open [GSeek’s install file](https://flatpak.fariszr.com/gseek.flatpakref) in your software manager. Both x86-64 and ARM64 use the same install link. Updates use GNOME Software, KDE Discover, or `flatpak update`.

GSeek downloads its model and official inference runtimes separately. They are not stored on Pages. The shared GNOME runtime comes from Flathub.

## Selo

Install the [CLI and background service](https://github.com/FarisZR/selo#install-on-linux)
through Homebrew first. The GNOME Flatpak includes the app, Quick Settings
extension and Files menu. Turn on the extensions in Preferences.

```sh
flatpak install --user https://flatpak.fariszr.com/selo.flatpakref
```

## Publication

Each app builds and tests both architectures in its own release workflow. This repository checks for new published releases every 15 minutes, validates the repository inputs, signs OSTree commits and metadata, and uploads the static repository directly to Cloudflare Pages at `flatpak.fariszr.com`. The successfully published state is retained on the `pages` branch. `flathub.fariszr.com` is an alias.

The pipeline prunes unreachable objects while retaining up to three commit parents, creates no static deltas, and rejects deployments above **25 MiB per file** or **20,000 files**. A missing object returns HTTP 404, and mutable OSTree metadata is never cached as an immutable asset. Pages deployment is atomic.

GitHub releases provide a `.flatpakref` installer and a repository-input archive. Only this publication repository uses the private signing key; users install from the signed repository through the `.flatpakref`.

The public signing key is `fariszr.gpg`. Configure its matching ASCII-armored private key as the **`FLATPAK_GPG_PRIVATE_KEY`** Actions secret. Publication fails if the key does not match. Keep a secure backup: replacing the signing key requires deliberate trust rotation for installed clients. Also configure a `CLOUDFLARE_API_TOKEN` secret with Account → Cloudflare Pages → Edit for the account containing `fariszr-flatpak`. The Pages project uses direct upload and does not require a GitHub app installation.

Add apps to `APPS` in `scripts/publish.py` using a unique slug and app ID.
Each GitHub release must include `<slug>.flatpakref`, `<slug>-repository-inputs.tar`
and `SHA256SUMS`. The archive contains only `<slug>-x86_64.flatpak` and
`<slug>-aarch64.flatpak` on the stable branch. Other release assets are ignored.
Incomplete releases are skipped. Scheduled runs and merges retain unchanged
apps. Run the workflow manually to rebuild all available releases. New apps
appear on the site after both architectures have been signed.

To run the tests with a temporary signing key, install Flatpak, OSTree
and GnuPG. For a local publication, use the matching key and a fresh
`bundles` directory.

```sh
python3 -m unittest discover -s scripts -v
GITHUB_EVENT_NAME=workflow_dispatch GITHUB_OUTPUT=/dev/null python3 scripts/releases.py
python3 scripts/publish.py --site site --bundles bundles --key KEY_FINGERPRINT --versions bundles/versions.json
```

The `pages` branch contains only public repository assets. Private keys never enter Git, release assets, or the deployment.
