from fastapi import FastAPI, Depends, HTTPException, Query, Form as FastForm, UploadFile, File
from sqlalchemy.orm import Session
from typing import Optional, List
import hashlib
import models
from database import engine, get_db
from pydantic import BaseModel
from datetime import datetime

import time
import urllib.request
import json

# Create database tables
models.Base.metadata.create_all(bind=engine)
try:
    import whatsapp_models
    whatsapp_models.Base.metadata.create_all(bind=engine)
except Exception as e:
    print(f"WhatsApp tables init notice: {e}")

from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi import Request

app = FastAPI(title="Smart Water Backend (ThingSpeak Clone)")

# ===== DASHBOARD ADMIN PASSWORD CONFIGURATION =====
import os
DASHBOARD_PASSWORD = os.getenv("DASHBOARD_PASSWORD", "pyezen")
DASHBOARD_COOKIE_NAME = "sw_dash_auth"
DASHBOARD_COOKIE_VALUE = "authenticated_admin_session"

def is_dashboard_authenticated(request: Request) -> bool:
    return request.cookies.get(DASHBOARD_COOKIE_NAME) == DASHBOARD_COOKIE_VALUE

def get_login_html(error: str = ""):
    error_banner = f'<div style="background:#fee2e2;color:#991b1b;padding:10px;border-radius:6px;margin-bottom:15px;font-size:14px;border:1px solid #f87171;">⚠️ {error}</div>' if error else ''
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Login - Smart Water Dashboard</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #f1f5f9; display: flex; align-items: center; justify-content: center; min-height: 80vh; margin: 0; padding: 20px; }}
  .login-card {{ background: white; padding: 30px; border-radius: 12px; box-shadow: 0 4px 15px rgba(0,0,0,0.08); width: 100%; max-width: 380px; text-align: center; }}
  h2 {{ color: #0f172a; margin-top: 0; margin-bottom: 8px; font-size: 22px; }}
  p {{ color: #64748b; font-size: 14px; margin-bottom: 24px; }}
  input[type="password"] {{ width: 100%; box-sizing: border-box; padding: 12px; border: 1.5px solid #cbd5e1; border-radius: 8px; font-size: 15px; margin-bottom: 16px; text-align: center; }}
  input[type="password"]:focus {{ outline: none; border-color: #2563eb; }}
  button {{ width: 100%; background: #2563eb; color: white; border: none; padding: 12px; border-radius: 8px; font-size: 16px; font-weight: bold; cursor: pointer; transition: 0.2s; }}
  button:hover {{ background: #1d4ed8; }}
</style>
</head>
<body>
<div class="login-card">
  <h2>🔒 Dashboard Access</h2>
  <p>Please enter the dashboard password to view and manage channels.</p>
  {error_banner}
  <form method="POST" action="/login">
    <input type="password" name="password" placeholder="Enter Dashboard Password" required autofocus>
    <button type="submit">Unlock Dashboard</button>
  </form>
</div>
</body>
</html>"""

@app.get('/login', response_class=HTMLResponse, tags=['Dashboard'])
def login_page(request: Request):
    if is_dashboard_authenticated(request):
        return RedirectResponse(url="/", status_code=303)
    return get_login_html()

@app.post('/login', tags=['Dashboard'])
def login_post(password: str = FastForm(...)):
    if password == DASHBOARD_PASSWORD:
        response = RedirectResponse(url="/", status_code=303)
        response.set_cookie(
            key=DASHBOARD_COOKIE_NAME,
            value=DASHBOARD_COOKIE_VALUE,
            httponly=True,
            max_age=86400 * 30, # 30 days
            samesite="lax"
        )
        return response
    return HTMLResponse(get_login_html("Invalid password! Please try again."), status_code=401)

@app.get('/logout', tags=['Dashboard'])
def logout():
    response = RedirectResponse(url="/login", status_code=303)
    response.delete_cookie(DASHBOARD_COOKIE_NAME)
    return response

@app.get('/', response_class=HTMLResponse, tags=['Dashboard'])
def web_dashboard(request: Request, db: Session = Depends(get_db)):
    if not is_dashboard_authenticated(request):
        return RedirectResponse(url="/login", status_code=303)

    channels = db.query(models.Channel).all()
    html = """<html><head><title>Smart Water Dashboard</title>
<style>
body{font-family:sans-serif;padding:20px;background:#f4f4f9;}
.header-bar{display:flex;justify-content:space-between;align-items:center;margin-bottom:20px;}
.logout-btn{background:#e53935;color:white;text-decoration:none;padding:8px 16px;border-radius:6px;font-size:14px;font-weight:bold;}
.card{background:white;padding:20px;margin-bottom:15px;border-radius:8px;box-shadow:0 2px 5px rgba(0,0,0,0.1);position:relative;}
input,button{padding:8px 12px;margin:4px;border-radius:4px;border:1px solid #ccc;}
button{background:#4CAF50;color:white;border:none;cursor:pointer;}
.btn-delete{background:#e53935;color:white;border:none;cursor:pointer;padding:8px 14px;border-radius:4px;font-weight:bold;}
.btn-delete:hover{background:#b71c1c;}
.btn-clear{background:#fb8c00;color:white;border:none;cursor:pointer;padding:8px 14px;border-radius:4px;font-weight:bold;}
.btn-clear:hover{background:#e65100;}
.actions-row{display:flex;gap:10px;align-items:center;margin-top:10px;}
.form-card{background:#e8f5e9;padding:20px;margin-bottom:20px;border-radius:8px;}
label{font-weight:bold;margin-right:8px;}
</style></head><body>
<div class="header-bar">
  <h1>💧 Smart Water Web Dashboard</h1>
  <a href="/logout" class="logout-btn">🔒 Logout</a>
</div>
<div class="form-card"><h2>➕ Create New Channel</h2>
<form method="POST" action="/channels/create">
<label>Name:</label><input type="text" name="name" required placeholder="My Channel"><br>
<label>ID (optional):</label><input type="number" name="id" placeholder="Auto"><br>
<label>Write Key (optional):</label><input type="text" name="write_api_key" placeholder="Auto"><br>
<label>Read Key (optional):</label><input type="text" name="read_api_key" placeholder="Auto"><br>
<button type="submit">Create Channel</button>
</form></div>"""
    ota_releases = db.query(models.FirmwareRelease).all()
    html += """<div class="form-card" style="background:#e0f2fe;"><h2>📡 Wireless OTA Firmware Manager</h2>
<form method="POST" action="/ota/upload" enctype="multipart/form-data">
<label>Device Type:</label><select name="device_type" style="padding:8px;border-radius:4px;border:1px solid #ccc;">
  <option value="ota_test">ota_test</option>
  <option value="dual_motor">dual_motor</option>
  <option value="roof_sensors">roof_sensors</option>
  <option value="yousvin8_tank">yousvin8_tank</option>
</select>
<label>Version:</label><input type="text" name="version" required placeholder="1.0.1">
<label>Firmware (.bin):</label><input type="file" name="file" accept=".bin" required>
<button type="submit" style="background:#0284c7;">Upload Firmware</button>
</form>"""
    if ota_releases:
        html += "<ul>"
        for rel in ota_releases:
            html += f"<li><b>{rel.device_type}</b>: v{rel.version} ({rel.size_bytes} bytes, {rel.filename}) - Updated {rel.updated_at.strftime('%Y-%m-%d %H:%M UTC')}</li>"
        html += "</ul>"
    html += "</div>"
    if not channels:
        html += '<p>No channels found.</p>'
    from sqlalchemy import func
    counts_by_ch = dict(
        db.query(models.Feed.channel_id, func.count(models.Feed.id))
        .group_by(models.Feed.channel_id)
        .all()
    )
    for c in channels:
        feed_count = counts_by_ch.get(c.id, 0)
        html += f'<div class="card"><h2>{c.name} (ID: {c.id})</h2>'
        html += f'<p><b>Read Key:</b> <code>{c.read_api_key}</code></p>'
        html += f'<p><b>Write Key:</b> <code>{c.write_api_key}</code></p>'
        html += f'<p><b>Total Feeds:</b> {feed_count}</p>'
        html += f'<a href="/channels/{c.id}/feeds.json?api_key={c.read_api_key}&results=5" target="_blank">View Data (JSON)</a>'
        html += '<div class="actions-row">'
        html += f'<form method="POST" action="/channels/{c.id}/clear" onsubmit="return confirm(\'Are you sure you want to clear all feed data for {c.name} (ID: {c.id})?\');" style="display:inline;">'
        html += '<button type="submit" class="btn-clear">🧹 Clear Data</button></form>'
        html += f'<form method="POST" action="/channels/{c.id}/delete" onsubmit="return confirm(\'Are you sure you want to completely DELETE channel {c.name} (ID: {c.id}) and all its data?\');" style="display:inline;">'
        html += '<button type="submit" class="btn-delete">🗑️ Delete Channel</button></form>'
        html += '</div></div>'
    html += '</body></html>'
    return html

@app.post('/channels/create', tags=['Management'])
def create_channel_form(
    request: Request,
    name: str = FastForm(...),
    id: Optional[int] = FastForm(None),
    write_api_key: Optional[str] = FastForm(None),
    read_api_key: Optional[str] = FastForm(None),
    db: Session = Depends(get_db)
):
    if not is_dashboard_authenticated(request):
        return RedirectResponse(url="/login", status_code=303)
    kwargs = {"name": name}
    if id is not None and id > 0:
        existing = db.query(models.Channel).filter(models.Channel.id == id).first()
        if existing:
            return HTMLResponse(f"<h2>Error: Channel {id} already exists!</h2><a href='/'>Go Back</a>", status_code=409)
        kwargs["id"] = id
    if write_api_key and write_api_key.strip():
        kwargs["write_api_key"] = write_api_key.strip()
    if read_api_key and read_api_key.strip():
        kwargs["read_api_key"] = read_api_key.strip()
    db_channel = models.Channel(**kwargs)
    db.add(db_channel)
    db.commit()
    return RedirectResponse(url="/", status_code=303)

@app.post('/channels/{channel_id}/delete', tags=['Management'])
def delete_channel_form(channel_id: int, request: Request, db: Session = Depends(get_db)):
    if not is_dashboard_authenticated(request):
        return RedirectResponse(url="/login", status_code=303)
    _LATEST_FEED_CACHE.pop(channel_id, None)
    db.query(models.Feed).filter(models.Feed.channel_id == channel_id).delete()
    channel = db.query(models.Channel).filter(models.Channel.id == channel_id).first()
    if channel:
        db.delete(channel)
        db.commit()
    return RedirectResponse(url="/", status_code=303)

@app.post('/channels/{channel_id}/clear', tags=['Management'])
def clear_channel_feeds(channel_id: int, request: Request, db: Session = Depends(get_db)):
    if not is_dashboard_authenticated(request):
        return RedirectResponse(url="/login", status_code=303)
    _LATEST_FEED_CACHE.pop(channel_id, None)
    db.query(models.Feed).filter(models.Feed.channel_id == channel_id).delete()
    db.commit()
    return RedirectResponse(url="/", status_code=303)

@app.delete('/channels/{channel_id}', tags=['Management'])
def delete_channel_api(channel_id: int, db: Session = Depends(get_db)):
    channel = db.query(models.Channel).filter(models.Channel.id == channel_id).first()
    if not channel:
        raise HTTPException(status_code=404, detail="Channel not found")
    _LATEST_FEED_CACHE.pop(channel_id, None)
    db.query(models.Feed).filter(models.Feed.channel_id == channel_id).delete()
    db.delete(channel)
    db.commit()
    return {"message": f"Channel {channel_id} deleted successfully"}

# -- In-memory cache of the latest feed per channel for O(1) instant reads/writes --
_LATEST_FEED_CACHE = {}

def _cache_feed(feed_obj):
    if not feed_obj:
        return None
    entry = {
        "id": feed_obj.id,
        "channel_id": feed_obj.channel_id,
        "created_at": feed_obj.created_at,
        "field1": feed_obj.field1,
        "field2": feed_obj.field2,
        "field3": feed_obj.field3,
        "field4": feed_obj.field4,
        "field5": feed_obj.field5,
        "field6": feed_obj.field6,
        "field7": feed_obj.field7,
        "field8": feed_obj.field8,
    }
    _LATEST_FEED_CACHE[feed_obj.channel_id] = entry
    return entry

# -- Seed known channels on startup so reads never 404 after a fresh deploy --
_SEED_CHANNELS = [
    {"id": 1, "name": "yousvin8 tank",         "write_api_key": "yousvin8",                "read_api_key": "elias gg"},
    {"id": 2, "name": "Smart Water Channel",  "write_api_key": "IPwXiTFSujeNNWd2HAMRfg", "read_api_key": "v_9jxuU6dHmXxNUsCdcERA"},
    {"id": 3, "name": "esp working",          "write_api_key": "esp",                    "read_api_key": "working"},
    {"id": 4, "name": "pyezdoor",               "write_api_key": "pyez",                    "read_api_key": "door"},
    {"id": 5, "name": "Tita Motor 1",          "write_api_key": "TITA_M1_WRITE",          "read_api_key": "TITA_M1_READ"},
    {"id": 6, "name": "Tita Motor 2",          "write_api_key": "TITA_M2_WRITE",          "read_api_key": "TITA_M2_READ"},
    {"id": 8, "name": "Mafia Game Sync",       "write_api_key": "MAFIA_WRITE_KEY",        "read_api_key": "MAFIA_READ_KEY"},
    {"id": 9, "name": "Pyezpulse",             "write_api_key": "pyezpulse_w",             "read_api_key": "pulse"},
    {"id": 10, "name": "pyezdoor3",            "write_api_key": "pyez3",                   "read_api_key": "door3"},
    {"id": 11, "name": "app version",          "write_api_key": "app",                     "read_api_key": "updater"},
    {"id": 123456, "name": "scool bell",       "write_api_key": "write",                   "read_api_key": "read"},
    {"id": 712014, "name": "pyezen portal",    "write_api_key": "most",                    "read_api_key": "important"},
]

def cleanup_old_feeds(db: Session, max_age_days: int = 2):
    """
    Feed auto-deletion is permanently disabled to preserve full chart history,
    channel calibration settings, and motor automation configurations.
    """
    pass

@app.on_event("startup")
def startup_init():
    from database import SessionLocal
    from sqlalchemy import text
    db = SessionLocal()
    try:
        # 1. Ensure high-speed composite indexes exist on feeds table (critical for 500k+ rows)
        try:
            db.execute(text("CREATE INDEX IF NOT EXISTS idx_feeds_channel_id_id ON feeds (channel_id, id DESC);"))
            db.execute(text("CREATE INDEX IF NOT EXISTS idx_feeds_channel_created_at ON feeds (channel_id, created_at DESC);"))
            db.commit()
            print("Database indexes verified/created on feeds table.")
        except Exception as idx_err:
            db.rollback()
            print(f"Index creation notice: {idx_err}")

        # 2. Seed/update channels
        for ch in _SEED_CHANNELS:
            exists = db.query(models.Channel).filter(models.Channel.id == ch["id"]).first()
            if not exists:
                db.add(models.Channel(**ch))
            else:
                exists.name = ch["name"]
                exists.write_api_key = ch["write_api_key"]
                exists.read_api_key = ch["read_api_key"]
        db.commit()
        print(f"Seeded/Updated {len(_SEED_CHANNELS)} channels")

        # 3. Ensure Channel 2 has default motor & alert settings if empty or missing after fresh deploy
        ch2_latest = (
            db.query(models.Feed)
            .filter(models.Feed.channel_id == 2)
            .order_by(models.Feed.id.desc())
            .first()
        )
        if not ch2_latest:
            seed_feed = models.Feed(
                channel_id=2,
                field1="24.0:20.0:25.0",
                field2="2",
                field3="50:95",
                field4="0;0;0",
                field5="2",
                field6="50:85",
                field7="4;0;02:53pm",
                field8="1:20:<=:0778461996",
            )
            db.add(seed_feed)
            db.commit()
        elif ch2_latest.field2 is None or ch2_latest.field5 is None:
            if ch2_latest.field2 is None: ch2_latest.field2 = "2"
            if ch2_latest.field3 is None: ch2_latest.field3 = "50:95"
            if ch2_latest.field4 is None: ch2_latest.field4 = "0;0;0"
            if ch2_latest.field5 is None: ch2_latest.field5 = "2"
            if ch2_latest.field6 is None: ch2_latest.field6 = "50:85"
            if ch2_latest.field7 is None: ch2_latest.field7 = "4;0;02:53pm"
            if ch2_latest.field8 is None: ch2_latest.field8 = "1:20:<=:0778461996"
            db.commit()

        # 3b. Ensure Channel 11 (app version) and Channel 712014 (pyezen portal) have initial feeds if empty
        if not db.query(models.Feed).filter(models.Feed.channel_id == 11).first():
            db.add(models.Feed(channel_id=11, field1="3.44.11"))
            db.commit()
        if not db.query(models.Feed).filter(models.Feed.channel_id == 712014).first():
            db.add(models.Feed(channel_id=712014, field1="smartwater: admin,tita o khalo,yousvin8"))
            db.commit()

        # 4. Pre-warm latest feed cache for each channel using index
        all_channels = db.query(models.Channel).all()
        for ch_obj in all_channels:
            latest = (
                db.query(models.Feed)
                .filter(models.Feed.channel_id == ch_obj.id)
                .order_by(models.Feed.id.desc())
                .first()
            )
            if latest:
                _cache_feed(latest)
        print(f"Pre-warmed latest feed cache for {len(_LATEST_FEED_CACHE)} channels.")
    except Exception as e:
        db.rollback()
        print(f"Startup initialization error: {e}")
    finally:
        db.close()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# --- Pydantic Schemas for API responses ---
class ChannelCreate(BaseModel):
    name: str
    description: Optional[str] = None
    id: Optional[int] = None
    write_api_key: Optional[str] = None
    read_api_key: Optional[str] = None

class FeedResponse(BaseModel):
    created_at: datetime
    entry_id: int
    field1: Optional[str] = None
    field2: Optional[str] = None
    field3: Optional[str] = None
    field4: Optional[str] = None
    field5: Optional[str] = None
    field6: Optional[str] = None
    field7: Optional[str] = None
    field8: Optional[str] = None

    class Config:
        from_attributes = True

# --- Management Endpoints ---
@app.post("/channels", tags=["Management"])
def create_channel(channel: ChannelCreate, db: Session = Depends(get_db)):
    kwargs = {"name": channel.name, "description": channel.description}
    if channel.id is not None:
        existing = db.query(models.Channel).filter(models.Channel.id == channel.id).first()
        if existing:
            raise HTTPException(status_code=409, detail=f"Channel {channel.id} already exists")
        kwargs["id"] = channel.id
    if channel.write_api_key:
        kwargs["write_api_key"] = channel.write_api_key
    if channel.read_api_key:
        kwargs["read_api_key"] = channel.read_api_key
    db_channel = models.Channel(**kwargs)
    db.add(db_channel)
    db.commit()
    db.refresh(db_channel)
    return {
        "channel_id": db_channel.id,
        "name": db_channel.name,
        "write_api_key": db_channel.write_api_key,
        "read_api_key": db_channel.read_api_key
    }

# --- ThingSpeak Compatible Endpoints ---

import smtplib
from email.message import EmailMessage

last_alarm_time = {"tank1": 0, "tank3": 0}

# ===== GMAIL CONFIGURATION =====
GMAIL_SENDER = "the.smart.water.app@gmail.com"
GMAIL_APP_PASSWORD = "lhdmvbptobgzjapa"

def send_email_alarm(target_email, tank_name, percentage):
    if not target_email or target_email == "none": return
    if GMAIL_SENDER == "the.smart.water.app@gmail.com":
        print("Gmail not configured! Cannot send email.")
        return
        
    msg = EmailMessage()
    msg.set_content(f"URGENT ALARM: {tank_name} water level is critically low! (Currently at {percentage}%)\n\nPlease turn on the pump.")
    msg['Subject'] = f"Water Alarm: {tank_name} is Low!"
    msg['From'] = GMAIL_SENDER
    msg['To'] = target_email

    try:
        server = smtplib.SMTP_SSL('smtp.gmail.com', 465)
        server.login(GMAIL_SENDER, GMAIL_APP_PASSWORD)
        server.send_message(msg)
        server.quit()
        print(f"Email successfully sent to {target_email}!")
    except Exception as e:
        print("Failed to send email:", e)

@app.get("/update", tags=["Data Update"])
def update_channel(
    api_key: str,
    field1: Optional[str] = None,
    field2: Optional[str] = None,
    field3: Optional[str] = None,
    field4: Optional[str] = None,
    field5: Optional[str] = None,
    field6: Optional[str] = None,
    field7: Optional[str] = None,
    field8: Optional[str] = None,
    db: Session = Depends(get_db)
):
    _keep_wa_gateway_awake()
    try:
        channel = db.query(models.Channel).filter(models.Channel.write_api_key == api_key).first()
        if not channel:
            if api_key == "yousvin8":
                ch1 = db.query(models.Channel).filter(models.Channel.id == 1).first()
                if ch1:
                    ch1.write_api_key = "yousvin8"
                    ch1.read_api_key = "elias gg"
                    ch1.name = "yousvin8 tank"
                    db.commit()
                    db.refresh(ch1)
                    channel = ch1
                else:
                    channel = models.Channel(id=1, name="yousvin8 tank", write_api_key="yousvin8", read_api_key="elias gg")
                    db.add(channel)
                    try: db.commit(); db.refresh(channel)
                    except: db.rollback(); channel = db.query(models.Channel).filter(models.Channel.write_api_key == api_key).first()
            elif api_key == "IPwXiTFSujeNNWd2HAMRfg":
                channel = models.Channel(id=2, name="Smart Water Channel", write_api_key="IPwXiTFSujeNNWd2HAMRfg", read_api_key="v_9jxuU6dHmXxNUsCdcERA")
                db.add(channel)
                try:
                    db.commit()
                    db.refresh(channel)
                except:
                    db.rollback()
                    channel = db.query(models.Channel).filter(models.Channel.write_api_key == api_key).first()
            elif api_key == "esp":
                channel = models.Channel(id=3, name="esp working", write_api_key="esp", read_api_key="working")
                db.add(channel)
                try: db.commit(); db.refresh(channel)
                except: db.rollback(); channel = db.query(models.Channel).filter(models.Channel.write_api_key == api_key).first()
            elif api_key == "MOTOR_WRITE_KEY":
                channel = models.Channel(id=3, name="Tank 3 Motor Channel", write_api_key="MOTOR_WRITE_KEY", read_api_key="MOTOR_READ_KEY")
                db.add(channel)
                try: db.commit(); db.refresh(channel)
                except: db.rollback(); channel = db.query(models.Channel).filter(models.Channel.write_api_key == api_key).first()
            elif api_key == "TITA_WRITE_KEY":
                channel = models.Channel(id=4, name="Tita Main Tanks", write_api_key="TITA_WRITE_KEY", read_api_key="TITA_READ_KEY")
                db.add(channel)
                try: db.commit(); db.refresh(channel)
                except: db.rollback(); channel = db.query(models.Channel).filter(models.Channel.write_api_key == api_key).first()
            elif api_key == "TITA_M1_WRITE":
                channel = models.Channel(id=5, name="Tita Motor 1", write_api_key="TITA_M1_WRITE", read_api_key="TITA_M1_READ")
                db.add(channel)
                try: db.commit(); db.refresh(channel)
                except: db.rollback(); channel = db.query(models.Channel).filter(models.Channel.write_api_key == api_key).first()
            elif api_key == "TITA_M2_WRITE":
                channel = models.Channel(id=6, name="Tita Motor 2", write_api_key="TITA_M2_WRITE", read_api_key="TITA_M2_READ")
                db.add(channel)
                try: db.commit(); db.refresh(channel)
                except: db.rollback(); channel = db.query(models.Channel).filter(models.Channel.write_api_key == api_key).first()
            elif api_key == "TANK1_M_WRITE":
                channel = models.Channel(id=7, name="Tank 1 Motor Channel", write_api_key="TANK1_M_WRITE", read_api_key="TANK1_M_READ")
                db.add(channel)
                try: db.commit(); db.refresh(channel)
                except: db.rollback(); channel = db.query(models.Channel).filter(models.Channel.write_api_key == api_key).first()
            elif api_key == "MAFIA_WRITE_KEY":
                channel = models.Channel(id=8, name="Mafia Game Sync", write_api_key="MAFIA_WRITE_KEY", read_api_key="MAFIA_READ_KEY")
                db.add(channel)
                try: db.commit(); db.refresh(channel)
                except: db.rollback(); channel = db.query(models.Channel).filter(models.Channel.write_api_key == api_key).first()
            elif api_key == "pyez":
                channel = models.Channel(id=4, name="pyezdoor", write_api_key="pyez", read_api_key="door")
                db.add(channel)
                try: db.commit(); db.refresh(channel)
                except: db.rollback(); channel = db.query(models.Channel).filter(models.Channel.write_api_key == api_key).first()
            elif api_key == "write":
                channel = models.Channel(id=123456, name="scool bell", write_api_key="write", read_api_key="read")
                db.add(channel)
                try: db.commit(); db.refresh(channel)
                except: db.rollback(); channel = db.query(models.Channel).filter(models.Channel.write_api_key == api_key).first()
            else:
                raise HTTPException(status_code=400, detail="Invalid API Key")

        # Inherit omitted fields in O(1) from cache (fallback to indexed PK query on cache miss)
        cached_prev = _LATEST_FEED_CACHE.get(channel.id)
        if cached_prev is None:
            prev_feed_obj = (
                db.query(models.Feed)
                .filter(models.Feed.channel_id == channel.id)
                .order_by(models.Feed.id.desc())
                .first()
            )
            cached_prev = _cache_feed(prev_feed_obj)

        if cached_prev:
            if field1 is None: field1 = cached_prev["field1"]
            if field2 is None: field2 = cached_prev["field2"]
            if field3 is None: field3 = cached_prev["field3"]
            if field4 is None: field4 = cached_prev["field4"]
            if field5 is None: field5 = cached_prev["field5"]
            if field6 is None: field6 = cached_prev["field6"]
            if field7 is None: field7 = cached_prev["field7"]
            if field8 is None: field8 = cached_prev["field8"]

        db_feed = models.Feed(
            channel_id=channel.id, field1=field1, field2=field2, field3=field3,
            field4=field4, field5=field5, field6=field6, field7=field7, field8=field8
        )
        db.add(db_feed)
        db.commit()
        _cache_feed(db_feed)

        # Non-blocking alarm logic using already-inherited field8 (zero extra DB queries)
        if (field1 is not None or field3 is not None) and field8:
            alarm_data = field8
            target_email = "none"
            threshold = 20.0

            parts = alarm_data.split("|")
            if len(parts) == 2:
                target_email = parts[0]
                try: threshold = float(parts[1])
                except: pass

            if target_email != "none" and "@" in target_email:
                import datetime as dt_module
                import threading
                if field1 is not None:
                    try:
                        pct1 = float(field1)
                        if pct1 < threshold:
                            now = dt_module.datetime.utcnow()
                            last = last_alarm_time.get("tank1")
                            if not last or (now - last).total_seconds() > 3600:
                                last_alarm_time["tank1"] = now
                                threading.Thread(target=send_email_alarm, args=(target_email, "Tank 1", pct1), daemon=True).start()
                    except: pass
                if field3 is not None:
                    try:
                        pct3 = float(field3)
                        if pct3 < threshold:
                            now = dt_module.datetime.utcnow()
                            last = last_alarm_time.get("tank3")
                            if not last or (now - last).total_seconds() > 3600:
                                last_alarm_time["tank3"] = now
                                threading.Thread(target=send_email_alarm, args=(target_email, "Tank 3", pct3), daemon=True).start()
                    except: pass

        return db_feed.id
        
    except Exception as e:
        import traceback
        print(traceback.format_exc())
        return str(traceback.format_exc())


@app.get("/channels/{channel_id}/feeds.json", tags=["Data Retrieval"])
def read_feeds(
    channel_id: int, 
    api_key: str, 
    results: int = 100,
    minutes: Optional[int] = None,
    db: Session = Depends(get_db)
):
    # Lookup by ID, or fallback to matching by read_api_key (supports channel 2 alias for channel 3211060)
    lookup_id = 2 if channel_id == 3211060 else channel_id
    channel = db.query(models.Channel).filter(models.Channel.id == lookup_id).first()
    if not channel and channel_id == 2:
        channel = db.query(models.Channel).filter(models.Channel.id == 3211060).first()
    if not channel:
        channel = db.query(models.Channel).filter(models.Channel.read_api_key == api_key).first()
        
    if not channel:
        raise HTTPException(status_code=404, detail="Channel not found")
        
    # Auto-repair channel 1 keys if accessed with 'elias gg'
    if channel.id == 1 and api_key == "elias gg" and channel.read_api_key != "elias gg":
        channel.read_api_key = "elias gg"
        channel.write_api_key = "yousvin8"
        channel.name = "yousvin8 tank"
        db.commit()

    if channel.read_api_key != api_key:
        raise HTTPException(status_code=403, detail="Invalid Read API Key")

    channel_meta = {
        "id": channel.id,
        "name": channel.name,
        "description": channel.description,
        "field1": channel.field1_name,
        "field2": channel.field2_name,
        "field3": channel.field3_name,
        "field4": channel.field4_name,
        "field5": channel.field5_name,
        "field6": channel.field6_name,
        "field7": channel.field7_name,
        "field8": channel.field8_name,
    }

    # Ultra-fast O(1) path for results=1 when cached
    if minutes is None and results == 1:
        cached = _LATEST_FEED_CACHE.get(channel.id)
        if cached is not None:
            return {
                "channel": channel_meta,
                "feeds": [
                    {
                        "created_at": cached["created_at"].isoformat() + "Z",
                        "entry_id": cached["id"],
                        "field1": cached["field1"],
                        "field2": cached["field2"],
                        "field3": cached["field3"],
                        "field4": cached["field4"],
                        "field5": cached["field5"],
                        "field6": cached["field6"],
                        "field7": cached["field7"],
                        "field8": cached["field8"],
                    }
                ],
            }

    query = db.query(models.Feed).filter(models.Feed.channel_id == channel.id)
    
    if minutes is not None and minutes > 0:
        import datetime as dt_module
        from sqlalchemy import func
        cutoff = dt_module.datetime.utcnow() - dt_module.timedelta(minutes=minutes)
        min_max = (
            db.query(func.min(models.Feed.id), func.max(models.Feed.id))
            .filter(models.Feed.channel_id == channel.id, models.Feed.created_at >= cutoff)
            .first()
        )
        if min_max and min_max[0] is not None and min_max[1] is not None:
            min_id, max_id = min_max[0], min_max[1]
            span = max_id - min_id
            step = max(1, span // 200)
            query = query.filter(models.Feed.id >= min_id)
            if step > 1:
                query = query.filter((models.Feed.id % step == 0) | (models.Feed.id == max_id))
            feeds = query.order_by(models.Feed.id.asc()).limit(250).all()
        else:
            feeds = []
    else:
        feeds = query.order_by(models.Feed.id.desc()).limit(results).all()
        if feeds:
            _cache_feed(feeds[0])
        feeds = list(reversed(feeds))
             
    return {
        "channel": channel_meta,
        "feeds": [
            {
                "created_at": feed.created_at.isoformat() + "Z",
                "entry_id": feed.id,
                "field1": feed.field1,
                "field2": feed.field2,
                "field3": feed.field3,
                "field4": feed.field4,
                "field5": feed.field5,
                "field6": feed.field6,
                "field7": feed.field7,
                "field8": feed.field8,
            } for feed in feeds
        ]
    }

@app.get("/channels/{channel_id}/fields/{field_id}/last.json", tags=["Data Retrieval"])
def read_last_field(
    channel_id: int,
    field_id: int,
    api_key: str,
    db: Session = Depends(get_db)
):
    if field_id < 1 or field_id > 8:
        raise HTTPException(status_code=400, detail="Invalid field ID (must be 1-8)")

    lookup_id = 2 if channel_id == 3211060 else channel_id
    channel = db.query(models.Channel).filter(models.Channel.id == lookup_id).first()
    if not channel:
        channel = db.query(models.Channel).filter(models.Channel.read_api_key == api_key).first()
    if not channel:
        return "-1"
        
    if channel.read_api_key != api_key:
        raise HTTPException(status_code=403, detail="-1")

    cached = _LATEST_FEED_CACHE.get(channel.id)
    if cached is None:
        feed = (
            db.query(models.Feed)
            .filter(models.Feed.channel_id == channel.id)
            .order_by(models.Feed.id.desc())
            .first()
        )
        cached = _cache_feed(feed)

    if not cached:
        return "-1"

    field_value = cached.get(f"field{field_id}")
    if field_value is None:
        return "-1"
    return str(field_value)


# ==========================================
# 🚀 PyezPulse WhatsApp Gateway Endpoints
# ==========================================

class WhatsAppSendRequest(BaseModel):
    to: str
    message: str
    api_key: Optional[str] = "pyezpulse_master_key"
    instance_id: Optional[str] = "instance193050"
    token: Optional[str] = "k29fx1k2eaq5wlcx"

@app.get("/api/whatsapp/quota", tags=["WhatsApp"])
def get_whatsapp_quota(api_key: str = "pyez", db: Session = Depends(get_db)):
    import whatsapp_service
    user = whatsapp_service.get_or_create_default_user(db, api_key=api_key)
    return {
        "status": "success",
        "username": user.username,
        "plan": user.plan_name,
        "daily_limit": user.daily_limit,
        "daily_sent": user.daily_sent,
        "daily_remaining": max(0, user.daily_limit - user.daily_sent),
        "last_reset_date": user.last_reset_date,
        "total_messages_sent": user.messages_sent,
        "is_active": user.is_active
    }

@app.post("/api/whatsapp/send", tags=["WhatsApp"])
def send_whatsapp_message(req: WhatsAppSendRequest, db: Session = Depends(get_db)):
    import whatsapp_service
    from whatsapp_models import WhatsAppMessageLog

    user = whatsapp_service.get_or_create_default_user(db, api_key=req.api_key or "pyez")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Subscription is inactive or suspended.")

    if user.daily_sent >= user.daily_limit:
        raise HTTPException(
            status_code=429,
            detail=f"Daily limit of {user.daily_limit} messages reached for today! It will automatically reset tomorrow."
        )

    try:
        dispatch_res = whatsapp_service.dispatch_whatsapp_message(
            to_number=req.to,
            message_text=req.message,
            instance_id=req.instance_id,
            token=req.token
        )
        # Increment daily counter & total sent
        user.daily_sent += 1
        user.messages_sent += 1
        log_entry = WhatsAppMessageLog(
            user_id=user.id,
            recipient=req.to,
            message=req.message,
            status="sent"
        )
        db.add(log_entry)
        db.commit()

        return {
            "status": "success",
            "gateway_response": dispatch_res,
            "daily_sent": user.daily_sent,
            "daily_limit": user.daily_limit,
            "daily_remaining": max(0, user.daily_limit - user.daily_sent)
        }
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"WhatsApp Dispatch Error: {str(e)}")

@app.get("/api/whatsapp/logs", tags=["WhatsApp"])
def get_whatsapp_logs(limit: int = 50, db: Session = Depends(get_db)):
    from whatsapp_models import WhatsAppMessageLog
    logs = db.query(WhatsAppMessageLog).order_by(WhatsAppMessageLog.created_at.desc()).limit(limit).all()
    return [{
        "id": l.id,
        "recipient": l.recipient,
        "message": l.message,
        "status": l.status,
        "created_at": l.created_at.isoformat() + "Z" if l.created_at else None
    } for l in logs]

_WA_RELAY_QUEUE: List[dict] = []
WA_GATEWAY_URL = os.environ.get("WA_GATEWAY_URL", "https://smart-water-backend-1.onrender.com").rstrip("/")
_LAST_WA_PING_TS = 0.0

def _keep_wa_gateway_awake():
    global _LAST_WA_PING_TS
    import time, threading, urllib.request
    now = time.time()
    if now - _LAST_WA_PING_TS < 300:
        return
    _LAST_WA_PING_TS = now
    def _ping():
        try:
            with urllib.request.urlopen(f"{WA_GATEWAY_URL}/api/status", timeout=5) as _:
                pass
        except Exception:
            pass
    threading.Thread(target=_ping, daemon=True).start()

class WhatsAppQueueRequest(BaseModel):
    phone: str
    message: str

@app.post("/api/whatsapp/queue", tags=["WhatsApp"])
def queue_whatsapp_relay(req: WhatsAppQueueRequest):
    if not req.phone.strip() or not req.message.strip():
        raise HTTPException(status_code=400, detail="phone and message required")

    # 1. Forward to Cloud Baileys Gateway (smart-water-backend-1.onrender.com)
    try:
        import urllib.request
        payload = json.dumps({"phone": req.phone.strip(), "message": req.message}).encode("utf-8")
        http_req = urllib.request.Request(
            f"{WA_GATEWAY_URL}/api/send",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(http_req, timeout=10) as resp:
            if resp.status == 200:
                return {"status": "sent_cloud_baileys", "pending": len(_WA_RELAY_QUEUE)}
    except Exception:
        pass

    # 2. Fallback to relay queue for PC Baileys poller
    _WA_RELAY_QUEUE.append({
        "phone": req.phone.strip(),
        "message": req.message,
        "created_at": datetime.utcnow().isoformat() + "Z",
    })
    if len(_WA_RELAY_QUEUE) > 100:
        del _WA_RELAY_QUEUE[:-100]
    return {"status": "queued", "pending": len(_WA_RELAY_QUEUE)}

@app.get("/api/whatsapp/gateway-status", tags=["WhatsApp"])
def get_whatsapp_gateway_status():
    try:
        import urllib.request
        with urllib.request.urlopen(f"{WA_GATEWAY_URL}/api/status", timeout=5) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        return {"ready": False, "status": f"Gateway offline ({e})", "qrImage": None}

WA_BACKUP_KEY = os.environ.get("WA_BACKUP_KEY", "pyezen_wa_backup")

class WhatsAppAuthBackupRequest(BaseModel):
    files: dict

@app.post("/api/whatsapp/auth-backup", tags=["WhatsApp"])
def save_whatsapp_auth_backup(req: WhatsAppAuthBackupRequest, key: str = "", db: Session = Depends(get_db)):
    if key != WA_BACKUP_KEY:
        raise HTTPException(status_code=403, detail="Forbidden")
    payload = json.dumps(req.files)
    row = db.query(models.WhatsAppAuthBackup).filter(models.WhatsAppAuthBackup.id == "default").first()
    if not row:
        row = models.WhatsAppAuthBackup(id="default", payload_json=payload, updated_at=datetime.utcnow())
        db.add(row)
    else:
        row.payload_json = payload
        row.updated_at = datetime.utcnow()
    db.commit()
    return {"status": "saved", "files": len(req.files)}

@app.get("/api/whatsapp/auth-backup", tags=["WhatsApp"])
def get_whatsapp_auth_backup(key: str = "", db: Session = Depends(get_db)):
    if key != WA_BACKUP_KEY:
        raise HTTPException(status_code=403, detail="Forbidden")
    row = db.query(models.WhatsAppAuthBackup).filter(models.WhatsAppAuthBackup.id == "default").first()
    if not row:
        return {"files": {}}
    return {"files": json.loads(row.payload_json), "updated_at": row.updated_at.isoformat() + "Z" if row.updated_at else None}

@app.get("/whatsapp/qr", response_class=HTMLResponse, tags=["WhatsApp"])
def whatsapp_qr_page():
    return """<!DOCTYPE html>
<html lang="ar" dir="rtl"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>Smart Water WhatsApp QR</title>
<style>body{font-family:sans-serif;background:#0b1120;color:#f8fafc;display:flex;align-items:center;justify-content:center;min-height:100vh;margin:0;padding:16px;}
.card{background:#1e293b;border:1px solid #334155;border-radius:16px;padding:24px;max-width:420px;width:100%;text-align:center;}
img{background:#fff;padding:10px;border-radius:12px;max-width:260px;margin-top:12px;}
.badge{display:inline-block;padding:5px 12px;border-radius:20px;font-size:13px;font-weight:bold;background:#0f172a;color:#38bdf8;margin-top:8px;}</style></head>
<body><div class="card"><h2>📱 ربط واتساب السحابي (Render)</h2>
<div id="st" class="badge">جاري الفحص...</div><div id="qr"></div></div>
<script>
async function refresh(){
  try{
    const r = await fetch('/api/whatsapp/gateway-status');
    const d = await r.json();
    document.getElementById('st').innerText = d.ready ? ('✅ متصل: ' + d.phone) : ('⏳ ' + d.status);
    document.getElementById('qr').innerHTML = (!d.ready && d.qrImage) ? ('<img src="'+d.qrImage+'" alt="QR">') : '';
  }catch(e){ document.getElementById('st').innerText = '⚠️ تعذر الاتصال'; }
}
refresh(); setInterval(refresh, 4000);
</script></body></html>"""

@app.get("/api/whatsapp/pending", tags=["WhatsApp"])
def drain_whatsapp_relay():
    items = list(_WA_RELAY_QUEUE)
    _WA_RELAY_QUEUE.clear()
    return {"messages": items}


# ==========================================
# 📡 Wireless OTA Firmware Endpoints (ESP8266)
# ==========================================

@app.post("/ota/upload", tags=["OTA"])
async def upload_ota_firmware(
    request: Request,
    device_type: str = FastForm(...),
    version: str = FastForm(...),
    file: UploadFile = File(...),
    password: Optional[str] = FastForm(None),
    db: Session = Depends(get_db)
):
    if not is_dashboard_authenticated(request) and password != DASHBOARD_PASSWORD:
        raise HTTPException(status_code=401, detail="Unauthorized")

    clean_type = device_type.strip()
    clean_ver = version.strip().lstrip("vV")
    if not clean_type or not clean_ver:
        raise HTTPException(status_code=400, detail="device_type and version are required")

    raw_bytes = await file.read()
    if len(raw_bytes) < 1024:
        raise HTTPException(status_code=400, detail="Invalid firmware binary (too small)")

    digest = hashlib.sha256(raw_bytes).hexdigest()
    existing = db.query(models.FirmwareRelease).filter(models.FirmwareRelease.device_type == clean_type).first()
    if existing:
        existing.version = clean_ver
        existing.filename = file.filename or f"{clean_type}.bin"
        existing.size_bytes = len(raw_bytes)
        existing.sha256 = digest
        existing.binary_data = raw_bytes
        existing.updated_at = datetime.utcnow()
    else:
        db.add(models.FirmwareRelease(
            device_type=clean_type,
            version=clean_ver,
            filename=file.filename or f"{clean_type}.bin",
            size_bytes=len(raw_bytes),
            sha256=digest,
            binary_data=raw_bytes,
            updated_at=datetime.utcnow()
        ))
    db.commit()

    if is_dashboard_authenticated(request):
        return RedirectResponse(url="/", status_code=303)
    return {
        "status": "ok",
        "device_type": clean_type,
        "version": clean_ver,
        "size_bytes": len(raw_bytes),
        "sha256": digest
    }


@app.get("/ota/{device_type}/version.json", tags=["OTA"])
def get_ota_version(device_type: str, db: Session = Depends(get_db)):
    rel = db.query(models.FirmwareRelease).filter(models.FirmwareRelease.device_type == device_type).first()
    if not rel:
        return {"device": device_type, "version": "", "size": 0}
    return {
        "device": rel.device_type,
        "version": rel.version,
        "size": rel.size_bytes,
        "sha256": rel.sha256,
        "url": f"/ota/{rel.device_type}/firmware.bin"
    }


@app.get("/ota/{device_type}/firmware.bin", tags=["OTA"])
def download_ota_firmware(device_type: str, db: Session = Depends(get_db)):
    rel = db.query(models.FirmwareRelease).filter(models.FirmwareRelease.device_type == device_type).first()
    if not rel:
        raise HTTPException(status_code=404, detail="Firmware not found")
    return Response(
        content=rel.binary_data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="{rel.filename}"',
            "Content-Length": str(rel.size_bytes),
        },
    )
