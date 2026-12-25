#!/usr/bin/env python3
"""A stand-in for cloudflared in tests/server_dry_run.sh: carries connections from 127.0.0.1:9000 to the service its
settings name for the dashboard, opening it anew for each, as cloudflared does. Several can run at once, as tunnel
processes can. `service install` makes its unit. With --metrics it answers /ready; while /tmp/tunnel-refuses exists it never connects."""
import asyncio
import os
import re
import signal
import socket
import subprocess
import sys

args = sys.argv[1:]
UNIT = """[Unit]
After=network.target
[Service]
Type=notify
ExecStart=/usr/local/bin/cloudflared --config /etc/cloudflared/config.yml tunnel run
Restart=on-failure
[Install]
WantedBy=multi-user.target
"""
if args == ["service", "install"]:
    with open("/etc/systemd/system/cloudflared.service", "w") as unit:
        unit.write(UNIT)
    subprocess.run("systemctl daemon-reload && systemctl enable --now cloudflared", shell=True, check=True)
    sys.exit()
option = lambda name: args[args.index(name) + 1] if name in args else None
service = re.search(r"hostname: dashboard\.\S+\s+service: (\S+)", open(option("--config")).read())[1]
if os.path.exists("/tmp/tunnel-refuses"):
    signal.pause()


async def pipe(reader, writer):
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    except OSError:
        pass
    finally:
        writer.close()


async def carry(reader, writer):
    try:
        if service.startswith("unix:"):
            there = await asyncio.open_unix_connection(service.removeprefix("unix:"))
        else:
            there = await asyncio.open_connection("127.0.0.1", int(service.rsplit(":", 1)[1]))
    except OSError:
        writer.write(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
        writer.close()
        return
    await asyncio.gather(pipe(reader, there[1]), pipe(there[0], writer))


async def ready(reader, writer):
    await reader.read(1000)
    writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")
    writer.close()


async def main():
    over = asyncio.Event()
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, over.set)
    visitors = await asyncio.start_server(carry, "127.0.0.1", 9000, reuse_port=True)
    if option("--metrics"):
        await asyncio.start_server(ready, *option("--metrics").split(":"))
    if os.environ.get("NOTIFY_SOCKET"):
        socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM).sendto(b"READY=1", os.environ["NOTIFY_SOCKET"])
    await over.wait()
    visitors.close()
    await asyncio.sleep(1)   # what is under way is finished


asyncio.run(main())
