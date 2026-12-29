const { app, BrowserWindow, ipcMain, dialog, shell } = require('electron');
const path = require('path');
const fs = require('fs');
const http = require('http');
const { spawn } = require('child_process');

const BACKEND_HOST = '127.0.0.1';
const BACKEND_PORT = 8000;
const BACKEND_URL = `http://${BACKEND_HOST}:${BACKEND_PORT}`;

let mainWindow = null;
let backendProcess = null;
let uiServer = null;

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
      res.writeHead(200, { 'Content-Type': MIME_TYPES[ext] || 'application/octet-stream' });
      fs.createReadStream(target).pipe(res);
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

  backendProcess.stdout.on('data', (d) => {
    process.stdout.write(`[backend] ${d.toString()}`);
  });
  backendProcess.stderr.on('data', (d) => {
    process.stderr.write(`[backend] ${d.toString()}`);
  });
  backendProcess.on('exit', () => {
    backendProcess = null;
  });

  // Poll until Django is accepting connections (up to 15s)
  for (let i = 0; i < 30; i++) {
    if (await isBackendAlive()) {
      return true;
    }
    await new Promise((r) => setTimeout(r, 500));
  }
  return false;
}

async function createWindow() {
  const isWindows = process.platform === 'win32';
  mainWindow = new BrowserWindow({
    width: 1440,
    height: 920,
    minWidth: 1024,
    minHeight: 680,
    backgroundColor: '#262624',
    title: 'Circle',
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
  if (devUrl) {
    await mainWindow.loadURL(devUrl);
  } else {
    const localUiUrl = await startLocalUiServer();
    await mainWindow.loadURL(localUiUrl);
  }

  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (url.startsWith('http://') || url.startsWith('https://')) {
      shell.openExternal(url);
    }
    return { action: 'deny' };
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
      backendProcess.kill();
    } catch (_) {}
    backendProcess = null;
  }
});
