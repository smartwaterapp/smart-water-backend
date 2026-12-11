// PyezPulse Cloud WhatsApp Gateway (Baileys Engine)
const express = require('express');
const cors = require('cors');
const { default: makeWASocket, useMultiFileAuthState, DisconnectReason, fetchLatestBaileysVersion } = require('@whiskeysockets/baileys');
const pino = require('pino');
const QRCode = require('qrcode');
const path = require('path');
const fs = require('fs');

const app = express();
app.use(cors());
app.use(express.json());

const PORT = process.env.PORT || 3000;
const AUTH_DIR = process.env.AUTH_DIR || path.join(__dirname, 'auth_info');

if (!fs.existsSync(AUTH_DIR)) {
  fs.mkdirSync(AUTH_DIR, { recursive: true });
}

let sock = null;
let qrCodeBase64 = null;
let isConnected = false;
let clientStatus = 'Initializing...';
let connectedPhone = null;

// Daily Quota Tracking (In-memory & auto reset at midnight)
let dailyQuota = {
  date: new Date().toISOString().split('T')[0],
  limit: 100,
  sent: 0
};

function checkAndResetDailyQuota() {
  const today = new Date().toISOString().split('T')[0];
  if (dailyQuota.date !== today) {
    dailyQuota.date = today;
    dailyQuota.sent = 0;
    console.log(`[PyezPulse Gateway] Quota automatically reset for new day: ${today}`);
  }
}

const BACKUP_URL = (process.env.BACKUP_URL || 'https://smart-water-backend-lunv.onrender.com').replace(/\/$/, '');
const BACKUP_KEY = process.env.WA_BACKUP_KEY || 'pyezen_wa_backup';
let backupTimer = null;
let authRestored = false;

async function restoreAuthFromBackend() {
  if (authRestored) return;
  authRestored = true;
  const credsPath = path.join(AUTH_DIR, 'creds.json');
  if (fs.existsSync(credsPath)) return;
  try {
    const res = await fetch(`${BACKUP_URL}/api/whatsapp/auth-backup?key=${encodeURIComponent(BACKUP_KEY)}`);
    if (!res.ok) return;
    const data = await res.json();
    const files = data.files || {};
    const names = Object.keys(files);
    if (names.length === 0) return;
    for (const name of names) {
      if (name.includes('/') || name.includes('\\') || name.includes('..')) continue;
      fs.writeFileSync(path.join(AUTH_DIR, name), Buffer.from(files[name], 'base64'));
    }
    console.log(`[PyezPulse Gateway] Restored ${names.length} auth files from backend backup.`);
  } catch (err) {
    console.error('[PyezPulse Gateway] Auth restore skipped:', err.message);
  }
}

async function backupAuthToBackend() {
  try {
    if (!fs.existsSync(AUTH_DIR)) return;
    const files = {};
    for (const name of fs.readdirSync(AUTH_DIR)) {
      const full = path.join(AUTH_DIR, name);
      if (fs.statSync(full).isFile()) {
        files[name] = fs.readFileSync(full).toString('base64');
      }
    }
    if (!files['creds.json']) return;
    await fetch(`${BACKUP_URL}/api/whatsapp/auth-backup?key=${encodeURIComponent(BACKUP_KEY)}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ files })
    });
    console.log(`[PyezPulse Gateway] Backed up ${Object.keys(files).length} auth files to backend.`);
  } catch (err) {
    console.error('[PyezPulse Gateway] Auth backup failed:', err.message);
  }
}

function scheduleAuthBackup() {
  if (backupTimer) clearTimeout(backupTimer);
  backupTimer = setTimeout(backupAuthToBackend, 5000);
}

async function startWhatsAppSocket() {
  try {
    await restoreAuthFromBackend();
    const { state, saveCreds } = await useMultiFileAuthState(AUTH_DIR);
    const { version } = await fetchLatestBaileysVersion();

    sock = makeWASocket({
      version,
      auth: state,
      logger: pino({ level: 'silent' }),
      printQRInTerminal: false,
      browser: ['Ubuntu', 'Chrome', '20.0.04']
    });

    sock.ev.on('creds.update', async () => {
      await saveCreds();
      scheduleAuthBackup();
    });

    sock.ev.on('connection.update', async (update) => {
      const { connection, lastDisconnect, qr } = update;

      if (qr) {
        try {
          qrCodeBase64 = await QRCode.toDataURL(qr);
          isConnected = false;
          clientStatus = 'Scan QR Code';
          console.log('[PyezPulse Gateway] Fresh QR code generated!');
        } catch (err) {
          console.error('[PyezPulse Gateway] QR code generation error:', err);
        }
      }

      if (connection === 'close') {
        isConnected = false;
        const statusCode = lastDisconnect?.error?.output?.statusCode;
        const shouldReconnect = statusCode !== DisconnectReason.loggedOut;
        console.log(`[PyezPulse Gateway] Connection closed (status: ${statusCode}), reconnecting:`, shouldReconnect);

        if (shouldReconnect) {
          clientStatus = 'Reconnecting...';
          setTimeout(startWhatsAppSocket, 3000);
        } else {
          clientStatus = 'Logged Out';
          qrCodeBase64 = null;
          connectedPhone = null;
          // Clear session files if logged out
          try {
            fs.rmSync(AUTH_DIR, { recursive: true, force: true });
            fs.mkdirSync(AUTH_DIR, { recursive: true });
          } catch (e) {}
        }
      } else if (connection === 'open') {
        isConnected = true;
        qrCodeBase64 = null;
        connectedPhone = sock.user?.id ? sock.user.id.split(':')[0] : 'Unknown';
        clientStatus = 'Connected';
        console.log(`[PyezPulse Gateway] 🚀 WhatsApp Connected successfully! Phone: ${connectedPhone}`);
      }
    });
  } catch (err) {
    console.error('[PyezPulse Gateway] Socket startup error:', err);
    setTimeout(startWhatsAppSocket, 5000);
  }
}

// 1. Health check & status
app.get('/', (req, res) => {
  checkAndResetDailyQuota();
  res.json({
    service: 'PyezPulse Cloud WhatsApp Gateway',
    version: '1.0.0',
    status: clientStatus,
    ready: isConnected,
    phone: connectedPhone,
    daily_sent: dailyQuota.sent,
    daily_limit: dailyQuota.limit,
    daily_remaining: Math.max(0, dailyQuota.limit - dailyQuota.sent)
  });
});

// 2. Status & QR endpoint
app.get('/api/status', (req, res) => {
  checkAndResetDailyQuota();
  res.json({
    engine: 'Baileys',
    ready: isConnected,
    status: clientStatus,
    phone: connectedPhone,
    qrImage: qrCodeBase64,
    daily_sent: dailyQuota.sent,
    daily_limit: dailyQuota.limit,
    daily_remaining: Math.max(0, dailyQuota.limit - dailyQuota.sent)
  });
});

// 3. Clear session / Logout endpoint
app.post('/api/logout', (req, res) => {
  try {
    if (sock) {
      try { sock.logout(); } catch (e) {}
    }
    fs.rmSync(AUTH_DIR, { recursive: true, force: true });
    fs.mkdirSync(AUTH_DIR, { recursive: true });
    isConnected = false;
    connectedPhone = null;
    clientStatus = 'Logged Out';
    qrCodeBase64 = null;
    setTimeout(startWhatsAppSocket, 1000);
    return res.json({ success: true, message: 'Logged out successfully. New QR will be generated.' });
  } catch (err) {
    return res.status(500).json({ success: false, error: err.message });
  }
});

// 4. Send Message Endpoint (100 msgs/day enforced)
app.post('/api/send', async (req, res) => {
  checkAndResetDailyQuota();

  if (dailyQuota.sent >= dailyQuota.limit) {
    return res.status(429).json({
      success: false,
      error: `Daily limit of ${dailyQuota.limit} messages reached! It resets automatically tomorrow.`
    });
  }

  if (!isConnected || !sock) {
    return res.status(503).json({
      success: false,
      error: 'WhatsApp is not connected. Please scan the QR code first.'
    });
  }

  const { phone, message } = req.body;
  if (!phone || !message) {
    return res.status(400).json({ success: false, error: 'Phone and message required.' });
  }

  try {
    const cleanNumber = phone.replace(/[^\d]/g, '');
    const jid = `${cleanNumber}@s.whatsapp.net`;

    console.log(`[PyezPulse Gateway] Sending to ${jid}...`);
    const result = await sock.sendMessage(jid, { text: message });

    dailyQuota.sent += 1;

    console.log(`[PyezPulse Gateway] Delivered to ${cleanNumber}! (${dailyQuota.sent}/${dailyQuota.limit} today)`);

    return res.json({
      success: true,
      messageId: result?.key?.id || 'delivered',
      daily_sent: dailyQuota.sent,
      daily_limit: dailyQuota.limit,
      daily_remaining: Math.max(0, dailyQuota.limit - dailyQuota.sent)
    });
  } catch (err) {
    console.error(`[PyezPulse Gateway] Error sending message:`, err);
    return res.status(500).json({ success: false, error: err.message });
  }
});

// Start listener and WhatsApp engine
app.listen(PORT, () => {
  console.log(`[PyezPulse Gateway] Server listening on port ${PORT}`);
  startWhatsAppSocket();
});
