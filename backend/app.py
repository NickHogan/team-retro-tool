#!/usr/bin/env python3
"""
Team Retro Tool - Clean Backend
Multiple retros per team, ordered ranking within each retro.
"""

from flask import Flask, request, jsonify, session, send_from_directory
from flask_cors import CORS
import sqlite3
import hashlib
import secrets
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
    db.commit()
    db.close()

def hash_password(password):
    """Hash password using SHA256."""
    return hashlib.sha256(password.encode()).hexdigest()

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

# ============================================================================
# RETRO MANAGEMENT
# ============================================================================

@app.route('/api/retros', methods=['GET'])
@login_required
def list_retros():
    """List all retros."""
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
@admin_required
def create_retro():
    """Create new retro (admin only)."""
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
    """Create event in a retro."""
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
    """Get current user's votes in this retro."""
    db = get_db()
    votes = db.execute('''
        SELECT event_id, rank FROM votes
        WHERE retro_id = ? AND user_id = ?
        ORDER BY rank ASC
    ''', (retro_id, session['user_id'])).fetchall()
    db.close()
    
    # Return as ordered list
    return jsonify({
        'votes': [{'event_id': v['event_id'], 'rank': v['rank']} for v in votes]
    })

@app.route('/api/retros/<int:retro_id>/votes', methods=['POST'])
@login_required
def submit_votes(retro_id):
    """Submit all votes for a retro. Expects: [{'event_id': X, 'rank': 1}, ...]"""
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
    """Get aggregated results for a retro."""
    db = get_db()
    
    # All events with their aggregated votes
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
    
    # Current user's votes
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
# CLUSTERING (user similarity and grouping)
# ============================================================================

@app.route('/api/retros/<int:retro_id>/clusters', methods=['GET'])
@login_required
def get_clusters(retro_id):
    """
    Analyze user clustering based on ranking similarity.
    
    Returns user-item ranking matrix, similarity matrix, and cluster assignments.
    Uses cosine similarity and K-means clustering.
    """
    db = get_db()
    
    # Get all events and votes
    events = db.execute('''
        SELECT id FROM events WHERE retro_id = ?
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
    
    # Build user-item ranking matrix
    # Matrix: rows = users, columns = items, values = rank (lower rank = higher priority)
    matrix = np.zeros((len(user_ids), len(event_ids)))
    
    db = get_db()
    for i, user_id in enumerate(user_ids):
        votes = db.execute('''
            SELECT event_id, rank FROM votes
            WHERE retro_id = ? AND user_id = ?
        ''', (retro_id, user_id)).fetchall()
        vote_dict = {v['event_id']: v['rank'] for v in votes}
        for j, event_id in enumerate(event_ids):
            # Use negative rank so cosine similarity works intuitively
            # (1 = highest priority, higher numbers = lower priority)
            matrix[i, j] = vote_dict.get(event_id, 0)
    
    # Handle all-zero rows (user didn't vote)
    # Add small noise to avoid zero vectors in cosine similarity
    matrix[matrix == 0] = np.nan
    
    # Compute cosine similarity between users
    # Replace NaN with 0 for similarity calculation
    matrix_filled = np.nan_to_num(matrix, nan=0)
    similarity_matrix = cosine_similarity(matrix_filled)
    
    # Determine optimal number of clusters (2-4 based on user count)
    n_clusters = max(2, min(4, len(user_ids) // 3 + 1))
    
    # Apply K-means clustering
    kmeans = KMeans(n_clusters=n_clusters, random_state=42, n_init=10)
    cluster_labels = kmeans.fit_predict(matrix_filled)
    
    # Get event texts
    event_texts = {}
    for event_id in event_ids:
        event = db.execute('SELECT text FROM events WHERE id = ?', (event_id,)).fetchone()
        event_texts[event_id] = event['text'] if event else f'Event {event_id}'
    db.close()
    
    # Build cluster results
    clusters = []
    for cluster_id in range(n_clusters):
        cluster_user_indices = np.where(cluster_labels == cluster_id)[0]
        cluster_users = [user_names[i] for i in cluster_user_indices]
        
        # Find items this cluster prioritizes (lowest average rank)
        cluster_matrix = matrix_filled[cluster_user_indices]
        avg_ranks = np.nanmean(cluster_matrix, axis=0)
        
        # Get top 3 items by priority (lowest rank)
        top_indices = np.argsort(avg_ranks)[:3]
        top_items = []
        for i in top_indices:
            if avg_ranks[i] > 0:
                top_items.append({
                    'id': event_ids[i],
                    'text': event_texts[event_ids[i]],
                    'avg_rank': float(avg_ranks[i])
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
        SELECT id, analysis, submitted_by,
               (SELECT username FROM users WHERE id = root_cause_analyses.submitted_by) as author,
               created_at
        FROM root_cause_analyses
        WHERE retro_id = ? AND event_id = ?
        ORDER BY created_at DESC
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

if __name__ == '__main__':
    if not os.path.exists(DATABASE):
        init_db()
    app.run(host='0.0.0.0', port=5003, debug=True)
