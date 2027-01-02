# Start the app by itself when your Mac starts

Goal: after a restart or a power cut, the meal planner is served again on your tailnet without you typing anything. Tailscale already starts by itself; this covers the app.

**Nothing below was run on a Mac when this was written.** Each step says where it comes from. Use the checks at the end of each part before relying on it.

## What has to be true after a power cut

1. The Mac turns on by itself.
2. Someone is logged in, because the app (and the Claude sign-in it uses) belongs to your user account.
3. Tailscale is running and still sharing the app.
4. The app and the bridge are running.

Parts 1 and 2 are Mac settings, part 3 is Tailscale, part 4 is the LaunchAgent below.

## 1. Turn on by itself after a power cut

- **Mac mini, Mac Studio, iMac:** System Settings, Energy, turn on **Start up automatically after a power failure**. On a 2024-or-later Mac mini or iMac or a 2025-or-later Mac Studio with macOS 26.5 or later, the setting is **Start up when power is connected**: choose **Always** ([Apple](https://support.apple.com/en-us/125517), [Apple](https://support.apple.com/guide/mac-help/change-energy-settings-mchlp1168/mac)).
- **MacBook:** Apple's pages do not list this setting for laptops. Assume it stays off until you press the power button (unverified).

## 2. Logging in: FileVault and automatic login

The app only starts once your user is logged in. So after a power cut it depends on how the Mac logs in:

- **FileVault off:** turn on System Settings, Users & Groups, **Automatically log in as** (your account). The Mac then reaches your desktop by itself and everything below starts.
- **FileVault on:** macOS turns automatic login off, and the Mac waits at the unlock screen until you type your password. Until then nothing of yours runs: not the app, and not the Tailscale app either ([Apple](https://support.apple.com/en-us/102316)). This is the safer setup. You choose between two things: turn FileVault off (the disk is no longer encrypted, and anyone who can touch the Mac can read your files), or accept that after a power cut you must type the password once, for example on the Mac itself.
- Automatic login also means anyone at the Mac gets your desktop. Fine for a locked room, poor for a laptop you carry.

## 3. Tailscale

- Start Tailscale at login: in the Tailscale menu bar icon, open Settings and check that it launches at login. You said it already does.
- `tailscale serve --bg 8000` keeps running after a reboot: Tailscale's docs say that with `--bg` "Serve automatically resumes sharing" after a restart or `tailscale down` and `tailscale up` ([Tailscale](https://tailscale.com/kb/1242/tailscale-serve)). So run it **once**; do not put it in the LaunchAgent. `tailscale serve status` shows it. The docs do not say what happens if only the background service restarts, so check the status after your first restart.
- Never use `tailscale funnel` (see the README).

## 4. Start the app at login, and restart it if it stops

A LaunchAgent is a small settings file that macOS reads at login. This one runs `make run` (the bridge and the app together) from your copy of the repository, restarts it 30 seconds after it stops, and keeps the Mac from sleeping while it runs.

One-time setup, in a terminal, **from the repository's folder**. First do the README's one-time setup (`uv sync`, the native Claude CLI at `~/.local/bin/claude` signed in, `make bridge-smoke` passing, `.env` filled in) and check that `make run` works by hand, including Find meals. If `make` is missing, run `xcode-select --install`.

```
REPO="$(pwd)"
mkdir -p ~/Library/LaunchAgents
cat > ~/Library/LaunchAgents/com.mealplanner.app.plist <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>com.mealplanner.app</string>
  <key>ProgramArguments</key>
  <array>
    <string>/bin/zsh</string>
    <string>-l</string>
    <string>-c</string>
    <string>export PATH=/opt/homebrew/bin:/usr/local/bin:\$PATH; caffeinate -i -w \$\$ &amp; exec make run</string>
  </array>
  <key>WorkingDirectory</key><string>$REPO</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>30</integer>
  <key>StandardOutPath</key><string>$HOME/Library/Logs/mealplanner.log</string>
  <key>StandardErrorPath</key><string>$HOME/Library/Logs/mealplanner.log</string>
</dict>
</plist>
EOF
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.mealplanner.app.plist
```

What each part is for:

- `WorkingDirectory` makes `make run` read your `.env` and keep its data in the repository's `data` folder, as when you run it by hand.
- The login shell (`zsh -l`) and the `export PATH` line let launchd find `make` and `uv`, which are not on launchd's short default PATH. Homebrew installs `uv` in `/opt/homebrew/bin` (Apple Silicon) or `/usr/local/bin` (Intel). The Claude CLI needs no PATH entry: the bridge runs `~/.local/bin/claude` by its full path (`src/bridge/commands.toml`).
- `caffeinate -i -w $$` stops the Mac from idle-sleeping while the app runs, and ends when the app does. It does not stop sleep when you close a laptop lid.
- `KeepAlive` restarts it after a crash. If `.env` is wrong the app exits at once and is retried every 30 seconds until you fix it.
- The log is `~/Library/Logs/mealplanner.log` (open it in Console, or `tail -f` it).

**Check it, using the phone:** `launchctl print gui/$(id -u)/com.mealplanner.app` should show `state = running`. Open the app on your phone, use **Find meals**, and confirm meals appear. Then restart the Mac and do the same, without opening a terminal.

### Risk: the Claude sign-in may not work from launchd

The Claude CLI keeps its sign-in in the macOS Keychain. A LaunchAgent runs in your logged-in session, which is the setup that should reach it ([source](https://openclawdc.com/blog/claude-code-works-in-terminal-fails-in-cron/)). But a Claude Code bug report describes exactly this case failing, with `claude -p` saying "Not logged in" when started from a LaunchAgent even though the Keychain entry exists. It was closed without a fix ([GitHub issue 77213](https://github.com/anthropics/claude-code/issues/77213)). Whether it affects you depends on your versions, so the **Find meals** check above matters. Symptoms: the app starts and the page loads, but finding meals or summarizing a note reports that Claude could not be reached, and the log shows the bridge's error.

If that happens, do not fight it. Use this fallback, which starts the app from Terminal, where the sign-in is known to work:

1. Remove the LaunchAgent (see "Turn it off" below).
2. Save this as `~/start-meal-planner.command` (fill in the path), then run `chmod +x ~/start-meal-planner.command`:

   ```
   #!/bin/zsh -l
   export PATH=/opt/homebrew/bin:/usr/local/bin:$PATH
   cd /path/to/weekly-meal-planner && caffeinate -i make run
   ```
3. System Settings, General, Login Items & Extensions, add that file under **Open at Login**. Terminal opens at login and runs it. Leave the window open. It does not restart itself after a crash (this part is untested too).

(The other workarounds in that bug report set `CLAUDE_CODE_OAUTH_TOKEN`. The bridge deliberately passes no such variable to the CLI, and changing that is a change to its protected registry, so it is not part of this setup.)

## Stop, update, turn off

| Want to | Command (in any terminal) |
| --- | --- |
| Stop it for now (it returns at next login) | `launchctl bootout gui/$(id -u)/com.mealplanner.app` |
| Start it again | `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.mealplanner.app.plist` |
| Update to the latest version | from the repo folder: `git checkout main && git pull && uv sync`, then `launchctl kickstart -k gui/$(id -u)/com.mealplanner.app` (restarts it) |
| Turn it off for good | `launchctl bootout gui/$(id -u)/com.mealplanner.app`, then `rm ~/Library/LaunchAgents/com.mealplanner.app.plist` |
| Stop sharing on the tailnet | `tailscale serve reset` |

After `git pull`, read the log once to confirm it restarted cleanly.

## After a power cut: what to expect

| Your Mac | Result |
| --- | --- |
| Desktop Mac, setting in part 1 on, FileVault off, automatic login on | Back by itself after a minute or two. |
| Same, FileVault on | Turns on, then waits at the unlock screen. The app and Tailscale come back after you type your password. |
| MacBook | Stays off until you press the power button, then as above. |

To confirm it end to end, restart the Mac once and open the app on your phone without touching anything. A pulled power cable is a fuller test than Restart.
