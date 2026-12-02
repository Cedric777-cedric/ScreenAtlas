CREATE TABLE submissions (participant TEXT PRIMARY KEY NOT NULL, receipt TEXT NOT NULL UNIQUE, payload TEXT NOT NULL, created_at TEXT NOT NULL);
