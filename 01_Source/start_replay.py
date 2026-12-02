"""Run the course replay in a new local database, never the original study DB."""
from pathlib import Path
import sys
import study_server
if __name__ == '__main__':
    root=Path(__file__).resolve().parent
    print('COURSE REPLAY ONLY: not the original 20-person study; use QA first.')
    sys.argv=['study_server.py','--host','127.0.0.1','--port','8787','--db',str(root/'study/course_replay.sqlite3')]
    study_server.main()
