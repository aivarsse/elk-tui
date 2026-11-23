"""Fake KWin night light on the session bus, for tests.
FAKE_KWIN_STYLE=plasma6|plasma5; the current temperature is read from FAKE_KWIN_TEMP_FILE on every request."""
import os
from jeepney import HeaderFields, MessageType, new_error, new_method_return
from jeepney.bus_messages import message_bus
from jeepney.io.blocking import open_dbus_connection

style = os.environ.get("FAKE_KWIN_STYLE", "plasma6")
bus, path, iface = (("org.kde.KWin.NightLight", "/org/kde/KWin/NightLight", "org.kde.KWin.NightLight")
                    if style == "plasma6" else ("org.kde.KWin", "/ColorCorrect", "org.kde.kwin.ColorCorrect"))
conn = open_dbus_connection(bus="SESSION")
conn.send_and_get_reply(message_bus.RequestName(bus))


def props():
    temp, enabled = open(os.environ["FAKE_KWIN_TEMP_FILE"]).read().split()
    return {"available": ("b", True), "enabled": ("b", enabled == "on"), "running": ("b", enabled == "on"),
            "inhibited": ("b", False), "mode": ("u", 0), "currentTemperature": ("u", int(temp)),
            "targetTemperature": ("u", int(temp))}


while True:
    msg = conn.receive()
    if msg.header.message_type != MessageType.method_call:
        continue
    f = msg.header.fields
    if f.get(HeaderFields.path) != path or f.get(HeaderFields.interface) != "org.freedesktop.DBus.Properties":
        conn.send(new_error(msg, "org.freedesktop.DBus.Error.UnknownObject"))
    elif f[HeaderFields.member] == "GetAll" and msg.body[0] == iface:
        conn.send(new_method_return(msg, "a{sv}", (props(),)))
    elif f[HeaderFields.member] == "Get" and msg.body[0] == iface:
        conn.send(new_method_return(msg, "v", (props()[msg.body[1]],)))
    else:
        conn.send(new_error(msg, "org.freedesktop.DBus.Error.InvalidArgs"))
