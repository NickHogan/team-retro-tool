#!/usr/bin/env python3
"""
Team Retro Tool - Backend API

A Flask server for managing team retrospectives with event collection and ranking.

Features:
- User authentication (register/login)
- Multiple retros per team (weekly retrospectives)
- Event submission and deletion
- Democratic ranking via Borda count
- Real-time results with aggregated statistics

Database: SQLite with schema for users, retros, events, and votes

Author: Team Retro Tool
License: MIT
"""

from flask import Flask, request, jsonify, session, send_from_directory
from flask_cors import CORS
import sqlite3
import hashlib
import secrets
from datetime import datetime
from functools import wraps
import os

# Flask app setup
app = Flask(__name__, static_folder='static', static_url_path='')
app.secret_key = os.environ.get('SECRET_KEY', secrets.token_hex(32))
CORS(app, supports_credentials=True, origins=[
    'http://localhost:3000',
    'http://157.230.30.42:3000',
    'http://157.230.30.42:5003'
])

DATABASE = 'retro.db'

# ============================================================================
# DATABASE LAYER - All data access in one place
# ============================================================================

def get_db():
    """
    Get a database connection with row factory for dict-like access.
    
    Returns:
        sqlite3.Connection: Database connection with Row factory
    """
    db = sqlite3.connect(DATABASE)
    db.row_factory = sqlite3.Row
    return db


def init_db():
    """
    Initialize database schema. Creates tables if they don't exist.
    
    Tables:
    - users: User accounts with password hash
    - retros: Weekly retrospectives
    - events: What happened, what didn't, improvements
    - votes: Team rankings of events (Borda count)
    """
    db = get_db()
    db.executescript('''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        
        CREATE TABLE IF NOT EXISTS retros (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            created_by INTEGER NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (created_by) REFERENCES users(id)
        );
        
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            retro_id INTEGER NOT NULL,
            text TEXT NOT NULL,
            user_id INTEGER NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (retro_id) REFERENCES retros(id),
            FOREIGN KEY (user_id) REFERENCES users(id)
        );
        
        CREATE TABLE IF NOT EXISTS votes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            retro_id INTEGER NOT NULL,
            event_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            rank INTEGER NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(retro_id, event_id, user_id),
            FOREIGN KEY (retro_id) REFERENCES retros(id),
            FOREIGN KEY (event_id) REFERENCES events(id),
            FOREIGN KEY (user_id) REFERENCES users(id)
        );
        
        CREATE INDEX IF NOT EXISTS idx_events_retro ON events(retro_id);
        CREATE INDEX IF NOT EXISTS idx_votes_retro ON votes(retro_id);
    ''')
    db.commit()
    db.close()


def hash_password(password):
    """
    Hash password using SHA256.
    
    Args:
        password (str): Plain text password
        
    Returns:
        str: SHA256 hex digest
    """
    return hashlib.sha256(password.encode()).hexdigest()


# ============================================================================
# AUTH DECORATORS & ROUTES
# ============================================================================

def login_required(f):
    """
    Decorator: Require user to be authenticated.
    
    Returns 401 if user_id not in session.
    """
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_id' not in session:
            return jsonify({'error': 'Authentication required'}), 401
        return f(*args, **kwargs)
    return decorated


@app.route('/api/register', methods=['POST'])
def register():
    """
    Register a new user account.
    
    Expected JSON:
        {"username": "alice", "password": "secret123"}
        
    Returns:
        - 200: {"success": true}
        - 400: {"error": "Username already taken"}
    """
    data = request.get_json()
    username = data.get('username', '').strip()
    password = data.get('password', '')
    
    # Validation
    if not username or not password:
        return jsonify({'error': 'Username and password required'}), 400
    if len(username) < 3:
        return jsonify({'error': 'Username must be at least 3 characters'}), 400
    if len(password) < 6:
        return jsonify({'error': 'Password must be at least 6 characters'}), 400
    
    db = get_db()
    try:
        db.execute(
            'INSERT INTO users (username, password_hash) VALUES (?, ?)',
            (username, hash_password(password))
        )
        db.commit()
        db.close()
        return jsonify({'success': True})
    except sqlite3.IntegrityError:
        db.close()
        return jsonify({'error': 'Username already taken'}), 400


@app.route('/api/login', methods=['POST'])
def login():
    """
    Authenticate user and create session.
    
    Expected JSON:
        {"username": "alice", "password": "secret123"}
        
    Returns:
        - 200: {"success": true, "user": {id, username}}
        - 401: {"error": "Invalid credentials"}
    """
    data = request.get_json()
    username = data.get('username', '').strip()
    password = data.get('password', '')
    
    if not username or not password:
        return jsonify({'error': 'Username and password required'}), 400
    
    db = get_db()
    user = db.execute(
        'SELECT id, username, password_hash FROM users WHERE username = ?',
        (username,)
    ).fetchone()
    db.close()
    
    if not user or user['password_hash'] != hash_password(password):
        return jsonify({'error': 'Invalid credentials'}), 401
    
    # Set session
    session['user_id'] = user['id']
    session['username'] = user['username']
    
    return jsonify({
        'success': True,
        'user': {'id': user['id'], 'username': user['username']}
    })


@app.route('/api/logout', methods=['POST'])
def logout():
    """Clear user session."""
    session.clear()
    return jsonify({'success': True})


@app.route('/api/me', methods=['GET'])
@login_required
def get_current_user():
    """Get current authenticated user."""
    return jsonify({
        'id': session['user_id'],
        'username': session['username']
    })


# ============================================================================
# RETRO MANAGEMENT
# ============================================================================

@app.route('/api/retros', methods=['GET'])
@login_required
def list_retros():
    """
    List all retrospectives.
    
    Returns:
        List of retros with metadata
    """
    db = get_db()
    retros = db.execute('''
        SELECT r.*, u.username as creator
        FROM retros r
        LEFT JOIN users u ON r.created_by = u.id
        ORDER BY r.created_at DESC
    ''').fetchall()
    db.close()
    return jsonify([dict(r) for r in retros])


@app.route('/api/retros', methods=['POST'])
@login_required
def create_retro():
    """
    Create a new retrospective.
    
    Expected JSON:
        {"title": "Week of Feb 10"}
        
    Returns:
        - 200: {"success": true, "retro_id": 1}
        - 400: {"error": "Title required"}
    """
    data = request.get_json()
    title = data.get('title', '').strip()
    
    if not title:
        return jsonify({'error': 'Title required'}), 400
    
    db = get_db()
    cursor = db.execute(
        'INSERT INTO retros (title, created_by) VALUES (?, ?)',
        (title, session['user_id'])
    )
    db.commit()
    retro_id = cursor.lastrowid
    db.close()
    
    return jsonify({'success': True, 'retro_id': retro_id})


@app.route('/api/retros/<int:retro_id>', methods=['GET'])
@login_required
def get_retro(retro_id):
    """Get details of a specific retrospective."""
    db = get_db()
    retro = db.execute('SELECT * FROM retros WHERE id = ?', (retro_id,)).fetchone()
    db.close()
    
    if not retro:
        return jsonify({'error': 'Retro not found'}), 404
    
    return jsonify(dict(retro))


# ============================================================================
# EVENTS (within a retro)
# ============================================================================

@app.route('/api/retros/<int:retro_id>/events', methods=['GET'])
@login_required
def list_events(retro_id):
    """
    List all events in a retrospective.
    
    Returns:
        List of events with vote count and submitter info
    """
    db = get_db()
    events = db.execute('''
        SELECT e.id, e.text, u.username, e.created_at,
               COUNT(v.id) as vote_count
        FROM events e
        LEFT JOIN users u ON e.user_id = u.id
        LEFT JOIN votes v ON e.id = v.event_id
        WHERE e.retro_id = ?
        GROUP BY e.id
        ORDER BY e.created_at DESC
    ''', (retro_id,)).fetchall()
    db.close()
    return jsonify([dict(e) for e in events])


@app.route('/api/retros/<int:retro_id>/events', methods=['POST'])
@login_required
def create_event(retro_id):
    """
    Create a new event in a retrospective.
    
    Expected JSON:
        {"text": "Fixed authentication bug"}
        
    Returns:
        - 200: {"success": true, "event_id": 5}
        - 400: {"error": "Event text required"}
    """
    data = request.get_json()
    text = data.get('text', '').strip()
    
    if not text:
        return jsonify({'error': 'Event text required'}), 400
    
    db = get_db()
    cursor = db.execute(
        'INSERT INTO events (retro_id, user_id, text) VALUES (?, ?, ?)',
        (retro_id, session['user_id'], text)
    )
    db.commit()
    event_id = cursor.lastrowid
    db.close()
    
    return jsonify({'success': True, 'event_id': event_id})


@app.route('/api/events/<int:event_id>', methods=['DELETE'])
@login_required
def delete_event(event_id):
    """
    Delete an event (owner only).
    
    Returns:
        - 200: {"success": true}
        - 403: {"error": "Not authorized"}
    """
    db = get_db()
    event = db.execute('SELECT user_id FROM events WHERE id = ?', (event_id,)).fetchone()
    
    if not event or event['user_id'] != session['user_id']:
        db.close()
        return jsonify({'error': 'Not authorized'}), 403
    
    # Delete votes for this event, then the event
    db.execute('DELETE FROM votes WHERE event_id = ?', (event_id,))
    db.execute('DELETE FROM events WHERE id = ?', (event_id,))
    db.commit()
    db.close()
    
    return jsonify({'success': True})


# ============================================================================
# VOTING (within a retro)
# ============================================================================

@app.route('/api/retros/<int:retro_id>/votes', methods=['GET'])
@login_required
def get_user_votes(retro_id):
    """
    Get current user's votes in this retrospective.
    
    Returns:
        {"votes": [{"event_id": 1, "rank": 1}, ...]}
    """
    db = get_db()
    votes = db.execute('''
        SELECT event_id, rank FROM votes
        WHERE retro_id = ? AND user_id = ?
        ORDER BY rank ASC
    ''', (retro_id, session['user_id'])).fetchall()
    db.close()
    
    return jsonify({
        'votes': [{'event_id': v['event_id'], 'rank': v['rank']} for v in votes]
    })


@app.route('/api/retros/<int:retro_id>/votes', methods=['POST'])
@login_required
def submit_votes(retro_id):
    """
    Submit or update user's votes for a retrospective.
    
    Expected JSON:
        {"votes": [
            {"event_id": 1, "rank": 1},
            {"event_id": 2, "rank": 2}
        ]}
    
    Deletes all previous votes for this user in this retro and inserts new ones.
    Wrapped in transaction for data integrity.
    
    Returns:
        - 200: {"success": true}
        - 400: {"error": "..."}
    """
    data = request.get_json()
    votes = data.get('votes', [])
    
    db = get_db()
    try:
        db.execute('BEGIN')
        
        # Clear old votes
        db.execute('DELETE FROM votes WHERE retro_id = ? AND user_id = ?',
                   (retro_id, session['user_id']))
        
        # Insert new votes
        for vote in votes:
            db.execute(
                'INSERT INTO votes (retro_id, event_id, user_id, rank) VALUES (?, ?, ?, ?)',
                (retro_id, vote['event_id'], session['user_id'], vote['rank'])
            )
        
        db.commit()
        db.close()
        return jsonify({'success': True})
    except Exception as e:
        db.rollback()
        db.close()
        return jsonify({'error': str(e)}), 400


# ============================================================================
# RESULTS (within a retro)
# ============================================================================

@app.route('/api/retros/<int:retro_id>/results', methods=['GET'])
@login_required
def get_results(retro_id):
    """
    Get aggregated results for a retrospective.
    
    Uses Borda count: lower total rank = higher priority
    
    Returns:
        {
            "results": [
                {
                    "id": 1,
                    "text": "Fixed login bug",
                    "submitted_by": "alice",
                    "vote_count": 3,
                    "total_rank": 4,
                    "avg_rank": 1.33
                },
                ...
            ],
            "user_votes": {event_id: rank, ...}
        }
    """
    db = get_db()
    
    # Get all events with aggregated vote data
    events = db.execute('''
        SELECT e.id, e.text, u.username as submitted_by,
               COUNT(DISTINCT v.user_id) as vote_count,
               COALESCE(SUM(v.rank), 0) as total_rank,
               ROUND(AVG(v.rank), 2) as avg_rank
        FROM events e
        LEFT JOIN users u ON e.user_id = u.id
        LEFT JOIN votes v ON e.id = v.event_id AND v.retro_id = ?
        WHERE e.retro_id = ?
        GROUP BY e.id
        ORDER BY total_rank ASC, e.created_at DESC
    ''', (retro_id, retro_id)).fetchall()
    
    # Get current user's votes
    user_votes = db.execute('''
        SELECT event_id, rank FROM votes
        WHERE retro_id = ? AND user_id = ?
    ''', (retro_id, session['user_id'])).fetchall()
    
    db.close()
    
    return jsonify({
        'results': [dict(e) for e in events],
        'user_votes': {v['event_id']: v['rank'] for v in user_votes}
    })


# ============================================================================
# SERVE FRONTEND
# ============================================================================

@app.route('/')
def index():
    """Serve the React frontend."""
    return send_from_directory('static', 'index.html')


# ============================================================================
# MAIN
# ============================================================================

if __name__ == '__main__':
    # Initialize database if needed
    if not os.path.exists(DATABASE):
        init_db()
    
    # Run development server
    app.run(host='0.0.0.0', port=5003, debug=True)
