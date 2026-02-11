# Contributing to Team Retro Tool

We'd love your contributions! Whether it's bug fixes, features, or documentation improvements.

## Getting Started

1. **Fork the repository**
   ```bash
   git clone https://github.com/yourusername/team-retro-tool.git
   cd team-retro-tool
   ```

2. **Set up development environment**
   ```bash
   cd backend
   python -m venv venv
   source venv/bin/activate  # On Windows: venv\Scripts\activate
   pip install -r requirements.txt
   ```

3. **Run the server**
   ```bash
   python app.py
   ```
   Visit `http://localhost:5003`

## Code Style

### Python (Backend)

- Use **docstrings** for all functions and classes
- Follow **PEP 8** style guide
- Use type hints where practical
- Keep functions focused and small

Example:
```python
def create_event(retro_id, user_id, text):
    """
    Create a new event in a retrospective.
    
    Args:
        retro_id (int): The retrospective ID
        user_id (int): The user submitting the event
        text (str): Event description
        
    Returns:
        int: The newly created event ID
    """
    db = get_db()
    cursor = db.execute(
        'INSERT INTO events (retro_id, user_id, text) VALUES (?, ?, ?)',
        (retro_id, user_id, text)
    )
    db.commit()
    return cursor.lastrowid
```

### JavaScript/React (Frontend)

- Use **descriptive component names**
- Keep components small and focused
- Add comments for complex logic
- Use meaningful variable names

Example:
```jsx
// DraggableRankList: Allows users to drag events to rank by priority
function DraggableRankList({ events, userVotes, onReorder, retroId }) {
  const handleDrop = (e, targetIdx) => {
    e.preventDefault();
    // ... drag-and-drop logic ...
  };
  
  return (
    <div>
      {/* Ranked items in order */}
    </div>
  );
}
```

## Making Changes

### For Bug Fixes

1. Create a branch: `git checkout -b fix/issue-description`
2. Make your changes with clear commits
3. Test thoroughly
4. Submit a PR with description of the fix

### For Features

1. Open an issue first to discuss the feature
2. Create a branch: `git checkout -b feature/feature-name`
3. Implement the feature with tests
4. Update README if needed
5. Submit a PR

### Commit Messages

Use clear, descriptive commit messages:
```
git commit -m "Fix: drag-and-drop not working in Firefox"
git commit -m "Feature: Add export as CSV"
git commit -m "Docs: Update API reference"
```

## Testing

### Manual Testing

1. **Test authentication**
   - Register new account
   - Login with correct/incorrect credentials
   - Logout

2. **Test retro workflow**
   - Create retro
   - Add events
   - Drag to rank
   - Verify results

3. **Test with multiple users**
   - Open two browser windows
   - Have each user vote
   - Verify aggregated results are correct

### Database Testing

```bash
# Test with fresh database
rm retro.db
python app.py
# Test flow above
```

## Pull Request Process

1. **Update documentation** if needed
2. **Test your changes** thoroughly
3. **Write clear PR description**
   - What problem does this solve?
   - How did you test it?
   - Any breaking changes?
4. **Reference related issues** if applicable
5. **Wait for code review** before merging

Example PR:
```markdown
## Description
Fixes issue #42: Drag-and-drop not working in Firefox

## Changes
- Fixed drag event listeners in DraggableRankList
- Added preventDefault() to dragover handler
- Tested in Firefox 115+, Chrome, Safari

## Testing
- Manual test: dragged items 5+ positions
- Verified data saves to server
- Tested with 0, 1, 5, 50 events
```

## Reporting Issues

When reporting a bug, include:
1. **Steps to reproduce**
2. **Expected behavior**
3. **Actual behavior**
4. **Browser and OS** you're using
5. **Screenshots/videos** if helpful

Example:
```markdown
## Bug: Items revert after drag

**Steps:**
1. Create retro
2. Add 3 events
3. Drag event to different position
4. Wait 3+ seconds

**Expected:** Event stays in new position

**Actual:** Event reverts to original position after 3 seconds

**Environment:** Chrome 120, MacOS 13

**Screenshot:** [attached]
```

## Documentation

We accept documentation improvements!

- Fix typos or unclear explanations
- Add examples or clarifications
- Improve API documentation
- Add troubleshooting tips

---

Thank you for contributing! 🎉
