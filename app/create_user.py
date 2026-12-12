"""Create a faculty or admin account (students can sign up on the login page).
Usage:  python -m app.create_user NAME PASSWORD faculty
        python -m app.create_user asha StrongPass1 student lm,os"""
import sys
from . import auth

if len(sys.argv) < 4:
    sys.exit(__doc__)
try:
    auth.create_user(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4] if len(sys.argv) > 4 else "")
    print(f"Created {sys.argv[3]} account: {sys.argv[1]}")
except ValueError as e:
    sys.exit(f"Error: {e}")
