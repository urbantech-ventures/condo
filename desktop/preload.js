const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("condo", {
  // Server URL
  getServerUrl: () => ipcRenderer.invoke("get-server-url"),
  setServerUrl: (url) => ipcRenderer.invoke("set-server-url", url),

  // Connection test
  testConnection: (url) => ipcRenderer.invoke("test-connection", url),

  // Pages config
  getPages: () => ipcRenderer.invoke("get-pages"),

  // Notifications
  getNotifications: () => ipcRenderer.invoke("get-notifications"),

  // Window controls
  openNewWindow: () => ipcRenderer.invoke("open-new-window"),
  toggleFullscreen: () => ipcRenderer.invoke("toggle-fullscreen"),

  // Navigation events from main process (tray menu)
  onNavigate: (callback) => {
    ipcRenderer.on("navigate-to", (_event, path) => callback(path));
  },
});
