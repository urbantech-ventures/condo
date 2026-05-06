const {
  app,
  BrowserWindow,
  Tray,
  Menu,
  ipcMain,
  Notification,
  globalShortcut,
  nativeImage,
  shell,
} = require("electron");
const path = require("path");
const Store = require("electron-store");

const store = new Store({
  defaults: {
    serverUrl: "",
    windowState: { width: 1400, height: 900, x: undefined, y: undefined, maximized: false },
  },
});

// ── Globals ─────────────────────────────────────────────────────
let tray = null;
let windows = [];
let lastNotificationCount = 0;
let notificationPollTimer = null;

// ── Pages (order matters for Ctrl+1-9) ──────────────────────────
const PAGES = [
  { key: "search",   label: "Search",   path: "/results" },
  { key: "terminal", label: "Terminal",  path: "/terminal" },
  { key: "news",     label: "News",     path: "/news" },
  { key: "compare",  label: "Compare",  path: "/compare" },
  { key: "heatmap",  label: "HeatMap",  path: "/heatmap" },
  { key: "orbit",    label: "Orbit",    path: "/orbit" },
  { key: "dossier",  label: "Dossier",  path: "/dossier" },
  { key: "mesh",     label: "Mesh",     path: "/mesh" },
  { key: "dispatch", label: "Dispatch", path: "/dispatch" },
];

// ── Window state persistence ────────────────────────────────────
function saveWindowState(win) {
  if (!win || win.isDestroyed()) return;
  const bounds = win.getBounds();
  store.set("windowState", {
    width: bounds.width,
    height: bounds.height,
    x: bounds.x,
    y: bounds.y,
    maximized: win.isMaximized(),
  });
}

// ── Create a window ─────────────────────────────────────────────
function createWindow(loadSetup = false) {
  const ws = store.get("windowState");
  const win = new BrowserWindow({
    width: ws.width,
    height: ws.height,
    x: ws.x,
    y: ws.y,
    minWidth: 800,
    minHeight: 600,
    title: ".condo",
    icon: path.join(__dirname, "assets", "icon.png"),
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      webviewTag: true,
    },
    show: false,
    backgroundColor: "#171717",
  });

  if (ws.maximized) win.maximize();

  // Persist state on move/resize
  win.on("resize", () => saveWindowState(win));
  win.on("move", () => saveWindowState(win));

  // Minimize to tray instead of closing (only for last window)
  win.on("close", (e) => {
    saveWindowState(win);
    if (windows.length === 1 && tray && !app.isQuitting) {
      e.preventDefault();
      win.hide();
    }
  });

  win.on("closed", () => {
    const idx = windows.indexOf(win);
    if (idx !== -1) windows.splice(idx, 1);
  });

  win.once("ready-to-show", () => win.show());

  const serverUrl = store.get("serverUrl");
  if (!serverUrl || loadSetup) {
    win.loadFile(path.join(__dirname, "renderer", "index.html"));
  } else {
    win.loadFile(path.join(__dirname, "renderer", "app.html"));
  }

  windows.push(win);
  return win;
}

// ── System Tray ─────────────────────────────────────────────────
function createTray() {
  const iconPath = path.join(__dirname, "assets", "icon.png");
  let trayIcon;
  try {
    trayIcon = nativeImage.createFromPath(iconPath);
    trayIcon = trayIcon.resize({ width: 16, height: 16 });
  } catch {
    trayIcon = nativeImage.createEmpty();
  }

  tray = new Tray(trayIcon);
  tray.setToolTip(".condo Web Directory");

  const contextMenu = Menu.buildFromTemplate([
    {
      label: "Open .condo",
      click: () => {
        if (windows.length === 0) {
          createWindow();
        } else {
          windows[0].show();
          windows[0].focus();
        }
      },
    },
    { type: "separator" },
    {
      label: "Terminal",
      click: () => navigateFirstWindow("/terminal"),
    },
    {
      label: "News",
      click: () => navigateFirstWindow("/news"),
    },
    { type: "separator" },
    {
      label: "Settings",
      click: () => {
        if (windows.length === 0) {
          createWindow(true);
        } else {
          windows[0].show();
          windows[0].focus();
          windows[0].loadFile(path.join(__dirname, "renderer", "index.html"));
        }
      },
    },
    { type: "separator" },
    {
      label: "Quit",
      click: () => {
        app.isQuitting = true;
        app.quit();
      },
    },
  ]);

  tray.setContextMenu(contextMenu);

  tray.on("double-click", () => {
    if (windows.length === 0) {
      createWindow();
    } else {
      windows[0].show();
      windows[0].focus();
    }
  });
}

function navigateFirstWindow(pagePath) {
  if (windows.length === 0) {
    const win = createWindow();
    win.once("ready-to-show", () => {
      win.webContents.send("navigate-to", pagePath);
    });
  } else {
    windows[0].show();
    windows[0].focus();
    windows[0].webContents.send("navigate-to", pagePath);
  }
}

// ── Notification polling ────────────────────────────────────────
async function pollNotifications() {
  const serverUrl = store.get("serverUrl");
  if (!serverUrl) return;

  try {
    const { net } = require("electron");
    const request = net.request(`${serverUrl}/api/notifications/count`);
    request.on("response", (response) => {
      let body = "";
      response.on("data", (chunk) => (body += chunk.toString()));
      response.on("end", () => {
        try {
          const data = JSON.parse(body);
          const count = data.count || 0;
          if (count > lastNotificationCount && lastNotificationCount >= 0) {
            const diff = count - lastNotificationCount;
            if (Notification.isSupported()) {
              new Notification({
                title: ".condo",
                body: `${diff} new notification${diff > 1 ? "s" : ""}`,
                icon: path.join(__dirname, "assets", "icon.png"),
              }).show();
            }
          }
          lastNotificationCount = count;

          // Update tray tooltip with count
          if (tray) {
            tray.setToolTip(count > 0 ? `.condo (${count} notifications)` : ".condo Web Directory");
          }
        } catch {}
      });
    });
    request.on("error", () => {});
    request.end();
  } catch {}
}

function startNotificationPolling() {
  if (notificationPollTimer) clearInterval(notificationPollTimer);
  pollNotifications();
  notificationPollTimer = setInterval(pollNotifications, 60000);
}

// ── IPC Handlers ────────────────────────────────────────────────
ipcMain.handle("get-server-url", () => store.get("serverUrl"));

ipcMain.handle("set-server-url", (_event, url) => {
  store.set("serverUrl", url);
  startNotificationPolling();
  return true;
});

ipcMain.handle("get-pages", () => PAGES);

ipcMain.handle("get-notifications", async () => {
  const serverUrl = store.get("serverUrl");
  if (!serverUrl) return { count: 0 };
  try {
    const { net } = require("electron");
    return new Promise((resolve) => {
      const request = net.request(`${serverUrl}/api/notifications/count`);
      request.on("response", (response) => {
        let body = "";
        response.on("data", (chunk) => (body += chunk.toString()));
        response.on("end", () => {
          try {
            resolve(JSON.parse(body));
          } catch {
            resolve({ count: 0 });
          }
        });
      });
      request.on("error", () => resolve({ count: 0 }));
      request.end();
    });
  } catch {
    return { count: 0 };
  }
});

ipcMain.handle("test-connection", async (_event, url) => {
  try {
    const { net } = require("electron");
    return new Promise((resolve) => {
      const timeout = setTimeout(() => resolve({ ok: false, error: "Connection timed out" }), 8000);
      const request = net.request(`${url}/api/auth/me`);
      request.on("response", (response) => {
        clearTimeout(timeout);
        let body = "";
        response.on("data", (chunk) => (body += chunk.toString()));
        response.on("end", () => {
          resolve({ ok: true, status: response.statusCode });
        });
      });
      request.on("error", (err) => {
        clearTimeout(timeout);
        resolve({ ok: false, error: err.message });
      });
      request.end();
    });
  } catch (err) {
    return { ok: false, error: err.message };
  }
});

ipcMain.handle("open-new-window", () => {
  createWindow();
  return true;
});

ipcMain.handle("toggle-fullscreen", (event) => {
  const win = BrowserWindow.fromWebContents(event.sender);
  if (win) {
    win.setFullScreen(!win.isFullScreen());
  }
  return true;
});

// ── App lifecycle ───────────────────────────────────────────────
app.whenReady().then(() => {
  createTray();
  createWindow();
  startNotificationPolling();

  // Register global shortcuts
  // Note: global shortcuts are registered but page-level ones
  // are handled in the renderer via accelerators
});

app.on("window-all-closed", () => {
  // Keep running in tray on Windows
  if (process.platform !== "darwin" && !tray) {
    app.quit();
  }
});

app.on("activate", () => {
  if (windows.length === 0) createWindow();
});

app.on("before-quit", () => {
  app.isQuitting = true;
  if (notificationPollTimer) clearInterval(notificationPollTimer);
});
