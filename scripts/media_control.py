import asyncio, ctypes, time

async def _media_action_async(action):
    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as MediaManager
    mgr = await MediaManager.request_async()
    sessions = list(mgr.get_sessions())
    cible = None
    for s in sessions:
        app_id = (s.source_app_user_model_id or "").lower()
        if any(nav in app_id for nav in ("firefox", "chrome", "msedge", "spotify", "vlc", "music", "deezer")):
            cible = s
            break
    if not cible:
        cible = mgr.get_current_session() or (sessions[0] if sessions else None)
    if not cible:
        return False
    if action == "next":
        return await cible.try_skip_next_async()
    elif action == "prev":
        await cible.try_skip_previous_async()
        await asyncio.sleep(0.4)
        return await cible.try_skip_previous_async()
    return False

def changer_piste(action):
    ok = False
    try:
        ok = asyncio.run(_media_action_async(action))
    except Exception:
        ok = False
    if not ok:
        vk = 0xB0 if action == "next" else 0xB1
        tours = 1 if action == "next" else 2
        for _ in range(tours):
            ctypes.windll.user32.keybd_event(vk, 0, 1, 0)
            time.sleep(0.05)
            ctypes.windll.user32.keybd_event(vk, 0, 3, 0)
            time.sleep(0.4)
