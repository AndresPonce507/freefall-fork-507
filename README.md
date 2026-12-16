<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/freefall-logo-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/freefall-logo-light.png">
    <img src="assets/freefall-logo-light.png" alt="Freefall" width="320">
  </picture>
</h1>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="License: MIT"></a>
  <img src="https://img.shields.io/badge/macOS-14%2B-black?logo=apple" alt="macOS 14 or later">
</p>

<p align="center"><b>Freefall Fork 507: talk to your Mac and it clicks, using your own Claude plan.</b></p>

> An unofficial fork of [walidboulanouar/freefall](https://github.com/walidboulanouar/freefall) (MIT), the open-source alternative to OpenAI Skydive. The idea and the original app are theirs. This fork is not made or endorsed by Anthropic, OpenAI or the original authors.

<p align="center">
  <img src="assets/freefall-hook-talk-small.gif" alt="Freefall in motion: you say what you want, and the Freefall companion flies to the right spot on screen and does it." width="420">
</p>

Freefall is a voice and screen agent for macOS that thinks with your Claude plan. It streams your screen to Claude and hears you through your Mac's own dictation, starts acting while you are still talking, and answers quick questions on your Mac so the big model only plans.

**New to this? Read [START-HERE.md](START-HERE.md).** It is written for people who do not code. Setting it up with an AI agent? Point it at [AGENTS.md](AGENTS.md).

## What this fork changes

- **Runs on your Claude plan.** It thinks through the Claude Code you already signed in with. There is no API key to paste.
- **Your voice stays on your Mac.** Dictation runs on the Mac, and the microphone closes after five quiet minutes.
- **Web pages.** It reads a page's buttons again when the first look finds none, and ordinary link clicks run with no question.
- **A 4 second countdown for sends and deletes.** They go ahead unless you press Stop or Esc, or say "stop". Payments, log-outs and passwords are meant to wait for your Yes.
- **Corrections.** "No, the other one" changes the task that is running.
- **A problem list.** `freefall issues` shows what failed, why, and a picture of the screen at that moment. It is kept only on your Mac.
- **Live mode is gone.**

### Known problems

This is early software that controls your Mac. Watch it, and do not use it on banking, payment or booking pages.

- It can still misread a page or a request. Say "stop" or press Esc twice, and `freefall issues` shows why it failed.
- Text Freefall types for you is kept in the local records in `~/.freefall`, on your Mac only. Do not dictate passwords or card numbers.

### Help fix it

Fixes are welcome. Fork this repository, make your change on a branch, run `make test`, and open a pull request here. Found a bug but do not code? Open an issue and say what you asked, what happened and which app was in front. `freefall issues` shows the reason; remove anything private before you paste it.

## Try it in 60 seconds

You need macOS 14 or later, the Command Line Tools (`xcode-select --install`, no Xcode) and Python 3.11+ or [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/AndresPonce507/freefall-fork-507 && cd freefall-fork-507
make app                      # Python brain in .venv + Freefall.app, one command
open app/build/Freefall.app
```

The app starts its own brain. Onboarding asks for three permissions, checks that Claude Code is installed and signed in with your Claude plan (there is no key to paste), tells you plainly what it will send and to whom (see [What leaves your computer](#what-leaves-your-computer)), then runs a **dry run**: Freefall plans steps on your real screen and shows where it would act, and clicks nothing. No Claude plan yet? Pick **Demo**, a scripted model that needs no network.

Terminal only, no app:

```bash
make demo                     # scripted dry run, no network needed
make doctor                   # what is missing, and how to fix it, in plain words
```

## How it works

<p align="center">
  <img src="assets/freefall-feature-how-it-works.png" alt="How Freefall works: the screen stream and voice feed a planner model that writes one command per line, a fast decision model answers quick questions, each line passes a safety gate and goes to the executor on your Mac, and fresh frames flow back. Esc twice stops everything; touching the mouse or keyboard pauses it.">
</p>

```mermaid
flowchart LR
    S[Screen stream<br/>change-gated, timestamped] --> P
    V[Voice<br/>partial transcripts] --> D
    D{Decision model<br/>for me? done? risky?} --> P
    P[Planner model<br/>one command per line] -->|each line as it is written| G
    D --> G
    G[Safety gate<br/>rules, risk, confirmation] --> E[Executor<br/>mouse and keyboard]
    E --> M[Your Mac]
    M -->|fresh frames| S
    U[You: Esc twice,<br/>mouse or keyboard] -.->|stop or pause| E
```

## Features

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/freefall-readme-hero-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/freefall-readme-hero-light.png">
    <img src="assets/freefall-readme-hero-light.png" alt="Talk, it clicks. A spoken request, &quot;Find Jev in Directory&quot;, and the Freefall cursor moving to the search field of a contacts app on a Mac.">
  </picture>
</p>

- **Native macOS app.** A menu-bar app where ⌘R starts and stops talking (press it again to stop, or hold it and let go), your own pointer turns into the Freefall icon while it is on, with a small icon at the top centre of the screen that shows what it is doing, and four input modes: Dry-run, Background (works inside another app while your pointer stays put), Drive, and Guide (explains, points and draws, never acts). See [The macOS app](#the-macos-app).
- **Spoken replies.** Every reply is spoken as it arrives, in your Mac's own voice with no key and no network. ⌘R or Esc stops it at once.
- **Your Claude plan.** The planner is Claude, through the Claude Code you already signed in with. No API key, and nothing is sent to any other company.
- **Continuous screen.** ScreenCaptureKit capture that only sends changed frames, downscaled and timestamped. Retina and multi-display aware. Hide any app from capture with `--exclude-app <bundle id>`.
- **Voice in.** Your Mac's own dictation turns your voice into words on your Mac. Partial words are checked while you speak, and the agent starts as soon as the request is complete.
- **Instant commands, no model.** "Scroll down", "next tab", "zoom in", "press cmd+t", "click", "type hello", "open Safari", and "again" or "a little more" after a scroll run in about a millisecond with no model call and no key, through the same safety gate and mode as everything else. Anything else goes to the model. See [Command grammar](#command-grammar).
- **Commands run as they stream.** The planner writes one command per line (`click`, `type`, `press`, `drag`, `scroll`, ...) and each line runs the moment it is complete.
- **Quick judgments on your Mac.** Bounded questions (is this speech for me, is the step done, is this action risky, is the plan stale) are answered by an offline heuristic that never leaves your computer.
- **Six clocks.** Every action logs observation, transport, inference, dispatch, app response and feedback time to local JSONL. `freefall replay` prints the table; `freefall bench` measures capture latency.
- **MCP server.** `freefall mcp` lets other agents (Claude Code, Codex, Cursor) watch the screen, start tasks and send commands through the same safety gate. See [Use it from other agents](#use-it-from-other-agents-mcp).
- **Brain server.** `freefall serve` runs the planner, safety gate and task list behind a local WebSocket. The macOS app streams frames and the words you say to it.
- **Out of your way.** The app acts in Background mode by default and asks only before sending, deleting, paying or entering a password. Esc twice stops everything. The command line stays dry-run unless you pass `--live`. See [Safety](#safety).

## Command line

`make app` (or `make brain-only` to skip the app) puts the `freefall` command in `.venv`. To install by hand instead:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

Grant Screen Recording, Accessibility and Input Monitoring to the terminal you run it from, then check your setup. `doctor` shows permissions and whether Claude Code is installed and signed in with your Claude plan, then lists what to fix in plain words, with the exact System Settings page to open:

```bash
freefall doctor
```

Dry run on your real screen. It prints the commands and the OS events they would cause, and injects nothing:

```bash
freefall run --dry-run --text "search for Jev in the browser"
```

When the dry run looks right, go live. Freefall asks you to confirm first. Press **Esc twice** within one second to stop everything; touching the mouse or keyboard pauses the agent.

```bash
freefall run --live --text "search for Jev in the browser"
freefall replay runs/                # timing table of the last run
```

## The macOS app

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/freefall-app-popover-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/freefall-app-popover-light.png">
    <img src="assets/freefall-app-popover-light.png" alt="The Freefall menu-bar popover: a field to ask Freefall to do something with a Control-Space hint, the Dry-run, Background and Drive mode switch, and a running task, Search for Jev, with its finished steps, a Press Search step waiting 3 seconds, and a Stop button." width="360">
  </picture>
  <img src="assets/freefall-app-onboarding-light.png" alt="Freefall onboarding, step 4 of 6: Pick a model, with the Claude plan row, and a link to use the Demo model instead." width="440">
</p>

Freefall for Mac is a menu-bar app in `app/` (Swift, macOS 14 or later). It captures the screen, streams it with the words you say to the Freefall brain, and runs the brain's commands. Build it with the Command Line Tools; Xcode is not needed.

```bash
make app                             # .venv brain + app/build/Freefall.app, ad-hoc signed
make app-debug                       # same with a faster debug build
```

Every ad-hoc build has a new signature, and macOS ties Screen Recording, Accessibility, Input Monitoring and Microphone to it, so after a rebuild those permissions quietly stop working (System Settings still shows them on, for the old build). If you rebuild often, use `make app-stable`: it creates a self-signed signing identity in its own keychain on the first run (`app/scripts/local-identity.sh`) and signs every later build with it, so the permissions you grant once are kept. The identity stays on your Mac and is not a Developer ID. Switching an existing install from ad-hoc to `make app-stable` needs one last round of granting.

When nothing answers at the brain URL (`ws://127.0.0.1:8765/v1/session` by default), the app starts the brain from this folder's `.venv` (or with `uv run`) using your Claude plan, and stops it when you quit. No key is stored or handed over anywhere. If something is missing, the popover says what to run. The brain's log is `~/Library/Logs/Freefall/brain.log`.

To run the brain yourself (another port, a remote machine), start it first and the app uses it as is, or turn off "Start the brain automatically" in Settings:

```bash
freefall serve
```

**Talk: press ⌘R** (Command and R) from any app. Press it again to close the microphone (a running task goes on; press once more to stop the task), or hold it and let go when you are done. Or type in the popover. The shortcut is shown on the last onboarding screen, under the popover's ask field and in Settings > Shortcuts. Before you have a Claude plan, try an instant command such as "scroll down" from the onboarding dry run.

**Permissions.** Onboarding walks you through each one and opens the right System Settings page.

| Permission | Why |
|---|---|
| Screen Recording | frames for the model |
| Accessibility | pressing buttons, focusing fields and inserting text; posting input; noticing when you touch the mouse or keyboard |
| Microphone | talking, open only from ⌘R until you stop it |
| Input Monitoring | only if macOS refuses the listen-only input tap without it |

**Four modes.** Pick one in the popover.

<p align="center">
  <img src="assets/freefall-feature-modes.png" alt="Three modes. Dry-run shows what it would do and clicks nothing. Background works inside the target app and your pointer never moves. Drive uses your real mouse and keyboard, and you move to take over. Esc twice stops everything.">
</p>

| Mode | What it does | Your pointer | When you touch the mouse or keyboard |
|---|---|---|---|
| Dry-run | Plans the input and marks the target. Posts nothing. | untouched | the current command stops |
| Background (app default) | Acts in the app it is working on through Accessibility (press, focus, insert text), else sends input to that app only. Another app can stay in front. | never moves | nothing: keep working in other apps |
| Drive | Uses the real mouse and keyboard, like a person. Needs "Allow Drive mode" in Settings. | moves | you take over: the command stops and held keys and buttons are released |
| Guide | Answers "how do I...?" out loud, then marks the right spot with a label and can circle, highlight or draw an arrow. Never clicks or types: the app refuses every acting command in this mode. | never moves | nothing: you are meant to follow along |

Say **"show me ..."** in any mode ("show me how to add a contact", "show me where the send button is") and that one request only points and draws, like Guide mode: it never clicks or types, and the next request acts as usual.

In every mode, **Esc twice** within one second stops everything. Actions that need your confirmation show a countdown pill with Cancel and Now:

<p align="center">
  <img src="assets/freefall-app-confirm-light.png" alt="A confirmation pill over a Directory window: Press Search in 30 seconds, with Cancel and Now buttons, while the paused Freefall companion waits on the Search button." width="600">
</p>

While Freefall is on or busy, your pointer is the Freefall icon (Settings can turn that off), and a small capsule at the top centre of the screen, under the menu bar, shows what it is doing at a glance: its state, what you said, what it says, and the question with Cancel and Now. The headless client keeps its flying companion, shown here in its states:

<p align="center">
  <img src="assets/freefall-app-states-dark.png" alt="The Freefall companion in seven states: Idle follows your cursor, Listening shows rings that follow your voice, Thinking shimmers, Working flies and leaves a trail, Paused is amber and still, Error shakes once with a plain message, Done has landed and verified.">
</p>

Background mode is tested end to end against `FixtureApp`, a small test app in the package: Freefall typed into its search field and pressed Search, the result label read back "Results for Jev" through Accessibility, and the frontmost app stayed the same.

For scripts and CI there is a headless client with the same stack and no UI:

```bash
app/build/freefall-client doctor           # permissions, displays, keyboard layout
app/build/freefall-client connect --brain ws://127.0.0.1:8765 --mode background --target-app FixtureApp
```

Swift tests run offline (no capture, no microphone, no posted input; one test starts the brain from `.venv` on a free local port when it exists):

```bash
cd app && ./scripts/test.sh                # use this rather than plain `swift test` with only the Command Line Tools
```

## Use it from other agents (MCP)

`freefall mcp` serves MCP over stdio. For HTTP, set `FREEFALL_MCP_TOKEN` to a random secret generated with `openssl rand -hex 32`, start `freefall mcp --http 127.0.0.1:8766`, and send `Authorization: Bearer <token>` on every request to `http://127.0.0.1:8766/mcp`. If a client cannot find `freefall`, use the full path from `command -v freefall`.

Claude Code:

```bash
claude mcp add freefall -- freefall mcp
```

Codex (`~/.codex/config.toml`):

```toml
[mcp_servers.freefall]
command = "freefall"
args = ["mcp"]
```

Cursor (`.cursor/mcp.json`):

```json
{ "mcpServers": { "freefall": { "command": "freefall", "args": ["mcp"] } } }
```

Tools:

| Tool | What it does |
|---|---|
| `freefall_observe` | Latest screen frame plus label, mode and tasks. Asks once to look, then works for 5 minutes or until a stop |
| `freefall_run_task` | Start a task (`text`, `mode`); returns a task id. The model and the checker are the ones you configured; the caller cannot pick them |
| `freefall_task_status`, `freefall_tasks` | Follow one task or list them |
| `freefall_act` | Send command lines, validated and passed through the safety gate |
| `freefall_decide` | Ask the decision model typed questions about the current frame (same ask to look as `freefall_observe`) |
| `freefall_point` | Hand one mouse step (`Click the "Apply" button`) to the optional pointer lane |
| `freefall_stop` | Stop the planner and cancel pending commands |
| `freefall_set_mode` | Switch between `dry-run`, `background`, `drive` and `guide` while idle |

Run `freefall serve` with the app connected and the MCP server drives the app through the same brain. In every mode, each `freefall_run_task` and `freefall_act` first asks you on screen and shows the whole request; one yes covers exactly that request. A request over 300 characters is refused as too long to show. A no, or no answer (the app gives up after about 10 seconds), refuses it. After a no the program must wait 30 seconds, and after three no's in a row it cannot ask again until the app reconnects. `freefall_observe` and `freefall_decide` ask "Other program wants to see your screen" once; one yes lets it look for 5 minutes, and a stop ends that sooner. With no app connected, it captures the screen itself and runs in dry-run only.

## The model

Freefall thinks with your Claude plan only: `claude-plan:<model>` (the default is `claude-plan:claude-sonnet-5-5`), which runs the Claude Code you installed and signed in with (`claude`), locked down (no shell, apps, web search or MCP servers, read-only, ephemeral) to one tool that returns command lines. In the app: Settings > Models > Use my Claude plan. There is no API key to set, and an old setting that names another company (a provider in `freefall.toml`, `--provider`, or a choice stored by an older app) is switched to the Claude plan; in the app that asks for your sharing consent first. `fake:<name>` is a scripted model for tests and the Demo. Quick judgments use `local`, an offline heuristic.

Pointer lane (optional): with `FREEFALL_POINTER=dexter` and `FREEFALL_DEXTER_URL=ws://host:port/ws` pointing at a running Dexter-1 server, the planner can write `point "Click the \"Apply\" button"` and a small pointer model finds the target. The clicks, scrolls and drags it returns go through the same safety gate and modes. It only sees frames of the one app the client targets. On an M1 Pro (MLX) a step takes about 0.95 s; a 4090-class GPU is built for about 0.13 s. `freefall doctor` checks the connection. The instruction text and the app's frames go to that server: for a remote one use `wss://` or an SSH tunnel and set `DEXTER_SERVER_KEY` (server) and `FREEFALL_DEXTER_KEY` (Freefall); `ws://` to another host is refused unless `FREEFALL_DEXTER_ALLOW_CLEARTEXT=1`.

## Why it feels fast

- **Continuous screen, not screenshot turns.** Frames stream in as the screen changes, so the planner always sees a recent picture without waiting for a capture step.
- **Commands dispatched line by line.** The first click runs while the model is still writing the second line.
- **Quick judgments on your Mac.** Yes/no and pick-one questions are answered by an offline heuristic instead of a model call, so they cost no network time.
- **Risk checks overlap with streaming.** Each command is assessed as soon as its line arrives, so safety does not wait for the whole reply.

## Freefall compared

<p align="center">
  <img src="assets/freefall-feature-compare.png" alt="Freefall compared with the two products in the table below on open source, models, platforms and price. Freefall: MIT, any model, macOS, free apart from your model usage.">
</p>

| | Freefall | OpenAI Skydive | HeyClicky |
|---|---|---|---|
| Open source | Yes, MIT | No | No (an old MIT snapshot exists) |
| Models | Your Claude plan | OpenAI only | Chosen by the vendor |
| Platforms | macOS | macOS | macOS and Windows |
| Price | Free, you use your own Claude plan | ChatGPT Pro, from $100 a month | Free tier, $20 and $100 plans |

Details for other products as of December 2026.

## Command grammar

```
move X Y            click X Y [left|right|middle] [xN]     double X Y
drag X1 Y1 X2 Y2    scroll X Y DX DY                        type "text"
press KEY[+KEY]     hold KEY | release KEY                  wait MS
hold mouse [left|right|middle] | release mouse
inspect X Y W H     say "short spoken reply"                done "summary"
task add "..." | task activate ID | task done ID | note "..."
point "Click the \"Apply\" button"   (pointer lane, when configured)
press #N            type #N "text"      focus #N             (accessibility element N)
open "Safari"       open "Downloads"                        (open an app or a folder)
point X Y ["label"] | point #N ["label"]                     (Guide mode: show, never act)
circle X Y R        arrow X1 Y1 X2 Y2   highlight X Y W H    clear   (ink on the overlay)
```

**Instant commands.** These requests skip the model: the brain matches them first and sends the lines above through the same safety gate and mode.

| Say or type | Runs |
|---|---|
| scroll up / down [N], scroll down a bit | `scroll` at the pointer (push to talk) or the screen centre |
| next tab, previous tab | `press control+tab`, `press control+shift+tab` |
| zoom in, zoom out | `press cmd+=`, `press cmd+-` |
| press cmd+t, press return | `press ...` |
| click, double click, right click | at the pointer when you release ⌘R |
| type hello, type "see you at 5, ok" | `type "..."` (quote text that reads like a task) |
| open Safari, open the Downloads folder | `open "..."`: brings the app or page forward in every acting mode, Dry-run only checks the name |
| again, a little more | repeats the last scroll (or half of it) within 15 seconds |

Coordinates are screenshot pixels; the executor maps them to screen points. When the app limits itself to one target app, each turn also lists that app's accessibility elements as `#N`, and the model can act on an element by its number instead of guessing pixels. The app checks the element again right before acting and refuses if it changed.

## What leaves your computer

While Freefall runs, it streams your screen to Anthropic through your Claude plan, like other screen agents. The first time, one screen says so before any frame is sent: "Freefall sends your screen, your voice and the text of the app you are using to Anthropic, while it is running." You accept it once. If an older version had you on another company, that screen comes back once, naming Anthropic, before anything is sent. While it is connected, the menu bar shows what goes where: "Screen → Anthropic" while it works for you and "Shared with Anthropic when you ask" while idle. The Demo model keeps everything on your Mac.

| What | Whole screen (default) | Private mode (one app) |
|---|---|---|
| Screen frames | Every window on the display you use | That app's windows only, the rest black |
| Voice | While ⌘R is on, turned into words on your Mac | Same |
| Accessibility text | The app being acted on; never password fields | That app only; never password fields |

| Who gets it | What | How often |
|---|---|---|
| Anthropic, through your Claude plan | Newest frame, the words you said, task, accessibility text | Once per planning turn |

Nobody else gets anything: no voice recording leaves your Mac, and the safety check runs on your Mac. The Demo model keeps it all on your Mac. Settings > Privacy switches between the whole screen and Private mode.

## Safety

Freefall acts for you and stays out of your way, and you can always stop it:

- **Background by default in the app.** It acts in your apps while your pointer stays put. Dry-run (plans, posts nothing) and Drive (real mouse and keyboard, its own opt-in in Settings) are one click away. The command line stays dry-run unless you pass `--live` and confirm.
- **Asks only before what you cannot undo.** Sending a message or email, deleting, purchases and payments, and entering credentials ask first. Everything else runs without a prompt. A send you asked for counts down four seconds first, so you can stop it. Nothing turns these questions off.
- **Esc twice stops everything.** Press it twice within one second; held keys are released. `--live` refuses to start if it cannot listen for this.
- **Your input wins.** In the CLI and in the app's Drive and Dry-run modes, moving the mouse or typing stops the agent. In Background mode you keep working in other apps while it acts, and Esc twice still stops it. With a gamepad, head pointer or other assistive pointer, set Settings > Safety > Pointer tolerance to Assistive: pointer drift no longer counts as taking over, while a deliberate move, a click or a key still does.
- **Passwords stay out.** Password and secure field values are never read or sent.
- **No telemetry.** Timing logs stay on your machine under `runs/`. Frames go only to Anthropic through your Claude plan; use the Demo model if that is not acceptable.
- **MCP stays local.** HTTP binds to `127.0.0.1` and requires a bearer token. Anyone with the token can use the same brain and see screen images. Share it only with trusted clients.

Report vulnerabilities privately; see [SECURITY.md](SECURITY.md).

## FAQ

**Do I need an API key?** No. Freefall thinks with your Claude plan through Claude Code, and the Demo model is scripted and runs offline.

**Where do my keys go?** Nowhere: Freefall keeps no key and reads none from the Keychain. The brain it starts gets your environment as is, and Claude Code signs in with your own Claude plan.

**What leaves my Mac?** Your whole screen while Freefall runs (or one app's windows in Private mode), the words you say while ⌘R is on, and the text of the app you are using, sent to Anthropic through your Claude plan. See [What leaves your computer](#what-leaves-your-computer). There is no telemetry. Use the Demo model if nothing should leave the machine.

**Will it take over my mouse?** Only in Drive mode, which you have to allow in Settings. Dry-run posts nothing, and Background acts in your apps while your pointer stays put. Esc twice stops everything in every mode.

**Do I need Xcode?** No. The Command Line Tools build and test everything.

**The app says it cannot find its brain.** Run `make app` in the Freefall folder (it records where the brain lives), then click Retry. `make doctor` explains anything else that is missing.

**Windows or Linux?** Not yet. Freefall is macOS 14 or later. Windows is in progress: an experimental, untested Windows CLI exists for contributors, see [issue #63](https://github.com/walidboulanouar/freefall/issues/63).

## Roadmap

- Signed and notarized app downloads, so you do not need to build the app yourself.
- MCP server: more tools and remote brains.
- Published latency benchmarks across models.

## Contributing

Pull requests are welcome. Tests run offline with no network and no real input. Read [CONTRIBUTING.md](CONTRIBUTING.md) for setup and the rules that keep this safe to run on people's machines.

```bash
make test                     # Python tests, then Swift tests (CI runs the same on macOS)
```

## License

MIT. See [LICENSE](LICENSE).

The optional pointer lane talks to [Dexter-1 0.8B](https://huggingface.co/SteelmanLabs/Dexter-1-0.8B) by Steelman Labs, whose model and [server code](https://github.com/Steelman-Labs/dexter) are licensed under Apache 2.0. Neither is bundled; you run the server yourself.
