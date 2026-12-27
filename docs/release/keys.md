# Release keys

How the keys behind a release are made, kept, changed and replaced. The reasons are
in [ADR 0014](../adr/0014-two-signing-keys-and-a-feed-worked-out-from-releases.md).

**No private key goes in this repository, in a chat, or on a computer that is not
yours.** The app holds only the public halves.

| Key | What it signs | Private half | Public half |
| --- | --- | --- | --- |
| Update key | The installer, for Scout's own updater | `release` environment on GitHub | `desktop/src-tauri/keys/update.pub` |
| Config key | `config/remote.json` | `remote-config` environment on GitHub | `desktop/src-tauri/keys/config.pub` |
| Windows certificate | The installer, for Windows | SignPath keeps it. GitHub holds a token that can ask | None: Windows checks it |

While a public half is empty, the app looks for nothing of that kind, and a version
tag stops the release workflow with an error.

## Setting up, once

### 1. Make the two keys

From the repository root, on your own computer. Each command asks for a password:
use a different long one for each, and keep both in a password manager.

```powershell
pnpm --dir desktop exec tauri signer generate -w "$HOME\scout-keys\update.key"
```

```powershell
pnpm --dir desktop exec tauri signer generate -w "$HOME\scout-keys\config.key"
```

Put a copy of the `scout-keys` folder on a USB stick that you keep somewhere safe.
**If the update key is lost, nobody's Scout can update itself again**, and everyone
has to install by hand.

### 2. Create the environments

On GitHub, under **Settings → Environments**:

| Environment | Required reviewers | Deployment branches and tags |
| --- | --- | --- |
| `release` | You | Tags `v*` |
| `beta` | You | Tags `v*` |
| `stable` | You | Branch `main` |
| `remote-config` | You | Branch `main` |
| `github-pages` | None | Branch `main` and tags `v*` |

The workflows stop if `beta`, `stable` or `remote-config` has no reviewer. Leave
"Prevent self-review" off while one person does the releases. `github-pages` is made
by GitHub when you choose **Settings → Pages → Source: GitHub Actions**; add the tag
rule to it, or a release cannot reach the beta channel.

### 3. Store the private halves

```powershell
Get-Content -Raw "$HOME\scout-keys\update.key" | gh secret set TAURI_SIGNING_PRIVATE_KEY --env release
```

```powershell
gh secret set TAURI_SIGNING_PRIVATE_KEY_PASSWORD --env release
```

```powershell
Get-Content -Raw "$HOME\scout-keys\config.key" | gh secret set CONFIG_SIGNING_PRIVATE_KEY --env remote-config
```

```powershell
gh secret set CONFIG_SIGNING_PRIVATE_KEY_PASSWORD --env remote-config
```

The two password commands ask for the password and do not show it.

### 4. Commit the public halves

```powershell
Copy-Item "$HOME\scout-keys\update.key.pub" desktop\src-tauri\keys\update.pub
```

```powershell
Copy-Item "$HOME\scout-keys\config.key.pub" desktop\src-tauri\keys\config.pub
```

Commit those two files and nothing else from that folder.

### 5. The Windows certificate

Until this is done a beta can be released, with a warning from Windows, and nothing
can be made stable. SignPath Foundation signs open-source projects without charge.
Its [terms](https://signpath.org/terms) ask for a project that has been released
already, multi-factor sign-in for everybody on the team, and a page that says who may
approve a signature. Windows will show SignPath Foundation as the publisher.

Once the project is accepted, set these in GitHub:

| Name | Kind | Where |
| --- | --- | --- |
| `SIGNPATH_API_TOKEN` | Secret | `release` environment |
| `SIGNPATH_ORGANIZATION_ID` | Variable | Repository |
| `SIGNPATH_PROJECT`, `SIGNPATH_POLICY` | Variable | Repository |

## Releasing

1. Describe the version in `CHANGELOG.md`, and set the same number in
   `core/pyproject.toml`, `desktop/package.json` and
   `desktop/src-tauri/tauri.conf.json`.
2. Tag the merge commit on `main` and push the tag. The workflow builds and signs, and
   leaves a draft.
3. Install the draft on a clean Windows account and walk `07-quality.md` §12.
4. Approve the `beta` environment in the workflow run. Beta users are offered it
   within six hours.
5. After seven days without trouble, run the `promote` workflow with the version.

**To withdraw a release**, turn it back into a draft and run the `pages` workflow.
Both channels then offer the version before it. Scout never installs a lower version,
so people who already have the bad one need the fix, under a higher number.

**To switch off a broken plugin or feature**, change `config/remote.json` in a pull
request, raise its `serial`, merge it, and run the `remote config` workflow.

## Changing a key

Do this once a year, and when somebody who had access leaves.

**Update key.** An installed Scout trusts only the key it was built with, so the new
one has to arrive in a release signed with the old one:

1. Make the new key, and commit its public half.
2. Release that version **with the old private key still in GitHub**.
3. When most people have it, replace the two secrets with the new key's. Every
   release after that is signed with the new key.

Somebody who skipped the release in step 2 cannot update by themselves after step 3.
They install the next version by hand, and keep all their data. Say so in the notes of
that release.

**Config key.** The same three steps. After step 3 an older Scout keeps the last file
it accepted, so make sure that file blocks nothing you want back. Run the
`remote config` workflow with a higher `serial` after changing the secrets.

**SignPath token.** Make a new one there, replace the secret, and delete the old one.

## If a key leaks

1. **Take away what it can reach.** Delete the secret on GitHub, and turn on
   **Settings → Actions → Disable** while you look. A leaked update key is dangerous
   only together with the website or the releases page, so check who can write to the
   repository, and the last runs of `pages`.
2. **Update key:** release a version with a new public key at once, signed with the
   old key, since that is what installed copies trust. Then change the secrets, and
   publish an advisory that tells people to install that version from the releases
   page.
3. **Config key:** the worst it can do is switch off plugins and the features in the
   file, or say that a version is too old. Release a version with a new public key.
4. **SignPath token:** delete it there, and tell SignPath which signatures were not
   yours, so that they can be revoked.
5. Write down what happened in a security advisory on GitHub.
