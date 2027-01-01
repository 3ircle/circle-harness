const { app, BrowserWindow, ipcMain, dialog, shell } = require('electron');
const path = require('path');
const fs = require('fs');
const http = require('http');
const { spawn, execFileSync } = require('child_process');

const BACKEND_HOST = '127.0.0.1';
const BACKEND_PORT = 8000;
const BACKEND_URL = `http://${BACKEND_HOST}:${BACKEND_PORT}`;

let mainWindow = null;
let backendProcess = null;
let uiServer = null;

const ALLOWED_EXTERNAL_PROTOCOLS = new Set(['http:', 'https:', 'mailto:']);

function getSafeExternalUrl(rawUrl) {
  if (typeof rawUrl !== 'string' || !rawUrl.trim()) return null;
  try {
    const parsed = new URL(rawUrl.trim());
    if (ALLOWED_EXTERNAL_PROTOCOLS.has(parsed.protocol)) {
      return parsed.toString();
    }
  } catch (_) {}
  return null;
}

const MIME_TYPES = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'application/javascript; charset=utf-8',
  '.mjs': 'application/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.ico': 'image/x-icon',
  '.woff2': 'font/woff2',
};

function startLocalUiServer() {
  return new Promise((resolve, reject) => {
    const distDir = path.resolve(__dirname, '..', 'dist');
    uiServer = http.createServer((req, res) => {
      const reqPath = (req.url || '/').split('?')[0];
      const safeRel = path.normalize(reqPath === '/' ? 'index.html' : reqPath.replace(/^\/+/, ''));
      let target = path.join(distDir, safeRel);
      if (!target.startsWith(distDir) || !fs.existsSync(target) || fs.statSync(target).isDirectory()) {
        target = path.join(distDir, 'index.html');
      }
      const ext = path.extname(target).toLowerCase();
      fs.readFile(target, (err, content) => {
        if (err) {
          res.writeHead(404);
          res.end('Not found');
          return;
        }
        res.writeHead(200, { 'Content-Type': MIME_TYPES[ext] || 'application/octet-stream' });
        res.end(content);
      });
    });
    uiServer.on('error', reject);
    uiServer.listen(0, BACKEND_HOST, () => {
      const addr = uiServer.address();
      resolve(`http://${BACKEND_HOST}:${addr.port}`);
    });
  });
}

function isBackendAlive() {
  return new Promise((resolve) => {
    const req = http.get(`${BACKEND_URL}/browser/status/`, { timeout: 1500 }, (res) => {
      res.resume();
      resolve(res.statusCode >= 200 && res.statusCode < 500);
    });
    req.on('error', () => resolve(false));
    req.on('timeout', () => {
      req.destroy();
      resolve(false);
    });
  });
}

async function ensureBackendRunning() {
  if (await isBackendAlive()) {
    return true;
  }

  // 1) Packaged standalone backend executable (bundled via electron-builder extraResources)
  const bundledExe = path.join(
    process.resourcesPath || '',
    'backend',
    process.platform === 'win32' ? 'circle-backend.exe' : 'circle-backend'
  );

  if (app.isPackaged && fs.existsSync(bundledExe)) {
    const userDataDir = app.getPath('userData');
    fs.mkdirSync(userDataDir, { recursive: true });
    backendProcess = spawn(bundledExe, [], {
      cwd: path.dirname(bundledExe),
      stdio: 'pipe',
      windowsHide: true,
      env: {
        ...process.env,
        PYTHONUNBUFFERED: '1',
        CIRCLE_DATA_DIR: userDataDir,
        CIRCLE_BROWSER_PROFILE_DIR: path.join(userDataDir, 'browser_profile'),
        CIRCLE_BACKEND_HOST: BACKEND_HOST,
        CIRCLE_BACKEND_PORT: String(BACKEND_PORT),
      },
    });
  } else {
    // 2) Development mode fallback: launch Django from repo backend/
    const repoRoot = path.resolve(__dirname, '..', '..');
    const backendDir = path.join(repoRoot, 'backend');
    const managePy = path.join(backendDir, 'manage.py');
    if (!fs.existsSync(managePy)) {
      return false;
    }

    const winVenvPy = path.join(backendDir, '.venv', 'Scripts', 'python.exe');
    const unixVenvPy = path.join(backendDir, '.venv', 'bin', 'python');
    const pythonExe = fs.existsSync(winVenvPy)
      ? winVenvPy
      : fs.existsSync(unixVenvPy)
      ? unixVenvPy
      : 'python';

    backendProcess = spawn(
      pythonExe,
      [managePy, 'runserver', `${BACKEND_HOST}:${BACKEND_PORT}`, '--noreload'],
      {
        cwd: backendDir,
        stdio: 'pipe',
        windowsHide: true,
        env: { ...process.env, PYTHONUNBUFFERED: '1' },
      }
    );
  }

  backendProcess.stdout.on('data', (d) => {
    process.stdout.write(`[backend] ${d.toString()}`);
  });
  backendProcess.stderr.on('data', (d) => {
    process.stderr.write(`[backend] ${d.toString()}`);
  });
  backendProcess.on('exit', () => {
    backendProcess = null;
  });

  // Poll until Django is accepting connections (up to 25s for first-run migrations)
  for (let i = 0; i < 50; i++) {
    if (await isBackendAlive()) {
      return true;
    }
    await new Promise((r) => setTimeout(r, 500));
  }
  return false;
}

async function createWindow() {
  const isWindows = process.platform === 'win32';
  const iconPath = path.resolve(__dirname, '..', 'build', 'icon.ico');
  mainWindow = new BrowserWindow({
    width: 1440,
    height: 920,
    minWidth: 1024,
    minHeight: 680,
    backgroundColor: '#262624',
    title: 'Circle',
    ...(fs.existsSync(iconPath) ? { icon: iconPath } : {}),
    ...(isWindows
      ? {
          titleBarStyle: 'hidden',
          titleBarOverlay: {
            color: '#262624',
            symbolColor: '#a8a69e',
            height: 40,
          },
        }
      : {}),
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });

  const devUrl = process.env.CIRCLE_DEV_URL;
  let appOrigin = '';
  if (devUrl) {
    try {
      appOrigin = new URL(devUrl).origin;
    } catch (_) {}
    await mainWindow.loadURL(devUrl);
  } else {
    const localUiUrl = await startLocalUiServer();
    try {
      appOrigin = new URL(localUiUrl).origin;
    } catch (_) {}
    await mainWindow.loadURL(localUiUrl);
  }

  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    const safeUrl = getSafeExternalUrl(url);
    if (safeUrl) {
      void shell.openExternal(safeUrl);
    }
    return { action: 'deny' };
  });

  mainWindow.webContents.on('will-navigate', (event, url) => {
    try {
      const parsed = new URL(url);
      if (appOrigin && parsed.origin === appOrigin) {
        return;
      }
    } catch (_) {}
    event.preventDefault();
    const safeUrl = getSafeExternalUrl(url);
    if (safeUrl) {
      void shell.openExternal(safeUrl);
    }
  });

  mainWindow.on('closed', () => {
    mainWindow = null;
  });
}

ipcMain.handle('dialog:pickFolder', async () => {
  if (!mainWindow) return null;
  const result = await dialog.showOpenDialog(mainWindow, {
    properties: ['openDirectory'],
    title: 'Select Project Folder',
  });
  if (result.canceled || !result.filePaths.length) return null;
  return result.filePaths[0];
});

ipcMain.handle('app:getConfig', async () => {
  return {
    backendUrl: BACKEND_URL,
    platform: process.platform,
    isElectron: true,
  };
});

ipcMain.handle('shell:openExternal', async (_event, rawUrl) => {
  const safeUrl = getSafeExternalUrl(rawUrl);
  if (!safeUrl) return false;
  await shell.openExternal(safeUrl);
  return true;
});

ipcMain.handle('window:setTitleBarTheme', async (_event, payload) => {
  if (!mainWindow || !payload || typeof payload !== 'object') return false;
  const hexRe = /^#[0-9a-fA-F]{6}$/;
  const color = typeof payload.color === 'string' && hexRe.test(payload.color) ? payload.color : null;
  const symbolColor =
    typeof payload.symbolColor === 'string' && hexRe.test(payload.symbolColor) ? payload.symbolColor : null;
  try {
    if (color) {
      mainWindow.setBackgroundColor(color);
    }
    if (process.platform === 'win32' && typeof mainWindow.setTitleBarOverlay === 'function' && color && symbolColor) {
      mainWindow.setTitleBarOverlay({ color, symbolColor, height: 40 });
    }
    return true;
  } catch (_) {
    return false;
  }
});

app.whenReady().then(async () => {
  await ensureBackendRunning();
  createWindow();

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createWindow();
    }
  });
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') {
    app.quit();
  }
});

app.on('will-quit', () => {
  if (uiServer) {
    try {
      uiServer.close();
    } catch (_) {}
    uiServer = null;
  }
  if (backendProcess) {
    try {
      if (process.platform === 'win32' && backendProcess.pid) {
        execFileSync('taskkill', ['/pid', String(backendProcess.pid), '/T', '/F'], {
          stdio: 'ignore',
          windowsHide: true,
        });
      } else {
        backendProcess.kill();
      }
    } catch (_) {}
    backendProcess = null;
  }
});
