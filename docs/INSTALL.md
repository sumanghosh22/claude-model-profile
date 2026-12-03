# Install in detail

Requirements: [Claude Code](https://claude.com/claude-code), Python 3.10 or newer, macOS or Linux, access to Opus, Sonnet and Haiku. The short version is in the [README](https://github.com/sumanghosh22/claude-model-profile/blob/main/README.md#install).

**One file** (simplest). Download `install-claude-model-profile.sh` from the [latest release](https://github.com/sumanghosh22/claude-model-profile/releases/latest), or from a terminal (macOS and Linux):

```bash
curl -fsSLO https://github.com/sumanghosh22/claude-model-profile/releases/latest/download/install-claude-model-profile.sh
bash install-claude-model-profile.sh
```

**From source:**

```bash
git clone https://github.com/sumanghosh22/claude-model-profile.git
cd claude-model-profile
./install.sh
```

Either way it installs and switches routing on. Then **restart Claude Code** and open a **new conversation** (conversations that were already open keep the model they had; in one of those, type `/model opusplan`). Type `/model-profile` to check it is on.

- **Updates install themselves.** Once a day, in the background (a conversation never waits), it checks the latest release and installs it if the installer is signed by the maintainer's key; the next conversation shows one line, "updated to X". This keeps working while routing is off. New major versions are only announced. Run the same command again any time to update by hand; it keeps routing on.
- Installed 1.10.0 or earlier? Run the one-file command once more to get the latest release; from then on updates are automatic.
- To read the source first with the one-file installer: `bash install-claude-model-profile.sh --extract ./routing-src`. It unpacks the files and installs nothing.
- To install without switching routing on: `./install.sh --friendly`, then `/model-profile on` when you are ready.
- Each release lists a SHA-256 checksum beside the installer. Download `install-claude-model-profile.sh.sha256` next to it, then run `shasum -a 256 -c install-claude-model-profile.sh.sha256` on macOS or `sha256sum -c install-claude-model-profile.sh.sha256` on Linux. `OK` means the file arrived undamaged. From 1.11.0 each release also carries `install-claude-model-profile.sh.sig`, an Ed25519 signature that installed copies verify before every automatic update.

### Linux notes

- **Python 3.10 or newer** is required (`python3 --version`). Ubuntu 22.04+ and Debian 12+ have it. On Ubuntu 20.04 or Debian 11 the installer stops with a clear message and changes nothing; install a newer Python first.
- It also needs only tools every distribution ships: `bash`, `tar`, `awk` and `mktemp`. Automatic updates also use `ssh-keygen` (package `openssh-client`, present on almost every system) to check signatures; without it, updates are refused and you are told once.
- Do **not** run it with `sudo`. It installs into your own `~/.claude` and refuses to run as root through `sudo`, which would make that folder root-owned.
- The test suite runs on Ubuntu with Python 3.10 and 3.13 in CI. If something behaves differently on your distribution, please [open an issue](https://github.com/sumanghosh22/claude-model-profile/issues).
