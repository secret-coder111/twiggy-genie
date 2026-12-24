"""Open the local demonstration once Uvicorn has finished starting."""
import asyncio
import socket
import webbrowser

import uvicorn


async def main():
    with socket.socket() as listener:
        try:
            listener.bind(("127.0.0.1", 8765))
        except OSError:
            listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        config = uvicorn.Config("backend.main:app", host="127.0.0.1", port=port)
        server = uvicorn.Server(config)
        task = asyncio.create_task(server.serve(sockets=[listener]))
        while not server.started and not task.done():
            await asyncio.sleep(0.1)
        if server.started:
            url = f"http://127.0.0.1:{port}/"
            print("Twiggy Genie is ready at", url, flush=True)
            webbrowser.open(url)
        await task
        if not server.started:
            raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())
