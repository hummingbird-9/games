import os
import sys
import asyncio
import socket
import threading
from http.server import SimpleHTTPRequestHandler, HTTPServer

# Configuration
PORT = int(os.environ.get("PORT", 8000))
BIND_ADDRESS = "0.0.0.0"

def get_local_ip():
    """Tries to find the local IP address for external connections."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"

# --- AIOHTTP IMPLEMENTATION (Recommended for Single Port) ---
def run_aiohttp():
    try:
        from aiohttp import web
    except ImportError:
        return False

    async def websocket_handler(request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        
        peername = request.transport.get_extra_info('peername')
        print(f"WebSocket connected: {peername}")
        
        request.app['sockets'].add(ws)
        try:
            async for msg in ws:
                # Relay messages to all other connected clients
                for client in request.app['sockets']:
                    if client is not ws and not client.closed:
                        if msg.type == web.WSMsgType.TEXT:
                            await client.send_str(msg.data)
                        elif msg.type == web.WSMsgType.BINARY:
                            await client.send_bytes(msg.data)
        finally:
            request.app['sockets'].remove(ws)
            print(f"WebSocket disconnected: {peername}")
        return ws

    app = web.Application()
    app['sockets'] = set()
    
    # Static files at root, WebSockets at / or /ws
    # server.js intercepted any upgrade request on any path.
    # We'll allow it on root and /ws to be safe.
    app.router.add_get('/', websocket_handler)
    app.router.add_get('/ws', websocket_handler)
    
    # Fallback to serving static files from current directory
    app.router.add_static('/', path='.', name='static', show_index=True)

    print("-" * 50)
    print(f"YOMI Hustle Web Relay Server (Python + aiohttp)")
    print(f"Serving files and WebSockets on port {PORT}")
    print(f"Local network access: http://{get_local_ip()}:{PORT}")
    print("-" * 50)
    
    web.run_app(app, host=BIND_ADDRESS, port=PORT, print=None)
    return True

# --- WEBSOCKETS + HTTP.SERVER FALLBACK (Dual Port) ---
def run_fallback():
    try:
        import websockets
    except ImportError:
        print("Error: No WebSocket library found.")
        print("Please install one of the following:")
        print("  pip install aiohttp    (Recommended: HTTP and WS on same port)")
        print("  pip install websockets (Fallback: WS on port 8001)")
        sys.exit(1)

    connected_clients = set()

    async def relay_handler(websocket, path):
        print(f"WebSocket connected: {websocket.remote_address}")
        connected_clients.add(websocket)
        try:
            async for message in websocket:
                # Broadcast to others
                if connected_clients:
                    await asyncio.gather(*[
                        client.send(message) for client in connected_clients 
                        if client != websocket
                    ], return_exceptions=True)
        finally:
            connected_clients.remove(websocket)
            print(f"WebSocket disconnected: {websocket.remote_address}")

    def start_http():
        server = HTTPServer((BIND_ADDRESS, PORT), SimpleHTTPRequestHandler)
        server.serve_forever()

    print("-" * 50)
    print(f"YOMI Hustle Web Relay Server (Python + websockets)")
    print(f"Serving files on port {PORT}")
    print(f"WebSocket relay on port 8001 (Note: adjust game config if needed)")
    print(f"Local network access: http://{get_local_ip()}:{PORT}")
    print("-" * 50)

    threading.Thread(target=start_http, daemon=True).start()
    
    start_server = websockets.serve(relay_handler, BIND_ADDRESS, 8001)
    asyncio.get_event_loop().run_until_complete(start_server)
    asyncio.get_event_loop().run_forever()

if __name__ == "__main__":
    # Prefer aiohttp for single-port parity with server.js
    if not run_aiohttp():
        run_fallback()
