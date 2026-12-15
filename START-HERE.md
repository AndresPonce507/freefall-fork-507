# Start here

Freefall lets you talk to your Mac, and it clicks and types for you.

## What you need

- A Mac with macOS 14 or newer.
- A paid Claude plan (Pro or Max), your own.
- About 15 minutes the first time.

## Set it up

Open the **Terminal** app. Copy one box at a time, paste it, and press Return.

**1. Apple's free tools.** A window pops up: click Install and wait for it to finish. If it says they are already installed, go on.

```bash
xcode-select --install
```

**2. Claude Code.** This is what connects Freefall to your Claude plan. Run `claude` once after it and sign in with your own account.

```bash
curl -fsSL https://claude.ai/install.sh | bash
```

**3. Python helper.** Close Terminal and open it again when this one is done.

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

**4. Freefall itself.** This takes a few minutes.

If someone sent you the zip: double-click it, type `cd ` (with a space) in Terminal, drag the unzipped folder into the window, press Return, then paste:

```bash
make app
```

If you are downloading it from GitHub instead, paste this:

```bash
git clone https://github.com/AndresPonce507/freefall-fork-507 && cd freefall-fork-507 && make app
```

**5. Open it.** It asks for a few permissions. Say yes to each and follow the screens.

```bash
open app/build/Freefall.app
```

## Use it

- Press **⌘R** and talk. Press it again to close the microphone.
- Try: "open Safari", "scroll down", "go to YouTube and look up a cooking video".
- To stop it, say **"stop"** or press **Esc twice**.

## Please know

- It is early software. It makes mistakes, so watch what it does.
- It sends pictures of your screen to Anthropic, the company behind Claude, while it runs.
- Do not use it on bank, payment or booking pages, and never tell it a password or card number.
- It uses up your own Claude plan's limits.

If something is wrong, run `make doctor` in the same folder. It says what is missing in plain words.
