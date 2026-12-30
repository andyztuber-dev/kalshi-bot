"""Private single-peer reader. No writes to motor databases or Telegram chats."""
import asyncio
import io
import os
import secrets
import sqlite3
import time
from contextlib import closing
from fastapi import APIRouter, HTTPException, Request, Response
from . import ROOT
from .degen_alert import record

router = APIRouter(prefix='/api/dg', include_in_schema=False)
folder = ROOT / 'dg-private'
session = folder / 'session.bin'
peer_id = 8897149151
worker = None
qr = None
status = 'sin vincular'
updated = 0


def protect(request):
    token = os.getenv('DG_PANEL_KEY', '')
    if len(token) < 32 or not secrets.compare_digest(
            request.headers.get('authorization', '').encode(), ('Bearer '+token).encode()):
        raise HTTPException(403)


def db_open():
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = sqlite3.connect(folder / 'alerts.sqlite3', timeout=1)
    record(db, peer_id, 0, 0, '')
    return db


def save(rows):
    with closing(db_open()) as db, db:
        for row in reversed(rows):
            record(db, *row)


def snapshot():
    with closing(db_open()) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute('SELECT end,side,actual,price FROM alerts ORDER BY end DESC LIMIT 96')
        data = [dict(row) for row in rows]
        n, hits = db.execute('SELECT count(actual),coalesce(sum(side=actual),0) FROM alerts').fetchone()
        return dict(status=status, updated=updated, rows=data, n=n, hits=hits)


async def follow(client):
    global updated, status
    await client.set_receive_updates(False)
    peer = await client.get_entity('DegenHedgeSignalsbot')
    if peer.id != peer_id or not getattr(peer, 'bot', False):
        status = 'chat no encontrado'
        return
    first = True
    while True:
        rows = []
        async for msg in client.iter_messages(peer, limit=100 if first else 6):
            if msg.sender_id == peer_id and msg.raw_text:
                rows.append((msg.sender_id, msg.id, int(msg.date.timestamp()), msg.raw_text))
        await asyncio.to_thread(save, rows)
        first = False
        updated = int(time.time())
        status = 'conectado'
        await asyncio.sleep(15)


async def run():
    global status, qr
    from telethon import TelegramClient, errors
    from telethon.sessions import StringSession
    from cryptography.fernet import Fernet
    import qrcode
    import qrcode.image.svg
    app_id, app_hash = os.environ['DG_TELEGRAM_APP'].split(':')
    cipher = Fernet(os.environ['DG_SESSION_KEY'].encode())
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    while True:
        client = None
        try:
            status = 'conectando'
            raw = cipher.decrypt(session.read_bytes()).decode() if session.exists() else ''
            client = TelegramClient(StringSession(raw), int(app_id), app_hash,
                                    device_model='Panel BTC Privado', receive_updates=not bool(raw),
                                    catch_up=False, request_retries=1, connection_retries=2)
            await asyncio.wait_for(client.connect(), 25)
            if not await client.is_user_authorized():
                if raw:
                    status = 'sesión revocada'
                    return
                for _ in range(5):
                    login = await client.qr_login()
                    image = io.BytesIO()
                    qrcode.make(login.url, image_factory=qrcode.image.svg.SvgPathImage).save(image)
                    qr = image.getvalue()
                    status = 'esperando QR'
                    try:
                        await login.wait()
                        break
                    except asyncio.TimeoutError:
                        continue
                    finally:
                        qr = None
                else:
                    status = 'QR vencido'
                    return
            if not await client.is_user_authorized():
                status = 'sin autorización'
                return
            tmp = session.with_suffix('.tmp')
            tmp.write_bytes(cipher.encrypt(client.session.save().encode()))
            tmp.chmod(0o600)
            tmp.replace(session)
            await follow(client)
            return
        except errors.SessionPasswordNeededError:
            status = 'requiere verificación en dos pasos'
            return
        except errors.FloodWaitError as exc:
            status = 'espera de Telegram'
            await asyncio.sleep(max(60, exc.seconds))
        except Exception as exc:
            status = 'error de conexión ' + type(exc).__name__
            if not session.exists():
                return
            await asyncio.sleep(60)
        finally:
            qr = None
            if client:
                await client.disconnect()


def launch():
    global worker
    if worker is None or worker.done():
        worker = asyncio.create_task(run())


@router.on_event('startup')
async def startup():
    if session.exists() and os.getenv('DG_TELEGRAM_APP') and os.getenv('DG_SESSION_KEY'):
        launch()


@router.on_event('shutdown')
async def shutdown():
    if worker:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)


@router.post('/link')
async def link(request: Request):
    protect(request)
    if not os.getenv('DG_TELEGRAM_APP') or not os.getenv('DG_SESSION_KEY'):
        raise HTTPException(503)
    launch()
    return {'ok': True}


@router.get('/status')
async def info(request: Request, response: Response):
    protect(request)
    response.headers['Cache-Control'] = 'no-store'
    return await asyncio.to_thread(snapshot)


@router.get('/qr')
async def show(request: Request):
    protect(request)
    if not qr:
        raise HTTPException(404)
    return Response(qr, media_type='image/svg+xml', headers={'Cache-Control': 'no-store',
                    'Content-Security-Policy': "default-src 'none'; sandbox"})
