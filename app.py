import uuid
from flask import Flask, redirect, render_template, request, jsonify
from flask_cors import CORS
from database import init_db, get_db

from utils.id_generator import generate_unique_note_id
from utils.expiry import is_note_expired, make_expiry_timestamp, delete_expired_notes
from utils.validators import validate_note_id, get_expiry_seconds, ALLOWED_EXPIRY_OPTIONS
from utils.error_handlers import register_error_handlers, error_response, success_response

import os
import sqlite3

app = Flask(__name__)
CORS(app)
init_db()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "notes.db")
app.config["DB_PATH"] = DB_PATH
app.config["MAX_CONTENT_LENGTH"] = 200 * 1024

register_error_handlers(app)


# ── Page Routes ───────────────────────────────────────────────────────────────

@app.route('/')
def index():
    db_path = app.config["DB_PATH"]
    try:
        note_id = generate_unique_note_id(db_path)
    except RuntimeError:
        note_id = str(uuid.uuid4())[:8]
    return redirect(f'/n/{note_id}')


@app.route('/n/<note_id>', methods=['GET'])
def get_note_page(note_id):
    return render_template('note.html', note_id=note_id)


# ── API Routes ────────────────────────────────────────────────────────────────

@app.get('/api/health')
def health():
    return success_response({"status": "ok", "message": "Online Notepad API is running"})


@app.get('/api/notes/<string:note_id>')
def get_note(note_id):
    is_valid, err_msg = validate_note_id(note_id)
    if not is_valid:
        return error_response(err_msg, 400)

    conn = get_db()
    row = conn.execute(
        'SELECT id, content, created_at, expires_at FROM notes WHERE id = ?',
        (note_id,)
    ).fetchone()
    conn.close()

    if row is None:
        return error_response("Note not found", 404)

    if is_note_expired(row["expires_at"]):
        conn = get_db()
        conn.execute('DELETE FROM notes WHERE id = ?', (note_id,))
        conn.commit()
        conn.close()
        return error_response("This note has expired and is no longer available", 410)

    return success_response({
        "id": row["id"],
        "content": row["content"],
        "created_at": row["created_at"],
        "expires_at": row["expires_at"],
    })


@app.post('/api/notes/<string:note_id>')
def save_note(note_id):
    is_valid, err_msg = validate_note_id(note_id)
    if not is_valid:
        return error_response(err_msg, 400)

    if not request.is_json:
        return error_response("Request body must be JSON", 400)

    data = request.get_json(silent=True)
    if data is None:
        return error_response("Malformed JSON in request body", 400)

    content = data.get('content', '')
    expires_in = data.get('expires_in')

    if len(content) > 100_000:
        return error_response("Note content exceeds maximum allowed size of 100,000 characters", 400)

    expiry_seconds = get_expiry_seconds(expires_in)
    expires_at = make_expiry_timestamp(expiry_seconds) if expiry_seconds else None

    conn = get_db()
    existing = conn.execute('SELECT id FROM notes WHERE id = ?', (note_id,)).fetchone()

    if existing:
        conn.execute(
            'UPDATE notes SET content = ?, updated_at = CURRENT_TIMESTAMP, expires_at = ? WHERE id = ?',
            (content, expires_at, note_id)
        )
    else:
        conn.execute(
            'INSERT INTO notes (id, content, expires_at) VALUES (?, ?, ?)',
            (note_id, content, expires_at)
        )

    conn.commit()
    conn.close()

    return success_response({"id": note_id, "expires_at": expires_at}, 200)


@app.delete('/api/notes/<string:note_id>')
def delete_note(note_id):
    is_valid, err_msg = validate_note_id(note_id)
    if not is_valid:
        return error_response(err_msg, 400)

    conn = get_db()
    cursor = conn.execute('DELETE FROM notes WHERE id = ?', (note_id,))
    conn.commit()
    conn.close()

    if cursor.rowcount == 0:
        return error_response("Note not found", 404)

    return success_response({"message": "Note deleted successfully"})


# ── Startup ───────────────────────────────────────────────────────────────────

if __name__ == '__main__':
    conn = sqlite3.connect(DB_PATH)
    cleaned = delete_expired_notes(conn)
    conn.close()
    if cleaned:
        print(f"[startup] Removed {cleaned} expired note(s).")
    app.run(debug=True, port=5000)
