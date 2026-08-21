import hmac
import os
from datetime import datetime
from html import escape

from flask import Flask, abort, request
from pyngrok import ngrok

app = Flask(__name__)
app.recordings = []

print("\n=== Starting Application ===\n")


def check_shared_secret():
    expected = os.environ.get("WEBHOOK_TOKEN")
    if not expected:
        abort(500, "Server configuration error")
    provided = request.args.get("token") or request.headers.get("X-Webhook-Token", "")
    if not hmac.compare_digest(provided, expected):
        abort(401)


@app.route('/recording-status', methods=['POST'])
def recording_status():
    check_shared_secret()

    recording_url = request.form.get('RecordingUrl')
    recording_data = {
        'sid': request.form.get('RecordingSid'),
        'url': f"{recording_url}.mp3" if recording_url else None,
        'status': request.form.get('RecordingStatus'),
        'duration': request.form.get('RecordingDuration'),
        'received_at': str(datetime.now())
    }

    app.recordings.append(recording_data)
    return 'OK', 200


@app.route('/recordings', methods=['GET'])
def list_recordings():
    check_shared_secret()

    html = "<h1>Recordings</h1>"
    html += f"<p>Total recordings: {len(app.recordings)}</p>"
    html += "<ul>"
    for recording in app.recordings:
        url = escape(recording['url'] or "", quote=True)
        html += f"<li>SID: {escape(recording['sid'] or '')}<br>"
        html += f"URL: <a href=\"{url}\" target=\"_blank\" rel=\"noopener noreferrer\">{url}</a><br>"
        html += f"Status: {escape(recording['status'] or '')}<br>"
        html += f"Duration: {escape(recording['duration'] or '')} seconds<br>"
        html += f"Received: {escape(recording['received_at'])}</li><br><br>"
    html += "</ul>"
    return html


def start_ngrok():
    public_url = ngrok.connect(5001).public_url
    print("\n=== NGROK URL ===")
    print(f"Public URL: {public_url}")
    print("\n=== USE THIS IN YOUR TWIML BIN ===")
    print(f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Record recordingStatusCallback="{public_url}/recording-status?token=$WEBHOOK_TOKEN"/>
    <Dial>{{{{To}}}}</Dial>
</Response>""")
    return public_url


if __name__ == '__main__':
    print("\n=== Starting Server ===")
    if not os.environ.get("WEBHOOK_TOKEN"):
        raise SystemExit("WEBHOOK_TOKEN must be set before starting the server")
    ngrok_url = start_ngrok()
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=5001)
