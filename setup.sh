#!/bin/bash
# Setup script for Team Retro Tool development

set -e

echo "🚀 Setting up Team Retro Tool..."

# Check Python version
if ! command -v python3 &> /dev/null; then
    echo "❌ Python 3 is required. Please install it first."
    exit 1
fi

echo "✓ Python 3 found"

# Create virtual environment
echo "📦 Creating virtual environment..."
cd backend
python3 -m venv venv
source venv/bin/activate

# Install dependencies
echo "📚 Installing dependencies..."
pip install --upgrade pip
pip install -r requirements.txt

# Initialize database
echo "🗄️  Initializing database..."
python3 << 'EOF'
from app import init_db
init_db()
print("✓ Database initialized")
EOF

echo ""
echo "✅ Setup complete!"
echo ""
echo "To start the server:"
echo "  cd backend"
echo "  source venv/bin/activate"
echo "  python app.py"
echo ""
echo "Then visit: http://localhost:5003"
