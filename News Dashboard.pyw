"""Double-click to open the local dashboard using the project environment."""
from pathlib import Path
import subprocess

root = Path(__file__).resolve().parent
subprocess.Popen([root / '.venv/Scripts/pythonw.exe', root / 'dashboard_server.py'], cwd=root)
