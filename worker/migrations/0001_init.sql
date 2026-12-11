CREATE TABLE users(name TEXT PRIMARY KEY, display TEXT NOT NULL, pw_hash TEXT NOT NULL,
 pw_salt TEXT NOT NULL, pw_iter INTEGER NOT NULL, created_at INTEGER NOT NULL,
 created_ip TEXT, last_login INTEGER);
CREATE TABLE mails(id INTEGER PRIMARY KEY AUTOINCREMENT, to_user TEXT NOT NULL,
 from_name TEXT NOT NULL, subject TEXT NOT NULL, body TEXT NOT NULL,
 created_at INTEGER NOT NULL, sent_sid TEXT, sent_resp INTEGER);
CREATE INDEX users_created ON users(created_at);
CREATE INDEX users_ip_created ON users(created_ip, created_at);
CREATE INDEX mails_recipient ON mails(to_user, id);
CREATE INDEX mails_sender_created ON mails(from_name, created_at);
-- Delivery deletes mailbox rows; retain only sender/time for the rolling send limit.
CREATE TABLE mail_sends(id INTEGER PRIMARY KEY AUTOINCREMENT, from_name TEXT NOT NULL, created_at INTEGER NOT NULL);
CREATE INDEX mail_sends_sender_created ON mail_sends(from_name, created_at);
