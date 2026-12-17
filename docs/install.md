# Install

Choose one way below. Each one gives you the `dome-copilot` command, and `dome-copilot serve` opens the app in your browser at an address on `127.0.0.1`.

Every release on GitHub has a `SHA256SUMS` file, so check a download against it before you run it. The one-line installers do this for you.

The repository is private for now, so these downloads work only for people with access to it. They work for everyone once the repository is made public. The download page at https://copilot.elixir-ireland.ie/download has the Windows and Linux files for everyone.

## Files in a release

| File | For |
|---|---|
| `dome-copilot-<version>-windows-x64.zip` | Windows, 64-bit |
| `dome-copilot-local_<version>_amd64.deb` | Debian, Ubuntu and other Linux with apt, on x86-64 |
| `dome-copilot-<version>-linux-x64.tar.gz` | Other Linux on x86-64 |
| `dome-copilot-<version>-macos-arm64.tar.gz` | macOS on Apple silicon, experimental and not in every release |
| `dome_copilot_local-<version>-py3-none-any.whl` | Python 3.11 or newer, on any system |
| `dome-agent-skill-<version>.zip` | The agent skill, to upload to claude.ai |
| `SHA256SUMS` | Checksums of all the files above |

## One-line installers

Linux and macOS, which installs the `.deb` with apt where it can and asks for your password:

```sh
curl -fsSL https://raw.githubusercontent.com/gavinf97/dome-copilot-local/main/packaging/install.sh | sh
```

Add `-s -- --version 0.1.0` after `sh` for a given version.

Windows, in PowerShell, which needs no administrator rights:

```powershell
irm https://raw.githubusercontent.com/gavinf97/dome-copilot-local/main/packaging/install.ps1 | iex
```

For a given version, run `& ([scriptblock]::Create((irm <the address above>))) -Version 0.1.0`.

## Docker

From a copy of the repository:

```sh
cp packaging/.env.example packaging/.env    # then add your keys
docker compose -f packaging/docker-compose.yml up -d
docker compose -f packaging/docker-compose.yml logs
```

Open the address that the log shows. The page is published on `127.0.0.1:8765` only, so other computers cannot reach it. Keep the same port number on both sides of `8765:8765`, because the app accepts a request only when the port in the browser is its own. Add `--build` to `up` to build the image from your copy instead of using the one on GitHub.

`packaging/.env.example` lists the names the app reads: `DOME_COPILOT_KEY_<ID>` for the key of each provider, `DOME_COPILOT_REGISTRY_URL` and `DOME_COPILOT_REGISTRY_TOKEN` for the Registry.

The image is at `ghcr.io/gavinf97/dome-copilot-local`. While the repository is private, run `docker login ghcr.io` with a GitHub token that can read packages before you pull it.

### Ollama with Docker

Inside the container, choose Ollama and use `http://host.docker.internal:11434` as its address on your computer.

On Windows and macOS with Docker Desktop this works as it is. On Linux, Ollama listens only on `127.0.0.1` by default, which the container cannot reach. Either install the app with the `.deb` or pipx instead, or start Ollama with `OLLAMA_HOST=0.0.0.0`, which opens it to your network, so check your firewall first.

## Python with pipx or pip

Download the wheel from the release, then:

```sh
pipx install './dome_copilot_local-<version>-py3-none-any.whl[mcp,keyring]'
```

The `mcp` extra adds `dome-copilot mcp`, which offers the Copilot tools to an AI assistant (see `docs/mcp.md`), and `keyring` keeps keys in the keyring of your system. Leave either out if you do not need it. Once the package is on PyPI, the same is `pipx install 'dome-copilot-local[mcp,keyring]'`.

Without pipx, use a virtual environment:

```sh
python3 -m venv ~/.venvs/dome-copilot
~/.venvs/dome-copilot/bin/pip install './dome_copilot_local-<version>-py3-none-any.whl[mcp,keyring]'
```

Without the `keyring` extra, keys typed into the page last until the app stops. With it they stay in the keyring of your system, such as the macOS Keychain or the Windows Credential Locker. The Windows, Linux and macOS builds and the Docker image have both extras already.

Once the repository is public, pipx can install straight from the release address. While it is private, `gh release download v<version> --repo gavinf97/dome-copilot-local --pattern '*.whl'` fetches the wheel for people with access.

## Windows

Download `dome-copilot-<version>-windows-x64.zip` and check it in PowerShell:

```powershell
Get-FileHash .\dome-copilot-<version>-windows-x64.zip -Algorithm SHA256
```

The hash must match the line for that file in `SHA256SUMS`.

The program is not signed, so the first time you start it Windows may show a blue box that says "Windows protected your PC" and "Microsoft Defender SmartScreen prevented an unrecognized app from starting", with "Unknown publisher". When the hash matches, select **More info**, then **Run anyway**. Windows remembers the choice for that file.

Unpack it, which gives a `dome-copilot` folder, and keep the folder whole, because the program needs the files beside it. Open `dome-copilot.exe` in that folder, and the app opens in your browser. Closing its window stops it. In a terminal the command is `.\dome-copilot\dome-copilot.exe serve`. The one-line installer unpacks it for you and puts it on your PATH as `dome-copilot`.

## Debian and Ubuntu

Download the `.deb` and install it with apt, which also checks what it needs:

```sh
sudo apt install ./dome-copilot-local_<version>_amd64.deb
```

The `./` matters, because without it apt looks for a package by that name. The package is built on Ubuntu 22.04, so it installs on Ubuntu 22.04, Debian 12 and newer. The app goes to `/opt/dome-copilot-local`, with the `dome-copilot` command and an entry in the applications menu. Remove it with `sudo apt remove dome-copilot-local`.

Installing by name with `sudo apt-get install dome-copilot-local` needs an apt repository, which is not set up yet. Until it is, apt does not update the app, so install each new `.deb` the same way.

## macOS

The macOS build is experimental. Unpack `dome-copilot-<version>-macos-arm64.tar.gz` and run `dome-copilot/dome-copilot serve`, or use the one-line installer. The program is not signed, so macOS may refuse to open a copy downloaded with a browser, and pipx with the wheel is the more reliable way for now.
