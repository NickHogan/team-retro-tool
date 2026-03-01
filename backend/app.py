#!/usr/bin/env python3
"""
Team Retro Tool - Clean Backend
Multiple retros per team, consensus voting within each retro.
"""

from flask import Flask, request, jsonify, session, send_from_directory
from flask_cors import CORS
import sqlite3
import hashlib
import secrets
import random
from datetime import datetime
from functools import wraps
import os
import numpy as np
from sklearn.metrics.pairwise import cosine_similarity
from sklearn.cluster import KMeans

app = Flask(__name__, static_folder='static', static_url_path='')
app.secret_key = os.environ.get('SECRET_KEY', secrets.token_hex(32))
CORS(app, supports_credentials=True, origins=['http://localhost:3000', 'http://157.230.30.42:3000', 'http://157.230.30.42:5003'])

DATABASE = 'retro.db'

# ============================================================================
# DATABASE LAYER
# ============================================================================

def get_db():
    """Get database connection with row factory."""
    db = sqlite3.connect(DATABASE)
    db.row_factory = sqlite3.Row
    return db

def init_db():
    """Initialize database schema."""
    db = get_db()
    db.executescript('''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT DEFAULT 'user',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        
        CREATE TABLE IF NOT EXISTS teams (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            created_by INTEGER NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (created_by) REFERENCES users(id)
        );
        
        CREATE TABLE IF NOT EXISTS team_members (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            team_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            team_role TEXT DEFAULT 'member',
            added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(team_id, user_id),
            FOREIGN KEY (team_id) REFERENCES teams(id),
            FOREIGN KEY (user_id) REFERENCES users(id)
        );
        
        CREATE TABLE IF NOT EXISTS retros (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            team_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            created_by INTEGER NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (team_id) REFERENCES teams(id),
            FOREIGN KEY (created_by) REFERENCES users(id)
        );
        
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            retro_id INTEGER NOT NULL,
            text TEXT NOT NULL,
            user_id INTEGER NOT NULL,
            color TEXT DEFAULT '#808080',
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
        
        CREATE TABLE IF NOT EXISTS vote_submissions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            retro_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            submitted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(retro_id, user_id),
            FOREIGN KEY (retro_id) REFERENCES retros(id),
            FOREIGN KEY (user_id) REFERENCES users(id)
        );
        
        CREATE TABLE IF NOT EXISTS root_cause_analyses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            retro_id INTEGER NOT NULL,
            event_id INTEGER NOT NULL,
            submitted_by INTEGER NOT NULL,
            analysis TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (retro_id) REFERENCES retros(id),
            FOREIGN KEY (event_id) REFERENCES events(id),
            FOREIGN KEY (submitted_by) REFERENCES users(id)
        );
        
        CREATE TABLE IF NOT EXISTS action_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            retro_id INTEGER NOT NULL,
            event_id INTEGER NOT NULL,
            description TEXT NOT NULL,
            owner INTEGER,
            due_date DATE,
            status TEXT DEFAULT 'open',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (retro_id) REFERENCES retros(id),
            FOREIGN KEY (event_id) REFERENCES events(id),
            FOREIGN KEY (owner) REFERENCES users(id)
        );
        
        CREATE INDEX IF NOT EXISTS idx_events_retro ON events(retro_id);
        CREATE INDEX IF NOT EXISTS idx_votes_retro ON votes(retro_id);
        CREATE INDEX IF NOT EXISTS idx_five_whys ON five_whys(retro_id, event_id);
    ''')

    # Add missing columns to events table
    columns = [row['name'] for row in db.execute('PRAGMA table_info(events)').fetchall()]
    if 'category' not in columns:
        db.execute("ALTER TABLE events ADD COLUMN category TEXT DEFAULT 'improve'")
    if 'submitted' not in columns:
        db.execute("ALTER TABLE events ADD COLUMN submitted INTEGER DEFAULT 1")

    db.commit()
    db.close()

def hash_password(password):
    """Hash password using SHA256."""
    return hashlib.sha256(password.encode()).hexdigest()

def random_color():
    """Generate a random color hex code."""
    colors = [
        '#FF6B6B', '#FF8E72', '#FFB347', '#FFE66D', '#95E1D3',
        '#85E89D', '#79B8FF', '#A4D1FF', '#D4A5FF', '#FF85C0',
        '#FF6B9D', '#C34A36', '#F27121', '#2ECC71', '#3498DB',
        '#9B59B6', '#E74C3C', '#E67E22', '#F39C12', '#16A085'
    ]
    return random.choice(colors)

def category_color(category: str) -> str:
    """Map category to a fixed color."""
    mapping = {
        'well': '#2ECC71',      # green
        'improve': '#F1C40F',   # yellow
        'badly': '#E74C3C'      # red
    }
    return mapping.get(category, '#808080')

# ============================================================================
# AUTH
# ============================================================================

def login_required(f):
    """Require user to be logged in."""
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_id' not in session:
            return jsonify({'error': 'Authentication required'}), 401
        return f(*args, **kwargs)
    return decorated


def admin_required(f):
    """Require user to be authenticated AND have admin role."""
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_id' not in session:
            return jsonify({'error': 'Authentication required'}), 401
        
        db = get_db()
        user = db.execute('SELECT role FROM users WHERE id = ?', 
                         (session['user_id'],)).fetchone()
        db.close()
        
        if not user or user['role'] != 'admin':
            return jsonify({'error': 'Admin access required'}), 403
        
        return f(*args, **kwargs)
    return decorated

@app.route('/api/register', methods=['POST'])
def register():
    """Register new user."""
    data = request.get_json()
    username = data.get('username', '').strip()
    password = data.get('password', '')
    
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
    """Login user."""
    data = request.get_json()
    username = data.get('username', '').strip()
    password = data.get('password', '')
    
    if not username or not password:
        return jsonify({'error': 'Username and password required'}), 400
    
    db = get_db()
    user = db.execute(
        'SELECT id, username, password_hash, role FROM users WHERE username = ?',
        (username,)
    ).fetchone()
    db.close()
    
    if not user or user['password_hash'] != hash_password(password):
        return jsonify({'error': 'Invalid credentials'}), 401
    
    session['user_id'] = user['id']
    session['username'] = user['username']
    session['role'] = user['role']
    
    return jsonify({
        'success': True,
        'user': {'id': user['id'], 'username': user['username'], 'role': user['role']}
    })

@app.route('/api/logout', methods=['POST'])
def logout():
    """Logout user."""
    session.clear()
    return jsonify({'success': True})

@app.route('/api/me', methods=['GET'])
@login_required
def get_current_user():
    """Get current user."""
    db = get_db()
    user = db.execute('SELECT role FROM users WHERE id = ?', (session['user_id'],)).fetchone()
    db.close()
    
    return jsonify({
        'id': session['user_id'],
        'username': session['username'],
        'role': user['role'] if user else 'user'
    })

@app.route('/api/users', methods=['GET'])
@admin_required
def list_users():
    """List all users (admin only)."""
    db = get_db()
    users = db.execute('''
        SELECT id, username, role, created_at
        FROM users
        ORDER BY username ASC
    ''').fetchall()
    db.close()
    return jsonify([dict(u) for u in users])

@app.route('/api/users/search', methods=['GET'])
@admin_required
def search_users():
    """Search users by username (admin only)."""
    query = request.args.get('q', '').strip()
    
    if not query or len(query) < 1:
        return jsonify([])
    
    db = get_db()
    users = db.execute('''
        SELECT id, username, role, created_at
        FROM users
        WHERE username LIKE ?
        ORDER BY username ASC
        LIMIT 20
    ''', (f'%{query}%',)).fetchall()
    db.close()
    
    return jsonify([dict(u) for u in users])

@app.route('/api/users/<int:user_id>/teams', methods=['GET'])
@admin_required
def get_user_teams(user_id):
    """Get all teams a user is in with their role in each team."""
    db = get_db()
    teams = db.execute('''
        SELECT t.id, t.name, tm.team_role, tm.added_at
        FROM team_members tm
        INNER JOIN teams t ON tm.team_id = t.id
        WHERE tm.user_id = ?
        ORDER BY t.name ASC
    ''', (user_id,)).fetchall()
    db.close()
    
    return jsonify([dict(t) for t in teams])

@app.route('/api/users/<int:user_id>', methods=['GET'])
@admin_required
def get_user_details(user_id):
    """Get user details including global role and team memberships."""
    db = get_db()
    
    # Get user
    user = db.execute('SELECT id, username, role, created_at FROM users WHERE id = ?', (user_id,)).fetchone()
    if not user:
        db.close()
        return jsonify({'error': 'User not found'}), 404
    
    # Get teams
    teams = db.execute('''
        SELECT t.id, t.name, tm.team_role, tm.added_at
        FROM team_members tm
        INNER JOIN teams t ON tm.team_id = t.id
        WHERE tm.user_id = ?
        ORDER BY t.name ASC
    ''', (user_id,)).fetchall()
    
    db.close()
    
    user_dict = dict(user)
    user_dict['teams'] = [dict(t) for t in teams]
    
    return jsonify(user_dict)

@app.route('/api/users/<int:user_id>/role', methods=['PUT'])
@admin_required
def update_user_global_role(user_id):
    """Update user's global role (admin only)."""
    data = request.get_json()
    new_role = data.get('role', '').strip()
    
    if new_role not in ['user', 'admin']:
        return jsonify({'error': 'Invalid role'}), 400
    
    db = get_db()
    db.execute('UPDATE users SET role = ? WHERE id = ?', (new_role, user_id))
    db.commit()
    db.close()
    
    return jsonify({'success': True})

@app.route('/api/teams/<int:team_id>/members/<int:user_id>/role', methods=['PUT'])
@admin_required
def update_team_member_role(team_id, user_id):
    """Update user's role within a team (admin only)."""
    data = request.get_json()
    new_role = data.get('team_role', '').strip()
    
    if new_role not in ['member', 'admin']:
        return jsonify({'error': 'Invalid role'}), 400
    
    db = get_db()
    db.execute(
        'UPDATE team_members SET team_role = ? WHERE team_id = ? AND user_id = ?',
        (new_role, team_id, user_id)
    )
    db.commit()
    db.close()
    
    return jsonify({'success': True})

# ============================================================================
# TEAMS MANAGEMENT
# ============================================================================

@app.route('/api/teams', methods=['GET'])
@login_required
def list_teams():
    """List all teams the user is a member of."""
    db = get_db()
    teams = db.execute('''
        SELECT DISTINCT t.id, t.name, t.created_by, t.created_at,
               (SELECT username FROM users WHERE id = t.created_by) as creator,
               COUNT(DISTINCT tm.user_id) as member_count
        FROM teams t
        INNER JOIN team_members tm ON t.id = tm.team_id
        WHERE tm.user_id = ?
        GROUP BY t.id
        ORDER BY t.created_at DESC
    ''', (session['user_id'],)).fetchall()
    db.close()
    return jsonify([dict(t) for t in teams])

@app.route('/api/teams', methods=['POST'])
@admin_required
def create_team():
    """Create new team (admin only)."""
    data = request.get_json()
    name = data.get('name', '').strip()
    
    if not name:
        return jsonify({'error': 'Team name required'}), 400
    
    db = get_db()
    cursor = db.execute(
        'INSERT INTO teams (name, created_by) VALUES (?, ?)',
        (name, session['user_id'])
    )
    db.commit()
    team_id = cursor.lastrowid
    
    # Add creator to team
    db.execute(
        'INSERT INTO team_members (team_id, user_id) VALUES (?, ?)',
        (team_id, session['user_id'])
    )
    db.commit()
    db.close()
    
    return jsonify({'success': True, 'team_id': team_id})

@app.route('/api/teams/<int:team_id>', methods=['DELETE'])
@admin_required
def delete_team(team_id):
    """Delete team (admin only)."""
    db = get_db()
    
    # Delete all team members
    db.execute('DELETE FROM team_members WHERE team_id = ?', (team_id,))
    
    # Delete all retros in this team
    db.execute('DELETE FROM votes WHERE retro_id IN (SELECT id FROM retros WHERE team_id = ?)', (team_id,))
    db.execute('DELETE FROM events WHERE retro_id IN (SELECT id FROM retros WHERE team_id = ?)', (team_id,))
    db.execute('DELETE FROM retros WHERE team_id = ?', (team_id,))
    
    # Delete the team
    db.execute('DELETE FROM teams WHERE id = ?', (team_id,))
    db.commit()
    db.close()
    
    return jsonify({'success': True})

@app.route('/api/teams/<int:team_id>/members', methods=['GET'])
@login_required
def get_team_members(team_id):
    """Get all members of a team."""
    db = get_db()
    members = db.execute('''
        SELECT u.id, u.username, u.role, tm.added_at
        FROM team_members tm
        INNER JOIN users u ON tm.user_id = u.id
        WHERE tm.team_id = ?
        ORDER BY u.username ASC
    ''', (team_id,)).fetchall()
    db.close()
    return jsonify([dict(m) for m in members])

@app.route('/api/teams/<int:team_id>/members', methods=['POST'])
@admin_required
def add_team_member(team_id):
    """Add member to team (admin only)."""
    data = request.get_json()
    username = data.get('username', '').strip()
    
    if not username:
        return jsonify({'error': 'Username required'}), 400
    
    db = get_db()
    user = db.execute('SELECT id FROM users WHERE username = ?', (username,)).fetchone()
    
    if not user:
        db.close()
        return jsonify({'error': 'User not found'}), 404
    
    try:
        db.execute(
            'INSERT INTO team_members (team_id, user_id) VALUES (?, ?)',
            (team_id, user['id'])
        )
        db.commit()
        db.close()
        return jsonify({'success': True})
    except sqlite3.IntegrityError:
        db.close()
        return jsonify({'error': 'User already in team'}), 400

@app.route('/api/teams/<int:team_id>/members/<int:user_id>', methods=['DELETE'])
@admin_required
def remove_team_member(team_id, user_id):
    """Remove member from team (admin only)."""
    db = get_db()
    db.execute('DELETE FROM team_members WHERE team_id = ? AND user_id = ?', (team_id, user_id))
    db.commit()
    db.close()
    return jsonify({'success': True})

# ============================================================================
# RETRO MANAGEMENT
# ============================================================================

@app.route('/api/teams/<int:team_id>/retros', methods=['GET'])
@login_required
def list_retros(team_id):
    """List all retros for a team."""
    db = get_db()
    retros = db.execute('''
        SELECT r.*, u.username as creator
        FROM retros r
        LEFT JOIN users u ON r.created_by = u.id
        WHERE r.team_id = ?
        ORDER BY r.created_at DESC
    ''', (team_id,)).fetchall()
    db.close()
    return jsonify([dict(r) for r in retros])

@app.route('/api/teams/<int:team_id>/retros', methods=['POST'])
@admin_required
def create_retro(team_id):
    """Create new retro in a team (admin only)."""
    data = request.get_json()
    title = data.get('title', '').strip()
    
    if not title:
        return jsonify({'error': 'Title required'}), 400
    
    db = get_db()
    cursor = db.execute(
        'INSERT INTO retros (team_id, title, created_by) VALUES (?, ?, ?)',
        (team_id, title, session['user_id'])
    )
    db.commit()
    retro_id = cursor.lastrowid
    db.close()
    
    return jsonify({'success': True, 'retro_id': retro_id})

@app.route('/api/retros/<int:retro_id>', methods=['GET'])
@login_required
def get_retro(retro_id):
    """Get retro details."""
    db = get_db()
    retro = db.execute('SELECT * FROM retros WHERE id = ?', (retro_id,)).fetchone()
    db.close()
    
    if not retro:
        return jsonify({'error': 'Retro not found'}), 404
    
    return jsonify(dict(retro))


@app.route('/api/retros/<int:retro_id>', methods=['DELETE'])
@admin_required
def delete_retro(retro_id):
    """Delete retro (admin only)."""
    db = get_db()
    
    # Delete all votes for this retro
    db.execute('DELETE FROM votes WHERE retro_id = ?', (retro_id,))
    
    # Delete all events for this retro
    db.execute('DELETE FROM events WHERE retro_id = ?', (retro_id,))
    
    # Delete the retro
    db.execute('DELETE FROM retros WHERE id = ?', (retro_id,))
    db.commit()
    db.close()
    
    return jsonify({'success': True})

# ============================================================================
# EVENTS (within a retro)
# ============================================================================

@app.route('/api/retros/<int:retro_id>/events', methods=['GET'])
@login_required
def list_events(retro_id):
    """List all events in a retro."""
    db = get_db()
    events = db.execute('''
        SELECT e.id, e.text, u.username, e.created_at, e.color, e.category,
               COUNT(v.id) as vote_count
        FROM events e
        LEFT JOIN users u ON e.user_id = u.id
        LEFT JOIN votes v ON e.id = v.event_id
        WHERE e.retro_id = ? AND e.submitted = 1
        GROUP BY e.id
        ORDER BY e.created_at DESC
    ''', (retro_id,)).fetchall()
    db.close()
    return jsonify([dict(e) for e in events])

@app.route('/api/retros/<int:retro_id>/events', methods=['POST'])
@login_required
def create_event(retro_id):
    """Create event in a retro."""
    data = request.get_json()
    text = data.get('text', '').strip()
    category = data.get('category', 'improve').strip()
    
    if not text:
        return jsonify({'error': 'Event text required'}), 400
    
    db = get_db()
    color = category_color(category)
    cursor = db.execute(
        'INSERT INTO events (retro_id, user_id, text, color, category, submitted) VALUES (?, ?, ?, ?, ?, 1)',
        (retro_id, session['user_id'], text, color, category)
    )
    db.commit()
    event_id = cursor.lastrowid
    db.close()
    
    return jsonify({'success': True, 'event_id': event_id, 'color': color, 'category': category})


@app.route('/api/retros/<int:retro_id>/drafts', methods=['GET'])
@login_required
def list_drafts(retro_id):
    # List current user's draft events for a retro.
    db = get_db()
    drafts = db.execute(
        "SELECT e.id, e.text, e.category, e.color, e.created_at FROM events e WHERE e.retro_id = ? AND e.user_id = ? AND e.submitted = 0 ORDER BY e.created_at DESC",
        (retro_id, session['user_id'])
    ).fetchall()
    db.close()
    return jsonify([dict(d) for d in drafts])


@app.route('/api/retros/<int:retro_id>/drafts', methods=['POST'])
@login_required
def create_draft(retro_id):
    # Create a draft event for a retro.
    data = request.get_json()
    text = data.get('text', '').strip()
    category = data.get('category', 'improve').strip()

    if not text:
        return jsonify({'error': 'Event text required'}), 400

    color = category_color(category)

    db = get_db()
    cursor = db.execute(
        'INSERT INTO events (retro_id, user_id, text, color, category, submitted) VALUES (?, ?, ?, ?, ?, 0)',
        (retro_id, session['user_id'], text, color, category)
    )
    db.commit()
    event_id = cursor.lastrowid
    db.close()

    return jsonify({'success': True, 'event_id': event_id, 'color': color, 'category': category})


@app.route('/api/retros/<int:retro_id>/drafts/<int:event_id>', methods=['PUT'])
@login_required
def update_draft(retro_id, event_id):
    # Update a draft event (owner only).
    data = request.get_json()
    text = data.get('text', '').strip()
    category = data.get('category', 'improve').strip()

    if not text:
        return jsonify({'error': 'Event text required'}), 400

    db = get_db()
    event = db.execute(
        'SELECT user_id, submitted FROM events WHERE id = ? AND retro_id = ?',
        (event_id, retro_id)
    ).fetchone()

    if not event or event['user_id'] != session['user_id'] or event['submitted'] != 0:
        db.close()
        return jsonify({'error': 'Not authorized'}), 403

    color = category_color(category)
    db.execute(
        'UPDATE events SET text = ?, category = ?, color = ? WHERE id = ? AND retro_id = ?',
        (text, category, color, event_id, retro_id)
    )
    db.commit()
    db.close()

    return jsonify({'success': True, 'color': color, 'category': category})


@app.route('/api/retros/<int:retro_id>/drafts/<int:event_id>', methods=['DELETE'])
@login_required
def delete_draft(retro_id, event_id):
    # Delete a draft event (owner only).
    db = get_db()
    event = db.execute(
        'SELECT user_id, submitted FROM events WHERE id = ? AND retro_id = ?',
        (event_id, retro_id)
    ).fetchone()

    if not event or event['user_id'] != session['user_id'] or event['submitted'] != 0:
        db.close()
        return jsonify({'error': 'Not authorized'}), 403

    db.execute('DELETE FROM events WHERE id = ? AND retro_id = ?', (event_id, retro_id))
    db.commit()
    db.close()

    return jsonify({'success': True})


@app.route('/api/retros/<int:retro_id>/drafts/submit', methods=['POST'])
@login_required
def submit_drafts(retro_id):
    # Submit all draft events for current user in a retro.
    db = get_db()
    db.execute(
        'UPDATE events SET submitted = 1 WHERE retro_id = ? AND user_id = ? AND submitted = 0',
        (retro_id, session['user_id'])
    )
    db.commit()
    db.close()

    return jsonify({'success': True})

@app.route('/api/events/<int:event_id>', methods=['DELETE'])
@login_required
def delete_event(event_id):
    """Delete event (owner only)."""
    db = get_db()
    event = db.execute('SELECT user_id FROM events WHERE id = ?', (event_id,)).fetchone()
    
    if not event or event['user_id'] != session['user_id']:
        db.close()
        return jsonify({'error': 'Not authorized'}), 403
    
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
    # Get current user's votes in this retro.
    db = get_db()
    votes = db.execute(
        "SELECT v.event_id, v.rank FROM votes v INNER JOIN events e ON v.event_id = e.id WHERE v.retro_id = ? AND v.user_id = ? AND e.submitted = 1 ORDER BY v.rank DESC",
        (retro_id, session['user_id'])
    ).fetchall()
    submitted = db.execute(
        'SELECT 1 FROM vote_submissions WHERE retro_id = ? AND user_id = ?',
        (retro_id, session['user_id'])
    ).fetchone()
    db.close()

    return jsonify({
        'votes': [{'event_id': v['event_id'], 'points': v['rank']} for v in votes],
        'submitted': True if submitted else False
    })

@app.route('/api/retros/<int:retro_id>/votes', methods=['POST'])
@login_required
def submit_votes(retro_id):
    """Submit all votes for a retro. Expects: [{'event_id': X, 'points': 1}, ...]"""
    data = request.get_json()
    votes = data.get('votes', [])
    max_points = 3
    max_double = 2
    max_triple = 1

    db = get_db()
    already = db.execute(
        'SELECT 1 FROM vote_submissions WHERE retro_id = ? AND user_id = ?',
        (retro_id, session['user_id'])
    ).fetchone()
    if already:
        db.close()
        return jsonify({'error': 'Votes already submitted'}), 400

    count2 = 0
    count3 = 0
    for vote in votes:
        points = vote.get('points', vote.get('rank', 0))
        if not isinstance(points, int):
            db.close()
            return jsonify({'error': 'Points must be an integer'}), 400
        if points < 1 or points > max_points:
            db.close()
            return jsonify({'error': f'Points must be between 1 and {max_points}'}), 400
        if points == 2:
            count2 += 1
        if points == 3:
            count3 += 1

    if count2 > max_double:
        db.close()
        return jsonify({'error': f'You can assign 2 points to at most {max_double} items'}), 400
    if count3 > max_triple:
        db.close()
        return jsonify({'error': f'You can assign 3 points to at most {max_triple} item'}), 400
    
    try:
        db.execute('BEGIN')
        
        # Clear old votes
        db.execute('DELETE FROM votes WHERE retro_id = ? AND user_id = ?',
                   (retro_id, session['user_id']))
        
        # Insert new votes
        for vote in votes:
            points = vote.get('points', vote.get('rank', 0))
            db.execute(
                'INSERT INTO votes (retro_id, event_id, user_id, rank) VALUES (?, ?, ?, ?)',
                (retro_id, vote['event_id'], session['user_id'], points)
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


@app.route('/api/retros/<int:retro_id>/votes/submit', methods=['POST'])
@login_required
def finalize_votes(retro_id):
    # Finalize votes for this retro (lock further changes).
    db = get_db()
    existing = db.execute(
        'SELECT 1 FROM vote_submissions WHERE retro_id = ? AND user_id = ?',
        (retro_id, session['user_id'])
    ).fetchone()
    if existing:
        db.close()
        return jsonify({'success': True, 'already_submitted': True})

    db.execute(
        'INSERT INTO vote_submissions (retro_id, user_id) VALUES (?, ?)',
        (retro_id, session['user_id'])
    )
    db.commit()
    db.close()
    return jsonify({'success': True})

@app.route('/api/retros/<int:retro_id>/results', methods=['GET'])
@login_required
def get_results(retro_id):
    """Get aggregated results for a retro."""
    db = get_db()
    
    # Get all events
    all_events = db.execute('''
        SELECT id FROM events WHERE retro_id = ? AND submitted = 1
    ''', (retro_id,)).fetchall()
    event_ids = [e['id'] for e in all_events]

    # Aggregate points per event
    total_points = {event_id: 0 for event_id in event_ids}
    vote_counts = {event_id: 0 for event_id in event_ids}
    avg_points = {event_id: 0 for event_id in event_ids}

    point_rows = db.execute('''
        SELECT event_id, rank as points
        FROM votes
        WHERE retro_id = ?
    ''', (retro_id,)).fetchall()

    for row in point_rows:
        total_points[row['event_id']] += row['points']
        vote_counts[row['event_id']] += 1

    for event_id in event_ids:
        if vote_counts[event_id] > 0:
            avg_points[event_id] = round(total_points[event_id] / vote_counts[event_id], 2)

    # All events with their aggregated votes
    events = db.execute('''
        SELECT e.id, e.text, u.username as submitted_by, e.color, e.category
        FROM events e
        LEFT JOIN users u ON e.user_id = u.id
        WHERE e.retro_id = ? AND e.submitted = 1
        ORDER BY e.created_at DESC
    ''', (retro_id,)).fetchall()
    
    # Current user's votes
    user_votes = db.execute('''
        SELECT v.event_id, v.rank FROM votes v
        INNER JOIN events e ON v.event_id = e.id
        WHERE v.retro_id = ? AND v.user_id = ? AND e.submitted = 1
    ''', (retro_id, session['user_id'])).fetchall()
    
    db.close()
    
    # Build results with calculated ranks
    results = []
    for e in events:
        eid = e['id']
        results.append({
            'id': e['id'],
            'text': e['text'],
            'submitted_by': e['submitted_by'],
            'color': e['color'],
            'vote_count': vote_counts.get(eid, 0),
            'total_points': total_points.get(eid, 0),
            'avg_points': avg_points.get(eid, 0)
        })
    
    # Sort by total points (higher = higher priority)
    results.sort(key=lambda x: (-x['total_points'], x['id']))
    
    return jsonify({
        'results': results,
        'user_votes': {v['event_id']: v['rank'] for v in user_votes}
    })

# ============================================================================
# CLUSTERING (user similarity and grouping)
# ============================================================================

@app.route('/api/retros/<int:retro_id>/clusters', methods=['GET'])
@login_required
def get_clusters(retro_id):
    """
    Analyze user clustering based on voting similarity.
    
    Returns user-item points matrix, similarity matrix, and cluster assignments.
    Uses cosine similarity and K-means clustering.
    """
    db = get_db()
    
    # Get all events and votes
    events = db.execute('''
        SELECT id FROM events WHERE retro_id = ? AND submitted = 1
        ORDER BY id ASC
    ''', (retro_id,)).fetchall()
    event_ids = [e['id'] for e in events]
    
    users = db.execute('''
        SELECT DISTINCT u.id, u.username FROM users u
        INNER JOIN votes v ON u.id = v.user_id
        WHERE v.retro_id = ?
        ORDER BY u.id ASC
    ''', (retro_id,)).fetchall()
    user_ids = [u['id'] for u in users]
    user_names = [u['username'] for u in users]
    
    db.close()
    
    # Not enough data
    if len(user_ids) < 2 or len(event_ids) < 2:
        return jsonify({
            'error': 'Need at least 2 users and 2 events to cluster',
            'clusters': []
        }), 400
    
    # Build user-item points matrix
    # Matrix: rows = users, columns = items, values = points (0-3)
    matrix = np.zeros((len(user_ids), len(event_ids)))
    
    db = get_db()
    for i, user_id in enumerate(user_ids):
        votes = db.execute('''
            SELECT v.event_id, v.rank FROM votes v
            INNER JOIN events e ON v.event_id = e.id
            WHERE v.retro_id = ? AND v.user_id = ? AND e.submitted = 1
        ''', (retro_id, user_id)).fetchall()
        vote_dict = {v['event_id']: v['rank'] for v in votes}
        for j, event_id in enumerate(event_ids):
            # If user didn't vote for this item, use 0
            matrix[i, j] = vote_dict.get(event_id, 0)
    
    # Compute cosine similarity between users
    similarity_matrix = cosine_similarity(matrix)
    
    # Determine optimal number of clusters (2-4 based on user count)
    n_clusters = max(2, min(4, len(user_ids) // 3 + 1))
    
    # Apply K-means clustering
    kmeans = KMeans(n_clusters=n_clusters, random_state=42, n_init=10)
    cluster_labels = kmeans.fit_predict(matrix)
    
    # Get event texts and colors
    event_texts = {}
    event_colors = {}
    for event_id in event_ids:
        event = db.execute('SELECT text, color FROM events WHERE id = ?', (event_id,)).fetchone()
        event_texts[event_id] = event['text'] if event else f'Event {event_id}'
        event_colors[event_id] = event['color'] if event else '#808080'
    db.close()
    
    # Build cluster results
    clusters = []
    for cluster_id in range(n_clusters):
        cluster_user_indices = np.where(cluster_labels == cluster_id)[0]
        cluster_users = [user_names[i] for i in cluster_user_indices]
        
        # Find items this cluster prioritizes (highest average points)
        cluster_matrix = matrix[cluster_user_indices]
        avg_points = np.mean(cluster_matrix, axis=0)
        
        # Get top 3 items by priority (highest points)
        top_indices = np.argsort(avg_points)[::-1][:3]
        top_items = []
        for i in top_indices:
            if avg_points[i] > 0 or len(top_items) < 3:
                top_items.append({
                    'id': event_ids[i],
                    'text': event_texts[event_ids[i]],
                    'color': event_colors[event_ids[i]],
                    'avg_points': float(avg_points[i])
                })
        
        clusters.append({
            'id': cluster_id,
            'members': cluster_users,
            'size': len(cluster_users),
            'top_items': top_items
        })
    
    return jsonify({
        'clusters': clusters,
        'n_clusters': n_clusters,
        'n_users': len(user_ids),
        'similarity_matrix': similarity_matrix.tolist(),
        'users': user_names
    })

# ============================================================================
# ROOT CAUSE ANALYSIS (Five Whys)
# ============================================================================

@app.route('/api/retros/<int:retro_id>/events/<int:event_id>/analyses', methods=['GET'])
@login_required
def get_root_cause_analyses(retro_id, event_id):
    """Get all root cause analyses submitted for an event."""
    db = get_db()
    analyses = db.execute('''
        SELECT rca.id, rca.analysis, rca.submitted_by, rca.created_at,
               u.username as author
        FROM root_cause_analyses rca
        LEFT JOIN users u ON rca.submitted_by = u.id
        WHERE rca.retro_id = ? AND rca.event_id = ?
        ORDER BY rca.created_at DESC
    ''', (retro_id, event_id)).fetchall()
    db.close()
    
    return jsonify([dict(a) for a in analyses])


@app.route('/api/retros/<int:retro_id>/events/<int:event_id>/analyses', methods=['POST'])
@login_required
def submit_root_cause_analysis(retro_id, event_id):
    """Submit a root cause analysis for an event."""
    data = request.get_json()
    analysis = data.get('analysis', '').strip()
    
    if not analysis:
        return jsonify({'error': 'Analysis cannot be empty'}), 400
    
    db = get_db()
    db.execute('''
        INSERT INTO root_cause_analyses 
        (retro_id, event_id, submitted_by, analysis)
        VALUES (?, ?, ?, ?)
    ''', (retro_id, event_id, session['user_id'], analysis))
    db.commit()
    db.close()
    
    return jsonify({'success': True})


@app.route('/api/retros/<int:retro_id>/events/<int:event_id>/action-items', methods=['GET'])
@login_required
def get_action_items(retro_id, event_id):
    """Get action items for an event."""
    db = get_db()
    actions = db.execute('''
        SELECT id, description, owner,
               (SELECT username FROM users WHERE id = action_items.owner) as owner_name,
               due_date, status
        FROM action_items
        WHERE retro_id = ? AND event_id = ?
        ORDER BY created_at DESC
    ''', (retro_id, event_id)).fetchall()
    db.close()
    
    return jsonify([dict(a) for a in actions])


@app.route('/api/retros/<int:retro_id>/events/<int:event_id>/action-items', methods=['POST'])
@login_required
def save_action_items(retro_id, event_id):
    """Save action items for an event."""
    data = request.get_json()
    items = data.get('items', [])
    
    db = get_db()
    
    # Clear old items for this event
    db.execute('DELETE FROM action_items WHERE retro_id = ? AND event_id = ?',
               (retro_id, event_id))
    
    # Insert new items
    for item in items:
        db.execute('''
            INSERT INTO action_items
            (retro_id, event_id, description, owner, due_date, status)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (
            retro_id,
            event_id,
            item.get('description', ''),
            item.get('owner'),
            item.get('due_date'),
            item.get('status', 'open')
        ))
    
    db.commit()
    db.close()
    
    return jsonify({'success': True})

# ============================================================================
# SERVE FRONTEND
# ============================================================================

@app.route('/')
def index():
    """Serve frontend."""
    return send_from_directory('static', 'index.html')

@app.route('/binary-rank-test')
def binary_rank_test():
    """Simple binary ranking test - 49 items from retro 7."""
    db = get_db()
    events = db.execute('SELECT id, text FROM events WHERE retro_id = 7 ORDER BY id').fetchall()
    db.close()
    
    events_list = [{'id': e['id'], 'text': e['text']} for e in events]
    import json
    events_json = json.dumps(events_list)
    
    return f'''<!DOCTYPE html>
<html>
<head>
    <title>Binary Ranking</title>
    <style>
        * {{ margin: 0; padding: 0; box-sizing: border-box; }}
        body {{ font-family: sans-serif; background: #f5f5f5; height: 100vh; display: flex; flex-direction: column; }}
        .header {{ background: white; padding: 20px 40px; display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid #eee; }}
        .header h1 {{ font-size: 24px; }}
        .progress {{ display: flex; gap: 20px; align-items: center; }}
        .timer {{ font-size: 18px; font-weight: bold; }}
        .count {{ font-size: 16px; color: #666; }}
        .main {{ flex: 1; display: flex; gap: 0; }}
        .sidebar {{ background: white; padding: 20px; width: 280px; border-right: 1px solid #eee; overflow-y: auto; }}
        .sidebar h2 {{ font-size: 12px; color: #999; text-transform: uppercase; margin-bottom: 16px; letter-spacing: 1px; }}
        .ranked-item {{ padding: 10px; margin-bottom: 8px; background: #f9f9f9; border-radius: 6px; border-left: 4px solid #2196F3; font-size: 13px; line-height: 1.4; }}
        .ranked-number {{ display: inline-block; background: #2196F3; color: white; padding: 2px 8px; border-radius: 3px; margin-right: 8px; font-weight: bold; font-size: 12px; }}
        .ranked-text {{ color: #1a1a1a; }}
        .sidebar-empty {{ color: #999; font-size: 13px; padding: 10px; }}
        .container {{ flex: 1; display: flex; align-items: center; justify-content: center; gap: 40px; padding: 40px; }}
        .comparison {{ display: flex; gap: 40px; width: 100%; max-width: 1000px; }}
        .box {{ flex: 1; background: white; padding: 40px; border-radius: 12px; box-shadow: 0 2px 8px rgba(0,0,0,0.1); cursor: pointer; transition: all 0.2s; text-align: center; border: 3px solid transparent; }}
        .box:hover {{ transform: translateY(-4px); box-shadow: 0 4px 16px rgba(0,0,0,0.15); }}
        .box.left:hover {{ border-color: #4CAF50; }}
        .box.right:hover {{ border-color: #2196F3; }}
        .box-label {{ font-size: 12px; color: #999; text-transform: uppercase; margin-bottom: 16px; letter-spacing: 1px; }}
        .box-text {{ font-size: 18px; line-height: 1.6; color: #1a1a1a; }}
        .box.flash-left {{ animation: flashLeft 0.3s ease-out; }}
        .box.flash-right {{ animation: flashRight 0.3s ease-out; }}
        @keyframes flashLeft {{ 0% {{ background: #4CAF50; color: white; }} 100% {{ background: white; color: #1a1a1a; }} }}
        @keyframes flashRight {{ 0% {{ background: #2196F3; color: white; }} 100% {{ background: white; color: #1a1a1a; }} }}
        .empty {{ font-size: 24px; color: #999; }}
        body.screen-flash {{ animation: screenFlash 0.4s ease-out; }}
        @keyframes screenFlash {{ 0% {{ background: #FFD700; }} 50% {{ background: #FFA500; }} 100% {{ background: #f5f5f5; }} }}
    </style>
</head>
<body>
    <div class="header">
        <h1>Rank It</h1>
        <div class="progress">
            <div class="timer"><span id="timer">00:00</span> / 5:00</div>
            <div class="count"><strong id="ranked">0</strong> / 49</div>
        </div>
    </div>

    <div class="main">
        <div class="sidebar">
            <h2>Ranked</h2>
            <div id="sidebar-list"></div>
        </div>

        <div class="container">
            <div class="comparison" id="comparison">
                <div class="box left" onclick="chooseLeft()">
                    <div class="box-label">This is more important</div>
                    <div class="box-text" id="left">Loading...</div>
                </div>
                <div class="box right" onclick="chooseRight()">
                    <div class="box-label">Or this one</div>
                    <div class="box-text" id="right">Loading...</div>
                </div>
            </div>
        </div>
    </div>

    <script>
        const events = {events_json};
        let ranked = [];
        let unranked = [...events];
        let startTime = Date.now();
        let busy = false;
        let currentItem = null;
        let searchLeft = 0;
        let searchRight = 0;

        setInterval(() => {{
            const elapsed = Math.floor((Date.now() - startTime) / 1000);
            const m = Math.floor(elapsed / 60);
            const s = elapsed % 60;
            document.getElementById('timer').textContent = `${{String(m).padStart(2, '0')}}:${{String(s).padStart(2, '0')}}`;
        }}, 100);

        function getNextItem() {{
            if (unranked.length === 0) return null;
            return unranked[0];
        }}

        function getPivotIndex() {{
            return Math.floor((searchLeft + searchRight) / 2);
        }}

        function getPivot() {{
            const idx = getPivotIndex();
            if (idx >= 0 && idx < ranked.length) return ranked[idx];
            return null;
        }}

        function startInsert() {{
            if (unranked.length === 0) return;
            
            currentItem = unranked[0];
            
            if (ranked.length === 0) {{
                // First item - no search needed, insert immediately
                ranked.push(currentItem);
                unranked.shift();
                startInsert(); // Get next item
            }} else {{
                // Start binary search
                searchLeft = 0;
                searchRight = ranked.length - 1;
            }}
        }}

        function insertItem(direction) {{
            const pivot = getPivot();
            if (direction === 'left') {{
                // currentItem is more important than pivot, search in left half
                searchRight = getPivotIndex() - 1;
            }} else {{
                // currentItem is less important than pivot, search in right half
                searchLeft = getPivotIndex() + 1;
            }}

            // Check if search is done
            if (searchLeft > searchRight) {{
                // Insert at searchLeft position
                ranked.splice(searchLeft, 0, currentItem);
                unranked.shift();
                startInsert(); // Get next item
                return true;
            }}
            return false; // More comparisons needed
        }}

        function render() {{
            document.getElementById('ranked').textContent = ranked.length;

            // Update sidebar
            const sidebarList = document.getElementById('sidebar-list');
            if (ranked.length === 0) {{
                sidebarList.innerHTML = '<div class="sidebar-empty">None yet...</div>';
            }} else {{
                sidebarList.innerHTML = ranked.map((e, i) =>
                    `<div class="ranked-item"><span class="ranked-number">${{i + 1}}</span><span class="ranked-text">${{e.text}}</span></div>`
                ).join('');
                setTimeout(() => {{ sidebarList.scrollTop = sidebarList.scrollHeight; }}, 0);
            }}

            if (!currentItem && unranked.length === 0) {{
                // All done
                document.getElementById('comparison').innerHTML = '<div class="empty">All done! 🎉</div>';
                return;
            }}

            if (!currentItem) {{
                // This shouldn't happen, but fallback
                document.getElementById('left').textContent = 'Ready...';
                document.getElementById('right').textContent = '...';
                return;
            }}

            const pivot = getPivot();
            document.getElementById('left').textContent = currentItem.text;
            
            if (!pivot) {{
                // Shouldn't happen
                document.getElementById('right').innerHTML = '<em style="color: #999;">No pivot</em>';
                document.querySelector('.right').style.pointerEvents = 'none';
                document.querySelector('.right').style.opacity = '0.5';
            }} else {{
                document.getElementById('right').textContent = pivot.text;
                document.querySelector('.right').style.pointerEvents = 'auto';
                document.querySelector('.right').style.opacity = '1';
                const pivotPos = getPivotIndex() + 1;
                document.querySelector('.right .box-label').textContent = 'Ranked at #' + pivotPos;
            }}
        }}

        function chooseLeft() {{
            if (busy || !currentItem) return;
            busy = true;

            document.querySelector('.left').classList.add('flash-left');
            setTimeout(() => {{
                const done = insertItem('left');
                document.querySelector('.left').classList.remove('flash-left');
                
                if (done) {{
                    document.body.classList.add('screen-flash');
                    setTimeout(() => {{
                        document.body.classList.remove('screen-flash');
                        render();
                        busy = false;
                    }}, 150);
                }} else {{
                    render();
                    busy = false;
                }}
            }}, 150);
        }}

        function chooseRight() {{
            if (busy || !currentItem || ranked.length === 0) return;
            busy = true;

            document.querySelector('.right').classList.add('flash-right');
            setTimeout(() => {{
                const done = insertItem('right');
                document.querySelector('.right').classList.remove('flash-right');
                
                if (done) {{
                    document.body.classList.add('screen-flash');
                    setTimeout(() => {{
                        document.body.classList.remove('screen-flash');
                        render();
                        busy = false;
                    }}, 150);
                }} else {{
                    render();
                    busy = false;
                }}
            }}, 150);
        }}

        // Initialize - start first item
        startInsert();
        render();

        document.addEventListener('keydown', (e) => {{
            if (e.key === 'ArrowLeft') chooseLeft();
            if (e.key === 'ArrowRight') chooseRight();
        }});
    </script>
</body>
</html>'''

@app.route('/quicksort-rank-test')
def quicksort_rank_test():
    """Quicksort-style ranking - partition items against a pivot."""
    db = get_db()
    events = db.execute('SELECT id, text FROM events WHERE retro_id = 7 ORDER BY id').fetchall()
    db.close()
    
    events_list = [{'id': e['id'], 'text': e['text']} for e in events]
    import json
    events_json = json.dumps(events_list)
    
    return f'''<!DOCTYPE html>
<html>
<head>
    <title>Quicksort Ranking</title>
    <style>
        * {{ margin: 0; padding: 0; box-sizing: border-box; }}
        body {{ font-family: sans-serif; background: #f5f5f5; height: 100vh; display: flex; flex-direction: column; }}
        .header {{ background: white; padding: 20px 40px; display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid #eee; }}
        .header h1 {{ font-size: 24px; }}
        .progress {{ display: flex; gap: 20px; align-items: center; }}
        .timer {{ font-size: 18px; font-weight: bold; }}
        .count {{ font-size: 16px; color: #666; }}
        .main {{ flex: 1; display: flex; gap: 0; }}
        .sidebar {{ background: white; padding: 20px; width: 280px; border-right: 1px solid #eee; overflow-y: auto; }}
        .sidebar h2 {{ font-size: 12px; color: #999; text-transform: uppercase; margin-bottom: 16px; letter-spacing: 1px; }}
        .ranked-item {{ padding: 10px; margin-bottom: 8px; background: #f9f9f9; border-radius: 6px; border-left: 4px solid #2196F3; font-size: 13px; line-height: 1.4; }}
        .ranked-number {{ display: inline-block; background: #2196F3; color: white; padding: 2px 8px; border-radius: 3px; margin-right: 8px; font-weight: bold; font-size: 12px; }}
        .sidebar-empty {{ color: #999; font-size: 13px; padding: 10px; }}
        .container {{ flex: 1; display: flex; align-items: center; justify-content: center; gap: 40px; padding: 40px; }}
        .comparison {{ display: flex; gap: 40px; width: 100%; max-width: 1000px; }}
        .box {{ flex: 1; background: white; padding: 40px; border-radius: 12px; box-shadow: 0 2px 8px rgba(0,0,0,0.1); cursor: pointer; transition: all 0.2s; text-align: center; border: 3px solid transparent; }}
        .box:hover {{ transform: translateY(-4px); box-shadow: 0 4px 16px rgba(0,0,0,0.15); }}
        .box.left:hover {{ border-color: #4CAF50; }}
        .box.right:hover {{ border-color: #FF6B6B; }}
        .box-label {{ font-size: 12px; color: #999; text-transform: uppercase; margin-bottom: 16px; letter-spacing: 1px; }}
        .box-text {{ font-size: 18px; line-height: 1.6; color: #1a1a1a; }}
        .box.flash-left {{ animation: flashLeft 0.3s ease-out; }}
        .box.flash-right {{ animation: flashRight 0.3s ease-out; }}
        @keyframes flashLeft {{ 0% {{ background: #4CAF50; color: white; }} 100% {{ background: white; color: #1a1a1a; }} }}
        @keyframes flashRight {{ 0% {{ background: #FF6B6B; color: white; }} 100% {{ background: white; color: #1a1a1a; }} }}
        .empty {{ font-size: 24px; color: #999; }}
        body.screen-flash {{ animation: screenFlash 0.4s ease-out; }}
        @keyframes screenFlash {{ 0% {{ background: #FFD700; }} 50% {{ background: #FFA500; }} 100% {{ background: #f5f5f5; }} }}
    </style>
</head>
<body>
    <div class="header">
        <h1>Quicksort Ranking</h1>
        <div class="progress">
            <div class="timer"><span id="timer">00:00</span> / 5:00</div>
            <div class="count"><strong id="ranked">0</strong> / 49</div>
        </div>
    </div>

    <div class="main">
        <div class="sidebar">
            <h2>Sorted</h2>
            <div id="sidebar-list"></div>
        </div>

        <div class="container">
            <div class="comparison" id="comparison">
                <div class="box left" onclick="chooseLeft()">
                    <div class="box-label">More important</div>
                    <div class="box-text" id="left">Loading...</div>
                </div>
                <div class="box right" onclick="chooseRight()">
                    <div class="box-label">Less important</div>
                    <div class="box-text" id="right">Loading...</div>
                </div>
            </div>
        </div>
    </div>

    <script>
        const events = {events_json};
        let sorted = [];
        let startTime = Date.now();
        let busy = false;
        let currentItem = null;
        let currentPivot = null;
        let itemsToCompare = [];
        let compareStack = [];

        setInterval(() => {{
            const elapsed = Math.floor((Date.now() - startTime) / 1000);
            const m = Math.floor(elapsed / 60);
            const s = elapsed % 60;
            document.getElementById('timer').textContent = `${{String(m).padStart(2, '0')}}:${{String(s).padStart(2, '0')}}`;
        }}, 100);

        function getUnsorted() {{
            return events.filter(e => !sorted.find(s => s.id === e.id));
        }}

        function startPartition() {{
            const unsorted = getUnsorted();
            if (unsorted.length === 0) {{
                return false; // All done
            }}
            
            currentPivot = unsorted[0];
            itemsToCompare = unsorted.slice(1);
            
            if (itemsToCompare.length === 0) {{
                // Last item
                sorted.push(currentPivot);
                currentPivot = null;
                return startPartition();
            }}
            
            currentItem = itemsToCompare.shift();
            return true;
        }}

        function render() {{
            document.getElementById('ranked').textContent = sorted.length;

            const sidebarList = document.getElementById('sidebar-list');
            if (sorted.length === 0) {{
                sidebarList.innerHTML = '<div class="sidebar-empty">None yet...</div>';
            }} else {{
                sidebarList.innerHTML = sorted.map((e, i) =>
                    `<div class="ranked-item"><span class="ranked-number">${{i + 1}}</span><span class="ranked-text">${{e.text}}</span></div>`
                ).join('');
                setTimeout(() => {{ sidebarList.scrollTop = sidebarList.scrollHeight; }}, 0);
            }}

            if (!currentItem || !currentPivot) {{
                if (sorted.length === 49) {{
                    document.getElementById('comparison').innerHTML = '<div class="empty">All sorted! 🎉</div>';
                }} else {{
                    document.getElementById('comparison').innerHTML = '<div class="empty">Preparing...</div>';
                }}
                return;
            }}

            document.getElementById('left').textContent = currentItem.text;
            document.getElementById('right').textContent = currentPivot.text;
            document.querySelector('.right .box-label').textContent = `Pivot (${{itemsToCompare.length}} left)`;
        }}

        function chooseLeft() {{
            if (busy || !currentItem || !currentPivot) return;
            busy = true;

            document.querySelector('.left').classList.add('flash-left');
            setTimeout(() => {{
                document.querySelector('.left').classList.remove('flash-left');
                
                // MORE important than pivot - move to left
                if (itemsToCompare.length > 0) {{
                    currentItem = itemsToCompare.shift();
                    render();
                    busy = false;
                }} else {{
                    sorted.push(currentPivot);
                    currentPivot = null;
                    currentItem = null;
                    
                    if (startPartition()) {{
                        render();
                        busy = false;
                    }} else {{
                        document.body.classList.add('screen-flash');
                        setTimeout(() => {{
                            document.body.classList.remove('screen-flash');
                            render();
                            busy = false;
                        }}, 150);
                    }}
                }}
            }}, 150);
        }}

        function chooseRight() {{
            if (busy || !currentItem || !currentPivot) return;
            busy = true;

            document.querySelector('.right').classList.add('flash-right');
            setTimeout(() => {{
                document.querySelector('.right').classList.remove('flash-right');
                
                // LESS important than pivot - goes before it in sorted
                sorted.push(currentItem);
                
                if (itemsToCompare.length > 0) {{
                    currentItem = itemsToCompare.shift();
                    render();
                    busy = false;
                }} else {{
                    sorted.push(currentPivot);
                    currentPivot = null;
                    currentItem = null;
                    
                    if (startPartition()) {{
                        render();
                        busy = false;
                    }} else {{
                        document.body.classList.add('screen-flash');
                        setTimeout(() => {{
                            document.body.classList.remove('screen-flash');
                            render();
                            busy = false;
                        }}, 150);
                    }}
                }}
            }}, 150);
        }}

        startPartition();
        render();

        document.addEventListener('keydown', (e) => {{
            if (e.key === 'ArrowLeft') chooseLeft();
            if (e.key === 'ArrowRight') chooseRight();
        }});
    </script>
</body>
</html>'''

@app.route('/hierarchical-rank-test')
def hierarchical_rank_test():
    """Hierarchical ranking - coarse to fine. Fully rank top tier, then refine lower tiers."""
    db = get_db()
    events = db.execute('SELECT id, text FROM events WHERE retro_id = 7 ORDER BY id').fetchall()
    db.close()
    
    events_list = [{'id': e['id'], 'text': e['text']} for e in events]
    import json
    events_json = json.dumps(events_list)
    
    return f'''<!DOCTYPE html>
<html>
<head>
    <title>Hierarchical Ranking</title>
    <style>
        * {{ margin: 0; padding: 0; box-sizing: border-box; }}
        body {{ font-family: sans-serif; background: #f5f5f5; height: 100vh; display: flex; flex-direction: column; }}
        .header {{ background: white; padding: 20px 40px; display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid #eee; }}
        .header h1 {{ font-size: 24px; }}
        .phase {{ display: inline-block; background: #2196F3; color: white; padding: 4px 12px; border-radius: 12px; font-size: 12px; margin-left: 16px; }}
        .progress {{ display: flex; gap: 20px; align-items: center; }}
        .timer {{ font-size: 18px; font-weight: bold; }}
        .count {{ font-size: 16px; color: #666; }}
        .main {{ flex: 1; display: flex; gap: 0; }}
        .sidebar {{ background: white; padding: 20px; width: 350px; border-right: 1px solid #eee; overflow-y: auto; }}
        .sidebar h3 {{ font-size: 11px; color: #999; text-transform: uppercase; margin: 16px 0 8px 0; letter-spacing: 1px; font-weight: 600; }}
        .sidebar h3:first-child {{ margin-top: 0; }}
        .ranked-item {{ padding: 8px; margin-bottom: 6px; background: #f9f9f9; border-radius: 4px; border-left: 3px solid #2196F3; font-size: 12px; line-height: 1.3; }}
        .ranked-number {{ display: inline-block; background: #2196F3; color: white; padding: 1px 6px; border-radius: 2px; margin-right: 6px; font-weight: bold; font-size: 11px; }}
        .tier2 {{ border-left-color: #FF9800; }}
        .tier3 {{ border-left-color: #9C27B0; }}
        .unranked-item {{ padding: 8px; margin-bottom: 6px; background: #f5f5f5; border-radius: 4px; border-left: 3px solid #ccc; font-size: 12px; line-height: 1.3; color: #999; }}
        .sidebar-empty {{ color: #999; font-size: 12px; padding: 8px; }}
        .container {{ flex: 1; display: flex; align-items: center; justify-content: center; gap: 40px; padding: 40px; }}
        .comparison {{ display: flex; gap: 40px; width: 100%; max-width: 1000px; }}
        .box {{ flex: 1; background: white; padding: 40px; border-radius: 12px; box-shadow: 0 2px 8px rgba(0,0,0,0.1); cursor: pointer; transition: all 0.2s; text-align: center; border: 3px solid transparent; }}
        .box:hover {{ transform: translateY(-4px); box-shadow: 0 4px 16px rgba(0,0,0,0.15); }}
        .box.left:hover {{ border-color: #4CAF50; }}
        .box.right:hover {{ border-color: #2196F3; }}
        .box-label {{ font-size: 12px; color: #999; text-transform: uppercase; margin-bottom: 16px; letter-spacing: 1px; }}
        .box-text {{ font-size: 18px; line-height: 1.6; color: #1a1a1a; }}
        .box.flash-left {{ animation: flashLeft 0.3s ease-out; }}
        .box.flash-right {{ animation: flashRight 0.3s ease-out; }}
        @keyframes flashLeft {{ 0% {{ background: #4CAF50; color: white; }} 100% {{ background: white; color: #1a1a1a; }} }}
        @keyframes flashRight {{ 0% {{ background: #2196F3; color: white; }} 100% {{ background: white; color: #1a1a1a; }} }}
        .empty {{ font-size: 24px; color: #999; }}
        body.screen-flash {{ animation: screenFlash 0.4s ease-out; }}
        @keyframes screenFlash {{ 0% {{ background: #FFD700; }} 50% {{ background: #FFA500; }} 100% {{ background: #f5f5f5; }} }}
    </style>
</head>
<body>
    <div class="header">
        <h1>Hierarchical Ranking <span class="phase" id="phase">Tier 1 (Top 25%)</span></h1>
        <div class="progress">
            <div class="timer"><span id="timer">00:00</span> / 5:00</div>
            <div class="count"><strong id="ranked">0</strong> / 49</div>
        </div>
    </div>

    <div class="main">
        <div class="sidebar">
            <h3>Tier 1 (Ranked)</h3>
            <div id="tier1-list"></div>
            <h3>Tier 2 (Not Ranked Yet)</h3>
            <div id="tier2-list"></div>
            <h3>Tier 3 (Bottom)</h3>
            <div id="tier3-list"></div>
        </div>

        <div class="container">
            <div class="comparison" id="comparison">
                <div class="box left" onclick="chooseLeft()">
                    <div class="box-label">More important</div>
                    <div class="box-text" id="left">Loading...</div>
                </div>
                <div class="box right" onclick="chooseRight()">
                    <div class="box-label">Less important</div>
                    <div class="box-text" id="right">Loading...</div>
                </div>
            </div>
        </div>
    </div>

    <script>
        const events = {events_json};
        let tier1 = [];  // Fully ranked top 25%
        let tier2 = [];  // Partially ranked 25-50%
        let tier3 = [];  // Bottom 50% (unranked)
        let phase = 1;   // 1, 2, or 3
        let startTime = Date.now();
        let busy = false;
        let currentItem = null;
        let searchLeft = 0;
        let searchRight = 0;

        setInterval(() => {{
            const elapsed = Math.floor((Date.now() - startTime) / 1000);
            const m = Math.floor(elapsed / 60);
            const s = elapsed % 60;
            document.getElementById('timer').textContent = `${{String(m).padStart(2, '0')}}:${{String(s).padStart(2, '0')}}`;
        }}, 100);

        function getTierList() {{
            return phase === 1 ? tier1 : phase === 2 ? tier2 : tier3;
        }}

        function getUnranked() {{
            if (phase === 1) {{
                return events.filter(e => !tier1.find(t => t.id === e.id) && !tier2.find(t => t.id === e.id) && !tier3.find(t => t.id === e.id));
            }} else if (phase === 2) {{
                return tier2.filter(e => e.fully_ranked !== true);
            }} else {{
                return tier3.filter(e => e.fully_ranked !== true);
            }}
        }}

        function getPivotIndex() {{
            const tier = getTierList();
            const threshold = phase === 1 ? Math.ceil(tier.length * 0.5) : Math.ceil(tier.length * 0.5);
            return Math.floor((searchLeft + searchRight) / 2);
        }}

        function getPivot() {{
            const idx = getPivotIndex();
            const tier = getTierList();
            if (idx >= 0 && idx < tier.length) return tier[idx];
            return null;
        }}

        function startInsert() {{
            const unranked = getUnranked();
            if (unranked.length === 0) {{
                // Move to next phase
                if (phase === 1) {{
                    phase = 2;
                    startInsert();
                }} else if (phase === 2) {{
                    phase = 3;
                    startInsert();
                }}
                return;
            }}
            
            currentItem = unranked[0];
            const tier = getTierList();
            
            if (tier.length === 0) {{
                // First item in this tier
                tier.push(currentItem);
                // Remove from lower tiers if moving up
                const idx2 = tier2.indexOf(currentItem);
                if (idx2 !== -1) tier2.splice(idx2, 1);
                const idx3 = tier3.indexOf(currentItem);
                if (idx3 !== -1) tier3.splice(idx3, 1);
                startInsert();
            }} else {{
                // Compare to LOWEST ranked item in this tier first
                searchLeft = 0;
                searchRight = tier.length - 1;
            }}
        }}

        function insertItem(direction) {{
            const tier = getTierList();
            const lowestIdx = tier.length - 1;
            const lowest = tier[lowestIdx];
            
            // First comparison is against the lowest ranked item
            if (searchRight === tier.length - 1 && searchLeft === 0) {{
                // First comparison
                if (direction === 'left') {{
                    // Item is MORE important than the lowest - do binary search
                    searchRight = lowestIdx - 1;
                }} else {{
                    // Item is LESS important than the lowest - put in next tier
                    if (phase === 1) {{
                        tier2.push(currentItem);
                    }} else if (phase === 2) {{
                        tier3.push(currentItem);
                    }}
                    currentItem = null;
                    startInsert();
                    return true;
                }}
                return false;
            }}
            
            // Binary search within tier
            if (direction === 'left') {{
                searchRight = getPivotIndex() - 1;
            }} else {{
                searchLeft = getPivotIndex() + 1;
            }}

            if (searchLeft > searchRight) {{
                // Insert at position
                tier.splice(searchLeft, 0, currentItem);
                currentItem = null;
                startInsert();
                return true;
            }}
            return false;
        }}

        function render() {{
            document.getElementById('ranked').textContent = tier1.length + tier2.filter(t => t.fully_ranked).length + tier3.filter(t => t.fully_ranked).length;
            document.getElementById('phase').textContent = phase === 1 ? 'Tier 1 (Top 25%)' : phase === 2 ? 'Tier 2 (25-50%)' : 'Tier 3 (Bottom)';

            // Update sidebar
            document.getElementById('tier1-list').innerHTML = tier1.map((e, i) =>
                `<div class="ranked-item"><span class="ranked-number">${{i + 1}}</span><span>${{e.text}}</span></div>`
            ).join('') || '<div class="sidebar-empty">None yet</div>';

            document.getElementById('tier2-list').innerHTML = tier2.map(e =>
                `<div class="unranked-item">• ${{e.text}}</div>`
            ).join('') || '<div class="sidebar-empty">None yet</div>';

            document.getElementById('tier3-list').innerHTML = tier3.map(e =>
                `<div class="unranked-item">• ${{e.text}}</div>`
            ).join('') || '<div class="sidebar-empty">None yet</div>';

            if (!currentItem) {{
                if (getUnranked().length === 0 && phase === 3) {{
                    document.getElementById('comparison').innerHTML = '<div class="empty">Complete! 🎉</div>';
                }} else {{
                    document.getElementById('comparison').innerHTML = '<div class="empty">Next tier...</div>';
                }}
                return;
            }}

            const tier = getTierList();
            let pivot;
            
            // First comparison in tier - compare against lowest
            if (searchRight === tier.length - 1 && searchLeft === 0 && tier.length > 0) {{
                pivot = tier[tier.length - 1];
                document.querySelector('.right .box-label').textContent = 'Threshold (lowest in tier)';
            }} else {{
                pivot = getPivot();
                document.querySelector('.right .box-label').textContent = phase === 1 ? 'Top tier' : phase === 2 ? 'Refining tier 2' : 'Refining tier 3';
            }}
            
            document.getElementById('left').textContent = currentItem.text;
            document.getElementById('right').textContent = pivot ? pivot.text : '...';
        }}

        function chooseLeft() {{
            if (busy || !currentItem) return;
            busy = true;

            document.querySelector('.left').classList.add('flash-left');
            setTimeout(() => {{
                document.querySelector('.left').classList.remove('flash-left');
                const done = insertItem('left');
                if (done) {{
                    document.body.classList.add('screen-flash');
                    setTimeout(() => {{
                        document.body.classList.remove('screen-flash');
                        render();
                        busy = false;
                    }}, 150);
                }} else {{
                    render();
                    busy = false;
                }}
            }}, 150);
        }}

        function chooseRight() {{
            if (busy || !currentItem) return;
            busy = true;

            document.querySelector('.right').classList.add('flash-right');
            setTimeout(() => {{
                document.querySelector('.right').classList.remove('flash-right');
                const done = insertItem('right');
                if (done) {{
                    document.body.classList.add('screen-flash');
                    setTimeout(() => {{
                        document.body.classList.remove('screen-flash');
                        render();
                        busy = false;
                    }}, 150);
                }} else {{
                    render();
                    busy = false;
                }}
            }}, 150);
        }}

        startInsert();
        render();

        document.addEventListener('keydown', (e) => {{
            if (e.key === 'ArrowLeft') chooseLeft();
            if (e.key === 'ArrowRight') chooseRight();
        }});
    </script>
</body>
</html>'''

if __name__ == '__main__':
    if not os.path.exists(DATABASE):
        init_db()
    app.run(host='0.0.0.0', port=5003, debug=True)
