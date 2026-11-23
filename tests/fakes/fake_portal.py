"""Minimal fake org.freedesktop.portal.Desktop (ScreenCast) for tests.
FAKE_PORTAL_MODE=ok|cancel, FAKE_NODE=<pipewire node id>, FAKE_PORTAL_LOG=<file>."""
import json, os, socket
from jeepney import DBusAddress, HeaderFields, MessageType, new_error, new_method_return, new_signal
from jeepney.bus_messages import message_bus
from jeepney.io.blocking import open_dbus_connection
mode, node, log = os.environ.get("FAKE_PORTAL_MODE", "ok"), int(os.environ["FAKE_NODE"]), open(os.environ["FAKE_PORTAL_LOG"], "a")
conn = open_dbus_connection(bus="SESSION", enable_fds=True)
conn.send_and_get_reply(message_bus.RequestName("org.freedesktop.portal.Desktop"))
n = 0
def respond(path, code, results):
    conn.send(new_signal(DBusAddress(path, interface="org.freedesktop.portal.Request"), "Response", "ua{sv}", (code, results)))
while True:
    msg = conn.receive()
    if msg.header.message_type != MessageType.method_call:
        continue
    f = msg.header.fields; member = f[HeaderFields.member]; sender = f[HeaderFields.sender][1:].replace(".", "_")
    log.write(json.dumps({"member": member, "body": repr(msg.body)}) + "\n"); log.flush()
    if member == "Get":
        val = {"version": ("u", 4), "AvailableCursorModes": ("u", 3), "AvailableSourceTypes": ("u", 3)}.get(msg.body[1])
        conn.send(new_method_return(msg, "v", (val,)) if val else new_error(msg, "org.freedesktop.DBus.Error.InvalidArgs"))
    elif member in ("CreateSession", "SelectSources", "Start"):
        req = f"/org/freedesktop/portal/desktop/request/{sender}/{msg.body[-1]['handle_token'][1]}"
        conn.send(new_method_return(msg, "o", (req,)))
        if member == "CreateSession":
            respond(req, 0, {"session_handle": ("s", f"/org/freedesktop/portal/desktop/session/{sender}/s1")})
        elif member == "SelectSources":
            respond(req, 0, {})
        elif mode == "cancel":
            respond(req, 1, {})
        else:
            n += 1
            respond(req, 0, {"streams": ("a(ua{sv})", [(node, {"size": ("(ii)", (1280, 720)), "source_type": ("u", 1)})]),
                             "restore_token": ("s", f"tok-{n}")})
    elif member == "OpenPipeWireRemote":
        s = socket.socket(socket.AF_UNIX); s.connect(os.environ["XDG_RUNTIME_DIR"] + "/pipewire-0")
        conn.send(new_method_return(msg, "h", (s.fileno(),))); s.close()
    elif member == "Close":
        conn.send(new_method_return(msg))
    else:
        conn.send(new_error(msg, "org.freedesktop.DBus.Error.UnknownMethod"))
