# Team Retro Tool

A simple, elegant web application for running team retrospectives. Collect events from the past week, rank them by priority through democratic voting, and identify what's most important for the team to focus on next.

## Features

- **Multiple Retros**: Create separate retrospectives for each week/sprint
- **Event Collection**: Team members submit events (what happened, what didn't go well, what could improve)
- **Drag-to-Rank**: Intuitive drag-and-drop interface to order events by priority
- **Auto-Save**: Rankings save instantly when you drop items
- **Real-Time Results**: See aggregated team priorities with voting statistics
- **Simple & Clean**: No complex workflows, just add → rank → see results

## Quick Start

### Prerequisites
- Python 3.8+
- Flask
- SQLite (included in Python)

### Installation

```bash
# Clone the repository
git clone https://github.com/yourusername/team-retro-tool.git
cd team-retro-tool/backend

# Install dependencies
pip install flask flask-cors

# Run the server
python app.py
```

The app will start at `http://localhost:5003`

### First Time Setup

1. Open `http://localhost:5003` in your browser
2. Create an account (username/password)
3. Create a new retro (e.g., "Week of Feb 10")
4. Invite team members to join using the same server
5. Start adding events and ranking!

## How It Works

### Workflow

1. **Add Events**
   - Team members describe what happened last week
   - Simple text input, one event per line
   - Events are anonymous (only submitter name shown)

2. **Rank Events**
   - Click an event to add it to your ranking
   - Drag items up/down to order by priority
   - Hover shows where it will land (green border)
   - Automatically saves when you drop

3. **View Results**
   - See all events sorted by total rank score
   - Lowest score = highest priority
   - Shows vote count and average rank for each event

## Architecture

### Backend (Flask + SQLite)

```
app.py
├── Database Layer
│   ├── init_db()          - Initialize database schema
│   ├── get_db()           - Get database connection
│   └── Schema: users, retros, events, votes
│
├── Auth Routes
│   ├── /api/register      - Create new user
│   ├── /api/login         - Authenticate user
│   ├── /api/logout        - Clear session
│   └── /api/me            - Get current user
│
├── Retro Management
│   ├── /api/retros        - List retros (GET) or create (POST)
│   └── /api/retros/<id>   - Get retro details
│
├── Events
│   ├── /api/retros/<id>/events - List events or create
│   └── /api/events/<id>        - Delete event
│
├── Voting
│   ├── /api/retros/<id>/votes  - Get user votes (GET) or submit (POST)
│   └── /api/retros/<id>/results - Get aggregated results
│
└── Frontend
    └── static/index.html   - React single-page app
```

**Key Design Decisions:**
- **Flat database schema**: Simple, no complex relationships
- **Transaction-safe voting**: Votes wrapped in BEGIN/COMMIT for data integrity
- **Stateless API**: Each request includes all needed context
- **Immediate persistence**: No client-side caching, changes save instantly

### Frontend (React)

```
Components:
├── App                 - Main entry point, auth check
├── Auth                - Login/Register forms
├── RetroList           - Landing page, select retro to enter
└── RetroView           - Inside a retro
    ├── DraggableRankList - Drag-to-rank interface
    ├── Vote Tab        - Add events + rank them
    └── Results Tab     - View team priorities
```

**Key Features:**
- Auto-polling every 3 seconds for new events/votes
- localStorage for temporary drag state during reordering
- Auto-save on drag drop (no manual save needed)
- Visual drop indicators (green border + label)

## Data Model

```sql
-- Users
users (id, username, password_hash, created_at)

-- Retros (weekly retrospectives)
retros (id, title, created_by, created_at)

-- Events (what happened, what didn't, improvements)
events (id, retro_id, text, user_id, created_at)

-- Votes (team ranking of events)
votes (id, retro_id, event_id, user_id, rank, created_at)
  UNIQUE(retro_id, event_id, user_id)
```

**Key Constraints:**
- One vote per user per event per retro (UNIQUE constraint)
- Deleting event cascades to votes
- Votes ordered by (retro_id, event_id) for fast queries

## Ranking System

**How Borda Count Works:**
- Each user ranks events 1, 2, 3, ... (lower = higher priority)
- Team total = sum of all user ranks for that event
- Results sorted by total (lowest score = most important)

**Example:**
```
Event: "Fix login bug"
  User1: rank 1 (= 1 point)
  User2: rank 2 (= 2 points)
  User3: rank 1 (= 1 point)
  Total Score: 4 (most important)

Event: "Update docs"
  User1: rank 3 (= 3 points)
  User2: rank 1 (= 1 point)
  User3: rank 2 (= 2 points)
  Total Score: 6 (less important)
```

## API Reference

### Authentication
```
POST /api/register
  {"username": "alice", "password": "secret"}
  → {"success": true}

POST /api/login
  {"username": "alice", "password": "secret"}
  → {"success": true, "user": {id, username}}

POST /api/logout
  → {"success": true}

GET /api/me
  → {id, username}
```

### Retros
```
GET /api/retros
  → [{id, title, creator, created_at}, ...]

POST /api/retros
  {"title": "Week of Feb 10"}
  → {"success": true, "retro_id": 1}

GET /api/retros/<id>
  → {id, title, created_by, created_at}
```

### Events
```
GET /api/retros/<id>/events
  → [{id, text, username, created_at, vote_count}, ...]

POST /api/retros/<id>/events
  {"text": "Fixed auth bug"}
  → {"success": true, "event_id": 5}

DELETE /api/events/<id>
  → {"success": true}
```

### Voting
```
GET /api/retros/<id>/votes
  → {"votes": [{event_id, rank}, ...]}

POST /api/retros/<id>/votes
  {"votes": [{event_id: 1, rank: 1}, {event_id: 2, rank: 2}]}
  → {"success": true}

GET /api/retros/<id>/results
  → {
      "results": [{id, text, submitted_by, vote_count, total_rank, avg_rank}, ...],
      "user_votes": {event_id: rank, ...}
    }
```

## Development

### Adding Features

**Backend Example: New endpoint**
```python
@app.route('/api/retros/<int:retro_id>/export', methods=['GET'])
@login_required
def export_retro(retro_id):
    """Export retro results as CSV."""
    results = get_results(retro_id)
    # ... generate CSV ...
    return csv_data
```

**Frontend Example: New component**
```jsx
function ExportButton({ retroId }) {
  const handleExport = async () => {
    const res = await fetch(`/api/retros/${retroId}/export`);
    // ... download file ...
  };
  return <button onClick={handleExport}>Export CSV</button>;
}
```

### Testing

```bash
# Test database
python -c "from app import init_db; init_db(); print('DB initialized')"

# Manual API test
curl -X POST http://localhost:5003/api/register \
  -H "Content-Type: application/json" \
  -d '{"username": "test", "password": "test123"}'
```

## Deployment

### Production Setup

1. **Use a real database**: Replace SQLite with PostgreSQL
   ```python
   # In app.py
   DATABASE = os.environ['DATABASE_URL']  # PostgreSQL connection string
   ```

2. **Use a production server**: Replace Flask's dev server
   ```bash
   pip install gunicorn
   gunicorn -w 4 -b 0.0.0.0:8000 app:app
   ```

3. **Add HTTPS**: Use nginx as reverse proxy
   ```nginx
   server {
     listen 443 ssl;
     server_name retro.example.com;
     ssl_certificate /path/to/cert;
     ssl_certificate_key /path/to/key;
     
     location / {
       proxy_pass http://localhost:8000;
     }
   }
   ```

4. **Environment variables**: Don't commit secrets
   ```bash
   export SECRET_KEY="$(openssl rand -hex 32)"
   export DATABASE_URL="postgresql://..."
   python app.py
   ```

## Troubleshooting

**Rankings not saving:**
- Check browser console for errors
- Verify API is running (`curl http://localhost:5003/api/me`)
- Check database file exists (retro.db)

**Drag-and-drop not working:**
- Ensure modern browser (Chrome, Firefox, Safari 13+)
- Clear browser cache and reload
- Check for JavaScript errors in console

**Events not appearing:**
- Refresh the page (data syncs every 3 seconds)
- Check that retro is selected
- Verify event text wasn't empty

## Future Ideas

- [ ] Export retro as PDF/CSV
- [ ] Category filtering (went well vs improvements)
- [ ] Comments on events
- [ ] Team statistics (who votes most, etc.)
- [ ] Dark mode
- [ ] Mobile app

## License

MIT - Feel free to use, modify, and distribute.

## Contributing

Contributions welcome! Please:
1. Fork the repo
2. Create a feature branch
3. Add tests if applicable
4. Submit a pull request

---

Built with ❤️ for better team retrospectives.
