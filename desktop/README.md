# .condo Desktop Client

Windows desktop client for the .condo web directory. Wraps the web interface in an Electron shell with native Windows features: system tray, notifications, keyboard shortcuts, and multi-window support.

## Prerequisites

- Node.js 18+ (https://nodejs.org/)
- npm (included with Node.js)

## Development

```bash
# Install dependencies
npm install

# Start in development mode
npm start
```

On first launch, enter your .condo server URL (e.g. `http://192.168.x.x:8787`). The app tests the connection before proceeding to the main interface.

## Build Windows Installer

```bash
# Build NSIS installer (outputs to dist/)
npm run build

# Build portable exe
npm run build:portable
```

The installer is created in the `dist/` folder.

## Keyboard Shortcuts

| Shortcut       | Action                        |
|----------------|-------------------------------|
| Ctrl+1-9       | Switch pages (Search, Terminal, News, ...) |
| Ctrl+L         | Focus address bar             |
| Ctrl+R         | Reload page                   |
| Ctrl+N         | Open new window               |
| Ctrl+Q         | Quit                          |
| F11            | Toggle fullscreen             |
| Alt+Left/Right | Navigate back/forward         |

## Pages

| # | Page     | Route      |
|---|----------|------------|
| 1 | Search   | /results   |
| 2 | Terminal | /terminal  |
| 3 | News     | /news      |
| 4 | Compare  | /compare   |
| 5 | HeatMap  | /heatmap   |
| 6 | Orbit    | /orbit     |
| 7 | Dossier  | /dossier   |
| 8 | Mesh     | /mesh      |
| 9 | Dispatch | /dispatch  |

## System Tray

The app minimizes to the system tray. Right-click for quick access to Terminal, News, Settings, or Quit. The tray icon tooltip shows unread notification count.

## App Icon

Place your icon files in `assets/`:
- `icon.ico` - Windows icon (256x256, multi-size)
- `icon.png` - PNG fallback (256x256)

The placeholder generates a simple red dot icon at build time. Replace with your actual .condo branding icon.
