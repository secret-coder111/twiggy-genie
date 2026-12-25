"""Public, temporary practice instance. No existing accounts or orders are shared."""
import asyncio
import json
import os
import re
import socket
import tempfile
from contextlib import suppress
from pathlib import Path

import uvicorn

# Pinned against https://localhost.run/docs/security before enabling the tunnel.
HOST_KEY = "localhost.run ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAILVqOuSMnyeGDVO1lG6EaG5In/dXABCchhmHKkuRU2s9"


async def hostname(output):
    while line := await output.readline():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("type") == "run.localhost.tunnel.registered":
            host = event.get("subject", "")
            if re.fullmatch(r"[a-z0-9-]+(?:\.app)?\.lhr\.(?:life|rocks)", host):
                return host
            raise RuntimeError("Unexpected public hostname")
    raise RuntimeError("No public URL returned by localhost.run")


async def main():
    with tempfile.TemporaryDirectory(prefix="twiggy-preview-") as folder, socket.socket() as listener:
        known = Path(folder) / "known_hosts"
        known.write_text(HOST_KEY + "\n", encoding="ascii")
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        # No local SSH configuration, credentials, interactive input or agent forwarding.
        process = await asyncio.create_subprocess_exec(
            "ssh", "-F", "none", "-T", "-o", "BatchMode=yes", "-o", "IdentityAgent=none",
            "-o", "PubkeyAuthentication=no", "-o", "HostKeyAlgorithms=ssh-ed25519",
            "-o", "StrictHostKeyChecking=yes", "-o", f'UserKnownHostsFile="{known.as_posix()}"',
            "-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=30",
            "-o", "ServerAliveCountMax=3", "-o", "ConnectTimeout=12",
            "-R", f"80:127.0.0.1:{port}", "nokey@localhost.run", "--", "--output", "json",
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE)
        try:
            host = await asyncio.wait_for(hostname(process.stdout), timeout=30)
            os.environ.update(TWIGGY_DB=str(Path(folder) / "preview.db"), DATABASE_URL="",
                              PUBLIC_HOST=host, GEMINI_DAILY_LIMIT="100")
            config = uvicorn.Config("backend.main:app", access_log=False, limit_concurrency=32,
                                    log_level="warning", timeout_graceful_shutdown=5)
            server = uvicorn.Server(config)
            task = asyncio.create_task(server.serve(sockets=[listener]))
            while not server.started and not task.done():
                await asyncio.sleep(0.1)
            if server.started:
                print("Temporary preview https://" + host, flush=True)
                print("Keep this process running. Use Ctrl+C to close the link.", flush=True)
            while not task.done():
                try:
                    line = await asyncio.wait_for(process.stdout.readline(), timeout=1)
                    if not line:
                        server.should_exit = True
                        break
                except asyncio.TimeoutError:
                    continue
            await task
        finally:
            if process.returncode is None:
                with suppress(ProcessLookupError):
                    process.terminate()
            await process.wait()


if __name__ == "__main__":
    asyncio.run(main())
