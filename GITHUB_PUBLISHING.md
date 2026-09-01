# Publishing Birdwatch on GitHub

## Recommended repository setup

Suggested repository name: `birdwatch`

Suggested description:

> Solar-powered ESP32-CAM bird monitoring with local AI species recognition, a web dashboard and Home Assistant integration.

Suggested topics:

`esp32`, `esp32-cam`, `birdwatching`, `home-assistant`, `docker`, `computer-vision`, `solar`, `ina219`, `yolo`, `3d-printing`

## First push using Git

Create an empty repository on GitHub first. Do not initialize it with another README, license or .gitignore because this release already contains those files.

Then, from the extracted `Birdwatch-1.0.0` directory:

```bash
git init
git add .
git commit -m "Birdwatch 1.0.0 - first public release"
git branch -M main
git remote add origin https://github.com/Danielson187/birdwatch.git
git push -u origin main
```

## Create the 1.0.0 release

After pushing `main`:

1. Open the repository on GitHub.
2. Open **Releases** and choose **Draft a new release**.
3. Create tag `v1.0.0` targeting `main`.
4. Release title: `Birdwatch 1.0.0 - First Public Release`.
5. Copy the text from `RELEASE_NOTES.md` into the release description.
6. Optionally attach the source ZIP as an additional convenience download.
7. Publish the release.

## Before making the repository public

- Change `FLASK_SECRET_KEY` in `docker-compose.yml` for a real deployment.
- Review the 3D enclosure placeholder and add the printable files when ready.
- Verify the wiring diagram against the final physical build.
- Verify that no real Wi-Fi passwords, API keys, database passwords or private hostnames/IP addresses were accidentally committed.
- Consider adding GitHub screenshots of the Birdwatch dashboard once the public UI is ready to show.

## Future releases

Use separate semantic versions for server, firmware and Home Assistant integration. The GitHub project release can follow the version of the overall release bundle. Document exactly which component versions are included in every release.

## Replacing the initial 1.0.0 repository contents

If an earlier 1.0.0 package was already pushed before the database packaging fixes, replace the repository working tree with the corrected 1.0.0 files, then commit and push normally:

```bash
git add -A
git commit -m "Fix Birdwatch 1.0.0 database deployment"
git push
```

The component versions remain `1.0.0`. If the `v1.0.0` GitHub Release already exists, keep the tag/release name and update its release notes if needed. GitHub's automatically generated source archives will reflect the commit that the tag points to; if you want the release archive to contain these corrected files, move/recreate the `v1.0.0` tag so it points at the corrected commit before the project has external users depending on that tag.
