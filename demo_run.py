
import http.server, socketserver, threading, json, pathlib, sys, time, os
sys.path.insert(0, ".")
root = pathlib.Path("demo_site"); root.mkdir(exist_ok=True)
page = root / "index.html"
page.write_text("<html><body><h1>Widget Pro</h1><p>Price: $199.00</p><p>In stock</p></body></html>")

import functools
class Q(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
Handler = functools.partial(Q, directory=str(root.resolve()))
srv = socketserver.TCPServer(("127.0.0.1", 0), Handler)
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()

url = f"http://127.0.0.1:{port}/index.html"
cfg = {"database": "demo.db", "interval_seconds": 60,
       "targets": [{"url": url, "alert_on": ["text", "price", "availability"]}],
       "notify": {"console": True}}
pathlib.Path("demo.config.json").write_text(json.dumps(cfg))

from webwatch.cli import main
print("--- PASS 1 (erste Erfassung) ---")
main(["-c", "demo.config.json", "check"])
print("--- PASS 2 (unveraendert -> muss still bleiben) ---")
main(["-c", "demo.config.json", "check"])
print("--- Preis + Verfuegbarkeit aendern ---")
page.write_text("<html><body><h1>Widget Pro</h1><p>Price: $149.00</p><p>Out of stock</p></body></html>")
time.sleep(0.2)
print("--- PASS 3 (muss Preis+Verfuegbarkeit melden) ---")
main(["-c", "demo.config.json", "check"])
print("--- EVENTS ---")
main(["-c", "demo.config.json", "events"])
srv.shutdown()
