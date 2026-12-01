import re
from kite_alerts.ui.app import build_context, create_app
from fastapi.testclient import TestClient
import tempfile
from pathlib import Path

with tempfile.TemporaryDirectory() as tmp:
    base = Path(tmp)
    ctx = build_context(env_file=base / '.env', db_path=base / 'alerts.db')
    app = create_app(ctx)
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    
    resp = client.get('/', headers={'Origin': 'http://127.0.0.1:8765'})
    print('HTML Status:', resp.status_code)
    
    # Check for CSRF meta tag
    match = re.search(r'name="kite-alerts-csrf" content="([^"]+)"', resp.text)
    if match:
        print('CSRF meta tag FOUND')
    else:
        print('CSRF meta tag NOT FOUND')
        # Print first 5000 chars of HTML to see what's there
        head_match = re.search(r'<head>(.*?)</head>', resp.text, re.DOTALL)
        if head_match:
            print('HTML head section:')
            print(head_match.group(1)[:2000])
        else:
            print('No head tag found')