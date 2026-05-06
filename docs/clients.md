
# Native Clients

Three first-party clients ship in-tree:

| Client | Path | Tech | Auto-discovery? |
|--------|------|------|------------------|
| Android | `android/` | Kotlin + Jetpack Compose | Yes (UDP broadcast on first launch) |
| Apple (iOS / macOS / tvOS) | `apple/` | Swift Package, SwiftUI | No (manual server URL) |
| Desktop (Windows / Linux / macOS) | `desktop/` | Electron | No (manual server URL) |

All three connect to the .condo server's HTTP API at port **8787** over the
LAN.

## UDP auto-discovery

On startup, the .condo server binds a UDP responder on port **8788**:

```
[DISCOVER] UDP responder on :8788, advertising http://<lan-ip>:8787
```

A client broadcasts the literal string `CONDO_DISCOVER` to
`255.255.255.255:8788`. Any .condo server on the same broadcast domain
replies with:

```
CONDO_SERVER:http://<lan-ip>:8787
```

The client parses the URL out of the response and pre-fills its setup form.
If no server replies within ~3 seconds, the client falls back to manual entry.

Currently only the **Android** client implements the broadcast; iOS and the
Electron desktop client always start with a manual URL field. The placeholder
in those clients is `http://192.168.x.x:8787` --- replace with whatever your
LAN actually shows.

## Android

Path: `android/`

Stack: Kotlin, Jetpack Compose, Material 3, Gson, OkHttp.

```
android/
├── build.gradle.kts
├── settings.gradle.kts
├── gradlew  gradlew.bat
└── app/
    └── src/main/java/org/condo/app/
        ├── MainActivity.kt
        ├── data/{api,model,repository}/
        └── ui/{screens,theme,components}/
```

Build:

```bash
cd android
./gradlew assembleDebug                  # debug APK
./gradlew assembleRelease                # release APK (unsigned)
```

Output APK: `android/app/build/outputs/apk/{debug,release}/app-*.apk`.

The `SetupScreen` runs the UDP broadcast from a coroutine on `Dispatchers.IO`,
3-second timeout, and pre-fills the URL field on success. Subsequent launches
read the URL from the persisted `AppViewModel`.

Screens implemented: Setup, Directory, Admin (with Discovery, Sites, Users,
Settings tabs).

## Apple (iOS / macOS / tvOS)

Path: `apple/`

Single Swift Package targets all three platforms:

```swift
// Package.swift
let package = Package(
    name: "CondoApp",
    platforms: [.iOS(.v17), .macOS(.v14), .tvOS(.v17)],
    products: [.executable(name: "CondoApp", targets: ["CondoApp"])],
    targets: [.executableTarget(name: "CondoApp", path: "Shared",
                                resources: [.process("Resources")])]
)
```

Source layout:

```
apple/
├── Package.swift
├── Shared/
│   ├── ContentView.swift
│   ├── API/{APITypes,CondoAPI}.swift
│   ├── Models/Models.swift
│   ├── ViewModels/AppViewModel.swift
│   └── Views/SetupView.swift
├── iOS/
├── macOS/
└── tvOS/
```

Build:

```bash
cd apple
swift build                      # macOS executable
# Or open Package.swift in Xcode and pick a destination (iOS device,
# simulator, Apple TV, ...).
```

`SetupView` renders the same brand wordmark + a `TextField` for the server URL.
Tap "Test Connection" to verify; tap "Connect" to persist via
`AppViewModel.setServerURL`.

## Desktop (Electron)

Path: `desktop/`

Wraps the web UI in a system-tray Electron shell with multi-window support
and native keyboard shortcuts.

```
desktop/
├── main.js
├── preload.js
├── package.json
├── renderer/
│   ├── index.html       # setup screen
│   ├── app.html         # main webview
│   ├── renderer.js
│   └── styles.css
└── assets/
```

Build:

```bash
cd desktop
npm install
npm start                        # development
npm run build                    # all platforms (NSIS, dmg, AppImage, deb, rpm)
npm run build:win                # Windows only (NSIS installer)
npm run build:linux              # Linux only
npm run build:mac                # macOS only
npm run build:portable           # Windows portable + Linux AppImage
```

Output goes to `desktop/dist/`.

Pages exposed in the navbar (`Ctrl+1` ... `Ctrl+9`):

| # | Label | Route |
|---|-------|-------|
| 1 | Search | `/results` |
| 2 | Terminal | `/terminal` |
| 3 | News | `/news` |
| 4 | Compare | `/compare` |
| 5 | HeatMap | `/heatmap` |
| 6 | Orbit | `/orbit` |
| 7 | Dossier | `/dossier` |
| 8 | Mesh | `/mesh` |
| 9 | Dispatch | `/dispatch` |

| Shortcut | Action |
|----------|--------|
| `Ctrl+L` | Focus address bar |
| `Ctrl+R` | Reload current page |
| `Ctrl+N` | New window |
| `Ctrl+Q` | Quit |
| `F11` | Toggle fullscreen |
| `Alt+←/→` | Navigate back / forward |

The setup screen is `renderer/index.html`. Once a server URL is verified, it is
persisted in Electron's `electron-store` and the main window loads
`renderer/app.html`, which webviews the .condo server.

## CORS for native clients

The server's CORS allowlist already accepts:

- Any `localhost:*` origin
- Any RFC1918 LAN IP (`10.x`, `172.16-31.x`, `192.168.x`)
- Any origin in the `CONDO_ALLOWED_ORIGINS` environment variable

The Android and iOS clients call the server directly with `Origin` set to
`null` or absent, which the server treats as same-origin --- no extra config
required. Electron passes its own origin header (`http://localhost:NNN` from
the Electron renderer process), which is also allowed by default.

If you serve the desktop client from a custom origin (e.g. a hosted webview),
add it to `CONDO_ALLOWED_ORIGINS`.

## Troubleshooting

### Android cannot find the server

- Phone and server must share an L2 broadcast domain. Most home Wi-Fi works,
  but corporate / hotel Wi-Fi often blocks broadcast --- type the URL manually
  on the setup screen.
- The server must be running and `start.sh` must have printed
  `[DISCOVER] UDP responder on :8788`.
- Try the manual fallback: `http://<your-server-ip>:8787`.

### "Connection failed" when testing the URL

- Verify the URL has the correct scheme and port (`http://<host>:8787`).
- Confirm the server is reachable from the client's network with `curl`:

  ```bash
  curl http://<your-server-ip>:8787/api/auth/me
  ```

- If the server runs in a container or behind a firewall, expose port 8787 to
  the LAN.

### Desktop installer won't open

- Windows SmartScreen may flag unsigned NSIS installers --- "More info" → "Run
  anyway".
- macOS Gatekeeper: right-click → Open → confirm.
- Linux: `chmod +x condo-*.AppImage && ./condo-*.AppImage`.
